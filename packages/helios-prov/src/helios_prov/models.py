from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

EventType = Literal[
    "branch.forked",
    "deliverable.rendered",
    "model.call",
    "tool.call",
    "resource.read",
    "plan.compiled",
    "claim.proposed",
    "evidence.verified",
    "argument.added",
    "debate.round",
    "debate.closed",
    "commit.created",
    "merge.completed",
    "l10n.stage",
    "review.decision",
    "budget.charge",
    "policy.decision",
    "capability.gap",
    "capability.discovered",
]

GENESIS_HASH = "sha256:" + "0" * 64


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ActorRef(_Frozen):
    kind: Literal["agent", "human", "system", "mcp_server"]
    id: str
    role: str | None = None
    model: str | None = None
    version: str | None = None


class EntityRef(_Frozen):
    uri: str
    hash: str | None = None
    role: str | None = None
    media_type: str | None = None


class Cost(_Frozen):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    usd: Decimal = Decimal("0")
    latency_ms: int | None = None


class TraceContext(_Frozen):
    traceparent: str | None = None
    tracestate: str | None = None


class ProvEventDraft(_Frozen):
    tenant_id: str
    run_id: str
    type: EventType
    actor: ActorRef
    activity: dict[str, Any] = Field(default_factory=dict)
    inputs: list[EntityRef] = Field(default_factory=list)
    outputs: list[EntityRef] = Field(default_factory=list)
    started_at: datetime
    ended_at: datetime
    cost: Cost | None = None
    trace: TraceContext | None = None

    @field_validator("started_at", "ended_at")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value.astimezone(timezone.utc)


class ProvEvent(ProvEventDraft):
    id: str
    seq: int
    prev_hash: str
    event_hash: str

    def as_record(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class ChainReport(BaseModel):
    run_id: str
    ok: bool
    events: int
    head_hash: str | None
    errors: list[str] = Field(default_factory=list)
