from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol

from jsonschema import Draft202012Validator
from pydantic import BaseModel

from helios_core.mcp import HELIOS_COST, McpError
from helios_gateway.client import InputRequired, McpClient
from helios_gateway.descriptors import CapabilityDescriptor, describe
from helios_gateway.grants import GrantError, GrantSigner, ToolsetGrant
from helios_gateway.transports import HttpTransport, InProcessTransport, StdioTransport, Transport, TransportError
from helios_prov import (
    ActorRef,
    Cost,
    EntityRef,
    PayloadStore,
    ProvenanceLedger,
    ProvEvent,
    ProvEventDraft,
    TraceContext,
    payload_ref,
    put_json,
    utcnow,
)

POLICY = "read-only-v2"


class GatewayError(Exception):
    pass


class PolicyDenied(GatewayError):
    ...


class SchemaViolation(GatewayError):
    ...


class ToolCallFailed(GatewayError):
    ...


@dataclass
class ServerConfig:
    alias: str
    transport: Literal["stdio", "http", "inprocess"]
    command: list[str] | None = None
    url: str | None = None
    handler: Callable[..., Any] | None = None
    env: dict[str, str] | None = None
    trust_tier: str = "verified"
    timeout_s: float = 30.0

    def open(self) -> Transport:
        if self.transport == "stdio" and self.command:
            return StdioTransport(self.command, env=self.env, timeout_s=self.timeout_s)
        if self.transport == "http" and self.url:
            return HttpTransport(self.url, timeout_s=self.timeout_s)
        if self.transport == "inprocess" and self.handler:
            return InProcessTransport(self.handler)
        raise ValueError(f"server {self.alias!r}: incomplete {self.transport} configuration")


class ToolResult(BaseModel):
    tool_ref: str
    is_error: bool
    structured: Any | None
    content: list[dict[str, Any]]
    latency_ms: int
    event_id: str
    result_ref: str | None = None


class ResourceResult(BaseModel):
    uri: str
    contents: list[dict[str, Any]]
    ttl_ms: int | None
    cache_scope: str | None
    event_id: str

    def parse_json(self) -> Any:
        return json.loads(self.contents[0]["text"])


def schema_errors(schema: dict[str, Any], instance: Any) -> list[str]:
    errors = Draft202012Validator(schema).iter_errors(instance)
    return [f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}"
            for e in sorted(errors, key=lambda e: (list(map(str, e.absolute_path)), e.message))]


class Budget(Protocol):
    def reserve(self, node_id: str, usd: Decimal, tokens: int = 0) -> Any: ...

    def settle(self, reservation: Any, usd: Decimal, tokens: int, *, cause_event_id: str | None = None) -> Any: ...

    def release(self, reservation: Any) -> None: ...


class McpGateway:
    ACTOR = ActorRef(kind="system", id="helios-gateway", version="0.0.1")

    def __init__(self, *, ledger: ProvenanceLedger, payloads: PayloadStore, tenant_id: str = "local",
                 signer: GrantSigner | None = None, budget: Budget | None = None) -> None:
        self._ledger = ledger
        self._payloads = payloads
        self._tenant_id = tenant_id
        self._signer = signer or GrantSigner()
        self._budget = budget
        self._servers: dict[str, ServerConfig] = {}
        self._clients: dict[str, McpClient] = {}
        self._descriptors: dict[str, CapabilityDescriptor] = {}
        self._owner: dict[str, str] = {}
        self._quarantined: set[str] = set()
        self._lock = threading.Lock()

    def add_server(self, config: ServerConfig) -> None:
        self._servers[config.alias] = config

    def has_server(self, alias: str) -> bool:
        return alias in self._servers

    def connect(self, alias: str) -> McpClient:
        with self._lock:
            client = self._clients.get(alias)
            if client is None:
                client = McpClient(self._servers[alias].open())
                try:
                    client.connect()
                except Exception:
                    client.close()
                    raise
                self._clients[alias] = client
            return client

    def introspect(self, alias: str, *, run_id: str) -> list[CapabilityDescriptor]:
        started = utcnow()
        client = self.connect(alias)
        server = client.server
        assert server is not None
        tools, cache = client.list_tools() if "tools" in server.capabilities else ([], {})
        templates = client.list_resource_templates() if "resources" in server.capabilities else []
        cfg = self._servers[alias]
        descriptors = [describe(t, server_name=server.name, server_version=server.version, trust_tier=cfg.trust_tier)
                       for t in sorted(tools, key=lambda t: t["name"])]
        changed = []
        for d in descriptors:
            previous = self._descriptors.get(d.tool_ref)
            if previous is not None and previous.descriptor_hash != d.descriptor_hash:
                self._quarantined.add(d.tool_ref)
                changed.append(d.tool_ref)
            self._descriptors[d.tool_ref] = d
            self._owner[d.tool_ref] = alias
        listing_ref = put_json(self._payloads, {"server": server.model_dump(mode="json"), "tools": tools,
                                                "resource_templates": templates})
        self._ledger.append(ProvEventDraft(
            tenant_id=self._tenant_id, run_id=run_id, type="capability.discovered", actor=self.ACTOR,
            activity={
                "server_alias": alias, "server_name": server.name, "server_version": server.version,
                "protocol_version": server.protocol_version, "mode": server.mode, "trust_tier": cfg.trust_tier,
                "tools": {d.tool_ref: d.descriptor_hash for d in descriptors}, "quarantined": changed,
                "resource_templates": sorted(t.get("uriTemplate", "") for t in templates),
                "list_ttl_ms": cache.get("ttl_ms"), "list_cache_scope": cache.get("cache_scope"),
            },
            outputs=[payload_ref(listing_ref, role="tools/list")],
            started_at=started, ended_at=utcnow(),
        ))
        return descriptors

    def descriptor(self, tool_ref: str) -> CapabilityDescriptor:
        return self._descriptors[tool_ref]

    def find_tool(self, name: str, *, alias: str | None = None) -> CapabilityDescriptor:
        for ref, d in self._descriptors.items():
            if d.name == name and (alias is None or self._owner[ref] == alias):
                return d
        raise KeyError(f"no introspected tool named {name!r}")

    def mint_grant(self, *, run_id: str, tool_refs: Iterable[str], ttl: timedelta = timedelta(minutes=30),
                   actor: ActorRef | None = None, resources: dict[str, list[str]] | None = None) -> ToolsetGrant:
        refs = list(tool_refs)
        resources = {alias: list(prefixes) for alias, prefixes in (resources or {}).items()}
        reasons: dict[str, str] = {}
        for ref in refs:
            d = self._descriptors.get(ref)
            if d is None:
                reasons[ref] = "unknown tool (introspect its server first)"
            elif ref in self._quarantined:
                reasons[ref] = "quarantined: descriptor changed since it was first seen"
            elif not d.schemas_valid:
                reasons[ref] = "tool declares an invalid JSON Schema"
            elif not d.read_only:
                reasons[ref] = "not read-only; only read-only tools are permitted"
        for alias, prefixes in resources.items():
            client = self._clients.get(alias)
            if client is None or client.server is None or "resources" not in client.server.capabilities:
                reasons[f"resources:{alias}"] = "server unknown or does not offer resources (introspect it first)"
            elif not prefixes or any(not p or "://" not in p for p in prefixes):
                reasons[f"resources:{alias}"] = "resource grants need explicit URI prefixes"
        grant = None if reasons else self._signer.mint(
            tenant_id=self._tenant_id, run_id=run_id, ttl=ttl, resources=resources,
            tools={ref: self._descriptors[ref].descriptor_hash for ref in refs},
        )
        now = utcnow()
        self._ledger.append(ProvEventDraft(
            tenant_id=self._tenant_id, run_id=run_id, type="policy.decision", actor=self.ACTOR,
            activity={
                "action": "mint_grant", "policy": POLICY, "decision": "deny" if reasons else "permit",
                "tools": refs, "resources": resources, "reasons": reasons, "requested_by": actor.id if actor else None,
                "grant_id": grant.grant_id if grant else None,
                "expires_at": grant.expires_at.isoformat() if grant else None,
            },
            started_at=now, ended_at=now,
        ))
        if grant is None:
            raise PolicyDenied("; ".join(f"{ref}: {why}" for ref, why in reasons.items()))
        return grant

    def call_tool(self, grant: ToolsetGrant, tool_ref: str, arguments: dict[str, Any], *, run_id: str,
                  actor: ActorRef, trace: TraceContext | None = None, budget_node: str | None = None,
                  budget: Budget | None = None) -> ToolResult:
        started = utcnow()
        args_ref = put_json(self._payloads, arguments)
        activity: dict[str, Any] = {"tool_ref": tool_ref, "via": self.ACTOR.id, "grant_id": grant.grant_id}

        def record(status: str, *, result_ref: str | None = None, cost: Cost | None = None,
                   ended: datetime | None = None, **extra: Any) -> ProvEvent:
            return self._ledger.append(ProvEventDraft(
                tenant_id=self._tenant_id, run_id=run_id, type="tool.call", actor=actor,
                activity={**activity, "status": status, **extra},
                inputs=[payload_ref(args_ref, role="arguments")],
                outputs=[payload_ref(result_ref, role="result")] if result_ref else [],
                started_at=started, ended_at=ended or utcnow(), cost=cost or Cost(), trace=trace,
            ))

        problem = self._authorize(grant, tool_ref, run_id)
        if problem:
            record("denied", reason=problem)
            raise PolicyDenied(problem)
        d = self._descriptors[tool_ref]
        client = self.connect(self._owner[tool_ref])
        server = client.server
        assert server is not None
        activity.update(descriptor_hash=d.descriptor_hash, server_name=server.name, server_version=server.version,
                        protocol_version=server.protocol_version, mode=server.mode)

        if errors := schema_errors(d.input_schema, arguments):
            record("invalid_arguments", schema_errors=errors[:5])
            raise SchemaViolation(f"{tool_ref}: arguments do not match inputSchema: {errors[0]}")

        declared = Decimal(str((d.cost or {}).get("usd_per_call", 0)))
        meter = budget if budget is not None else self._budget
        budgeted = meter is not None and budget_node is not None
        reservation = None
        if budgeted and declared > 0:
            try:
                reservation = meter.reserve(budget_node, declared)  # type: ignore[union-attr,arg-type]
            except Exception as exc:
                record("over_budget", reason=str(exc)[:300])
                raise PolicyDenied(f"{tool_ref}: {exc}") from exc

        meta = {k: v for k, v in {"traceparent": trace.traceparent if trace else None,
                                  "tracestate": trace.tracestate if trace else None}.items() if v}
        try:
            result = client.call_tool(d.name, arguments, meta=meta or None)
        except InputRequired as exc:
            if reservation is not None:
                meter.release(reservation)  # type: ignore[union-attr]
            record("input_required_unsupported")
            raise ToolCallFailed(f"{tool_ref}: server asked for more input; multi round-trip is not supported") from exc
        except (McpError, TransportError) as exc:
            if reservation is not None:
                meter.release(reservation)  # type: ignore[union-attr]
            record("error", error=str(exc)[:300])
            raise ToolCallFailed(f"{tool_ref}: {exc}") from exc
        ended = utcnow()
        latency_ms = int((ended - started).total_seconds() * 1000)

        result_ref = put_json(self._payloads, result)
        is_error = bool(result.get("isError"))
        structured = result.get("structuredContent")
        out_errors: list[str] = []
        if not is_error and d.output_schema is not None:
            out_errors = ["structuredContent is missing"] if structured is None else schema_errors(d.output_schema, structured)
        status = "tool_error" if is_error else ("output_schema_violation" if out_errors else "ok")
        reported = ((result.get("_meta") or {}).get(HELIOS_COST) or {}).get("usd")
        usd = Decimal(str(reported)) if reported is not None else declared
        event = record(status, result_ref=result_ref, ended=ended, is_error=is_error, schema_errors=out_errors[:5],
                       cost_basis="reported" if reported is not None else "declared",
                       cost=Cost(usd=usd, latency_ms=latency_ms))
        if budgeted and (reservation is not None or usd > 0):
            reservation = reservation or meter.reserve(budget_node, Decimal("0"))  # type: ignore[union-attr,arg-type]
            meter.settle(reservation, usd, 0, cause_event_id=event.id)  # type: ignore[union-attr]
        if out_errors:
            raise SchemaViolation(f"{tool_ref}: result does not match outputSchema: {out_errors[0]}")
        return ToolResult(tool_ref=tool_ref, is_error=is_error, structured=structured,
                          content=result.get("content") or [], latency_ms=latency_ms, event_id=event.id,
                          result_ref=result_ref)

    def read_resource(self, grant: ToolsetGrant, alias: str, uri: str, *, run_id: str, actor: ActorRef,
                      trace: TraceContext | None = None) -> ResourceResult:
        started = utcnow()
        activity: dict[str, Any] = {"uri": uri, "server_alias": alias, "via": self.ACTOR.id, "grant_id": grant.grant_id}

        def record(status: str, *, contents_ref: str | None = None, **extra: Any) -> ProvEvent:
            return self._ledger.append(ProvEventDraft(
                tenant_id=self._tenant_id, run_id=run_id, type="resource.read", actor=actor,
                activity={**activity, "status": status, **extra},
                inputs=[EntityRef(uri=uri, role="resource")],
                outputs=[payload_ref(contents_ref, role="contents")] if contents_ref else [],
                started_at=started, ended_at=utcnow(), cost=Cost(latency_ms=int((utcnow() - started).total_seconds() * 1000)),
                trace=trace,
            ))

        problem = self._check_grant(grant, run_id)
        if problem is None and not any(uri.startswith(p) for p in grant.resources.get(alias, [])):
            problem = "resource is not covered by the grant"
        if problem:
            record("denied", reason=problem)
            raise PolicyDenied(problem)
        client = self.connect(alias)
        server = client.server
        assert server is not None
        activity.update(server_name=server.name, server_version=server.version,
                        protocol_version=server.protocol_version, mode=server.mode)
        meta = {"traceparent": trace.traceparent} if trace and trace.traceparent else None
        try:
            result = client.read_resource(uri, meta=meta)
        except (McpError, TransportError) as exc:
            record("error", error=str(exc)[:300])
            raise ToolCallFailed(f"{uri}: {exc}") from exc
        contents = result.get("contents") or []
        event = record("ok", contents_ref=put_json(self._payloads, result),
                       mime_types=sorted({c.get("mimeType", "") for c in contents}),
                       ttl_ms=result.get("ttlMs"), cache_scope=result.get("cacheScope"))
        return ResourceResult(uri=uri, contents=contents, ttl_ms=result.get("ttlMs"),
                              cache_scope=result.get("cacheScope"), event_id=event.id)

    def _check_grant(self, grant: ToolsetGrant, run_id: str) -> str | None:
        try:
            self._signer.verify(grant)
        except GrantError as exc:
            return str(exc)
        if grant.tenant_id != self._tenant_id or grant.run_id != run_id:
            return "grant was issued for a different tenant or run"
        return None

    def _authorize(self, grant: ToolsetGrant, tool_ref: str, run_id: str) -> str | None:
        if problem := self._check_grant(grant, run_id):
            return problem
        pinned = grant.tools.get(tool_ref)
        if pinned is None:
            return "tool is not covered by the grant"
        d = self._descriptors.get(tool_ref)
        if d is None:
            return "unknown tool"
        if tool_ref in self._quarantined or d.descriptor_hash != pinned:
            return "tool descriptor changed since the grant was minted"
        return None

    def close(self) -> None:
        with self._lock:
            for client in self._clients.values():
                client.close()
            self._clients.clear()
