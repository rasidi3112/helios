from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

from helios_core import new_id
from helios_debate import DEBATER, VERDICTS, DebateConfig, DebateRunner, Place
from helios_gateway import McpGateway, PolicyDenied, SchemaViolation, ToolCallFailed, ToolResult, ToolsetGrant
from helios_l10n import load_locale
from helios_l10n.pipeline import LOCALIZER, BriefClaim, BriefDoc, BriefPlace, BriefQuestion, BriefSource, Localizer
from helios_models import BudgetLedger, ModelBinding, ModelRequest, ModelRouter
from helios_orchestrator.claims import (
    MAX_WORK_CLAIMS,
    Finding,
    cereal_yield_finding,
    climate_finding,
    comparison_finding,
    literature_finding,
    location_finding,
    population_finding,
    seasonality_finding,
)
from helios_orchestrator.inquiry import CapabilityGapNote, InquirySpec, PlanStep, ResearchPlan, ResolvedPlace
from helios_orchestrator.lookup import new_traceparent
from helios_orchestrator.planner import COUNTRY_NAMES, plan_inquiry
from helios_verifier import CitationVerifier
from helios_verifier import VERSION as VERIFIER_VERSION
from helios_prov import (
    ActorRef,
    EntityRef,
    PayloadStore,
    ProvenanceLedger,
    ProvEventDraft,
    TraceContext,
    payload_ref,
    put_json,
    utcnow,
)
from helios_world import AddClaim, AddEvidence, Patch, WorldMeta, WorldStore, claim_uri, claims_uri

ORCHESTRATOR = ActorRef(kind="system", id="inquiry-orchestrator", version="0.1.0")
SERVERS = ("geo", "climate", "world")
OPTIONAL_SERVERS = ("scholarly", "stats")
BUILDERS = {"location": location_finding, "climate_normals": climate_finding, "rainfall_seasonality": seasonality_finding,
            "population": population_finding, "cereal_yield": cereal_yield_finding}
CLAIM_ID = re.compile(r"clm_[0-9A-HJKMNP-TV-Z]{26}")
BRIEF_SYSTEM = (
    "Write a short brief (100-200 words) that answers the question using only the claims provided. End every "
    "sentence with the id of each claim it relies on, in square brackets, for example [clm_01ABC…]. If the claims "
    "do not cover part of the question, say so plainly. Do not add facts, numbers or places that are not in the claims."
)


@dataclass
class RQOutcome:
    id: str
    kind: str
    question: str
    status: str
    claims: list[str]
    commit: str | None
    notes: list[str]


@dataclass
class InquiryResult:
    run_id: str
    inquiry_id: str
    question: str
    status: str
    world: str
    branch: str | None
    base_commit: str | None
    head_commit: str | None
    claims_uri: str | None
    places: list[dict[str, Any]]
    unresolved: list[str]
    planner: str | None
    topics: list[str]
    questions: list[RQOutcome]
    claims: list[dict[str, Any]]
    verification: dict[str, int]
    debate: dict[str, int]
    debate_mode: str
    new_commits: int
    gaps: list[dict[str, str]]
    deliverables: dict[str, str]
    brief_renderer: str | None
    tool_calls: int
    tool_latency_ms: int
    tool_usd: Decimal
    model_calls: int
    model_usd: Decimal
    model_priced: bool
    total_usd: Decimal
    budget_usd: Decimal
    budget_remaining_usd: Decimal
    events: int
    chain_ok: bool
    head_hash: str | None
    world_ok: bool
    locale: str | None = None
    localization: dict[str, Any] | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "completed" and self.chain_ok and self.world_ok

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2, default=str)


def run_inquiry(
    spec: InquirySpec,
    *,
    ledger: ProvenanceLedger,
    payloads: PayloadStore,
    gateway: McpGateway,
    world_store: WorldStore,
    tenant_id: str = "local",
    budget: BudgetLedger | None = None,
    router: ModelRouter | None = None,
    model: ModelBinding | None = None,
    run_id: str | None = None,
    verify_with_model: bool = False,
    debate: str = "off",
    debate_with_model: bool = False,
    refine: bool | None = None,
    debate_config: DebateConfig | None = None,
    locale: str | None = None,
    audience: str | None = None,
    localize_with_model: bool = False,
) -> InquiryResult:
    if debate not in ("off", "material", "all"):
        raise ValueError("debate must be 'off', 'material' or 'all'")
    target = load_locale(locale, audience=audience) if locale and locale != "en" else None
    run_id = run_id or new_id("run")
    budget = budget or BudgetLedger(ledger, tenant_id=tenant_id)
    root = budget.allocate(None, f"run:{run_id}", spec.budget_usd, run_id=run_id)
    trace = TraceContext(traceparent=new_traceparent())
    gaps: list[CapabilityGapNote] = []
    errors: list[str] = []

    def record(type_: str, activity: dict[str, Any], *, inputs: list[EntityRef] | None = None,
               outputs: list[EntityRef] | None = None) -> None:
        now = utcnow()
        ledger.append(ProvEventDraft(tenant_id=tenant_id, run_id=run_id, type=type_, actor=ORCHESTRATOR,  # type: ignore[arg-type]
                                     activity=activity, inputs=inputs or [], outputs=outputs or [],
                                     started_at=now, ended_at=now, trace=trace))

    def gap(topic: str, detail: str, source: str) -> None:
        gaps.append(CapabilityGapNote(topic=topic, detail=detail))
        record("capability.gap", {"topic": topic, "detail": detail, "source": source, "inquiry_id": spec.inquiry_id})

    available: set[str] = set()
    for alias in (*SERVERS, *(a for a in OPTIONAL_SERVERS if gateway.has_server(a))):
        try:
            gateway.introspect(alias, run_id=run_id)
            available.add(alias)
        except Exception as exc:
            gap(f"server:{alias}", f"the {alias} server is unavailable: {exc}"[:300], "discovery")

    places, unresolved = _scope(spec, gateway, run_id=run_id, trace=trace) if "geo" in available else ([], [])
    if not places:
        return _finish(spec, run_id, ledger, payloads, world_store, budget, root, status="no_places", places=[],
                       unresolved=unresolved or list(spec.geography) or [spec.question], plan=None, branch=None,
                       base=None, head=None, outcomes=[], claim_rows=[], gaps=gaps, deliverables={},
                       brief_renderer=None, errors=["no place in the question could be resolved; pass --place"],
                       debate_mode=debate)

    if not world_store.has_world(spec.world):
        title = "Helios demo world" if spec.world == "helios-demo" else spec.world
        world_store.create_world(WorldMeta(world=spec.world, title=title, tenant_id=tenant_id),
                                 author=ORCHESTRATOR, run_id=run_id)
    branch = f"runs/{run_id}"
    base = world_store.fork(spec.world, "main", branch, actor=ORCHESTRATOR, run_id=run_id).head

    plan = plan_inquiry(spec, places, servers=available)
    compiled_steps, tool_refs = [], set()
    for q in plan.questions:
        for step in q.steps:
            d = _descriptor(gateway, step.server, step.tool)
            compiled_steps.append({**step.model_dump(), "rq": q.id, "tool_ref": d.tool_ref if d else None,
                                   "descriptor_hash": d.descriptor_hash if d else None})
            if d:
                tool_refs.add(d.tool_ref)
    record("plan.compiled", {
        "planner": plan.planner, "plan_id": plan.plan_id, "topics": plan.topics,
        "questions": [{"id": q.id, "kind": q.kind} for q in plan.questions], "gaps": [g.topic for g in plan.gaps],
    }, inputs=[payload_ref(put_json(payloads, spec.model_dump(mode="json")), role="inquiry"),
               payload_ref(put_json(payloads, [p.model_dump(mode="json") for p in places]), role="scope")],
        outputs=[payload_ref(put_json(payloads, {"plan": plan.model_dump(mode="json"), "steps": compiled_steps}),
                             role="plan")])
    for note in plan.gaps:
        gap(note.topic, note.detail, "planner")

    grant = gateway.mint_grant(run_id=run_id, tool_refs=sorted(tool_refs), actor=ORCHESTRATOR,
                               resources={"world": [f"helios://worlds/{spec.world}"]} if "world" in available else None)

    by_id = {p.admin_area_id: p for p in places}
    normals: dict[str, tuple[str, dict[str, Any]]] = {}
    seasons: dict[str, tuple[str, dict[str, Any]]] = {}
    outcomes: list[RQOutcome] = []
    head = base
    for q in plan.questions:
        notes: list[str] = []
        if q.kind == "comparison":
            finding = comparison_finding([by_id[a] for a in q.places], normals, seasons, rq_id=q.id, author=ORCHESTRATOR.id)
            if not finding.claims:
                notes.append("not enough data gathered to compare the places")
        else:
            finding = Finding()
            for step in q.steps:
                place = by_id[step.place]

                def failed(why: str, s=step, p=place) -> None:
                    notes.append(f"{s.id} ({p.name}): {why}")
                    gap(f"tool:{s.tool}", f"{s.tool} gave no result for {p.name}: {why}"[:300], "execution")

                result = _run_step(gateway, grant, step.server, step.tool, step.arguments, run_id=run_id, trace=trace,
                                   on_failure=failed, budget=budget, budget_node=root)
                if result is None:
                    continue
                if q.kind == "literature":
                    part = _literature(gateway, grant, step, place, result, rq_id=q.id, run_id=run_id, trace=trace,
                                       on_failure=failed, budget=budget, budget_node=root)
                else:
                    part = BUILDERS[q.kind](place, result, rq_id=q.id, author=ORCHESTRATOR.id)
                finding.evidence += part.evidence
                finding.claims += part.claims
                if q.kind == "climate_normals":
                    normals[place.admin_area_id] = (part.evidence[0].id, result.structured)
                elif q.kind == "rainfall_seasonality":
                    seasons[place.admin_area_id] = (part.evidence[0].id, result.structured)
        commit_id = None
        if finding.claims or finding.evidence:
            ops = [AddEvidence(evidence=e) for e in finding.evidence] + [AddClaim(claim=c) for c in finding.claims]
            commit = world_store.apply(spec.world, branch, Patch(base_commit=head, ops=ops, author=ORCHESTRATOR,
                                                                 run_id=run_id, message=f"{q.id}: {q.question}"))
            head = commit_id = commit.id
        status = "answered" if finding.claims and not notes else ("partial" if finding.claims else "failed")
        outcomes.append(RQOutcome(q.id, q.kind, q.question, status, [c.id for c in finding.claims], commit_id, notes))

    verifier = CitationVerifier(payloads, ledger=ledger, tenant_id=tenant_id,
                                router=router if verify_with_model else None, model=model if verify_with_model else None)
    _, verification_commit = verifier.verify_branch(world_store, spec.world, branch, run_id=run_id, author=ORCHESTRATOR,
                                                    budget_node=root, trace=trace)
    if verification_commit is not None:
        head = verification_commit.id

    if debate != "off":
        weight = {q.id: q.materiality for q in plan.questions}
        state = world_store.state(spec.world, head)
        materiality = {c.id: weight.get(c.rq_id or "", "medium") for c in state.claims.values()}
        chosen = [c.id for c in sorted(state.claims.values(), key=lambda c: (c.rq_id or "", c.id))
                  if c.status != "retracted" and (debate == "all" or materiality[c.id] == "high")]
        runner = DebateRunner(payloads, ledger=ledger, tenant_id=tenant_id,
                              router=router if debate_with_model else None, model=model if debate_with_model else None,
                              places={p.admin_area_id: Place(p.name, p.local_name, COUNTRY_NAMES.get(p.country))
                                      for p in places}, config=debate_config, refine=refine)
        _, debate_commit = runner.debate_branch(world_store, spec.world, branch, claim_ids=chosen,
                                                materiality=materiality, run_id=run_id, author=ORCHESTRATOR,
                                                budget_node=root, trace=trace)
        if debate_commit is not None:
            head = debate_commit.id

    claim_rows: list[dict[str, Any]] = []
    if "world" in available:
        try:
            doc = gateway.read_resource(grant, "world", claims_uri(spec.world, head), run_id=run_id,
                                        actor=ORCHESTRATOR, trace=trace).parse_json()
            claim_rows = doc["claims"]
        except (PolicyDenied, ToolCallFailed) as exc:
            errors.append(f"could not read claims back over MCP: {exc}")
    if not claim_rows:
        state = world_store.state(spec.world, head)
        claim_rows = [{"id": c.id, "statement": c.statement, "rq_id": c.rq_id, "status": c.status,
                       "evidence": c.evidence, "uri": claim_uri(spec.world, head, c.id),
                       "verification": (v.verdict if (v := state.verification(c.id)) else None),
                       "debate": (d.verdict if (d := state.debate(c.id)) else None),
                       "refined_from_debate": c.refined_from_debate}
                      for c in state.claims.values()]

    deliverables, renderer = _render(spec, run_id, places, outcomes, claim_rows, gaps, world_store, head,
                                     router=router, model=model, budget_node=root, trace=trace)
    for kind, text in deliverables.items():
        media = "text/markdown" if kind == "context_brief" else "application/json"
        record("deliverable.rendered", {
            "deliverable": kind, "media_type": media, "renderer": renderer if kind == "context_brief" else "template-v1",
            "world": spec.world, "commit": head, "claims": [c["id"] for c in claim_rows],
        }, inputs=[EntityRef(uri=claims_uri(spec.world, head), hash=head, role="claims")],
            outputs=[payload_ref(payloads.put(text.encode("utf-8")), role=kind, media_type=media)])

    localization = None
    if target is not None:
        localizer = Localizer(target, ledger=ledger, payloads=payloads, tenant_id=tenant_id,
                              router=router if localize_with_model else None,
                              model=model if localize_with_model else None)
        doc = _brief_doc(spec, run_id, plan, places, outcomes, claim_rows, gaps, world_store, head)
        localized = localizer.brief(doc, english=deliverables.get("context_brief"), run_id=run_id, budget_node=root,
                                    trace=trace)
        key = f"context_brief@{target.code}"
        deliverables[key] = localized.text
        localization = localized.report
        record("deliverable.rendered", {
            "deliverable": key, "media_type": "text/markdown", "renderer": LOCALIZER, "locale": target.code,
            "audience": target.profile.audience, "status": localization["status"], "world": spec.world, "commit": head,
            "claims": [c["id"] for c in claim_rows],
        }, inputs=[EntityRef(uri=claims_uri(spec.world, head), hash=head, role="claims")],
            outputs=[payload_ref(payloads.put(localized.text.encode("utf-8")), role=key, media_type="text/markdown")])

    return _finish(spec, run_id, ledger, payloads, world_store, budget, root, status="completed", places=places,
                   unresolved=unresolved, plan=plan, branch=branch, base=base, head=head, outcomes=outcomes,
                   claim_rows=claim_rows, gaps=gaps, deliverables=deliverables, brief_renderer=renderer, errors=errors,
                   debate_mode=debate, locale=locale if localization else None, localization=localization)


def _descriptor(gateway: McpGateway, alias: str, tool: str):
    try:
        return gateway.find_tool(tool, alias=alias)
    except KeyError:
        return None


def _run_step(gateway: McpGateway, grant: ToolsetGrant, alias: str, tool: str, arguments: dict[str, Any], *,
              run_id: str, trace: TraceContext, on_failure, budget: BudgetLedger | None = None,
              budget_node: str | None = None) -> ToolResult | None:
    d = _descriptor(gateway, alias, tool)
    if d is None:
        on_failure(f"{alias}.{tool} is not available")
        return None
    try:
        result = gateway.call_tool(grant, d.tool_ref, arguments, run_id=run_id, actor=ORCHESTRATOR, trace=trace,
                                   budget=budget, budget_node=budget_node)
    except (ToolCallFailed, SchemaViolation, PolicyDenied) as exc:
        on_failure(str(exc))
        return None
    if result.is_error:
        on_failure(" ".join(c.get("text", "") for c in result.content).strip() or "tool error")
        return None
    return result


def _literature(gateway: McpGateway, grant: ToolsetGrant, step: PlanStep, place: ResolvedPlace, result: ToolResult, *,
                rq_id: str, run_id: str, trace: TraceContext, on_failure, budget: BudgetLedger,
                budget_node: str) -> Finding:
    narrow = literature_finding(place, result, rq_id=rq_id, author=ORCHESTRATOR.id)
    found = len((result.structured or {}).get("works") or [])
    if step.fallback_arguments is None or step.min_results is None or found >= step.min_results:
        return narrow
    wider = _run_step(gateway, grant, step.server, step.tool, step.fallback_arguments, run_id=run_id, trace=trace,
                      on_failure=on_failure, budget=budget, budget_node=budget_node)
    if wider is None:
        return narrow
    listed = frozenset(w["id"] for w in result.structured["works"][:MAX_WORK_CLAIMS])
    broad = literature_finding(place, wider, rq_id=rq_id, author=ORCHESTRATOR.id, exclude=listed,
                               max_works=MAX_WORK_CLAIMS - len(listed), widened_from=step.arguments.get("query"))
    return Finding(narrow.evidence + broad.evidence, narrow.claims + broad.claims)


def _scope(spec: InquirySpec, gateway: McpGateway, *, run_id: str, trace: TraceContext) -> tuple[list[ResolvedPlace], list[str]]:
    resolve, finder = _descriptor(gateway, "geo", "resolve_place"), _descriptor(gateway, "geo", "find_places")
    if resolve is None or finder is None:
        return [], list(spec.geography)
    grant = gateway.mint_grant(run_id=run_id, tool_refs=[resolve.tool_ref, finder.tool_ref], actor=ORCHESTRATOR)
    places: list[ResolvedPlace] = []
    unresolved: list[str] = []

    def add(query: str, area: dict[str, Any], match: str) -> None:
        if all(p.admin_area_id != area["admin_area_id"] for p in places):
            places.append(ResolvedPlace(query=query, admin_area_id=area["admin_area_id"], name=area["name"],
                                        local_name=area.get("local_name"), country=area["country"],
                                        point=area["point"], match=match))

    if spec.geography:
        for name in spec.geography:
            result = _run_step(gateway, grant, "geo", "resolve_place", {"name": name}, run_id=run_id, trace=trace,
                               on_failure=lambda why: None)
            candidates = (result.structured or {}).get("candidates", []) if result else []
            if candidates:
                add(name, candidates[0], candidates[0]["match"])
            else:
                unresolved.append(name)
    else:
        result = _run_step(gateway, grant, "geo", "find_places", {"text": spec.question, "limit": 3}, run_id=run_id,
                           trace=trace, on_failure=lambda why: None)
        for m in (result.structured or {}).get("matches", []) if result else []:
            add(m["matched_text"], m, m["match"])
    return places[:3], unresolved


def _sources(world_store: WorldStore, world: str, head: str) -> list[str]:
    state = world_store.state(world, head)
    publishers = sorted({e.source.publisher or "unknown" for e in state.evidence.values()
                         if any(e.id in c.evidence for c in state.claims.values())})
    lines = []
    for publisher in publishers:
        if publisher.startswith("helios-gazetteer"):
            lines.append(f"{publisher}: approximate, hand-entered admin areas; not for analysis.")
        elif publisher.startswith("NASA"):
            from helios_climate import ATTRIBUTION

            lines.append(f"NASA POWER monthly climatology (MERRA-2). {ATTRIBUTION}")
        elif publisher == "OpenAlex":
            from helios_scholarly import ATTRIBUTION as OPENALEX_ATTRIBUTION

            lines.append(f"{OPENALEX_ATTRIBUTION} Search matches are by text: a matching work may not be about "
                         "the place, and the claims state only what each bibliographic record says.")
        elif publisher == "World Bank":
            from helios_stats import ATTRIBUTION as WORLDBANK_ATTRIBUTION

            lines.append(WORLDBANK_ATTRIBUTION)
        else:
            lines.append(publisher)
    return lines


def _render(spec: InquirySpec, run_id: str, places: list[ResolvedPlace], outcomes: list[RQOutcome],
            claim_rows: list[dict[str, Any]], gaps: list[CapabilityGapNote], world_store: WorldStore, head: str, *,
            router: ModelRouter | None, model: ModelBinding | None, budget_node: str,
            trace: TraceContext) -> tuple[dict[str, str], str | None]:
    statements = {c["id"]: c["statement"] for c in claim_rows}
    hex12 = head.split(":", 1)[1][:12]
    out: dict[str, str] = {}
    renderer = None
    if "context_brief" in spec.deliverables:
        place_lines = [f"- {p.name}{f' ({p.local_name})' if p.local_name and p.local_name != p.name else ''}, "
                       f"{p.country} · `{p.admin_area_id}` (from “{p.query}”, {p.match} match)" for p in places]
        verdicts = {c["id"]: c.get("verification") or "unchecked" for c in claim_rows}
        debated = {c["id"]: c["debate"].replace("_", " ") + (" · refined" if c.get("refined_from_debate") else "")
                   for c in claim_rows if c.get("debate")}
        findings: list[str] = []
        for o in outcomes:
            findings.append(f"### {o.id} · {o.question}")
            findings += [f"- {statements[cid]} [{cid} · {verdicts[cid]}{f' · {debated[cid]}' if cid in debated else ''}]"
                         for cid in o.claims if cid in statements]
            if o.status != "answered":
                findings.append(f"- _{o.status}: {'; '.join(o.notes) or 'no claims'}_")
            findings.append("")
        body = "\n".join(findings).rstrip()
        renderer = "template-v1"
        if router is not None and model is not None and statements:
            brief, why = _model_brief(spec, statements, gaps, router, model, run_id=run_id, budget_node=budget_node,
                                      trace=trace)
            if brief is not None:
                body, renderer = brief, f"model:{model.model}"
            else:
                body += f"\n\n_The model-written brief was not used: {why}._"
        tally = {v: sum(1 for x in verdicts.values() if x == v) for v in ("verified", "partial", "unsupported", "unverifiable")}
        check_lines = [f"- {sum(tally.values())} claims checked by the citation verifier ({VERIFIER_VERSION}): "
                       + ", ".join(f"{n} {v}" for v, n in tally.items() if n) + "."]
        check_lines += [f"- **{verdicts[c['id']]}** · {c['id']}: {c['statement']}" for c in claim_rows
                        if verdicts[c["id"]] in ("partial", "unsupported")]
        sections = [f"# {spec.question}", "",
                    f"_Inquiry {spec.inquiry_id} · run {run_id} · world `{spec.world}` at commit `{hex12}`_", "",
                    "## Places", *place_lines, "", "## Findings", body, "", "## Citation check", *check_lines]
        if debated:
            sections += ["", "## Debate", *_debate_lines(world_store.state(spec.world, head), claim_rows)]
        if gaps:
            sections += ["", "## Not covered yet", *[f"- **{g.topic}**: {g.detail}" for g in gaps]]
        sections += ["", "## Sources", *[f"- {s}" for s in _sources(world_store, spec.world, head)],
                     "", "## Check it",
                     f"- Claims at this commit: `{claims_uri(spec.world, head)}`",
                     f"- `python -m helios_world show {spec.world} --ref {hex12}`",
                     f"- `python -m helios_prov verify {run_id}`"]
        out["context_brief"] = "\n".join(sections) + "\n"
    if "claims_table" in spec.deliverables:
        state = world_store.state(spec.world, head)
        rows = []
        for c in claim_rows:
            claim = state.claims[c["id"]]
            record = state.verification(claim.id)
            rows.append({
                "id": claim.id, "rq_id": claim.rq_id, "statement": claim.statement, "status": claim.status,
                "scope": claim.scope.model_dump(mode="json"), "uri": c["uri"],
                "verification": record.model_dump(mode="json") if record else None,
                "debate": d.model_dump(mode="json") if (d := state.debate(claim.id)) else None,
                "debates": [d.model_dump(mode="json") for d in state.debate_history(claim.id)],
                "versions": [{"version": v.version, "statement": v.statement} for v in state.history.get(claim.id, [])],
                "evidence": [{"id": e, "design": state.evidence[e].design, "excerpt": state.evidence[e].excerpt,
                              "source": state.evidence[e].source.model_dump(mode="json")} for e in claim.evidence],
            })
        out["claims_table"] = json.dumps({"world": spec.world, "commit": head, "claims": rows}, ensure_ascii=False, indent=2)
    return out, renderer


def _brief_doc(spec: InquirySpec, run_id: str, plan: ResearchPlan, places: list[ResolvedPlace], outcomes: list[RQOutcome],
               claim_rows: list[dict[str, Any]], gaps: list[CapabilityGapNote], world_store: WorldStore,
               head: str) -> BriefDoc:
    state = world_store.state(spec.world, head)
    by_area = {p.admin_area_id: p for p in places}
    planned = {q.id: q for q in plan.questions}
    claims = []
    for row in claim_rows:
        c = state.claims[row["id"]]
        history, final = state.debate_history(c.id), state.debate(c.id)
        first = history[0] if history else None
        refined = bool(c.refined_from_debate)
        claims.append(BriefClaim(
            id=c.id, rq_id=c.rq_id, statement=c.statement, citation=row.get("verification"),
            debate=final.verdict if final else None, refined=refined,
            first_version=first.claim_version if first else None, final_version=c.version,
            first_verdict=first.verdict if first else None,
            first_open=[a.rule or a.attack_type or "" for a in first.arguments if a.id in first.open_attacks] if first else [],
            added=c.statement[len(state.history[c.id][0].statement):].strip() if refined else None,
            notes=len(final.notes) if final else 0))
    sources = []
    for publisher in sorted({e.source.publisher or "unknown" for e in state.evidence.values()
                             if any(e.id in c.evidence for c in state.claims.values())}):
        if publisher.startswith("NASA"):
            from helios_climate import ATTRIBUTION

            sources.append(BriefSource(kind="nasa_power", publisher=publisher, attribution=ATTRIBUTION))
        elif publisher == "OpenAlex":
            sources.append(BriefSource(kind="openalex", publisher=publisher))
        elif publisher == "World Bank":
            from helios_stats import ATTRIBUTION as WORLDBANK_ATTRIBUTION

            sources.append(BriefSource(kind="world_bank", publisher=publisher, attribution=WORLDBANK_ATTRIBUTION))
        elif publisher.startswith("helios-gazetteer"):
            sources.append(BriefSource(kind="gazetteer", publisher=publisher))
        elif publisher.startswith("helios-debate/"):
            sources.append(BriefSource(kind="computation", publisher=publisher))
        else:
            sources.append(BriefSource(kind="other", publisher=publisher))
    return BriefDoc(
        question=spec.question, inquiry_id=spec.inquiry_id, run_id=run_id, world=spec.world,
        commit=head.split(":", 1)[1][:12], claims_uri=claims_uri(spec.world, head),
        places=[BriefPlace(name=p.name, local_name=p.local_name, country=p.country, admin_area_id=p.admin_area_id,
                           query=p.query, match=p.match) for p in places],
        questions=[BriefQuestion(id=o.id, kind=o.kind, question=o.question, status=o.status, notes=o.notes,
                                 claims=o.claims, places=[by_area[a].name for a in planned[o.id].places if a in by_area])
                   for o in outcomes],
        claims=claims, gaps=[g.model_dump() for g in gaps], sources=sources,
        verifier=f"helios-verifier/{VERIFIER_VERSION}",
        debater=DEBATER if any(c.debate for c in claims) else None,
    )


def _open(record: Any) -> str:
    args = {a.id: a for a in record.arguments}
    return "; ".join(f"“{args[a].statement}”" for a in record.open_attacks) or record.reason


def _debate_lines(state: Any, claim_rows: list[dict[str, Any]]) -> list[str]:
    debated = [(c, state.debate_history(c["id"])) for c in claim_rows if state.debate(c["id"]) is not None]
    tally = {v: sum(h[-1].verdict == v for _, h in debated) for v in VERDICTS}
    refined = [(c, h) for c, h in debated if len(h) > 1 and h[0].refinement]
    lines = [f"- {len(debated)} claims debated ({DEBATER}): "
             + ", ".join(f"{n} {v.replace('_', ' ')}" for v, n in tally.items() if n)
             + (f"; {len(refined)} of them were refined first." if refined else ".")]
    for c, history in refined:
        versions = state.history[c["id"]]
        added = versions[-1].statement[len(versions[0].statement):].strip()
        lines.append(f"- **refined** · {c['rq_id']} · {c['id']}: {history[0].verdict} at version {history[0].claim_version} "
                     f"(open: {_open(history[0])}); version {history[-1].claim_version} adds “{added}” and is "
                     f"{history[-1].verdict.replace('_', ' ')}.")
    for c, history in debated:
        if history[-1].verdict != "accepted":
            lines.append(f"- **{history[-1].verdict.replace('_', ' ')}** · {c['rq_id']} · {c['id']}: open challenge "
                         f"{_open(history[-1])}")
        elif history[-1].notes:
            lines.append(f"- **accepted with notes** · {c['rq_id']} · {c['id']}: " + "; ".join(history[-1].notes))
    answered = sum(1 for _, h in debated for a in h[-1].arguments if a.responds_to)
    lines.append(f"- {answered} challenges to the final versions were answered from the claims' own wording; arguments "
                 "and answers are in the claims table and at each claim's `helios://…` resource.")
    return lines


def _model_brief(spec: InquirySpec, statements: dict[str, str], gaps: list[CapabilityGapNote], router: ModelRouter,
                 model: ModelBinding, *, run_id: str, budget_node: str, trace: TraceContext) -> tuple[str | None, str]:
    facts = {"question": spec.question, "claims": [{"id": k, "statement": v} for k, v in statements.items()],
             "not_covered": [f"{g.topic}: {g.detail}" for g in gaps]}
    try:
        response = router.call(
            model,
            ModelRequest(system=BRIEF_SYSTEM, max_tokens=4000,
                         messages=[{"role": "user", "content": json.dumps(facts, ensure_ascii=False)}]),
            run_id=run_id, budget_node=budget_node, trace=trace,
            actor=ActorRef(kind="agent", id=new_id("agt"), role="synthesizer", model=model.model),
        )
    except Exception as exc:
        return None, f"the model call failed ({type(exc).__name__})"
    if response.stop_reason == "refusal":
        return None, "the model declined"
    cited = set(CLAIM_ID.findall(response.text))
    if not cited:
        return None, "it cited no claims"
    if unknown := cited - set(statements):
        return None, f"it cited unknown claim ids {sorted(unknown)}"
    return response.text.strip(), "ok"


def _finish(spec: InquirySpec, run_id: str, ledger: ProvenanceLedger, payloads: PayloadStore, world_store: WorldStore,
            budget: BudgetLedger, root: str, *, status: str, places: list[ResolvedPlace], unresolved: list[str],
            plan: ResearchPlan | None, branch: str | None, base: str | None, head: str | None,
            outcomes: list[RQOutcome], claim_rows: list[dict[str, Any]], gaps: list[CapabilityGapNote],
            deliverables: dict[str, str], brief_renderer: str | None, errors: list[str],
            debate_mode: str = "off", locale: str | None = None,
            localization: dict[str, Any] | None = None) -> InquiryResult:
    report = ledger.verify_run(run_id, payloads=payloads)
    world_report = world_store.verify(spec.world, branch) if branch else None
    events = ledger.events(run_id)
    tools = [e for e in events if e.type == "tool.call"]
    models = [e for e in events if e.type == "model.call"]
    tool_usd = sum((e.cost.usd for e in tools if e.cost), Decimal("0"))
    model_usd = sum((e.cost.usd for e in models if e.cost), Decimal("0"))
    return InquiryResult(
        run_id=run_id, inquiry_id=spec.inquiry_id, question=spec.question, status=status, world=spec.world,
        branch=branch, base_commit=base, head_commit=head,
        claims_uri=claims_uri(spec.world, head) if head else None,
        places=[p.model_dump(mode="json") for p in places], unresolved=unresolved,
        planner=plan.planner if plan else None, topics=plan.topics if plan else [],
        questions=outcomes, claims=claim_rows, gaps=[g.model_dump() for g in gaps], deliverables=deliverables,
        verification={v: sum(1 for c in claim_rows if (c.get("verification") or "unchecked") == v)
                      for v in ("verified", "partial", "unsupported", "unverifiable", "unchecked")},
        debate={**{v: sum(1 for c in claim_rows if (c.get("debate") or "not_debated") == v) for v in (*VERDICTS, "not_debated")},
                "refined": sum(1 for c in claim_rows if c.get("refined_from_debate"))},
        debate_mode=debate_mode, locale=locale, localization=localization,
        new_commits=len(world_store.log(spec.world, head)) - len(world_store.log(spec.world, base)) if head and base else 0,
        brief_renderer=brief_renderer,
        tool_calls=len(tools), tool_latency_ms=sum(e.cost.latency_ms or 0 for e in tools if e.cost), tool_usd=tool_usd,
        model_calls=len(models), model_usd=model_usd, model_priced=all(e.activity.get("priced") for e in models),
        total_usd=tool_usd + model_usd, budget_usd=spec.budget_usd, budget_remaining_usd=budget.remaining(root),
        events=report.events, chain_ok=report.ok, head_hash=report.head_hash,
        world_ok=world_report.ok if world_report else True,
        errors=errors + report.errors + (world_report.errors if world_report else []),
    )


def format_inquiry(r: InquiryResult, *, db_url: str, world_db_url: str, payload_dir: str) -> str:
    lines = [f"Helios inquiry · run {r.run_id}", f"  Question      {r.question}"]
    if r.places:
        lines.append("  Places        " + "; ".join(
            f"{p['name']}{' (' + p['local_name'] + ')' if p.get('local_name') and p['local_name'] != p['name'] else ''}"
            f" {p['country']} · {p['admin_area_id']}" for p in r.places))
    if r.unresolved:
        lines.append(f"  Unresolved    {', '.join(r.unresolved)}")
    if r.status != "completed":
        lines.append(f"  Status        {r.status}: {'; '.join(r.errors)}")
    else:
        topics = f" · topics {', '.join(r.topics)}" if r.topics else ""
        lines.append(f"  Plan          {r.planner} · {len(r.questions)} research questions{topics}")
        verdict_of = {c["id"]: c.get("verification") for c in r.claims}
        debate_of = {c["id"]: c.get("debate") for c in r.claims}
        refined_of = {c["id"]: c.get("refined_from_debate") for c in r.claims}
        for o in r.questions:
            n_ok = sum(1 for cid in o.claims if verdict_of.get(cid) == "verified")
            debated = [debate_of[cid] for cid in o.claims if debate_of.get(cid)]
            tally = "".join(f" · {n} {v.replace('_', ' ')}" for v in VERDICTS if (n := debated.count(v)))
            if n_refined := sum(1 for cid in o.claims if refined_of.get(cid)):
                tally += f" · {n_refined} refined"
            lines.append(f"    {o.id} {o.status:<9} {o.question} → {len(o.claims)} claim{'s' if len(o.claims) != 1 else ''}"
                         f" ({n_ok} verified{tally})")
            for note in o.notes:
                lines.append(f"               note: {note}")
        lines.append("  Not covered   " + ("; ".join(f"{g['topic']} ({g['detail']})" for g in r.gaps) if r.gaps else "none"))
        hex12 = (r.head_commit or "").split(":", 1)[-1][:12]
        lines.append(f"  World         {r.world} · branch {r.branch} · {r.new_commits} new commits · head {hex12}")
        lines.append(f"  Claims        {len(r.claims)} at {r.claims_uri}")
        lines.append("  Citations     " + " · ".join(f"{n} {v}" for v, n in r.verification.items() if n or v != "unchecked")
                     + f" (helios-verifier/{VERIFIER_VERSION})")
        if r.debate_mode == "off":
            lines.append("  Debate        off (add --debate to challenge the material claims)")
        else:
            n = sum(r.debate[v] for v in VERDICTS)
            lines.append(f"  Debate        {n} debated ({r.debate_mode}) · "
                         + " · ".join(f"{r.debate[v]} {v.replace('_', ' ')}" for v in VERDICTS)
                         + (f" · {r.debate['refined']} refined first" if r.debate.get("refined") else "")
                         + f" ({DEBATER})")
    if r.localization:
        loc = r.localization
        lines.append(f"  Localized     {loc['locale']} ({loc['audience']}) · {loc['template']} of {loc['segments']} sentences "
                     f"from templates, {loc['model']} by model, {loc['kept']} kept in English · {loc['checked']} checked, "
                     f"{loc['failed']} failed · {loc['status']} ({LOCALIZER})")
    lines.append(f"  Tool calls    {r.tool_calls} · {r.tool_latency_ms} ms · ${r.tool_usd:.6f}")
    if r.model_calls:
        price = f"${r.model_usd:.6f}" if r.model_priced else "unpriced model, $0 recorded"
        lines.append(f"  Model calls   {r.model_calls} · {price} · brief by {r.brief_renderer}")
    else:
        lines.append("  Model calls   none (add --model claude-opus-5-5 for a model-written brief)")
    lines.append(f"  Total cost    ${r.total_usd:.6f} of ${r.budget_usd} budget (${r.budget_remaining_usd:.6f} left)")
    chain = "chain verified" if r.chain_ok else "CHAIN VERIFICATION FAILED"
    world = "world history verified" if r.world_ok else "WORLD VERIFICATION FAILED"
    lines.append(f"  Provenance    {r.events} events · {chain} · {world}")
    lines.append(f"  Audit it      python -m helios_prov verify {r.run_id} --db {db_url} --payloads {payload_dir}")
    if r.branch:
        lines.append(f"                python -m helios_world verify {r.world} --ref {r.branch} --db {world_db_url}")
    return "\n".join(lines)
