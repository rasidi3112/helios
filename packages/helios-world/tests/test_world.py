import json
import os
import sqlite3

import pytest

from helios_core.mcp import INVALID_PARAMS, META_PROTOCOL_VERSION, request
from helios_gateway import GrantSigner, McpGateway, PolicyDenied, ServerConfig
from helios_prov import ActorRef, InMemoryLedger, InMemoryPayloadStore
from helios_world import (
    AddClaim,
    AddEvidence,
    BranchExists,
    Claim,
    EvidenceItem,
    Patch,
    PatchRejected,
    RetractClaim,
    Scope,
    SourceRef,
    StaleBranch,
    SupersedeClaim,
    WorldExists,
    WorldMeta,
    WorldStore,
    branch_uri,
    build_world_server,
    claim_uri,
    claims_uri,
    commit_uri,
    evidence_uri,
    parse_uri,
)
from helios_world import open_world_store
from helios_world.models import InitWorld
from helios_world.uris import ParsedUri

AUTHOR = ActorRef(kind="system", id="test-orchestrator")
META = {"_meta": {META_PROTOCOL_VERSION: "2026-07-28"}}
W = "test-world"


def evidence(eid="ev_1"):
    return EvidenceItem(id=eid, source=SourceRef(kind="tool_result", uri="payload:sha256:" + "a" * 64, tool_ref="geo#admin_to_bbox"),
                        excerpt="bbox lon 101.73 to 103.27", design="reference_data", extracted_by="test")


def claim(cid="clm_1", ev=("ev_1",)):
    return Claim(id=cid, statement="Khon Kaen lies within lon 101.73 to 103.27.", kind="descriptive",
                 scope=Scope(areas=["iso3166-2:TH-40"]), evidence=list(ev), created_by="test")


def commit(store, branch, ops, run_id="run_w"):
    head = store.resolve(W, branch)
    return store.apply(W, branch, Patch(base_commit=head, ops=ops, author=AUTHOR, run_id=run_id, message="test patch"))


@pytest.fixture
def setup():
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    store = WorldStore.sqlite(":memory:", ledger=ledger, payloads=payloads)
    root = store.create_world(WorldMeta(world=W, title="Test world"), author=AUTHOR, run_id="run_w")
    return store, ledger, payloads, root


def test_create_fork_and_commit(setup):
    store, ledger, payloads, root = setup
    assert store.resolve(W, "main") == root.id
    assert store.fork(W, "main", "runs/run_w", actor=AUTHOR, run_id="run_w").head == root.id
    c = commit(store, "runs/run_w", [AddEvidence(evidence=evidence()), AddClaim(claim=claim())])
    assert c.parents == [root.id]
    assert store.resolve(W, "runs/run_w") == c.id and store.resolve(W, "main") == root.id
    state = store.state(W, "runs/run_w")
    assert set(state.claims) == {"clm_1"} and set(state.evidence) == {"ev_1"}
    assert store.state(W, c.hex[:12]).commit == c.id
    assert [x.id for x in store.log(W, "runs/run_w")] == [c.id, root.id]
    assert store.verify(W, "runs/run_w").ok
    assert [e.type for e in ledger.events("run_w")] == ["commit.created", "branch.forked", "commit.created"]
    assert ledger.events("run_w")[-1].activity["claim_ids"] == ["clm_1"]
    assert ledger.verify_run("run_w", payloads=payloads).ok


def test_invariants_are_enforced(setup):
    store, *_ = setup
    with pytest.raises(PatchRejected, match="unknown evidence"):
        commit(store, "main", [AddClaim(claim=claim(ev=("ev_missing",)))])
    commit(store, "main", [AddEvidence(evidence=evidence())])
    with pytest.raises(PatchRejected, match="already exists"):
        commit(store, "main", [AddEvidence(evidence=evidence())])
    with pytest.raises(PatchRejected, match="init_world"):
        commit(store, "main", [InitWorld(meta=WorldMeta(world=W, title="again"))])
    stale = Patch(base_commit=store.root_commit(W), ops=[AddEvidence(evidence=evidence("ev_2"))], author=AUTHOR, message="stale")
    with pytest.raises(StaleBranch):
        store.apply(W, "main", stale)
    with pytest.raises(BranchExists):
        store.fork(W, "main", "main", actor=AUTHOR)
    with pytest.raises(WorldExists):
        store.create_world(WorldMeta(world=W, title="again"), author=AUTHOR)


def test_supersede_and_retract_keep_history(setup):
    store, *_ = setup
    commit(store, "main", [AddEvidence(evidence=evidence()), AddClaim(claim=claim())])
    v2 = claim().model_copy(update={"version": 2, "supersedes": "clm_1@1", "statement": "A refined statement."})
    commit(store, "main", [SupersedeClaim(claim=v2)])
    with pytest.raises(PatchRejected, match="expected version 3"):
        commit(store, "main", [SupersedeClaim(claim=v2)])
    commit(store, "main", [RetractClaim(claim_id="clm_1", reason="replaced by better data")])
    state = store.state(W, "main")
    assert state.claims["clm_1"].status == "retracted"
    assert [c.version for c in state.history["clm_1"]] == [1, 2, 3]
    assert store.verify(W).ok


def test_tampering_is_detected(tmp_path):
    db = tmp_path / "world.sqlite"
    store = WorldStore.sqlite(db)
    store.create_world(WorldMeta(world=W, title="T"), author=AUTHOR)
    c = commit(store, "main", [AddEvidence(evidence=evidence()), AddClaim(claim=claim())], run_id=None)
    conn = sqlite3.connect(db)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE wm_commit SET body = '{}'")
    conn.execute("DROP TRIGGER wm_commit_no_update")
    conn.execute("UPDATE wm_commit SET body = replace(body, 'lon 101.73', 'lon 99.99') WHERE id = ?", (c.id,))
    conn.commit()
    report = WorldStore.sqlite(db).verify(W)
    assert not report.ok and any("patch does not match" in e for e in report.errors)


def test_uris_round_trip():
    cid = "sha256:" + "ab" * 32
    assert parse_uri(claim_uri(W, "runs/run_1", "clm_1")) == ParsedUri("claim", W, "runs/run_1", "clm_1")
    assert parse_uri(commit_uri(W, cid)).ref == cid
    assert parse_uri(f"helios://worlds/{W}@abababababab/claims").ref == "abababababab"
    assert parse_uri("helios://worlds").kind == "worlds"
    with pytest.raises(ValueError):
        parse_uri("https://example.com/worlds")


def test_world_mcp_resources(setup):
    store, *_ = setup
    store.fork(W, "main", "runs/run_w", actor=AUTHOR)
    c = commit(store, "runs/run_w", [AddEvidence(evidence=evidence()), AddClaim(claim=claim())])
    server = build_world_server(store)

    def rpc(method, params=None):
        return server.handle(request(1, method, {**META, **(params or {})}))

    assert rpc("server/discover")["result"]["capabilities"] == {"resources": {}}
    listed = {r["uri"] for r in rpc("resources/list")["result"]["resources"]}
    assert {"helios://worlds", f"helios://worlds/{W}", branch_uri(W, "runs/run_w")} <= listed
    templates = {t["uriTemplate"] for t in rpc("resources/templates/list")["result"]["resourceTemplates"]}
    assert "helios://worlds/{world}@{ref}/claims/{claim_id}" in templates

    by_branch = rpc("resources/read", {"uri": claims_uri(W, "runs/run_w")})["result"]
    doc = json.loads(by_branch["contents"][0]["text"])
    assert doc["commit"] == c.id and doc["claims"][0]["id"] == "clm_1" and by_branch["ttlMs"] == 10_000

    pinned = rpc("resources/read", {"uri": claim_uri(W, c.id, "clm_1")})["result"]
    assert pinned["ttlMs"] == 86_400_000 and pinned["cacheScope"] == "private"
    assert pinned["contents"][0]["mimeType"] == "application/vnd.helios.claim+json"
    assert json.loads(pinned["contents"][0]["text"])["evidence_uris"] == [evidence_uri(W, c.id, "ev_1")]

    assert rpc("resources/read", {"uri": claim_uri(W, c.id, "clm_nope")})["error"]["code"] == INVALID_PARAMS


def test_gateway_reads_world_resources_under_a_grant(setup):
    store, ledger, payloads, _ = setup
    commit(store, "main", [AddEvidence(evidence=evidence()), AddClaim(claim=claim())])
    gw = McpGateway(ledger=ledger, payloads=payloads, signer=GrantSigner(b"w" * 32))
    gw.add_server(ServerConfig(alias="world", transport="inprocess", handler=build_world_server(store).handle))
    gw.introspect("world", run_id="run_w")
    grant = gw.mint_grant(run_id="run_w", tool_refs=[], resources={"world": [f"helios://worlds/{W}"]})
    result = gw.read_resource(grant, "world", claims_uri(W, "main"), run_id="run_w", actor=AUTHOR)
    assert result.parse_json()["claims"][0]["id"] == "clm_1"
    with pytest.raises(PolicyDenied):
        gw.read_resource(grant, "world", "helios://worlds/another-world", run_id="run_w", actor=AUTHOR)
    reads = [e for e in ledger.events("run_w") if e.type == "resource.read"]
    assert [e.activity["status"] for e in reads] == ["ok", "denied"]
    assert ledger.verify_run("run_w", payloads=payloads).ok


@pytest.mark.skipif(not os.environ.get("HELIOS_TEST_DATABASE_URL"), reason="set HELIOS_TEST_DATABASE_URL to test PostgreSQL")
def test_postgres_world_store():
    store = open_world_store(os.environ["HELIOS_TEST_DATABASE_URL"])
    world = f"pg-test-{os.getpid()}"
    store.create_world(WorldMeta(world=world, title="Postgres test"), author=AUTHOR)
    store.fork(world, "main", "runs/pg", actor=AUTHOR)
    head = store.resolve(world, "runs/pg")
    store.apply(world, "runs/pg", Patch(base_commit=head, ops=[AddEvidence(evidence=evidence()), AddClaim(claim=claim())],
                                        author=AUTHOR, message="pg patch"))
    with pytest.raises(StaleBranch):
        store.apply(world, "runs/pg", Patch(base_commit=head, ops=[AddEvidence(evidence=evidence("ev_2"))],
                                            author=AUTHOR, message="stale"))
    report = store.verify(world, "runs/pg")
    assert report.ok and report.commits == 2 and report.claims == 1
