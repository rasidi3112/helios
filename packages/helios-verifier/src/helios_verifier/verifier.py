from __future__ import annotations

import json
from typing import Any

from jsonschema import Draft202012Validator

from helios_core import hash_json, new_id
from helios_models import ModelBinding, ModelRequest, ModelRouter
from helios_prov import (
    ActorRef,
    EntityRef,
    PayloadStore,
    ProvenanceLedger,
    ProvEventDraft,
    TraceContext,
    payload_ref,
    utcnow,
)
from helios_verifier.facts import Fact, SourceIndex, extract_facts
from helios_world import (
    Claim,
    Commit,
    EvidenceCheck,
    EvidenceItem,
    FactCheck,
    Patch,
    RecordVerification,
    VerificationRecord,
    WorldStore,
    claim_uri,
)

VERSION = "rules-v1"
ACTOR = ActorRef(kind="system", id="citation-verifier", version=VERSION)
MODEL_SCHEMA = {
    "type": "object",
    "properties": {"verdict": {"type": "string", "enum": ["verified", "partial", "unsupported"]},
                   "reason": {"type": "string"}},
    "required": ["verdict", "reason"],
    "additionalProperties": False,
}
MODEL_SYSTEM = (
    "You check citations. Decide whether the evidence supports the claim: 'verified' if everything the claim "
    "states is supported, 'partial' if only some of it is, 'unsupported' if the evidence does not support it. "
    "Judge only from the evidence given. Give a one-sentence reason."
)


class CitationVerifier:
    def __init__(self, payloads: PayloadStore, *, ledger: ProvenanceLedger | None = None, tenant_id: str = "local",
                 router: ModelRouter | None = None, model: ModelBinding | None = None) -> None:
        self._payloads = payloads
        self._ledger = ledger
        self._tenant_id = tenant_id
        self._router = router
        self._model = model
        self._indexes: dict[str, SourceIndex] = {}

    @property
    def name(self) -> str:
        return f"helios-verifier/{VERSION}"

    def check(self, claim: Claim, evidence: list[EvidenceItem], *, run_id: str | None = None,
              budget_node: str | None = None, trace: TraceContext | None = None) -> VerificationRecord:
        facts, fact_checks, checks, verdict, reason = self._assess(claim.statement, claim.scope.areas, evidence)
        record = VerificationRecord(id=new_id("vrf"), claim_id=claim.id, claim_version=claim.version, verdict=verdict,
                                    method="rules", verifier=self.name, reason=reason, facts=fact_checks, evidence=checks)
        wants_model = self._router is not None and self._model is not None and run_id and budget_node
        if verdict in ("partial", "unverifiable") and wants_model:
            record = self._second_opinion(record, claim, evidence, run_id=run_id, budget_node=budget_node, trace=trace)
        return record

    def check_statement(self, statement: str, evidence: list[EvidenceItem], *, areas: list[str] | None = None,
                        derived: tuple[float, ...] | list[float] = ()) -> tuple[str, str, list[FactCheck]]:
        _, fact_checks, _, verdict, reason = self._assess(statement, list(areas or []), evidence, derived)
        return verdict, reason, fact_checks

    def _assess(self, statement: str, areas: list[str], evidence: list[EvidenceItem],
                derived: tuple[float, ...] | list[float] = ()) -> tuple[list[Fact], list[FactCheck], list[EvidenceCheck], str, str]:
        facts = extract_facts(statement)
        indexes: dict[str, SourceIndex | None] = {}
        checks: list[EvidenceCheck] = []
        for ev in evidence:
            payload_ok: bool | None = None
            index = None
            if ev.source.uri.startswith("payload:"):
                ref = ev.source.uri.removeprefix("payload:")
                payload_ok = self._payloads.verify(ref)
                if payload_ok:
                    index = self._index(ref)
            indexes[ev.id] = index
            scope_ok = bool(set(areas) & set(ev.context.areas)) if areas and ev.context.areas else None
            checks.append(EvidenceCheck(evidence_id=ev.id, payload_ok=payload_ok, scope_ok=scope_ok,
                                        facts_found=sum(1 for f in facts if index is not None and index.has(f))))
        if derived:
            indexes["derived"] = SourceIndex(numbers=[float(x) for x in derived])
        fact_checks = [FactCheck(kind=f.kind, text=f.text,  # type: ignore[arg-type]
                                 found_in=[ev_id for ev_id, idx in indexes.items() if idx is not None and idx.has(f)])
                       for f in facts]
        verdict, reason = self._rules_verdict(facts, fact_checks, checks)
        return facts, fact_checks, checks, verdict, reason

    def _index(self, ref: str) -> SourceIndex:
        index = self._indexes.get(ref)
        if index is None:
            index = self._indexes[ref] = SourceIndex.of(json.loads(self._payloads.get(ref)))
        return index

    @staticmethod
    def _rules_verdict(facts: list[Fact], fact_checks: list[FactCheck], checks: list[EvidenceCheck]) -> tuple[str, str]:
        if any(c.payload_ok is False for c in checks):
            return "unsupported", "a cited source is missing from the payload store or no longer matches its hash"
        known_scope = [c.scope_ok for c in checks if c.scope_ok is not None]
        if known_scope and not any(known_scope):
            return "unsupported", "the cited evidence is about different areas than the claim"
        if not facts:
            return "unverifiable", "the statement has no facts these rules can check"
        found = [fc for fc in fact_checks if fc.found_in]
        missing = [fc.text for fc in fact_checks if not fc.found_in]
        if not missing:
            return "verified", f"all {len(facts)} checkable facts appear in the cited evidence"
        if found:
            return "partial", f"{len(found)} of {len(facts)} facts found; not found: {', '.join(missing)}"
        return "unsupported", f"none of the {len(facts)} checkable facts appear in the cited evidence"

    def _second_opinion(self, record: VerificationRecord, claim: Claim, evidence: list[EvidenceItem], *, run_id: str,
                        budget_node: str, trace: TraceContext | None) -> VerificationRecord:
        assert self._router is not None and self._model is not None
        sources = []
        for ev in evidence:
            entry: dict[str, Any] = {"id": ev.id, "excerpt": ev.excerpt}
            if ev.source.uri.startswith("payload:") and self._payloads.verify(ev.source.uri.removeprefix("payload:")):
                body = json.loads(self._payloads.get(ev.source.uri.removeprefix("payload:")))
                entry["source"] = json.dumps(body.get("structuredContent", body), ensure_ascii=False)[:4000]
            sources.append(entry)
        prompt = {"claim": claim.statement, "evidence": sources}
        try:
            response = self._router.call(
                self._model,
                ModelRequest(system=MODEL_SYSTEM, max_tokens=2000, output_schema=MODEL_SCHEMA,
                             messages=[{"role": "user", "content": json.dumps(prompt, ensure_ascii=False)}]),
                run_id=run_id, budget_node=budget_node, trace=trace,
                actor=ActorRef(kind="agent", id=new_id("agt"), role="citation_verifier", model=self._model.model),
            )
            answer = json.loads(response.text)
            Draft202012Validator(MODEL_SCHEMA).validate(answer)
        except Exception as exc:
            return record.model_copy(update={"reason": f"{record.reason}; model check failed ({type(exc).__name__})"})
        return record.model_copy(update={"verdict": answer["verdict"], "method": "rules+model", "model": self._model.model,
                                         "model_verdict": answer["verdict"], "model_reason": answer["reason"]})

    def verify_branch(self, store: WorldStore, world: str, branch: str, *, run_id: str, author: ActorRef,
                      budget_node: str | None = None, trace: TraceContext | None = None,
                      ) -> tuple[list[VerificationRecord], Commit | None]:
        head = store.resolve(world, branch)
        state = store.state(world, head)
        records: list[VerificationRecord] = []
        for claim in sorted(state.claims.values(), key=lambda c: c.id):
            if claim.status == "retracted" or state.verification(claim.id) is not None:
                continue
            started = utcnow()
            cited = [state.evidence[e] for e in claim.evidence]
            record = self.check(claim, cited, run_id=run_id, budget_node=budget_node, trace=trace)
            records.append(record)
            self.record_event(world, head, claim, cited, record, run_id=run_id, started=started, trace=trace)
        if not records:
            return [], None
        counts = {v: sum(r.verdict == v for r in records) for v in ("verified", "partial", "unsupported", "unverifiable")}
        message = f"Citation check ({VERSION}): " + ", ".join(f"{n} {v}" for v, n in counts.items() if n)
        commit = store.apply(world, branch, Patch(base_commit=head, author=author, run_id=run_id, message=message,
                                                  ops=[RecordVerification(record=r) for r in records]))
        return records, commit

    def record_event(self, world: str, head: str, claim: Claim, cited: list[EvidenceItem], record: VerificationRecord,
                     *, run_id: str, started: Any = None, trace: TraceContext | None = None) -> None:
        started = started or utcnow()
        if self._ledger is None:
            return
        inputs = [EntityRef(uri=claim_uri(world, head, claim.id), hash=head, role="claim")]
        inputs += [payload_ref(ev.source.uri.removeprefix("payload:"), role="evidence_source")
                   for ev in cited if ev.source.uri.startswith("payload:")]
        self._ledger.append(ProvEventDraft(
            tenant_id=self._tenant_id, run_id=run_id, type="evidence.verified", actor=ACTOR,
            activity={
                "summary": (f"{claim.id} v{claim.version} {record.verdict}: "
                            f"{sum(1 for f in record.facts if f.found_in)} of {len(record.facts)} facts found"),
                "claim_id": claim.id, "claim_version": claim.version, "verdict": record.verdict, "method": record.method,
                "facts_total": len(record.facts), "facts_found": sum(1 for f in record.facts if f.found_in),
                "not_found": [f.text for f in record.facts if not f.found_in], "record_id": record.id,
                "reason": record.reason, "model_verdict": record.model_verdict,
            },
            inputs=inputs,
            outputs=[EntityRef(uri=f"helios-verification:{record.id}", hash=hash_json(record.model_dump(mode="json")),
                               role="verification")],
            started_at=started, ended_at=utcnow(), trace=trace,
        ))
