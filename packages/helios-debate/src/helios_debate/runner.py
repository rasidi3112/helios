from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from typing import Any, get_args

from jsonschema import Draft202012Validator

from helios_core import hash_json, new_id
from helios_debate import rules
from helios_debate.config import DEFAULT_CONFIG, DebateConfig
from helios_debate.rules import ClaimView, Draft, Place
from helios_models import ModelBinding, ModelRequest, ModelRouter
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
from helios_verifier import CitationVerifier
from helios_world import (
    AddEvidence,
    Argument,
    AttackType,
    Commit,
    DebateRecord,
    EvidenceItem,
    Patch,
    RecordDebate,
    RecordVerification,
    Scope,
    SourceRef,
    SupersedeClaim,
    VerificationRecord,
    WorldState,
    WorldStore,
    apply_patch,
)

VERSION = rules.VERSION
DEBATER = f"helios-debate/{VERSION}"
PROPONENT = ActorRef(kind="system", id="debate-proponent", version=VERSION)
CRITIC = ActorRef(kind="system", id="debate-critic", version=VERSION)
MODERATOR = ActorRef(kind="system", id="debate-moderator", version=VERSION)
ATTACK_TYPES = list(get_args(AttackType))
VERDICTS = ("accepted", "contested", "needs_review")
STRENGTHS = ("strong", "caveat", "weak", "redundant")

MODEL_SCHEMA = {
    "type": "object",
    "properties": {"arguments": {"type": "array", "items": {
        "type": "object",
        "properties": {"kind": {"type": "string", "enum": ["support", "attack"]},
                       "attack_type": {"type": "string", "enum": [*ATTACK_TYPES, "none"]},
                       "statement": {"type": "string"},
                       "evidence": {"type": "array", "items": {"type": "string"}}},
        "required": ["kind", "attack_type", "statement", "evidence"],
        "additionalProperties": False,
    }}},
    "required": ["arguments"],
    "additionalProperties": False,
}
MODEL_SYSTEM = (
    "You take part in a structured debate about one claim. Give at most two arguments that support it and at most two "
    "that attack it. Each argument must rest on the evidence provided: list the ids of the evidence it relies on, and "
    "use only numbers, months and names that appear in that evidence. An attack names a real weakness: the quality or "
    "method of the evidence, whether it applies to the claim's place and period, a claim broader than its evidence, or "
    "evidence that points the other way. Give each attack one attack_type; use \"none\" for supports. Keep each "
    "argument to one or two sentences."
)


class DebateRunner:
    def __init__(self, payloads: PayloadStore, *, verifier: CitationVerifier | None = None,
                 ledger: ProvenanceLedger | None = None, tenant_id: str = "local", router: ModelRouter | None = None,
                 model: ModelBinding | None = None, places: dict[str, Place] | None = None,
                 config: DebateConfig | None = None, refine: bool | None = None) -> None:
        self._payloads = payloads
        self.config = config or DEFAULT_CONFIG
        if refine is not None:
            self.config = replace(self.config, refine=refine)
        self._config_ref: str | None = None
        self._verifier = verifier or CitationVerifier(payloads, ledger=ledger, tenant_id=tenant_id)
        self._ledger = ledger
        self._tenant_id = tenant_id
        self._router = router
        self._model = model
        self._places = places or {}
        self._sources: dict[str, Any] = {}

    def debate(self, state: WorldState, claim_id: str, *, materiality: str = "high", world: str | None = None,
               head: str | None = None, run_id: str | None = None, budget_node: str | None = None,
               trace: TraceContext | None = None) -> DebateRecord:
        record = self._run(state, claim_id, materiality=materiality, run_id=run_id, budget_node=budget_node, trace=trace)
        self._log(record, state, run_id=run_id, trace=trace)
        return record

    def _run(self, state: WorldState, claim_id: str, *, materiality: str, run_id: str | None,
             budget_node: str | None, trace: TraceContext | None) -> DebateRecord:
        claim = state.claims[claim_id]
        verification = state.verification(claim_id) or self._verifier.check(
            claim, [state.evidence[e] for e in claim.evidence])
        view = ClaimView(claim, state, verification, load=lambda ev_id: self._source(state, ev_id), places=self._places,
                         config=self.config)
        debate_id = new_id("dbt")

        drafts: list[tuple[ActorRef, Draft]] = [(PROPONENT, d) for d in rules.supports(view)]
        drafts += [(CRITIC, d) for d in rules.attacks(view)]
        method, note = "rules", None
        if self._router is not None and self._model is not None and run_id and budget_node:
            agent, model_drafts, note = self._model_drafts(view, run_id=run_id, budget_node=budget_node, trace=trace)
            drafts += [(agent, d) for d in model_drafts]
            method = "rules+model" if note is None else "rules"
        first = [self._argument(view, d, actor, round=1) for actor, d in drafts]

        answers = []
        for (_, d), a in zip(drafts, first):
            answer = rules.ANSWERS.get(d.rule or "")
            if a.kind == "attack" and not a.dismissed and answer is not None and (reply := answer(view, d)) is not None:
                answers.append(self._argument(view, reply, PROPONENT, round=2, responds_to=a.id))

        arguments = assess(first + answers, self.config)
        outcome = decide(verification, arguments, self.config)
        return DebateRecord(
            id=debate_id, claim_id=claim.id, claim_version=claim.version, debater=DEBATER, method=method,  # type: ignore[arg-type]
            materiality=materiality, rounds=2 if answers else 1, arguments=arguments, verdict=outcome.verdict,  # type: ignore[arg-type]
            reason=outcome.reason + (f"; {note}" if note else ""), open_attacks=outcome.open_attacks, notes=outcome.notes,
            citation_verdict=verification.verdict, config_hash=self.config.hash(),
            model=self._model.model if method == "rules+model" and self._model else None,
        )

    def debate_branch(self, store: WorldStore, world: str, branch: str, *, claim_ids: list[str],
                      materiality: dict[str, str] | None = None, run_id: str, author: ActorRef,
                      budget_node: str | None = None, trace: TraceContext | None = None,
                      ) -> tuple[list[DebateRecord], Commit | None]:
        head = store.resolve(world, branch)
        state = store.state(world, head)
        ops: list[Any] = []
        records: list[DebateRecord] = []
        first: list[DebateRecord] = []
        for cid in claim_ids:
            if cid not in state.claims or state.claims[cid].status == "retracted":
                continue
            record = self._run(state, cid, materiality=(materiality or {}).get(cid, "high"), run_id=run_id,
                               budget_node=budget_node, trace=trace)
            step = self._refine(state, record, world=world, head=head, run_id=run_id, budget_node=budget_node,
                                trace=trace) if self.config.refine and record.verdict == "contested" else None
            if step is None:
                self._log(record, state, run_id=run_id, trace=trace)
                step = [RecordDebate(record=record)]
            state = apply_patch(state, Patch(base_commit=head, author=author, run_id=run_id, message="preview",
                                             ops=step), is_root=False)
            ops += step
            debated = [op.record for op in step if isinstance(op, RecordDebate)]
            first.append(debated[0])
            records += debated
        if not ops:
            return [], None
        commit = store.apply(world, branch, Patch(base_commit=head, author=author, run_id=run_id,
                                                  message=commit_message(first, state), ops=ops))
        return records, commit

    def _refine(self, state: WorldState, record: DebateRecord, *, world: str | None, head: str | None,
                run_id: str | None, budget_node: str | None, trace: TraceContext | None) -> list[Any] | None:
        claim = state.claims[record.claim_id]
        view = ClaimView(claim, state, state.verification(claim.id), load=lambda e: self._source(state, e),
                         places=self._places, config=self.config)
        open_rules = [a.rule for a in record.arguments if a.id in record.open_attacks and a.rule in rules.REFINEMENTS]
        refinements = [r for rule in dict.fromkeys(open_rules) if (r := rules.REFINEMENTS[rule](view)) is not None]  # type: ignore[index]
        if not refinements:
            return None
        new_evidence: list[EvidenceItem] = []
        cited = list(claim.evidence)
        for r in refinements:
            cited += [e for e in r.evidence if e not in cited]
            if r.computation is not None:
                ev = self._computation(claim, r, inputs=[*claim.evidence, *r.evidence])
                new_evidence.append(ev)
                cited.append(ev.id)
        version = claim.version + 1
        refined = claim.model_copy(update={
            "version": version, "supersedes": f"{claim.id}@{claim.version}", "evidence": cited,
            "statement": " ".join([claim.statement, *(r.condition for r in refinements)]),
            "refined_from_debate": record.id, "created_by": DEBATER,
        })
        linked = record.model_copy(update={"refinement": f"{claim.id}@{version}"})
        ops: list[Any] = [RecordDebate(record=linked), *(AddEvidence(evidence=e) for e in new_evidence),
                          SupersedeClaim(claim=refined)]
        preview = apply_patch(state, Patch(base_commit=head or "", author=MODERATOR, message="preview", ops=ops),
                              is_root=False)
        evidence = [preview.evidence[e] for e in refined.evidence]
        check = self._verifier.check(refined, evidence)
        if check.verdict != "verified":
            note = f"a refinement was drafted but not kept: its citation check was {check.verdict}"
            noted = record.model_copy(update={"notes": [*record.notes, note]})
            self._log(noted, state, run_id=run_id, trace=trace)
            return [RecordDebate(record=noted)]
        self._log(linked, state, run_id=run_id, trace=trace,
                  computations=[e.source.uri.removeprefix("payload:") for e in new_evidence])
        if world and head and run_id:
            self._verifier.record_event(world, head, refined, evidence, check, run_id=run_id, trace=trace)
        ops.append(RecordVerification(record=check))
        preview = apply_patch(preview, Patch(base_commit=head or "", author=MODERATOR, message="preview",
                                             ops=[RecordVerification(record=check)]), is_root=False)
        again = self._run(preview, claim.id, materiality=record.materiality, run_id=run_id, budget_node=budget_node,
                          trace=trace)
        self._log(again, preview, run_id=run_id, trace=trace)
        return [*ops, RecordDebate(record=again)]

    def _computation(self, claim: Any, r: rules.Refinement, *, inputs: list[str]) -> EvidenceItem:
        body = {"structuredContent": {**(r.computation or {}), "inputs": [{"evidence_id": e} for e in dict.fromkeys(inputs)],
                                      "computed_by": DEBATER}}
        ref = put_json(self._payloads, body)
        return EvidenceItem(id=new_id("ev"), source=SourceRef(kind="computation", uri=f"payload:{ref}", title=r.title,
                                                              publisher=DEBATER),
                            excerpt=r.title or "values computed from the claim's evidence", design="computation",
                            context=Scope(areas=claim.scope.areas), license=None, extracted_by=DEBATER)

    def _source(self, state: WorldState, evidence_id: str) -> Any:
        uri = state.evidence[evidence_id].source.uri
        if not uri.startswith("payload:"):
            return None
        ref = uri.removeprefix("payload:")
        if ref not in self._sources:
            body = json.loads(self._payloads.get(ref)) if self._payloads.verify(ref) else None
            self._sources[ref] = body.get("structuredContent", body) if isinstance(body, dict) else body
        return self._sources[ref]

    def _config_payload(self) -> str:
        if self._config_ref is None:
            self._config_ref = put_json(self._payloads, {"debate_config": self.config.to_dict(), "debater": DEBATER})
        return self._config_ref

    def _log(self, record: DebateRecord, state: WorldState, *, run_id: str | None, trace: TraceContext | None,
             computations: list[str] = ()) -> None:  # type: ignore[assignment]
        if self._ledger is None or not run_id:
            return
        claim = state.claims[record.claim_id]
        refines = claim.refined_from_debate if claim.version == record.claim_version else None
        cited = dict.fromkeys([*claim.evidence, *(e for a in record.arguments for e in a.evidence_refs)])
        sources: list[EntityRef] = []
        for e in cited:
            uri = state.evidence[e].source.uri
            if uri.startswith("payload:") and (ref := payload_ref(uri.removeprefix("payload:"), role="evidence_source")) not in sources:
                sources.append(ref)
        counted = [a for a in record.arguments if not a.dismissed]
        now = utcnow()
        self._ledger.append(ProvEventDraft(
            tenant_id=self._tenant_id, run_id=run_id, type="debate.closed", actor=MODERATOR,
            activity={
                "summary": summary(record, refines), "debate_id": record.id, "claim_id": record.claim_id,
                "claim_version": record.claim_version, "verdict": record.verdict, "reason": record.reason[:300],
                "rounds": record.rounds, "supports": sum(a.kind == "support" and not a.responds_to for a in counted),
                "attacks": sum(a.kind == "attack" for a in counted), "answers": sum(bool(a.responds_to) for a in counted),
                "dismissed": sum(a.dismissed for a in record.arguments),
                "open": [a.rule or a.attack_type for a in record.arguments if a.id in record.open_attacks],
                "refinement": record.refinement, "refines": refines, "notes": record.notes, "method": record.method,
                "materiality": record.materiality, "citation_verdict": record.citation_verdict, "debater": record.debater,
                "config_hash": record.config_hash,
            },
            inputs=[EntityRef(uri=f"helios-claim:{claim.id}@{claim.version}", hash=hash_json(claim.model_dump(mode="json")),
                              role="claim"), payload_ref(self._config_payload(), role="debate_config"), *sources],
            outputs=[payload_ref(put_json(self._payloads, record.model_dump(mode="json")), role="debate"),
                     *(payload_ref(c, role="computation") for c in computations)],
            started_at=now, ended_at=now, trace=trace,
        ))

    def _argument(self, view: ClaimView, d: Draft, actor: ActorRef, *, round: int,
                  responds_to: str | None = None) -> Argument:
        refs = [e for e in d.evidence_refs if e in view.state.evidence]
        evidence = [view.state.evidence[e] for e in refs]
        verdict, _, _ = self._verifier.check_statement(d.statement, evidence, areas=view.claim.scope.areas,
                                                       derived=d.derived)
        return Argument(
            id=new_id("arg"), claim_id=view.claim.id, claim_version=view.claim.version, kind=d.kind,
            statement=d.statement[:1500], evidence_refs=refs, author=_author(actor), round=round,
            attack_type=d.attack_type if d.kind == "attack" else None, responds_to=responds_to,  # type: ignore[arg-type]
            response=d.response if responds_to else None, rule=d.rule, citation=verdict,  # type: ignore[arg-type]
            dismissed=not refs or verdict in ("partial", "unsupported"),
        )

    def _model_drafts(self, view: ClaimView, *, run_id: str, budget_node: str,
                      trace: TraceContext | None) -> tuple[ActorRef, list[Draft], str | None]:
        assert self._router is not None and self._model is not None
        agent = ActorRef(kind="agent", id=new_id("agt"), role="debater", model=self._model.model)
        evidence = [{"id": e, "excerpt": view.state.evidence[e].excerpt,
                     "source": json.dumps(view.source(e), ensure_ascii=False)[:3000] if view.source(e) else None}
                    for e in view.claim.evidence]
        prompt = {"claim": view.claim.statement, "scope": view.claim.scope.model_dump(mode="json"), "evidence": evidence}
        try:
            response = self._router.call(
                self._model,
                ModelRequest(system=MODEL_SYSTEM, max_tokens=2000, output_schema=MODEL_SCHEMA,
                             messages=[{"role": "user", "content": json.dumps(prompt, ensure_ascii=False)}]),
                run_id=run_id, budget_node=budget_node, trace=trace, actor=agent,
            )
            answer = json.loads(response.text)
            Draft202012Validator(MODEL_SCHEMA).validate(answer)
        except Exception as exc:
            return agent, [], f"the model debater failed ({type(exc).__name__})"
        drafts, taken = [], {"support": 0, "attack": 0}
        for item in answer["arguments"]:
            kind, attack_type = item["kind"], item["attack_type"]
            if (taken[kind] >= self.config.max_model_arguments or (kind == "attack" and attack_type not in ATTACK_TYPES)
                    or not item["statement"].strip()):
                continue
            taken[kind] += 1
            drafts.append(Draft(kind, item["statement"].strip(), [e for e in item["evidence"] if e in view.claim.evidence],
                                rule=None, attack_type=attack_type if kind == "attack" else None))
        return agent, drafts, None


def commit_message(first: list[DebateRecord], state: WorldState) -> str:
    counts = {v: sum(r.verdict == v for r in first) for v in VERDICTS}
    message = f"Debate ({VERSION}): {len(first)} debated, " + ", ".join(
        f"{n} {v.replace('_', ' ')}" for v, n in counts.items() if n)
    refined = [r for r in first if r.refinement]
    if refined:
        after = [d.verdict for r in refined if (d := state.debate(r.claim_id)) is not None]
        message += f"; {len(refined)} refined, now " + ", ".join(
            f"{after.count(v)} {v.replace('_', ' ')}" for v in VERDICTS if after.count(v))
    return message


@dataclass(frozen=True)
class Outcome:
    verdict: str
    reason: str
    open_attacks: list[str]
    notes: list[str]


WORD = re.compile(r"[a-z]{4,}")
COMMON = frozenset("""that this these those with from into than then they them their there which while where when what
would could should about over under only also have been being were will such more most some here does""".split())


def _words(text: str) -> set[str]:
    return {w for w in WORD.findall(text.casefold()) if w not in COMMON}


def same_point(a: Argument, b: Argument, overlap: float) -> bool:
    if a.attack_type != b.attack_type or (a.rule and b.rule):
        return False
    wa, wb = _words(a.statement), _words(b.statement)
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= overlap


def assess(arguments: list[Argument], config: DebateConfig = DEFAULT_CONFIG) -> list[Argument]:
    answered = {a.responds_to for a in arguments if a.responds_to and not a.dismissed}
    base: dict[str, str] = {}
    for a in arguments:
        if a.kind == "attack" and not a.dismissed:
            base[a.id] = ("strong" if a.rule in config.strong_rules else "caveat" if a.rule in config.caveat_rules
                          else "strong" if a.citation == "verified" else "weak")
    attacks = [a for a in arguments if a.id in base]
    rank = {"strong": 0, "caveat": 1, "weak": 2}
    kept: list[Argument] = []
    strength: dict[str, str] = {}
    for a in sorted(attacks, key=lambda a: (a.id not in answered, rank[base[a.id]], attacks.index(a))):
        if any(same_point(a, k, config.redundancy_overlap) for k in kept):
            strength[a.id] = "redundant"
        else:
            kept.append(a)
            strength[a.id] = base[a.id]
    return [a.model_copy(update={"strength": strength[a.id]}) if a.id in strength else a for a in arguments]


def decide(verification: VerificationRecord, arguments: list[Argument], config: DebateConfig = DEFAULT_CONFIG) -> Outcome:
    counted = [a for a in arguments if not a.dismissed]
    answered = {a.responds_to for a in counted if a.responds_to}
    attacks = [a for a in counted if a.kind == "attack"]
    standing = [a for a in attacks if a.id not in answered and a.strength != "redundant"]
    weak = [a for a in standing if a.strength == "weak"]
    contesting = [a for a in standing if a.strength in ("strong", "caveat") or (a.strength == "weak" and config.weak_attacks_contest)]
    notes = []
    if dismissed := sum(a.dismissed for a in arguments):
        notes.append(f"{dismissed} argument{'s were' if dismissed > 1 else ' was'} dismissed: the facts "
                     f"{'they' if dismissed > 1 else 'it'} state are not in the evidence cited")
    if weak and not config.weak_attacks_contest:
        notes.append(f"{len(weak)} weak challenge{'s' if len(weak) > 1 else ''} did not count, giving no fact the "
                     f"evidence contains: “{weak[0].statement}”")
    if repeats := sum(a.strength == "redundant" for a in attacks):
        notes.append(f"{repeats} challenge{'s' if repeats > 1 else ''} repeated another and counted once")
    ids = [a.id for a in contesting]
    if verification.verdict != "verified":
        return Outcome("needs_review", f"the claim's own citations do not check out ({verification.verdict})", ids, notes)
    if disputing := [a for a in contesting if a.strength == "strong" and a.attack_type in config.disputing_types]:
        return Outcome("needs_review", f"an open, evidence-backed challenge disputes the claim itself "
                       f"({disputing[0].attack_type})", ids, notes)
    if contesting:
        n = len(contesting)
        return Outcome("contested", f"{n} open challenge{'s' if n > 1 else ''}: {contesting[0].statement}", ids, notes)
    reason = "every challenge was answered" if attacks else "no challenge was raised"
    return Outcome("accepted", reason + (" (with notes)" if notes else ""), [], notes)


def _author(actor: ActorRef) -> str:
    return f"{actor.id}/{actor.version}" if actor.kind == "system" and actor.version else actor.id


def summary(record: DebateRecord, refines: str | None = None) -> str:
    counted = [a for a in record.arguments if not a.dismissed]
    for_, against = sum(a.kind == "support" and not a.responds_to for a in counted), sum(a.kind == "attack" for a in counted)
    answered = sum(bool(a.responds_to) for a in counted)
    line = (f"{record.claim_id} v{record.claim_version} {record.verdict.replace('_', ' ')}: {for_} for, {against} against, "
            f"{answered} answered")
    names = [a.rule or a.attack_type or "attack" for a in record.arguments if a.id in record.open_attacks]
    if names:
        line += f"; open: {', '.join(names)}"
    if dismissed := sum(a.dismissed for a in record.arguments):
        line += f"; {dismissed} dismissed"
    if record.notes:
        line += f"; {len(record.notes)} note{'s' if len(record.notes) > 1 else ''}"
    if refines:
        line += f"; refines v{record.claim_version - 1} after {refines}"
    if record.refinement:
        line += f"; refined into v{record.refinement.rsplit('@', 1)[1]}"
    return line
