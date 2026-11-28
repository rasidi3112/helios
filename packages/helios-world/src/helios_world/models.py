from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from helios_core import hash_json
from helios_prov import ActorRef

WORLD_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
BRANCH_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*$")
ROOT_BASE = "sha256:" + "0" * 64


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Scope(_Frozen):
    areas: list[str] = []
    point: dict[str, float] | None = None
    period: str | None = None
    notes: str | None = None


EvidenceDesign = Literal[
    "systematic_review", "meta_analysis", "rct", "quasi_experimental", "observational",
    "official_statistics", "model_output", "case_study", "grey_literature", "expert_opinion",
    "local_knowledge", "reference_data",
    "computation",
]


class SourceRef(_Frozen):
    kind: Literal["tool_result", "document", "dataset", "web", "computation"]
    uri: str
    title: str | None = None
    publisher: str | None = None
    tool_ref: str | None = None
    prov_event_id: str | None = None


class EvidenceItem(_Frozen):
    id: str
    source: SourceRef
    excerpt: str
    design: EvidenceDesign
    context: Scope = Scope()
    language: str = "en"
    license: str | None = None
    extracted_by: str
    verification: Literal["pending", "verified", "partial", "unsupported"] = "pending"


ClaimStatus = Literal["proposed", "accepted", "contested", "not_supported", "insufficient_evidence", "retracted"]


class Claim(_Frozen):
    id: str
    version: int = 1
    supersedes: str | None = None
    statement: str
    kind: Literal["descriptive", "causal", "predictive", "recommendation"]
    subject: list[str] = []
    scope: Scope = Scope()
    evidence: list[str] = Field(min_length=1)
    status: ClaimStatus = "proposed"
    status_note: str | None = None
    rq_id: str | None = None
    created_by: str
    refined_from_debate: str | None = None


Verdict = Literal["verified", "partial", "unsupported", "unverifiable"]


class FactCheck(_Frozen):
    kind: Literal["number", "month", "quote", "doi", "id"]
    text: str
    found_in: list[str] = []


class EvidenceCheck(_Frozen):
    evidence_id: str
    payload_ok: bool | None
    scope_ok: bool | None
    facts_found: int


class VerificationRecord(_Frozen):
    id: str
    claim_id: str
    claim_version: int
    verdict: Verdict
    method: Literal["rules", "rules+model"]
    verifier: str
    reason: str
    facts: list[FactCheck] = []
    evidence: list[EvidenceCheck] = []
    model: str | None = None
    model_verdict: str | None = None
    model_reason: str | None = None


AttackType = Literal[
    "evidence_quality",
    "external_validity",
    "contrary_evidence",
    "causal_mechanism",
    "scope_overreach",
    "citation_mismatch",
    "numeric_error",
    "harm_equity",
]
DebateVerdict = Literal["accepted", "contested", "needs_review"]
Materiality = Literal["high", "medium", "low"]


class Argument(_Frozen):
    id: str
    claim_id: str
    claim_version: int
    kind: Literal["support", "attack"]
    statement: str = Field(min_length=1, max_length=1500)
    evidence_refs: list[str] = []
    author: str
    round: int = Field(default=1, ge=1)
    attack_type: AttackType | None = None
    responds_to: str | None = None
    response: Literal["rebuttal", "concession"] | None = None
    rule: str | None = None
    citation: Verdict | None = None
    dismissed: bool = False
    strength: Literal["strong", "caveat", "weak", "redundant"] | None = None

    @model_validator(mode="after")
    def _shape(self) -> Argument:
        if (self.kind == "attack") != (self.attack_type is not None):
            raise ValueError("an attack needs an attack_type, and only attacks have one")
        if (self.responds_to is None) != (self.response is None):
            raise ValueError("an answer needs both responds_to and response")
        if self.response is not None and self.kind != "support":
            raise ValueError("answers to attacks are support arguments")
        if self.strength is not None and self.kind != "attack":
            raise ValueError("only attacks have a strength")
        return self


class DebateRecord(_Frozen):
    id: str
    claim_id: str
    claim_version: int
    debater: str
    method: Literal["rules", "rules+model"]
    materiality: Materiality
    rounds: int = Field(ge=1)
    arguments: list[Argument] = Field(min_length=1)
    verdict: DebateVerdict
    reason: str
    open_attacks: list[str] = []
    citation_verdict: Verdict | None = None
    model: str | None = None
    refinement: str | None = None
    notes: list[str] = []
    config_hash: str | None = None


class Entity(_Frozen):
    id: str
    kind: Literal["place", "dataset", "organization", "concept"]
    name: str
    canonical: str | None = None
    attributes: dict[str, Any] = {}


class WorldMeta(_Frozen):
    world: str
    title: str
    license: str = "CC-BY-4.0"
    visibility: Literal["private", "tenant", "public"] = "tenant"
    tenant_id: str = "local"

    @field_validator("world")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not WORLD_ID.fullmatch(value):
            raise ValueError("world ids are lowercase letters, digits and hyphens (2-63 characters)")
        return value


class InitWorld(_Frozen):
    op: Literal["init_world"] = "init_world"
    meta: WorldMeta


class AddEntity(_Frozen):
    op: Literal["add_entity"] = "add_entity"
    entity: Entity


class AddEvidence(_Frozen):
    op: Literal["add_evidence"] = "add_evidence"
    evidence: EvidenceItem


class AddClaim(_Frozen):
    op: Literal["add_claim"] = "add_claim"
    claim: Claim


class SupersedeClaim(_Frozen):
    op: Literal["supersede_claim"] = "supersede_claim"
    claim: Claim


class RetractClaim(_Frozen):
    op: Literal["retract_claim"] = "retract_claim"
    claim_id: str
    reason: str


class RecordVerification(_Frozen):
    op: Literal["record_verification"] = "record_verification"
    record: VerificationRecord


class RecordDebate(_Frozen):
    op: Literal["record_debate"] = "record_debate"
    record: DebateRecord


PatchOp = Annotated[InitWorld | AddEntity | AddEvidence | AddClaim | SupersedeClaim | RetractClaim | RecordVerification
                    | RecordDebate, Field(discriminator="op")]


class Patch(_Frozen):
    base_commit: str
    ops: list[PatchOp] = Field(min_length=1)
    author: ActorRef
    run_id: str | None = None
    message: str

    def patch_hash(self) -> str:
        return hash_json(self.model_dump(mode="json"))


class Commit(_Frozen):
    id: str
    world: str
    parents: list[str]
    patch_hash: str
    author: ActorRef
    run_id: str | None
    message: str
    created_at: datetime
    patch: Patch

    def header(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude={"id", "patch"})

    def computed_id(self) -> str:
        return hash_json(self.header())

    @property
    def hex(self) -> str:
        return self.id.split(":", 1)[1]


class BranchRef(_Frozen):
    world: str
    name: str
    head: str


class WorldReport(BaseModel):
    world: str
    ref: str
    head: str | None
    ok: bool
    commits: int
    claims: int
    errors: list[str] = []


class PatchRejected(ValueError):
    ...


@dataclass
class WorldState:
    world: str
    commit: str | None = None
    meta: WorldMeta | None = None
    entities: dict[str, Entity] = field(default_factory=dict)
    evidence: dict[str, EvidenceItem] = field(default_factory=dict)
    claims: dict[str, Claim] = field(default_factory=dict)
    history: dict[str, list[Claim]] = field(default_factory=dict)
    verifications: dict[str, VerificationRecord] = field(default_factory=dict)
    debates: dict[str, list[DebateRecord]] = field(default_factory=dict)

    def copy(self) -> WorldState:
        return replace(self, entities=dict(self.entities), evidence=dict(self.evidence), claims=dict(self.claims),
                       history={k: list(v) for k, v in self.history.items()}, verifications=dict(self.verifications),
                       debates={k: list(v) for k, v in self.debates.items()})

    def verification(self, claim_id: str) -> VerificationRecord | None:
        record, claim = self.verifications.get(claim_id), self.claims.get(claim_id)
        return record if record is not None and claim is not None and record.claim_version == claim.version else None

    def debate(self, claim_id: str) -> DebateRecord | None:
        claim = self.claims.get(claim_id)
        current = [d for d in self.debates.get(claim_id, []) if claim is not None and d.claim_version == claim.version]
        return current[-1] if current else None

    def debate_history(self, claim_id: str) -> list[DebateRecord]:
        return list(self.debates.get(claim_id, []))


def apply_patch(state: WorldState, patch: Patch, *, is_root: bool) -> WorldState:
    s = state.copy()

    def put_version(claim: Claim) -> None:
        s.claims[claim.id] = claim
        s.history.setdefault(claim.id, []).append(claim)

    def check_evidence(claim: Claim, where: str) -> None:
        missing = [e for e in claim.evidence if e not in s.evidence]
        if missing:
            raise PatchRejected(f"{where}: claim {claim.id} cites unknown evidence {missing}")

    for i, op in enumerate(patch.ops):
        where = f"op {i} ({op.op})"
        if isinstance(op, InitWorld):
            if not is_root or s.meta is not None:
                raise PatchRejected(f"{where}: init_world is only valid in a world's first commit")
            s.meta = op.meta
        elif isinstance(op, AddEntity):
            if op.entity.id in s.entities:
                raise PatchRejected(f"{where}: entity {op.entity.id} already exists")
            s.entities[op.entity.id] = op.entity
        elif isinstance(op, AddEvidence):
            if op.evidence.id in s.evidence:
                raise PatchRejected(f"{where}: evidence {op.evidence.id} already exists")
            s.evidence[op.evidence.id] = op.evidence
        elif isinstance(op, AddClaim):
            c = op.claim
            if c.id in s.claims:
                raise PatchRejected(f"{where}: claim {c.id} already exists; supersede it instead")
            if c.version != 1 or c.supersedes is not None or c.status == "retracted":
                raise PatchRejected(f"{where}: a new claim starts at version 1, supersedes nothing, and is not retracted")
            check_evidence(c, where)
            put_version(c)
        elif isinstance(op, SupersedeClaim):
            c, prev = op.claim, s.claims.get(op.claim.id)
            if prev is None or prev.status == "retracted":
                raise PatchRejected(f"{where}: claim {c.id} does not exist or is retracted")
            if c.version != prev.version + 1 or c.supersedes != f"{c.id}@{prev.version}":
                raise PatchRejected(f"{where}: expected version {prev.version + 1} superseding {c.id}@{prev.version}")
            if c.refined_from_debate is not None:
                origin = next((d for d in s.debates.get(c.id, []) if d.id == c.refined_from_debate), None)
                if origin is None or origin.claim_version != prev.version or origin.refinement != f"{c.id}@{c.version}":
                    raise PatchRejected(f"{where}: {c.id}@{c.version} names debate {c.refined_from_debate}, which is not "
                                        f"a debate about {c.id}@{prev.version} that led to this version")
            check_evidence(c, where)
            put_version(c)
        elif isinstance(op, RetractClaim):
            prev = s.claims.get(op.claim_id)
            if prev is None or prev.status == "retracted":
                raise PatchRejected(f"{where}: claim {op.claim_id} does not exist or is already retracted")
            put_version(prev.model_copy(update={
                "version": prev.version + 1, "supersedes": f"{prev.id}@{prev.version}",
                "status": "retracted", "status_note": op.reason,
            }))
        elif isinstance(op, RecordVerification):
            r, claim = op.record, s.claims.get(op.record.claim_id)
            if claim is None:
                raise PatchRejected(f"{where}: verification for unknown claim {r.claim_id}")
            if r.claim_version != claim.version:
                raise PatchRejected(f"{where}: verification is for {r.claim_id}@{r.claim_version}, "
                                    f"but the current version is {claim.version}")
            if not {e.evidence_id for e in r.evidence} <= set(claim.evidence):
                raise PatchRejected(f"{where}: verification checks evidence the claim does not cite")
            s.verifications[r.claim_id] = r
        elif isinstance(op, RecordDebate):
            d, claim = op.record, s.claims.get(op.record.claim_id)
            if claim is None or claim.status == "retracted":
                raise PatchRejected(f"{where}: debate about an unknown or retracted claim {d.claim_id}")
            if d.claim_version != claim.version:
                raise PatchRejected(f"{where}: debate is about {d.claim_id}@{d.claim_version}, "
                                    f"but the current version is {claim.version}")
            ids = [a.id for a in d.arguments]
            if len(set(ids)) != len(ids):
                raise PatchRejected(f"{where}: argument ids repeat")
            attacks = {a.id for a in d.arguments if a.kind == "attack"}
            for a in d.arguments:
                if (a.claim_id, a.claim_version) != (d.claim_id, d.claim_version):
                    raise PatchRejected(f"{where}: argument {a.id} is about another claim version")
                if a.responds_to is not None and a.responds_to not in attacks:
                    raise PatchRejected(f"{where}: argument {a.id} answers an attack that is not in this debate")
                if a.round > d.rounds:
                    raise PatchRejected(f"{where}: argument {a.id} is from round {a.round} of a {d.rounds}-round debate")
                if missing := [e for e in a.evidence_refs if e not in s.evidence]:
                    raise PatchRejected(f"{where}: argument {a.id} cites unknown evidence {missing}")
            if not set(d.open_attacks) <= attacks:
                raise PatchRejected(f"{where}: open_attacks must be attacks in this debate")
            if d.refinement is not None and d.refinement != f"{d.claim_id}@{d.claim_version + 1}":
                raise PatchRejected(f"{where}: a debate can only lead to the claim's next version")
            s.debates.setdefault(d.claim_id, []).append(d)
    if is_root and s.meta is None:
        raise PatchRejected("a world's first commit must contain init_world")
    return s
