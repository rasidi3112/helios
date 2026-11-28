from __future__ import annotations

import json
import sqlite3
import threading
from collections import Counter, OrderedDict
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from helios_core import canonical_json
from helios_prov import ActorRef, EntityRef, PayloadStore, ProvenanceLedger, ProvEventDraft, payload_ref, put_json, utcnow
from helios_world.models import (
    BRANCH_NAME,
    ROOT_BASE,
    AddClaim,
    AddEvidence,
    BranchRef,
    Commit,
    InitWorld,
    Patch,
    PatchRejected,
    RecordDebate,
    RecordVerification,
    RetractClaim,
    SupersedeClaim,
    WorldMeta,
    WorldReport,
    WorldState,
    apply_patch,
)
from helios_world.uris import branch_uri, commit_uri, is_hex_prefix

COMMIT_MIME = "application/vnd.helios.commit+json"


class WorldError(Exception):
    pass


class WorldNotFound(WorldError, LookupError):
    pass


class WorldExists(WorldError):
    pass


class RefNotFound(WorldError, LookupError):
    pass


class BranchExists(WorldError):
    pass


class StaleBranch(WorldError):
    ...


_SQLITE_DDL = """
CREATE TABLE IF NOT EXISTS wm_world (
    world       TEXT PRIMARY KEY,
    tenant_id   TEXT NOT NULL,
    root_commit TEXT NOT NULL,
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE TABLE IF NOT EXISTS wm_commit (
    id          TEXT PRIMARY KEY,
    world       TEXT NOT NULL,
    parent      TEXT,
    body        TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE INDEX IF NOT EXISTS wm_commit_world ON wm_commit (world);
CREATE TABLE IF NOT EXISTS wm_branch (
    world      TEXT NOT NULL,
    name       TEXT NOT NULL,
    head       TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (world, name)
);
CREATE TRIGGER IF NOT EXISTS wm_commit_no_update BEFORE UPDATE ON wm_commit
BEGIN SELECT RAISE(ABORT, 'wm_commit is append-only'); END;
CREATE TRIGGER IF NOT EXISTS wm_commit_no_delete BEFORE DELETE ON wm_commit
BEGIN SELECT RAISE(ABORT, 'wm_commit is append-only'); END;
CREATE TRIGGER IF NOT EXISTS wm_world_no_update BEFORE UPDATE ON wm_world
BEGIN SELECT RAISE(ABORT, 'wm_world is append-only'); END;
CREATE TRIGGER IF NOT EXISTS wm_world_no_delete BEFORE DELETE ON wm_world
BEGIN SELECT RAISE(ABORT, 'wm_world is append-only'); END;
"""

_POSTGRES_DDL = [
    """CREATE TABLE IF NOT EXISTS wm_world (
        world TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, root_commit TEXT NOT NULL, body TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS wm_commit (
        id TEXT PRIMARY KEY, world TEXT NOT NULL, parent TEXT, body TEXT NOT NULL,
        recorded_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    "CREATE INDEX IF NOT EXISTS wm_commit_world ON wm_commit (world)",
    """CREATE TABLE IF NOT EXISTS wm_branch (
        world TEXT NOT NULL, name TEXT NOT NULL, head TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY (world, name))""",
    """CREATE OR REPLACE FUNCTION wm_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION '% is append-only (% blocked)', TG_TABLE_NAME, TG_OP;
    END;
    $$""",
    """CREATE OR REPLACE TRIGGER wm_commit_append_only BEFORE UPDATE OR DELETE ON wm_commit
        FOR EACH ROW EXECUTE FUNCTION wm_append_only()""",
    """CREATE OR REPLACE TRIGGER wm_world_append_only BEFORE UPDATE OR DELETE ON wm_world
        FOR EACH ROW EXECUTE FUNCTION wm_append_only()""",
    """CREATE OR REPLACE TRIGGER wm_commit_no_truncate BEFORE TRUNCATE ON wm_commit
        FOR EACH STATEMENT EXECUTE FUNCTION wm_append_only()""",
]


def _body(model: Any) -> str:
    return canonical_json(model.model_dump(mode="json")).decode("utf-8")


class WorldStore:
    ACTOR = ActorRef(kind="system", id="helios-world", version="0.1.0")
    CACHE_SIZE = 256

    def __init__(self, connect: Callable[[], Any], dialect: Literal["sqlite", "postgres"],
                 integrity_errors: tuple[type[BaseException], ...], *, ledger: ProvenanceLedger | None = None,
                 payloads: PayloadStore | None = None, tenant_id: str = "local") -> None:
        self._conn = connect()
        self._dialect = dialect
        self._integrity_errors = integrity_errors
        self._p = "?" if dialect == "sqlite" else "%s"
        self._lock = threading.RLock()
        self._ledger, self._payloads, self._tenant_id = ledger, payloads, tenant_id
        self._states: OrderedDict[str, WorldState] = OrderedDict()
        self.ensure_schema()

    @classmethod
    def sqlite(cls, path: str | Path, **kwargs: Any) -> WorldStore:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        return cls(lambda: sqlite3.connect(str(path), check_same_thread=False), "sqlite", (sqlite3.IntegrityError,), **kwargs)

    @classmethod
    def postgres(cls, dsn: str, **kwargs: Any) -> WorldStore:
        try:
            import psycopg
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise RuntimeError("PostgreSQL world store needs psycopg: install helios-world[postgres]") from exc
        return cls(lambda: psycopg.connect(dsn), "postgres", (psycopg.IntegrityError,), **kwargs)

    def ensure_schema(self) -> None:
        with self._lock:
            if self._dialect == "sqlite":
                self._conn.executescript(_SQLITE_DDL)
            else:
                for statement in _POSTGRES_DDL:
                    self._conn.execute(statement)
            self._conn.commit()

    def _rows(self, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(sql.format(p=self._p), params)
            rows = cur.fetchall()
            if self._dialect == "postgres":
                self._conn.rollback()
            return rows

    def _write(self, statements: list[tuple[str, tuple[Any, ...]]], *, expect_rowcount: int | None = None) -> None:
        with self._lock:
            cur = self._conn.cursor()
            try:
                for sql, params in statements:
                    cur.execute(sql.format(p=self._p), params)
                if expect_rowcount is not None and cur.rowcount != expect_rowcount:
                    raise StaleBranch("the branch moved while this commit was being written")
                self._conn.commit()
            except BaseException:
                self._conn.rollback()
                raise

    def _remember(self, commit_id: str, state: WorldState) -> None:
        with self._lock:
            self._states[commit_id] = state
            self._states.move_to_end(commit_id)
            while len(self._states) > self.CACHE_SIZE:
                self._states.popitem(last=False)

    def worlds(self) -> list[WorldMeta]:
        return [WorldMeta.model_validate(json.loads(r[0])) for r in self._rows("SELECT body FROM wm_world ORDER BY world")]

    def has_world(self, world: str) -> bool:
        return bool(self._rows("SELECT 1 FROM wm_world WHERE world = {p}", (world,)))

    def world_meta(self, world: str) -> WorldMeta:
        rows = self._rows("SELECT body FROM wm_world WHERE world = {p}", (world,))
        if not rows:
            raise WorldNotFound(f"no world {world!r}")
        return WorldMeta.model_validate(json.loads(rows[0][0]))

    def root_commit(self, world: str) -> str:
        rows = self._rows("SELECT root_commit FROM wm_world WHERE world = {p}", (world,))
        if not rows:
            raise WorldNotFound(f"no world {world!r}")
        return rows[0][0]

    def branches(self, world: str) -> list[BranchRef]:
        rows = self._rows("SELECT name, head FROM wm_branch WHERE world = {p} ORDER BY name", (world,))
        return [BranchRef(world=world, name=name, head=head) for name, head in rows]

    def _head(self, world: str, branch: str) -> str | None:
        rows = self._rows("SELECT head FROM wm_branch WHERE world = {p} AND name = {p}", (world, branch))
        return rows[0][0] if rows else None

    def resolve(self, world: str, ref: str) -> str:
        self.world_meta(world)
        if BRANCH_NAME.fullmatch(ref) and (head := self._head(world, ref)):
            return head
        if ref.startswith("sha256:"):
            rows = self._rows("SELECT id FROM wm_commit WHERE world = {p} AND id = {p}", (world, ref))
        elif is_hex_prefix(ref):
            rows = self._rows("SELECT id FROM wm_commit WHERE world = {p} AND id LIKE {p}", (world, f"sha256:{ref}%"))
        else:
            rows = []
        if len(rows) == 1:
            return rows[0][0]
        if len(rows) > 1:
            raise RefNotFound(f"commit prefix {ref!r} is ambiguous in world {world!r}")
        raise RefNotFound(f"no branch or commit {ref!r} in world {world!r}")

    def get_commit(self, commit_id: str) -> Commit:
        rows = self._rows("SELECT body FROM wm_commit WHERE id = {p}", (commit_id,))
        if not rows:
            raise RefNotFound(f"no commit {commit_id!r}")
        return Commit.model_validate(json.loads(rows[0][0]))

    def log(self, world: str, ref: str = "main", limit: int | None = None) -> list[Commit]:
        commits: list[Commit] = []
        cur: str | None = self.resolve(world, ref)
        while cur is not None and (limit is None or len(commits) < limit):
            commit = self.get_commit(cur)
            commits.append(commit)
            cur = commit.parents[0] if commit.parents else None
        return commits

    def state(self, world: str, ref: str = "main") -> WorldState:
        return self._state_at(self.resolve(world, ref)).copy()

    def _state_at(self, commit_id: str) -> WorldState:
        with self._lock:
            if (cached := self._states.get(commit_id)) is not None:
                self._states.move_to_end(commit_id)
                return cached
        chain: list[Commit] = []
        base: WorldState | None = None
        cur: str | None = commit_id
        while cur is not None:
            with self._lock:
                base = self._states.get(cur)
            if base is not None:
                break
            commit = self.get_commit(cur)
            chain.append(commit)
            cur = commit.parents[0] if commit.parents else None
        state = base if base is not None else WorldState(world=chain[-1].world)
        for commit in reversed(chain):
            state = apply_patch(state, commit.patch, is_root=not commit.parents)
            state.commit = commit.id
            self._remember(commit.id, state)
        return state

    def verify(self, world: str, ref: str = "main") -> WorldReport:
        try:
            head = self.resolve(world, ref)
            chain = list(reversed(self.log(world, head)))
            root = self.root_commit(world)
        except (WorldError, ValidationError, ValueError) as exc:
            return WorldReport(world=world, ref=ref, head=None, ok=False, commits=0, claims=0, errors=[str(exc)])
        errors: list[str] = []
        if chain and chain[0].id != root:
            errors.append("history does not start at the world's root commit")
        state = WorldState(world=world)
        for i, c in enumerate(chain):
            label = f"commit {c.hex[:12]}"
            if c.world != world:
                errors.append(f"{label}: belongs to world {c.world!r}")
            if c.patch.patch_hash() != c.patch_hash:
                errors.append(f"{label}: patch does not match patch_hash (the patch was modified)")
            if c.computed_id() != c.id:
                errors.append(f"{label}: id does not match the commit contents (the commit was modified)")
            if c.parents != ([chain[i - 1].id] if i else []):
                errors.append(f"{label}: parent link is broken")
            try:
                state = apply_patch(state, c.patch, is_root=(i == 0))
            except PatchRejected as exc:
                errors.append(f"{label}: {exc}")
        return WorldReport(world=world, ref=ref, head=head, ok=not errors, commits=len(chain),
                           claims=len(state.claims), errors=errors)

    def create_world(self, meta: WorldMeta, *, author: ActorRef, run_id: str | None = None) -> Commit:
        if self.has_world(meta.world):
            raise WorldExists(f"world {meta.world!r} already exists")
        patch = Patch(base_commit=ROOT_BASE, ops=[InitWorld(meta=meta)], author=author, run_id=run_id,
                      message=f"Create world {meta.world}")
        state = apply_patch(WorldState(world=meta.world), patch, is_root=True)
        commit = self._make_commit(meta.world, [], patch)
        try:
            self._write([
                ("INSERT INTO wm_commit (id, world, parent, body) VALUES ({p}, {p}, {p}, {p})",
                 (commit.id, meta.world, None, _body(commit))),
                ("INSERT INTO wm_world (world, tenant_id, root_commit, body) VALUES ({p}, {p}, {p}, {p})",
                 (meta.world, meta.tenant_id, commit.id, _body(meta))),
                ("INSERT INTO wm_branch (world, name, head, updated_at) VALUES ({p}, {p}, {p}, {p})",
                 (meta.world, "main", commit.id, utcnow().isoformat())),
            ])
        except self._integrity_errors as exc:
            raise WorldExists(f"world {meta.world!r} already exists") from exc
        state.commit = commit.id
        self._remember(commit.id, state)
        self._record_commit(commit, branch="main")
        return commit

    def fork(self, world: str, from_ref: str, branch: str, *, actor: ActorRef, run_id: str | None = None) -> BranchRef:
        if not BRANCH_NAME.fullmatch(branch):
            raise ValueError(f"invalid branch name {branch!r}")
        head = self.resolve(world, from_ref)
        try:
            self._write([("INSERT INTO wm_branch (world, name, head, updated_at) VALUES ({p}, {p}, {p}, {p})",
                          (world, branch, head, utcnow().isoformat()))])
        except self._integrity_errors as exc:
            raise BranchExists(f"branch {branch!r} already exists in world {world!r}") from exc
        self._record(run_id, "branch.forked", actor,
                     activity={"world": world, "branch": branch, "from_ref": from_ref, "from_commit": head,
                               "via": self.ACTOR.id},
                     inputs=[EntityRef(uri=commit_uri(world, head), hash=head, role="from_commit")],
                     outputs=[EntityRef(uri=branch_uri(world, branch), hash=head, role="branch")])
        return BranchRef(world=world, name=branch, head=head)

    def apply(self, world: str, branch: str, patch: Patch) -> Commit:
        if any(isinstance(op, InitWorld) for op in patch.ops):
            raise PatchRejected("init_world is only valid when creating a world")
        head = self._head(world, branch)
        if head is None:
            raise RefNotFound(f"no branch {branch!r} in world {world!r}")
        if patch.base_commit != head:
            raise StaleBranch(f"branch {branch!r} is at {head}, but the patch was written against {patch.base_commit}")
        new_state = apply_patch(self._state_at(head), patch, is_root=False)
        commit = self._make_commit(world, [head], patch)
        try:
            self._write([
                ("INSERT INTO wm_commit (id, world, parent, body) VALUES ({p}, {p}, {p}, {p})",
                 (commit.id, world, head, _body(commit))),
                ("UPDATE wm_branch SET head = {p}, updated_at = {p} WHERE world = {p} AND name = {p} AND head = {p}",
                 (commit.id, utcnow().isoformat(), world, branch, head)),
            ], expect_rowcount=1)
        except self._integrity_errors as exc:
            raise StaleBranch("an identical commit already exists") from exc
        new_state.commit = commit.id
        self._remember(commit.id, new_state)
        self._record_commit(commit, branch=branch)
        return commit

    def _make_commit(self, world: str, parents: list[str], patch: Patch) -> Commit:
        unsealed = Commit(id="", world=world, parents=parents, patch_hash=patch.patch_hash(), author=patch.author,
                          run_id=patch.run_id, message=patch.message, created_at=utcnow(), patch=patch)
        return unsealed.model_copy(update={"id": unsealed.computed_id()})

    def _record_commit(self, commit: Commit, *, branch: str) -> None:
        ops = commit.patch.ops
        outputs = [EntityRef(uri=commit_uri(commit.world, commit.id), hash=commit.id, role="commit", media_type=COMMIT_MIME)]
        if self._payloads is not None:
            outputs.append(payload_ref(put_json(self._payloads, commit.model_dump(mode="json")), role="commit_body"))
        self._record(commit.run_id, "commit.created", commit.author,
                     activity={
                         "world": commit.world, "branch": branch, "commit_id": commit.id, "parents": commit.parents,
                         "message": commit.message, "ops": dict(Counter(op.op for op in ops)),
                         "claim_ids": [op.claim.id for op in ops if isinstance(op, (AddClaim, SupersedeClaim))]
                                      + [op.claim_id for op in ops if isinstance(op, RetractClaim)],
                         "evidence_ids": [op.evidence.id for op in ops if isinstance(op, AddEvidence)],
                         "verified_claim_ids": [op.record.claim_id for op in ops if isinstance(op, RecordVerification)],
                         "debated_claim_ids": [op.record.claim_id for op in ops if isinstance(op, RecordDebate)],
                         "via": self.ACTOR.id,
                     },
                     inputs=[EntityRef(uri=commit_uri(commit.world, p), hash=p, role="parent") for p in commit.parents],
                     outputs=outputs)

    def _record(self, run_id: str | None, type_: str, actor: ActorRef, *, activity: dict[str, Any],
                inputs: list[EntityRef], outputs: list[EntityRef]) -> None:
        if self._ledger is None or run_id is None:
            return
        now = utcnow()
        self._ledger.append(ProvEventDraft(tenant_id=self._tenant_id, run_id=run_id, type=type_,  # type: ignore[arg-type]
                                           actor=actor, activity=activity, inputs=inputs, outputs=outputs,
                                           started_at=now, ended_at=now))

    def close(self) -> None:
        self._conn.close()


def open_world_store(url: str | None, *, ledger: ProvenanceLedger | None = None, payloads: PayloadStore | None = None,
                     tenant_id: str = "local") -> WorldStore:
    kwargs: dict[str, Any] = {"ledger": ledger, "payloads": payloads, "tenant_id": tenant_id}
    if not url or url == "memory://":
        return WorldStore.sqlite(":memory:", **kwargs)
    if url.startswith("sqlite:///"):
        return WorldStore.sqlite(url[len("sqlite:///"):], **kwargs)
    if url.startswith(("postgresql://", "postgres://")):
        return WorldStore.postgres(url, **kwargs)
    raise ValueError(f"unsupported world store URL: {url!r}")
