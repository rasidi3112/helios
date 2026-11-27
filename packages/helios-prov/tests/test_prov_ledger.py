import os
import sqlite3
from datetime import timedelta
from decimal import Decimal

import pytest

from helios_prov import (
    GENESIS_HASH,
    ActorRef,
    Cost,
    FilesystemPayloadStore,
    InMemoryLedger,
    InMemoryPayloadStore,
    PayloadCorrupted,
    ProvEventDraft,
    SqlLedger,
    open_ledger,
    payload_ref,
    put_json,
    utcnow,
)
from helios_prov.__main__ import main as prov_cli

ACTOR = ActorRef(kind="system", id="test-harness")


def draft(run_id: str, n: int, payloads=None) -> ProvEventDraft:
    t0 = utcnow()
    outputs = [payload_ref(put_json(payloads, {"n": n}), role="result")] if payloads is not None else []
    return ProvEventDraft(
        tenant_id="t1", run_id=run_id, type="tool.call", actor=ACTOR,
        activity={"tool_ref": "demo#tool", "n": n}, outputs=outputs,
        started_at=t0, ended_at=t0 + timedelta(milliseconds=5),
        cost=Cost(usd=Decimal("0.000125"), latency_ms=5),
    )


def test_append_builds_a_hash_chain():
    ledger = InMemoryLedger()
    events = [ledger.append(draft("run_a", i)) for i in range(3)]
    assert [e.seq for e in events] == [0, 1, 2]
    assert events[0].prev_hash == GENESIS_HASH
    assert events[1].prev_hash == events[0].event_hash
    assert events[2].prev_hash == events[1].event_hash
    report = ledger.verify_run("run_a")
    assert report.ok and report.events == 3 and report.head_hash == events[-1].event_hash


def test_runs_are_independent_chains():
    ledger = InMemoryLedger()
    ledger.append(draft("run_a", 0))
    b0 = ledger.append(draft("run_b", 0))
    assert b0.seq == 0 and b0.prev_hash == GENESIS_HASH


def test_verify_detects_modified_and_missing_events():
    ledger = InMemoryLedger()
    for i in range(3):
        ledger.append(draft("run_a", i))
    chain = ledger._runs["run_a"]
    chain[1] = chain[1].model_copy(update={"activity": {"tool_ref": "demo#tool", "n": 999}})
    report = ledger.verify_run("run_a")
    assert not report.ok and any("event_hash mismatch" in e for e in report.errors)

    del chain[1]
    report = ledger.verify_run("run_a")
    assert any("expected seq 1" in e for e in report.errors)
    assert any("prev_hash" in e for e in report.errors)


def test_empty_run_does_not_verify():
    assert not InMemoryLedger().verify_run("nothing").ok


def test_payload_store_is_content_addressed(tmp_path):
    store = FilesystemPayloadStore(tmp_path)
    ref = store.put(b"hello")
    assert store.put(b"hello") == ref
    assert store.get(ref) == b"hello"
    path = store.path_for(ref)
    assert path.parts[-4:-1] == ("sha256", ref[7:9], ref[9:11])
    path.write_bytes(b"tampered")
    with pytest.raises(PayloadCorrupted):
        store.get(ref)
    assert not store.verify(ref)


def test_verify_checks_payloads():
    ledger, payloads = InMemoryLedger(), InMemoryPayloadStore()
    ledger.append(draft("run_p", 0, payloads))
    assert ledger.verify_run("run_p", payloads=payloads).ok
    assert not ledger.verify_run("run_p", payloads=InMemoryPayloadStore()).ok


def test_sqlite_ledger_round_trip_and_append_only(tmp_path):
    db = tmp_path / "ledger.sqlite"
    ledger = SqlLedger.sqlite(db)
    for i in range(3):
        ledger.append(draft("run_s", i))
    assert ledger.verify_run("run_s").ok
    assert [e.seq for e in open_ledger(f"sqlite:///{db}").events("run_s")] == [0, 1, 2]

    conn = sqlite3.connect(db)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("UPDATE prov_event SET body = '{}' WHERE seq = 1")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        conn.execute("DELETE FROM prov_event WHERE seq = 1")

    conn.execute("DROP TRIGGER prov_event_no_update")
    conn.execute("UPDATE prov_event SET body = replace(body, '\"n\":1', '\"n\":7') WHERE seq = 1")
    conn.commit()
    report = SqlLedger.sqlite(db).verify_run("run_s")
    assert not report.ok and any("seq 1: event_hash mismatch" in e for e in report.errors)


def test_cli_verify(tmp_path, capsys):
    db, pdir = tmp_path / "l.sqlite", tmp_path / "payloads"
    ledger, payloads = SqlLedger.sqlite(db), FilesystemPayloadStore(pdir)
    ledger.append(draft("run_cli", 0, payloads))
    assert prov_cli(["verify", "run_cli", "--db", f"sqlite:///{db}", "--payloads", str(pdir)]) == 0
    assert "OK  run run_cli: 1 events" in capsys.readouterr().out
    assert prov_cli(["verify", "missing", "--db", f"sqlite:///{db}", "--payloads", str(pdir)]) == 1


@pytest.mark.skipif(not os.environ.get("HELIOS_TEST_DATABASE_URL"), reason="set HELIOS_TEST_DATABASE_URL to test PostgreSQL")
def test_postgres_ledger():
    ledger = open_ledger(os.environ["HELIOS_TEST_DATABASE_URL"])
    run_id = f"run_pg_{os.getpid()}_{utcnow().timestamp():.0f}"
    for i in range(3):
        ledger.append(draft(run_id, i))
    assert ledger.verify_run(run_id).ok
