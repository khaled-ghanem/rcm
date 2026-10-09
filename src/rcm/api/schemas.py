"""Response schemas. Field names are part of the public API contract."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Light = Literal["green", "yellow", "red", "grey"]


class RuleFired(BaseModel):
    id: str
    action: str
    family: str
    message: str


class Factor(BaseModel):
    label: str
    direction: Literal["up", "down"]


class ExplanationOut(BaseModel):
    headline: str
    bullets: list[str]
    next_steps: list[str]
    caveats: list[str]
    footer: str


class LineResult(BaseModel):
    line_id: str
    light: Light
    p_approved: float | None = None
    p_partial: float | None = None
    p_reject: float | None = None
    p_cut: float | None = None
    confidence: Literal["high", "medium", "low"] | None = None
    model_used: Literal["full", "no_clinical"] | None = None
    clinical_quality: Literal["ok", "missing_fields", "defect_month"] | None = None
    reason_family: str | None = None
    reason_p: float | None = None
    rules_fired: list[RuleFired] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)
    top_factors: list[Factor] = Field(default_factory=list)
    explanation: ExplanationOut | None = None
    error: str | None = None


class ModelInfo(BaseModel):
    name: str
    version: str
    rules_version: str
    normalizer_version: str


class ScoreResponse(BaseModel):
    tenant_id: str
    model: ModelInfo
    batch_warning: str | None = None
    latency_ms: float
    lines: list[LineResult]
