import json
from decimal import Decimal

import anthropic
import httpx
import httpx2
import pytest

from helios_models import (
    PRICES,
    AnthropicAdapter,
    BudgetExceeded,
    BudgetLedger,
    FakeAdapter,
    ModelBinding,
    ModelRequest,
    ModelRouter,
    OpenAICompatibleAdapter,
    TokenUsage,
    estimate_cost,
)
from helios_prov import ActorRef, InMemoryLedger, InMemoryPayloadStore

ACTOR = ActorRef(kind="agent", id="agt_test", role="tester")
HELLO = ModelRequest(messages=[{"role": "user", "content": "hi"}])


def test_cost_estimates():
    assert estimate_cost("claude-opus-5-5", TokenUsage(input_tokens=1000, output_tokens=500)) == (Decimal("0.014000"), True)
    assert estimate_cost("claude-opus-5-5", TokenUsage(cache_read_tokens=1_000_000)) == (Decimal("0.200000"), True)
    assert estimate_cost("claude-haiku-5-5", TokenUsage(input_tokens=150_000, output_tokens=1000))[0] == Decimal("0.077500")
    assert estimate_cost("some-local-model", TokenUsage(input_tokens=10)) == (Decimal("0"), False)


def test_budget_allocate_reserve_settle():
    b = BudgetLedger()
    root = b.allocate(None, "run", Decimal("1.00"))
    child = b.allocate(root, "rq1", Decimal("0.40"))
    with pytest.raises(BudgetExceeded):
        b.allocate(root, "rq2", Decimal("0.70"))

    r = b.reserve(child, Decimal("0.30"))
    assert b.remaining(child) == Decimal("0.10")
    assert b.remaining(root) == Decimal("0.70")
    with pytest.raises(BudgetExceeded):
        b.reserve(child, Decimal("0.20"))

    status = b.settle(r, Decimal("0.25"), tokens=1000)
    assert status.spent_usd == Decimal("0.25") and not status.overrun
    assert b.remaining(child) == Decimal("0.15") and b.remaining(root) == Decimal("0.75")

    r2 = b.reserve(child, Decimal("0.05"))
    assert b.settle(r2, Decimal("0.08"), tokens=10).overrun

    r3 = b.reserve(child, Decimal("0.01"))
    b.release(r3)
    with pytest.raises(ValueError):
        b.release(r3)


def _router(budget_usd="1.00", adapter=None):
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    budget = BudgetLedger(ledger, tenant_id="t")
    node = budget.allocate(None, "run", Decimal(budget_usd), run_id="run_m")
    adapter = adapter or FakeAdapter(text="hello", usage=TokenUsage(input_tokens=1000, output_tokens=500))
    router = ModelRouter(ledger=ledger, payloads=payloads, budget=budget, tenant_id="t",
                         adapters={"fake": adapter}, prices={"fake-model": PRICES["claude-opus-5-5"]})
    return router, ledger, payloads, budget, node, adapter


def test_router_records_cost_and_provenance():
    router, ledger, payloads, budget, node, _ = _router()
    resp = router.call(ModelBinding("fake", "fake-model"), HELLO, run_id="run_m", budget_node=node, actor=ACTOR)
    assert resp.text == "hello"
    call, charge = ledger.events("run_m")
    assert (call.type, charge.type) == ("model.call", "budget.charge")
    assert call.cost.usd == Decimal("0.014000") and call.activity["priced"] is True
    assert call.cost.input_tokens == 1000 and call.cost.output_tokens == 500
    assert charge.activity["cause_event_id"] == call.id and charge.activity["actual_usd"] == "0.014000"
    assert budget.remaining(node) == Decimal("0.986")
    assert ledger.verify_run("run_m", payloads=payloads).ok


def test_router_refuses_calls_that_do_not_fit_the_budget():
    router, ledger, _, _, node, fake = _router(budget_usd="0.001")
    with pytest.raises(BudgetExceeded):
        router.call(ModelBinding("fake", "fake-model"), HELLO, run_id="run_m", budget_node=node, actor=ACTOR)
    assert fake.requests == [] and ledger.events("run_m") == []


def test_router_records_failed_calls_and_releases_budget():
    class Broken:
        provider = "fake"

        def complete(self, binding, request):
            raise RuntimeError("provider down")

    router, ledger, _, budget, node, _ = _router(adapter=Broken())
    with pytest.raises(RuntimeError):
        router.call(ModelBinding("fake", "fake-model"), HELLO, run_id="run_m", budget_node=node, actor=ACTOR)
    (event,) = ledger.events("run_m")
    assert event.activity["status"] == "error" and event.activity["error"] == "RuntimeError"
    assert budget.remaining(node) == Decimal("1.00")


def test_anthropic_adapter_through_the_real_sdk():
    captured = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        captured.update(path=request.url.path, headers=dict(request.headers), body=json.loads(request.content))
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "thinking", "thinking": "", "signature": "sig"},
                        {"type": "text", "text": "Khon Kaen is a province in Northeast Thailand."}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 200, "output_tokens": 50, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
        })

    client = anthropic.Anthropic(api_key="example-anthropic-key", max_retries=0,
                                 http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)))
    resp = AnthropicAdapter(client).complete(
        ModelBinding("anthropic", "claude-opus-5-5", effort="low", max_tokens=2000),
        ModelRequest(system="Be brief.", messages=[{"role": "user", "content": "Describe Khon Kaen."}]),
    )
    body = captured["body"]
    assert captured["path"] == "/v1/messages"
    assert body["model"] == "claude-opus-5-5" and body["max_tokens"] == 2000 and body["system"] == "Be brief."
    assert body["output_config"] == {"effort": "low"} and body["fallbacks"] == "default"
    assert "thinking" not in body and "temperature" not in body
    assert "server-side-fallback-2026-07-01" in captured["headers"]["anthropic-beta"]
    assert resp.text == "Khon Kaen is a province in Northeast Thailand."
    assert resp.stop_reason == "end_turn" and not resp.fallback_used
    assert estimate_cost(resp.model, resp.usage) == (Decimal("0.001800"), True)

    schema = {"type": "object", "properties": {"verdict": {"type": "string"}}, "required": ["verdict"],
              "additionalProperties": False}
    AnthropicAdapter(client).complete(
        ModelBinding("anthropic", "claude-opus-5-5", effort="low"),
        ModelRequest(messages=[{"role": "user", "content": "Check this."}], output_schema=schema),
    )
    assert captured["body"]["output_config"] == {"effort": "low", "format": {"type": "json_schema", "schema": schema}}


def test_openai_compatible_adapter():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(url=str(request.url), body=json.loads(request.content))
        return httpx.Response(200, json={
            "model": "qwen-local", "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 7, "prompt_tokens_details": {"cached_tokens": 10}},
        })

    adapter = OpenAICompatibleAdapter(client=httpx.Client(transport=httpx.MockTransport(handler)))
    resp = adapter.complete(ModelBinding.parse("openai:qwen-local@http://llm.local/v1"),
                            ModelRequest(system="Be brief.", messages=[{"role": "user", "content": "hi"}]))
    assert captured["url"] == "http://llm.local/v1/chat/completions"
    assert captured["body"]["messages"][0] == {"role": "system", "content": "Be brief."}
    assert resp.text == "ok" and resp.usage == TokenUsage(input_tokens=40, output_tokens=7, cache_read_tokens=10)


def test_binding_parse():
    assert ModelBinding.parse("claude-opus-5-5", effort="low") == ModelBinding("anthropic", "claude-opus-5-5", effort="low")
    assert ModelBinding.parse("fake:demo").provider == "fake"
    with pytest.raises(ValueError):
        ModelBinding.parse("openai:missing-url")
