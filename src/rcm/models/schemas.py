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
    detail: str | None = None
    direction: Literal["up", "down"]
    kind: Literal["actionable", "context"] = "context"  # actionable: something to change before sending


class DataNoteOut(BaseModel):
    code: str
    field: str
    message: str
    value: str | None = None
    suggestions: list[str] = Field(default_factory=list)


class ExplanationOut(BaseModel):
    headline: str
    bullets: list[str]
    next_steps: list[str]
    caveats: list[str]
    footer: str


class MemoryCode(BaseModel):
    code: str
    share: float  # of this payer's denials of this service


class PayerMemory(BaseModel):
    """What this payer did with this service at this organization, from its own answer files (rcm.outcomes.memory)."""

    lines: int
    denied_lines: int
    rate: float
    rate_low: float
    rate_high: float
    codes: list[MemoryCode] = Field(default_factory=list)
    from_month: str | None = None
    to_month: str | None = None


class LineResult(BaseModel):
    line_id: str
    light: Light
    # "not_assessed": unseen payer or service, so no probabilities are given (light is grey and `error` is empty).
    assessment: Literal["scored", "not_assessed"] = "scored"
    borderline: bool = False  # close to the review threshold: a small change could flip the light
    p_approved: float | None = None
    p_partial: float | None = None
    p_reject: float | None = None
    p_cut: float | None = None
    confidence: Literal["high", "medium", "low"] | None = None
    model_used: Literal["full", "no_clinical"] | None = None
    clinical_quality: Literal["ok", "missing_fields", "defect_month"] | None = None
    reason_family: str | None = None
    reason_code: str | None = None  # CHI sub-code such as MN-1-1, when the code itself is clear enough
    reason_p: float | None = None
    rules_fired: list[RuleFired] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)
    top_factors: list[Factor] = Field(default_factory=list)
    data_notes: list[DataNoteOut] = Field(default_factory=list)
    explanation: ExplanationOut | None = None
    payer_memory: PayerMemory | None = None  # None until the organization's answers are uploaded, or too few lines
    error: str | None = None


class ModelInfo(BaseModel):
    name: str
    version: str
    rules_version: str
    normalizer_version: str


class ScoreResponse(BaseModel):
    tenant_id: str
    lang: Literal["en", "ar"] = "en"
    model: ModelInfo
    batch_warning: str | None = None
    latency_ms: float
    lines: list[LineResult]


class AdviceOut(BaseModel):
    """`source` "llm": wording written by a language model and checked against the evidence; "template": the standard wording."""

    source: Literal["llm", "template"]
    headline: str = ""
    steps: list[str] = Field(default_factory=list)
    why: list[str] = Field(default_factory=list)
    model: str | None = None
    cached: bool = False
    fallback_reason: str | None = None
