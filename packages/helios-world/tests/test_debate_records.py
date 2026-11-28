import json

import pytest
from pydantic import ValidationError

from helios_core.mcp import META_PROTOCOL_VERSION, request
from helios_prov import ActorRef, InMemoryLedger, InMemoryPayloadStore
from helios_world import (
    AddClaim,
    AddEvidence,
    Argument,
    Claim,
    DebateRecord,
    EvidenceItem,
    Patch,
    PatchRejected,
    RecordDebate,
    RetractClaim,
    Scope,
    SourceRef,
    SupersedeClaim,
    WorldMeta,
    WorldStore,
    build_world_server,
    claim_uri,
    claims_uri,
)

AUTHOR = ActorRef(kind="system", id="test-orchestrator")
W, B = "debate-world", "runs/run_d"
META = {"_meta": {META_PROTOCOL_VERSION: "2026-07-28"}}


def arg(aid, kind="support", version=1, **kw):
    return Argument(id=aid, claim_id="clm_1", claim_version=version, kind=kind, statement=f"{kind} {aid}",
                    evidence_refs=["ev_1"], author="test", **kw)


def record(arguments, *, version=1, verdict="contested", open_attacks=("arg_a",)):
    return DebateRecord(id="dbt_1", claim_id="clm_1", claim_version=version, debater="test/rules", method="rules",
                        materiality="high", rounds=2, arguments=arguments, verdict=verdict, reason="test",
                        open_attacks=list(open_attacks), citation_verdict="verified")


@pytest.fixture
def store():
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    s = WorldStore.sqlite(":memory:", ledger=ledger, payloads=payloads)
    s.create_world(WorldMeta(world=W, title="Debate world"), author=AUTHOR, run_id="run_d")
    s.fork(W, "main", B, actor=AUTHOR, run_id="run_d")
    ev = EvidenceItem(id="ev_1", source=SourceRef(kind="tool_result", uri="payload:sha256:" + "a" * 64),
                      excerpt="October 102.3 mm", design="model_output", extracted_by="test")
    c = Claim(id="clm_1", statement="The rainy season runs from May to October.", kind="descriptive",
              scope=Scope(areas=["iso3166-2:TH-40"]), evidence=["ev_1"], created_by="test")
    apply(s, [AddEvidence(evidence=ev), AddClaim(claim=c)])
    s.ledger = ledger
    return s


def apply(store, ops):
    head = store.resolve(W, B)
    return store.apply(W, B, Patch(base_commit=head, ops=ops, author=AUTHOR, run_id="run_d", message="test"))


def test_a_debate_is_stored_with_its_claim_version_and_served_as_a_resource(store):
    debate = record([arg("arg_s"), arg("arg_a", "attack", attack_type="evidence_quality"),
                     arg("arg_c", round=2, responds_to="arg_a", response="concession")],
                    verdict="accepted", open_attacks=())
    commit = apply(store, [RecordDebate(record=debate)])
    state = store.state(W, B)
    assert state.debate("clm_1") == debate
    assert store.verify(W, B).ok
    assert store.ledger.events("run_d")[-1].activity["debated_claim_ids"] == ["clm_1"]

    server = build_world_server(store)

    def read(uri):
        result = server.handle(request(1, "resources/read", {**META, "uri": uri}))["result"]
        return json.loads(result["contents"][0]["text"])

    assert read(claims_uri(W, commit.id))["claims"][0]["debate"] == "accepted"
    assert read(claim_uri(W, commit.id, "clm_1"))["debate"]["arguments"][2]["responds_to"] == "arg_a"


def test_a_new_claim_version_needs_a_new_debate(store):
    apply(store, [RecordDebate(record=record([arg("arg_a", "attack", attack_type="evidence_quality")]))])
    state = store.state(W, B)
    revised = state.claims["clm_1"].model_copy(update={"version": 2, "supersedes": "clm_1@1",
                                                        "statement": "The rainy season runs from May to September."})
    apply(store, [SupersedeClaim(claim=revised)])
    assert store.state(W, B).debate("clm_1") is None
    with pytest.raises(PatchRejected, match="current version is 2"):
        apply(store, [RecordDebate(record=record([arg("arg_a", "attack", attack_type="evidence_quality")]))])


@pytest.mark.parametrize("arguments, open_attacks, message", [
    ([arg("arg_s", responds_to="arg_x", response="rebuttal")], (), "answers an attack that is not in this debate"),
    ([arg("arg_a", "attack", attack_type="scope_overreach"), arg("arg_a")], ("arg_a",), "argument ids repeat"),
    ([arg("arg_a", "attack", attack_type="scope_overreach", version=2)], ("arg_a",), "another claim version"),
    ([arg("arg_s")], ("arg_s",), "open_attacks must be attacks"),
    ([arg("arg_a", "attack", attack_type="scope_overreach", round=3)], ("arg_a",), "round 3 of a 2-round debate"),
])
def test_debate_records_are_checked(store, arguments, open_attacks, message):
    with pytest.raises(PatchRejected, match=message):
        apply(store, [RecordDebate(record=record(arguments, open_attacks=open_attacks))])


def test_arguments_cite_known_evidence_and_claims_must_exist(store):
    unknown_evidence = arg("arg_a", "attack", attack_type="scope_overreach").model_copy(update={"evidence_refs": ["ev_9"]})
    with pytest.raises(PatchRejected, match="cites unknown evidence"):
        apply(store, [RecordDebate(record=record([unknown_evidence]))])
    apply(store, [RetractClaim(claim_id="clm_1", reason="test")])
    with pytest.raises(PatchRejected, match="unknown or retracted claim"):
        apply(store, [RecordDebate(record=record([arg("arg_a", "attack", attack_type="scope_overreach")], version=2))])


def test_argument_shapes_are_validated():
    with pytest.raises(ValidationError, match="attack needs an attack_type"):
        arg("arg_a", "attack")
    with pytest.raises(ValidationError, match="only attacks have one"):
        arg("arg_s", attack_type="scope_overreach")
    with pytest.raises(ValidationError, match="needs both responds_to and response"):
        arg("arg_s", responds_to="arg_a")
    with pytest.raises(ValidationError, match="answers to attacks are support arguments"):
        arg("arg_b", "attack", attack_type="scope_overreach", responds_to="arg_a", response="rebuttal")


def test_a_refinement_links_the_debate_to_the_next_claim_version(store):
    first = record([arg("arg_a", "attack", attack_type="evidence_quality")]).model_copy(update={"refinement": "clm_1@2"})
    claim = store.state(W, B).claims["clm_1"]
    refined = claim.model_copy(update={"version": 2, "supersedes": "clm_1@1", "refined_from_debate": "dbt_1",
                                       "statement": claim.statement + " Its end depends on the 100 mm threshold."})
    second = record([arg("arg_b", "attack", version=2, attack_type="evidence_quality"),
                     arg("arg_c", version=2, round=2, responds_to="arg_b", response="concession")],
                    version=2, verdict="accepted", open_attacks=()).model_copy(update={"id": "dbt_2"})
    apply(store, [RecordDebate(record=first), SupersedeClaim(claim=refined), RecordDebate(record=second)])
    state = store.state(W, B)
    assert state.claims["clm_1"].refined_from_debate == "dbt_1"
    assert [d.id for d in state.debate_history("clm_1")] == ["dbt_1", "dbt_2"] and state.debate("clm_1").id == "dbt_2"
    assert store.verify(W, B).ok


def test_refinement_links_must_match(store):
    claim = store.state(W, B).claims["clm_1"]
    orphan = claim.model_copy(update={"version": 2, "supersedes": "clm_1@1", "refined_from_debate": "dbt_9"})
    with pytest.raises(PatchRejected, match="not a debate about clm_1@1 that led to this version"):
        apply(store, [SupersedeClaim(claim=orphan)])
    unlinked = record([arg("arg_a", "attack", attack_type="evidence_quality")])
    with pytest.raises(PatchRejected, match="that led to this version"):
        apply(store, [RecordDebate(record=unlinked), SupersedeClaim(claim=orphan.model_copy(update={"refined_from_debate": "dbt_1"}))])
    skips = record([arg("arg_a", "attack", attack_type="evidence_quality")]).model_copy(update={"refinement": "clm_1@3"})
    with pytest.raises(PatchRejected, match="only lead to the claim's next version"):
        apply(store, [RecordDebate(record=skips)])
