from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

from helios_core import new_id
from helios_prov import utcnow

DeliverableType = Literal["context_brief", "claims_table"]
RQKind = Literal["location", "climate_normals", "rainfall_seasonality", "comparison", "literature", "population",
                 "cereal_yield"]


class InquirySpec(BaseModel):
    inquiry_id: str = Field(default_factory=lambda: new_id("inq"))
    question: str = Field(min_length=5, max_length=1000)
    geography: list[str] = Field(default_factory=list, max_length=3)
    deliverables: list[DeliverableType] = Field(default_factory=lambda: ["context_brief"], min_length=1, max_length=2)
    world: str = "helios-demo"
    budget_usd: Decimal = Decimal("1.00")


class ResolvedPlace(BaseModel):
    query: str
    admin_area_id: str
    name: str
    local_name: str | None = None
    country: str
    point: dict[str, float]
    match: str


class PlanStep(BaseModel):
    id: str
    server: str
    tool: str
    arguments: dict[str, Any]
    place: str
    produces: list[str]
    fallback_arguments: dict[str, Any] | None = None
    min_results: int | None = None


class ResearchQuestion(BaseModel):
    id: str
    kind: RQKind
    question: str
    rationale: str
    places: list[str]
    steps: list[PlanStep] = []
    depends_on: list[str] = []
    materiality: Literal["high", "medium", "low"] = "medium"


class CapabilityGapNote(BaseModel):
    topic: str
    detail: str


class ResearchPlan(BaseModel):
    plan_id: str = Field(default_factory=lambda: new_id("pln"))
    inquiry_id: str
    planner: str
    created_at: datetime = Field(default_factory=utcnow)
    questions: list[ResearchQuestion] = Field(min_length=2, max_length=5)
    gaps: list[CapabilityGapNote] = []
    topics: list[str] = []
