from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

from helios_core import new_id
from helios_gateway import McpGateway
from helios_models import BudgetLedger, ModelBinding, ModelRequest, ModelRouter
from helios_prov import (
    ActorRef,
    PayloadStore,
    ProvenanceLedger,
    ProvEventDraft,
    TraceContext,
    payload_ref,
    put_json,
    utcnow,
)

ORCHESTRATOR = ActorRef(kind="system", id="lookup-orchestrator", version="0.0.1")
PLANNER = "lookup-fixed-v1"
SUMMARY_SYSTEM = (
    "You write one short paragraph for a field report. Use only the facts provided. "
    "Say plainly that the coordinates are approximate. Do not add facts."
)


@dataclass
class LookupResult:
    run_id: str
    query: str
    found: bool
    area: dict[str, Any] | None
    bbox: dict[str, Any] | None
    data_note: str | None
    server: dict[str, Any]
    tool_calls: int
    tool_latency_ms: int
    tool_usd: Decimal
    model_calls: int
    model_name: str | None
    model_input_tokens: int
    model_output_tokens: int
    model_usd: Decimal
    model_priced: bool
    summary: str | None
    total_usd: Decimal
    budget_usd: Decimal
    budget_remaining_usd: Decimal
    events: int
    chain_ok: bool
    head_hash: str | None
    chain_errors: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2, default=str)


def new_traceparent() -> str:
    return f"00-{os.urandom(16).hex()}-{os.urandom(8).hex()}-01"


def run_place_lookup(
    query: str,
    *,
    ledger: ProvenanceLedger,
    payloads: PayloadStore,
    gateway: McpGateway,
    tenant_id: str = "local",
    budget_usd: Decimal = Decimal("1.00"),
    router: ModelRouter | None = None,
    model: ModelBinding | None = None,
    budget: BudgetLedger | None = None,
    run_id: str | None = None,
) -> LookupResult:
    run_id = run_id or new_id("run")
    budget = budget or BudgetLedger(ledger, tenant_id=tenant_id)
    root = budget.allocate(None, f"run:{run_id}", budget_usd, run_id=run_id)
    trace = TraceContext(traceparent=new_traceparent())

    gateway.introspect("geo", run_id=run_id)
    resolve = gateway.find_tool("resolve_place", alias="geo")
    to_bbox = gateway.find_tool("admin_to_bbox", alias="geo")

    goal = {"produce": "geo:BBox", "have": [{"type": "geo:PlaceName", "value": query}]}
    plan = {
        "planner": PLANNER, "goal": goal,
        "steps": [
            {"id": "s1", "tool_ref": resolve.tool_ref, "descriptor_hash": resolve.descriptor_hash, "mode": "deterministic",
             "bindings": [{"param": "/properties/name", "source": "fact", "ref": "have/0"}],
             "produces": ["geo:AdminArea[*;1]", "geo:Point"]},
            {"id": "s2", "tool_ref": to_bbox.tool_ref, "descriptor_hash": to_bbox.descriptor_hash, "mode": "deterministic",
             "bindings": [{"param": "/properties/admin_area_id", "source": "step_output", "ref": "s1:/candidates/0/admin_area_id"}],
             "produces": ["geo:BBox"]},
        ],
        "edges": [["s1", "s2"]],
    }
    now = utcnow()
    ledger.append(ProvEventDraft(
        tenant_id=tenant_id, run_id=run_id, type="plan.compiled", actor=ORCHESTRATOR,
        activity={"planner": PLANNER, "goal": "geo:BBox", "steps": 2},
        inputs=[payload_ref(put_json(payloads, goal), role="goal")],
        outputs=[payload_ref(put_json(payloads, plan), role="plan")],
        started_at=now, ended_at=now, trace=trace,
    ))

    grant = gateway.mint_grant(run_id=run_id, tool_refs=[resolve.tool_ref, to_bbox.tool_ref], actor=ORCHESTRATOR)
    found = gateway.call_tool(grant, resolve.tool_ref, {"name": query}, run_id=run_id, actor=ORCHESTRATOR, trace=trace)
    candidates = [] if found.is_error else (found.structured or {}).get("candidates", [])
    area = candidates[0] if candidates else None
    box = note = None
    if area is not None:
        result = gateway.call_tool(grant, to_bbox.tool_ref, {"admin_area_id": area["admin_area_id"]},
                                   run_id=run_id, actor=ORCHESTRATOR, trace=trace)
        if not result.is_error:
            box, note = result.structured["bbox"], result.structured.get("note")

    summary = None
    if router is not None and model is not None and area is not None and box is not None:
        facts = {"name": area["name"], "local_name": area.get("local_name"), "country": area["country"],
                 "point": area["point"], "bbox_wgs84": box, "data_note": note}
        response = router.call(
            model,
            ModelRequest(system=SUMMARY_SYSTEM, max_tokens=4000,
                         messages=[{"role": "user", "content": "Facts:\n" + json.dumps(facts, ensure_ascii=False)}]),
            run_id=run_id, budget_node=root, trace=trace,
            actor=ActorRef(kind="agent", id=new_id("agt"), role="summarizer", model=model.model),
        )
        summary = response.text if response.stop_reason != "refusal" else None

    report = ledger.verify_run(run_id, payloads=payloads)
    events = ledger.events(run_id)
    tool_events = [e for e in events if e.type == "tool.call"]
    model_events = [e for e in events if e.type == "model.call"]
    discovered = next(e for e in events if e.type == "capability.discovered")
    tool_usd = sum((e.cost.usd for e in tool_events if e.cost), Decimal("0"))
    model_usd = sum((e.cost.usd for e in model_events if e.cost), Decimal("0"))
    return LookupResult(
        run_id=run_id, query=query, found=area is not None and box is not None, area=area, bbox=box, data_note=note,
        server={k: discovered.activity[k] for k in ("server_name", "server_version", "protocol_version", "mode")},
        tool_calls=len(tool_events),
        tool_latency_ms=sum(e.cost.latency_ms or 0 for e in tool_events if e.cost),
        tool_usd=tool_usd,
        model_calls=len(model_events),
        model_name=model_events[-1].activity.get("model") if model_events else None,
        model_input_tokens=sum(e.cost.input_tokens + e.cost.cache_read_tokens + e.cost.cache_write_tokens
                               for e in model_events if e.cost),
        model_output_tokens=sum(e.cost.output_tokens for e in model_events if e.cost),
        model_usd=model_usd,
        model_priced=all(e.activity.get("priced") for e in model_events),
        summary=summary,
        total_usd=tool_usd + model_usd,
        budget_usd=budget_usd,
        budget_remaining_usd=budget.remaining(root),
        events=report.events, chain_ok=report.ok, head_hash=report.head_hash, chain_errors=report.errors,
    )


def format_result(r: LookupResult, *, db_url: str, payload_dir: str, transport: str) -> str:
    lines = [f"Helios lookup · run {r.run_id}", f"  Query         {r.query}"]
    if r.found and r.area and r.bbox:
        local = f" ({r.area['local_name']})" if r.area.get("local_name") else ""
        lines += [
            f"  Resolved      {r.area['name']}{local}, {r.area['country']} · {r.area['admin_area_id']} · match {r.area['match']}",
            f"  Point         {r.area['point']['lat']}, {r.area['point']['lon']}",
            f"  Bounding box  lon {r.bbox['min_lon']} to {r.bbox['max_lon']}, lat {r.bbox['min_lat']} to {r.bbox['max_lat']} (EPSG:4326)",
        ]
        if r.data_note:
            lines.append("  Data note     approximate fixture data, not for analysis")
    else:
        lines.append("  Resolved      no matching admin area")
    s = r.server
    lines.append(f"  MCP server    {s['server_name']} {s['server_version']} · protocol {s['protocol_version']} ({s['mode']}) over {transport}")
    latency = f"{r.tool_latency_ms} ms" if r.tool_latency_ms else "<1 ms"
    lines.append(f"  Tool calls    {r.tool_calls} · {latency} · ${r.tool_usd:.6f}")
    if r.model_calls:
        price = f"${r.model_usd:.6f}" if r.model_priced else "unpriced model, $0 recorded"
        lines.append(f"  Model calls   {r.model_calls} · {r.model_name} · {r.model_input_tokens} in / {r.model_output_tokens} out tokens · {price}")
        if r.summary:
            lines.append(f"  Summary       {r.summary.strip()}")
    else:
        lines.append("  Model calls   none (add --model claude-opus-5-5 for a summary step)")
    lines.append(f"  Total cost    ${r.total_usd:.6f} of ${r.budget_usd} budget (${r.budget_remaining_usd:.6f} left)")
    status = "chain verified" if r.chain_ok else f"VERIFICATION FAILED: {'; '.join(r.chain_errors[:3])}"
    lines.append(f"  Provenance    {r.events} events · {status} · head {(r.head_hash or '')[:23]}…")
    lines.append(f"  Audit it      python -m helios_prov verify {r.run_id} --db {db_url} --payloads {payload_dir}")
    return "\n".join(lines)
