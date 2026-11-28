import json
from decimal import Decimal

import pytest

from helios_models import BudgetLedger, ModelBinding, ModelResponse, ModelRouter, TokenUsage
from helios_prov import ActorRef, FilesystemPayloadStore, InMemoryLedger, InMemoryPayloadStore, put_json
from helios_verifier import MODEL_SCHEMA, CitationVerifier, extract_facts
from helios_world import (
    AddClaim,
    AddEvidence,
    Claim,
    EvidenceItem,
    Patch,
    Scope,
    SourceRef,
    SupersedeClaim,
    WorldMeta,
    WorldStore,
    build_world_server,
    claim_uri,
)

AUTHOR = ActorRef(kind="system", id="test-orchestrator")
TH40, LAVT = "iso3166-2:TH-40", "iso3166-2:LA-VT"
SEASON = {
    "point": {"lat": 16.4419, "lon": 102.836}, "threshold_mm": 100,
    "wettest": {"month": "AUG", "precip_mm": 263.8}, "driest": {"month": "DEC", "precip_mm": 4.0},
    "wet_months": ["MAY", "JUN", "JUL", "AUG", "SEP", "OCT"],
    "wet_season": {"start": "MAY", "end": "OCT", "months": 6, "share_of_annual": 0.876},
    "annual_precip_mm": 1366.0, "period": "January 2001 - December 2025",
}
STATEMENT = ("At the representative point of Khon Kaen, the rainy season runs from May to October (6 months with more "
             "than 100 mm each) and brings about 88% of the year's rain; August is the wettest month (about 264 mm) and "
             "December the driest (about 4 mm) (January 2001 - December 2025).")


def mcp_result(structured):
    return {"content": [{"type": "text", "text": json.dumps(structured)}], "structuredContent": structured,
            "isError": False, "resultType": "complete"}


def evidence(payloads, structured=SEASON, areas=(TH40,), eid="ev_1"):
    ref = put_json(payloads, mcp_result(structured))
    return EvidenceItem(id=eid, source=SourceRef(kind="tool_result", uri=f"payload:{ref}", tool_ref="climate#rainfall_seasonality"),
                        excerpt="seasonality result", design="model_output", context=Scope(areas=list(areas)),
                        extracted_by="test")


def claim(statement, ev_ids=("ev_1",), cid="clm_1", areas=(TH40,)):
    return Claim(id=cid, statement=statement, kind="descriptive", scope=Scope(areas=list(areas)), evidence=list(ev_ids),
                 created_by="test")


def test_facts_are_extracted_and_names_are_ignored():
    facts = {(f.kind, f.text) for f in extract_facts(STATEMENT)}
    assert facts == {("month", "May"), ("month", "October"), ("month", "August"), ("month", "December"),
                     ("month", "January"), ("number", "6"), ("number", "100"), ("number", "88%"), ("number", "264"),
                     ("number", "4"), ("number", "2001"), ("number", "2025")}
    other = extract_facts('Mean 2 m air temperature (MERRA-2, WGS 84) for iso3166-2:TH-40 may vary; see '
                          '“Rainfall variability in Isan” (doi 10.1234/abcd.5678).')
    assert {(f.kind, f.text) for f in other} == {("doi", "10.1234/abcd.5678"), ("quote", "Rainfall variability in Isan"),
                                                ("id", "iso3166-2:TH-40")}


def test_verdicts_from_the_rules():
    payloads = InMemoryPayloadStore()
    verifier, ev = CitationVerifier(payloads), [evidence(payloads)]
    verified = verifier.check(claim(STATEMENT), ev)
    assert verified.verdict == "verified" and all(f.found_in == ["ev_1"] for f in verified.facts)

    partial = verifier.check(claim(STATEMENT.replace("about 88%", "about 1,500 mm, or 88%")), ev)
    assert partial.verdict == "partial" and "not found: 1,500" in partial.reason

    wrong = verifier.check(claim("In Khon Kaen it rains most in March (about 900 mm)."), ev)
    assert wrong.verdict == "unsupported"

    vague = verifier.check(claim("Khon Kaen has a tropical savanna climate."), ev)
    assert vague.verdict == "unverifiable"


def test_tampered_sources_and_wrong_places_are_unsupported(tmp_path):
    payloads = FilesystemPayloadStore(tmp_path)
    ev = evidence(payloads)
    payloads.path_for(ev.source.uri.removeprefix("payload:")).write_bytes(b"{}")
    tampered = CitationVerifier(payloads).check(claim(STATEMENT), [ev])
    assert tampered.verdict == "unsupported" and "no longer matches" in tampered.reason

    memory = InMemoryPayloadStore()
    elsewhere = CitationVerifier(memory).check(claim(STATEMENT), [evidence(memory, areas=(LAVT,))])
    assert elsewhere.verdict == "unsupported" and "different areas" in elsewhere.reason


class JsonAdapter:
    provider = "fake"

    def __init__(self, text):
        self.text, self.requests = text, []

    def complete(self, binding, request):
        self.requests.append(request)
        return ModelResponse(text=self.text, model=binding.model, stop_reason="end_turn",
                             usage=TokenUsage(input_tokens=300, output_tokens=30), raw={"text": self.text})


@pytest.mark.parametrize("reply,verdict,method", [
    ('{"verdict": "verified", "reason": "The source gives the climate classification."}', "verified", "rules+model"),
    ("not json", "unverifiable", "rules"),
])
def test_model_second_opinion(reply, verdict, method):
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    budget = BudgetLedger(ledger)
    node = budget.allocate(None, "run", Decimal("1"), run_id="run_v")
    adapter = JsonAdapter(reply)
    router = ModelRouter(ledger=ledger, payloads=payloads, budget=budget, adapters={"fake": adapter})
    verifier = CitationVerifier(payloads, router=router, model=ModelBinding("fake", "fake-model"))
    record = verifier.check(claim("Khon Kaen has a tropical savanna climate."), [evidence(payloads)],
                            run_id="run_v", budget_node=node)
    assert (record.verdict, record.method) == (verdict, method)
    assert adapter.requests[0].output_schema == MODEL_SCHEMA
    assert [e.type for e in ledger.events("run_v")] == ["model.call", "budget.charge"]


def test_verify_branch_commits_records_and_emits_provenance():
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    store = WorldStore.sqlite(":memory:", ledger=ledger, payloads=payloads)
    store.create_world(WorldMeta(world="w-test", title="T"), author=AUTHOR, run_id="run_b")
    store.fork("w-test", "main", "runs/b", actor=AUTHOR, run_id="run_b")
    head = store.resolve("w-test", "runs/b")
    good, half = claim(STATEMENT, cid="clm_good"), claim(STATEMENT.replace("about 4 mm", "about 40 mm"), cid="clm_half")
    store.apply("w-test", "runs/b", Patch(base_commit=head, author=AUTHOR, run_id="run_b", message="claims",
                                          ops=[AddEvidence(evidence=evidence(payloads)), AddClaim(claim=good), AddClaim(claim=half)]))
    verifier = CitationVerifier(payloads, ledger=ledger)
    records, commit = verifier.verify_branch(store, "w-test", "runs/b", run_id="run_b", author=AUTHOR)
    assert {r.claim_id: r.verdict for r in records} == {"clm_good": "verified", "clm_half": "partial"}
    state = store.state("w-test", "runs/b")
    assert state.verification("clm_good").verdict == "verified" and state.commit == commit.id
    assert commit.message == "Citation check (rules-v1): 1 verified, 1 partial"
    types = [e.type for e in ledger.events("run_b")]
    assert types[-3:] == ["evidence.verified", "evidence.verified", "commit.created"]

    doc = json.loads(build_world_server(store).resources.read(claim_uri("w-test", commit.id, "clm_good")).contents[0]["text"])
    assert doc["verification"]["verdict"] == "verified"

    assert verifier.verify_branch(store, "w-test", "runs/b", run_id="run_b", author=AUTHOR) == ([], None)
    v2 = half.model_copy(update={"version": 2, "supersedes": "clm_half@1", "statement": STATEMENT})
    store.apply("w-test", "runs/b", Patch(base_commit=store.resolve("w-test", "runs/b"), author=AUTHOR, run_id="run_b",
                                          message="fix", ops=[SupersedeClaim(claim=v2)]))
    assert store.state("w-test", "runs/b").verification("clm_half") is None
    again, _ = verifier.verify_branch(store, "w-test", "runs/b", run_id="run_b", author=AUTHOR)
    assert [(r.claim_id, r.claim_version, r.verdict) for r in again] == [("clm_half", 2, "verified")]
    assert store.verify("w-test", "runs/b").ok and ledger.verify_run("run_b", payloads=payloads).ok
