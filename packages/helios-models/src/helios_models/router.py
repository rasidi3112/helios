from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol

import httpx
from pydantic import BaseModel, Field

from helios_core import canonical_json
from helios_models.budget import BudgetLedger
from helios_models.pricing import PRICES, Price, TokenUsage, estimate_cost
from helios_prov import (
    ActorRef,
    Cost,
    PayloadStore,
    ProvenanceLedger,
    ProvEventDraft,
    TraceContext,
    payload_ref,
    put_json,
    utcnow,
)

Provider = Literal["anthropic", "openai_compatible", "fake"]


@dataclass(frozen=True)
class ModelBinding:
    provider: Provider
    model: str
    effort: str | None = None
    max_tokens: int = 16000
    base_url: str | None = None
    api_key_env: str = "OPENAI_API_KEY"

    @classmethod
    def parse(cls, spec: str, *, effort: str | None = None) -> ModelBinding:
        if spec.startswith("openai:"):
            model, sep, base_url = spec[len("openai:"):].partition("@")
            if not sep or not model or not base_url:
                raise ValueError("expected openai:<model>@<base_url>")
            return cls("openai_compatible", model, base_url=base_url)
        if spec.startswith("fake:"):
            return cls("fake", spec[len("fake:"):] or "fake")
        model = spec.removeprefix("anthropic:")
        return cls("anthropic", model, effort=effort)


class ModelRequest(BaseModel):
    system: str | None = None
    messages: list[dict[str, Any]]
    max_tokens: int | None = None
    output_schema: dict[str, Any] | None = None


class ModelResponse(BaseModel):
    text: str
    model: str
    stop_reason: str | None
    usage: TokenUsage
    raw: dict[str, Any] = Field(repr=False)
    fallback_used: bool = False
    iterations: list[dict[str, Any]] = Field(default_factory=list)

    model_config = {"arbitrary_types_allowed": True}


class ModelAdapter(Protocol):
    provider: str

    def complete(self, binding: ModelBinding, request: ModelRequest) -> ModelResponse: ...


FALLBACK_MODELS = frozenset({"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"})
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicAdapter:
    provider = "anthropic"

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic()
        return self._client

    def complete(self, binding: ModelBinding, request: ModelRequest) -> ModelResponse:
        client = self._get_client()
        kwargs: dict[str, Any] = {
            "model": binding.model,
            "max_tokens": request.max_tokens or binding.max_tokens,
            "messages": request.messages,
        }
        if request.system:
            kwargs["system"] = request.system
        output_config: dict[str, Any] = {}
        if binding.effort:
            output_config["effort"] = binding.effort
        if request.output_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": request.output_schema}
        if output_config:
            kwargs["output_config"] = output_config
        if binding.model in FALLBACK_MODELS:
            message = client.beta.messages.create(**kwargs, betas=[FALLBACK_BETA], fallbacks="default")
        else:
            message = client.messages.create(**kwargs)

        raw = json.loads(message.to_json())
        text = "".join(block.text for block in message.content if getattr(block, "type", None) == "text")
        usage = message.usage
        iterations = raw.get("usage", {}).get("iterations") or []
        return ModelResponse(
            text=text,
            model=message.model,
            stop_reason=message.stop_reason,
            usage=TokenUsage(
                input_tokens=usage.input_tokens or 0,
                output_tokens=usage.output_tokens or 0,
                cache_read_tokens=getattr(usage, "cache_read_input_tokens", None) or 0,
                cache_write_tokens=getattr(usage, "cache_creation_input_tokens", None) or 0,
            ),
            raw=raw,
            fallback_used=any(it.get("type") == "fallback_message" for it in iterations),
            iterations=iterations,
        )


class OpenAICompatibleAdapter:
    provider = "openai_compatible"

    def __init__(self, client: httpx.Client | None = None, timeout_s: float = 120.0) -> None:
        self._client = client or httpx.Client(timeout=timeout_s)

    def complete(self, binding: ModelBinding, request: ModelRequest) -> ModelResponse:
        if not binding.base_url:
            raise ValueError("OpenAI-compatible binding needs base_url")
        headers = {"Content-Type": "application/json"}
        if key := os.environ.get(binding.api_key_env):
            headers["Authorization"] = f"Bearer {key}"
        messages = ([{"role": "system", "content": request.system}] if request.system else []) + request.messages
        body: dict[str, Any] = {"model": binding.model, "messages": messages,
                                "max_tokens": request.max_tokens or binding.max_tokens}
        if request.output_schema is not None:
            body["response_format"] = {"type": "json_object"}
        resp = self._client.post(binding.base_url.rstrip("/") + "/chat/completions", json=body, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        choice = data["choices"][0]
        u = data.get("usage") or {}
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        return ModelResponse(
            text=choice["message"].get("content") or "",
            model=data.get("model") or binding.model,
            stop_reason=choice.get("finish_reason"),
            usage=TokenUsage(
                input_tokens=max(0, (u.get("prompt_tokens") or 0) - cached),
                output_tokens=u.get("completion_tokens") or 0,
                cache_read_tokens=cached,
            ),
            raw=data,
        )


class FakeAdapter:
    provider = "fake"

    def __init__(self, text: str = "(fake model output)", usage: TokenUsage | None = None) -> None:
        self.text = text
        self.usage = usage or TokenUsage(input_tokens=120, output_tokens=40)
        self.requests: list[ModelRequest] = []

    def complete(self, binding: ModelBinding, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        return ModelResponse(text=self.text, model=binding.model, stop_reason="end_turn", usage=self.usage,
                             raw={"fake": True, "model": binding.model, "text": self.text})


class ModelRouter:
    def __init__(
        self,
        *,
        ledger: ProvenanceLedger,
        payloads: PayloadStore,
        budget: BudgetLedger,
        tenant_id: str = "local",
        adapters: Mapping[str, ModelAdapter] | None = None,
        prices: dict[str, Price] | None = None,
    ) -> None:
        self._ledger = ledger
        self._payloads = payloads
        self._budget = budget
        self._tenant_id = tenant_id
        self._adapters: dict[str, ModelAdapter] = dict(adapters) if adapters else {
            "anthropic": AnthropicAdapter(),
            "openai_compatible": OpenAICompatibleAdapter(),
        }
        self._prices = prices or PRICES

    def call(
        self,
        binding: ModelBinding,
        request: ModelRequest,
        *,
        run_id: str,
        budget_node: str,
        actor: ActorRef,
        trace: TraceContext | None = None,
    ) -> ModelResponse:
        adapter = self._adapters.get(binding.provider)
        if adapter is None:
            raise ValueError(f"no adapter registered for provider {binding.provider!r}")
        max_tokens = request.max_tokens or binding.max_tokens
        request_record = {
            "provider": binding.provider, "model": binding.model, "effort": binding.effort, "max_tokens": max_tokens,
            "system": request.system, "messages": request.messages, "output_schema": request.output_schema,
        }
        est_input = math.ceil(len(canonical_json(request_record)) / 3)
        est_usd, _ = estimate_cost(binding.model, TokenUsage(input_tokens=est_input, output_tokens=max_tokens), self._prices)
        reservation = self._budget.reserve(budget_node, est_usd, est_input + max_tokens)

        request_ref = put_json(self._payloads, request_record)
        started = utcnow()
        try:
            response = adapter.complete(binding, request)
        except Exception as exc:
            self._budget.release(reservation)
            self._ledger.append(ProvEventDraft(
                tenant_id=self._tenant_id, run_id=run_id, type="model.call", actor=actor,
                activity={"provider": binding.provider, "requested_model": binding.model, "effort": binding.effort,
                          "status": "error", "error": type(exc).__name__, "budget_node_id": budget_node},
                inputs=[payload_ref(request_ref, role="request")],
                started_at=started, ended_at=utcnow(), cost=Cost(), trace=trace,
            ))
            raise
        ended = utcnow()

        usd, priced, basis = self._price(response)
        response_ref = put_json(self._payloads, response.raw)
        event = self._ledger.append(ProvEventDraft(
            tenant_id=self._tenant_id, run_id=run_id, type="model.call", actor=actor,
            activity={
                "provider": binding.provider, "requested_model": binding.model, "model": response.model,
                "effort": binding.effort, "max_tokens": max_tokens, "stop_reason": response.stop_reason,
                "fallback_used": response.fallback_used, "priced": priced, "cost_basis": basis,
                "status": "ok", "budget_node_id": budget_node,
            },
            inputs=[payload_ref(request_ref, role="request")],
            outputs=[payload_ref(response_ref, role="response")],
            started_at=started, ended_at=ended, trace=trace,
            cost=Cost(
                input_tokens=response.usage.input_tokens, output_tokens=response.usage.output_tokens,
                cache_read_tokens=response.usage.cache_read_tokens, cache_write_tokens=response.usage.cache_write_tokens,
                usd=usd, latency_ms=int((ended - started).total_seconds() * 1000),
            ),
        ))
        self._budget.settle(reservation, usd, response.usage.total, cause_event_id=event.id)
        return response

    def _price(self, response: ModelResponse) -> tuple[Decimal, bool, str]:
        if response.iterations and all("input_tokens" in it for it in response.iterations):
            total, all_priced = Decimal("0"), True
            for it in response.iterations:
                usage = TokenUsage(
                    input_tokens=it.get("input_tokens") or 0, output_tokens=it.get("output_tokens") or 0,
                    cache_read_tokens=it.get("cache_read_input_tokens") or 0,
                    cache_write_tokens=it.get("cache_creation_input_tokens") or 0,
                )
                usd, priced = estimate_cost(it.get("model") or response.model, usage, self._prices)
                total, all_priced = total + usd, all_priced and priced
            return total, all_priced, "usage.iterations"
        usd, priced = estimate_cost(response.model, response.usage, self._prices)
        return usd, priced, "usage"
