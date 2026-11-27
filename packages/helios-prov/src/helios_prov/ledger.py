from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal, Protocol

from helios_core import canonical_json, hash_json, new_id

from helios_prov.models import GENESIS_HASH, ChainReport, ProvEvent, ProvEventDraft
from helios_prov.payloads import PayloadStore


class LedgerConflict(Exception):
    ...


class ProvenanceLedger(Protocol):
    def append(self, draft: ProvEventDraft) -> ProvEvent: ...

    def events(self, run_id: str) -> list[ProvEvent]: ...

    def verify_run(self, run_id: str, payloads: PayloadStore | None = None) -> ChainReport: ...


def seal(draft: ProvEventDraft, *, seq: int, prev_hash: str) -> ProvEvent:
    unsealed = ProvEvent(**draft.model_dump(), id=new_id("evt"), seq=seq, prev_hash=prev_hash, event_hash="")
    return unsealed.model_copy(update={"event_hash": record_hash(unsealed.as_record())})


def record_hash(record: dict[str, Any]) -> str:
    return hash_json({k: v for k, v in record.items() if k != "event_hash"})


def verify_chain(run_id: str, records: Sequence[dict[str, Any]], payloads: PayloadStore | None = None) -> ChainReport:
    errors: list[str] = []
    if not records:
        errors.append("run has no events")
    prev = GENESIS_HASH
    for expected_seq, rec in enumerate(records):
        seq = rec.get("seq")
        if rec.get("run_id") != run_id:
            errors.append(f"seq {seq}: belongs to run {rec.get('run_id')!r}")
        if seq != expected_seq:
            errors.append(f"seq {seq}: expected seq {expected_seq} (an event is missing or out of order)")
        if rec.get("prev_hash") != prev:
            errors.append(f"seq {seq}: prev_hash does not match the previous event")
        if record_hash(rec) != rec.get("event_hash"):
            errors.append(f"seq {seq}: event_hash mismatch (the event was modified)")
        if payloads is not None:
            for ref in [*rec.get("inputs", []), *rec.get("outputs", [])]:
                h = ref.get("hash")
                if h and str(ref.get("uri", "")).startswith("payload:") and not payloads.verify(h):
                    errors.append(f"seq {seq}: payload {h} is missing or corrupted")
        prev = rec.get("event_hash")
    return ChainReport(
        run_id=run_id,
        ok=not errors,
        events=len(records),
        head_hash=records[-1].get("event_hash") if records else None,
        errors=errors,
    )


class InMemoryLedger:
    def __init__(self) -> None:
        self._runs: dict[str, list[ProvEvent]] = {}
        self._lock = threading.Lock()

    def append(self, draft: ProvEventDraft) -> ProvEvent:
        with self._lock:
            chain = self._runs.setdefault(draft.run_id, [])
            event = seal(draft, seq=len(chain), prev_hash=chain[-1].event_hash if chain else GENESIS_HASH)
            chain.append(event)
            return event

    def events(self, run_id: str) -> list[ProvEvent]:
        return list(self._runs.get(run_id, []))

    def verify_run(self, run_id: str, payloads: PayloadStore | None = None) -> ChainReport:
        return verify_chain(run_id, [e.as_record() for e in self.events(run_id)], payloads)


_SQLITE_DDL = """
CREATE TABLE IF NOT EXISTS prov_event (
    id          TEXT PRIMARY KEY,
    tenant_id   TEXT NOT NULL,
    run_id      TEXT NOT NULL,
    seq         INTEGER NOT NULL CHECK (seq >= 0),
    type        TEXT NOT NULL,
    prev_hash   TEXT NOT NULL,
    event_hash  TEXT NOT NULL UNIQUE,
    body        TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (run_id, seq)
);
CREATE TRIGGER IF NOT EXISTS prov_event_no_update BEFORE UPDATE ON prov_event
BEGIN SELECT RAISE(ABORT, 'prov_event is append-only'); END;
CREATE TRIGGER IF NOT EXISTS prov_event_no_delete BEFORE DELETE ON prov_event
BEGIN SELECT RAISE(ABORT, 'prov_event is append-only'); END;
"""

_POSTGRES_DDL = [
    """
    CREATE TABLE IF NOT EXISTS prov_event (
        id          TEXT PRIMARY KEY,
        tenant_id   TEXT NOT NULL,
        run_id      TEXT NOT NULL,
        seq         INTEGER NOT NULL CHECK (seq >= 0),
        type        TEXT NOT NULL,
        prev_hash   TEXT NOT NULL,
        event_hash  TEXT NOT NULL UNIQUE,
        body        TEXT NOT NULL,
        recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (run_id, seq)
    )
    """,
    """
    CREATE OR REPLACE FUNCTION prov_event_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'prov_event is append-only (% blocked)', TG_OP;
    END;
    $$
    """,
    """
    CREATE OR REPLACE TRIGGER prov_event_no_update_delete
        BEFORE UPDATE OR DELETE ON prov_event
        FOR EACH ROW EXECUTE FUNCTION prov_event_append_only()
    """,
    """
    CREATE OR REPLACE TRIGGER prov_event_no_truncate
        BEFORE TRUNCATE ON prov_event
        FOR EACH STATEMENT EXECUTE FUNCTION prov_event_append_only()
    """,
]


class SqlLedger:
    def __init__(self, connect: Callable[[], Any], dialect: Literal["sqlite", "postgres"], integrity_errors: tuple[type[BaseException], ...]):
        self._conn = connect()
        self._dialect = dialect
        self._integrity_errors = integrity_errors
        self._p = "?" if dialect == "sqlite" else "%s"
        self._lock = threading.Lock()
        self.ensure_schema()

    @classmethod
    def sqlite(cls, path: str | Path) -> SqlLedger:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return cls(lambda: sqlite3.connect(path, check_same_thread=False), "sqlite", (sqlite3.IntegrityError,))

    @classmethod
    def postgres(cls, dsn: str) -> SqlLedger:
        try:
            import psycopg
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise RuntimeError("PostgreSQL ledger needs psycopg: install helios-prov[postgres]") from exc
        return cls(lambda: psycopg.connect(dsn), "postgres", (psycopg.IntegrityError,))

    def ensure_schema(self) -> None:
        with self._lock:
            if self._dialect == "sqlite":
                self._conn.executescript(_SQLITE_DDL)
            else:
                for statement in _POSTGRES_DDL:
                    self._conn.execute(statement)
            self._conn.commit()

    def append(self, draft: ProvEventDraft) -> ProvEvent:
        p = self._p
        for _ in range(5):
            with self._lock:
                try:
                    cur = self._conn.cursor()
                    cur.execute(f"SELECT seq, event_hash FROM prov_event WHERE run_id = {p} ORDER BY seq DESC LIMIT 1", (draft.run_id,))
                    row = cur.fetchone()
                    event = seal(draft, seq=row[0] + 1 if row else 0, prev_hash=row[1] if row else GENESIS_HASH)
                    cur.execute(
                        "INSERT INTO prov_event (id, tenant_id, run_id, seq, type, prev_hash, event_hash, body) "
                        f"VALUES ({p}, {p}, {p}, {p}, {p}, {p}, {p}, {p})",
                        (event.id, event.tenant_id, event.run_id, event.seq, event.type, event.prev_hash,
                         event.event_hash, canonical_json(event.as_record()).decode("utf-8")),
                    )
                    self._conn.commit()
                    return event
                except self._integrity_errors:
                    self._conn.rollback()
        raise LedgerConflict(f"could not append to run {draft.run_id}")

    def _rows(self, run_id: str) -> list[tuple[Any, ...]]:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(f"SELECT seq, prev_hash, event_hash, type, body FROM prov_event WHERE run_id = {self._p} ORDER BY seq", (run_id,))
            rows = cur.fetchall()
            if self._dialect == "postgres":
                self._conn.rollback()
            return rows

    def events(self, run_id: str) -> list[ProvEvent]:
        return [ProvEvent.model_validate(json.loads(row[4])) for row in self._rows(run_id)]

    def verify_run(self, run_id: str, payloads: PayloadStore | None = None) -> ChainReport:
        rows = self._rows(run_id)
        records = [json.loads(row[4]) for row in rows]
        report = verify_chain(run_id, records, payloads)
        for (seq, prev_hash, event_hash, type_, _), rec in zip(rows, records):
            if (seq, prev_hash, event_hash, type_) != (rec.get("seq"), rec.get("prev_hash"), rec.get("event_hash"), rec.get("type")):
                report.errors.append(f"seq {seq}: indexed columns disagree with the stored event body")
        report.ok = not report.errors
        return report

    def close(self) -> None:
        self._conn.close()


def open_ledger(url: str | None) -> ProvenanceLedger:
    if not url or url == "memory://":
        return InMemoryLedger()
    if url.startswith("sqlite:///"):
        return SqlLedger.sqlite(url[len("sqlite:///"):])
    if url.startswith(("postgresql://", "postgres://")):
        return SqlLedger.postgres(url)
    raise ValueError(f"unsupported ledger URL: {url!r}")
