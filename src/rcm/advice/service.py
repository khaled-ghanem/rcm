"""AdviceService: wording for one line. Cache first, then the model, then checks; any failure falls back to the standard wording."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rcm.advice.evidence import signature
from rcm.advice.llm import LlmClient, LlmError
from rcm.advice.prompt import JUDGE_SYSTEM, WRITER_SYSTEM, judge_prompt, writer_prompt
from rcm.advice.verifier import Rejected, parse_advice, verify
from rcm.db.models import AdviceCache
from rcm.logging import get_logger
from rcm.platform.clinical_text import tenant_scope

log = get_logger(__name__)
SOURCE_LLM, SOURCE_TEMPLATE = "llm", "template"


@dataclass(frozen=True)
class Advice:
    source: str
    headline: str
    steps: list[str]
    why: list[str] = field(default_factory=list)
    model: str | None = None
    cached: bool = False
    fallback_reason: str | None = None  # why the standard wording is shown instead of the model's (never contains text)


def standard_advice(evidence: Mapping, reason: str | None = None) -> Advice:
    """The wording the system already produced without a language model."""
    steps = list(evidence["standard_steps"]) or []
    return Advice(SOURCE_TEMPLATE, "", steps, [], None, False, reason)


class AdviceService:
    def __init__(self, client: LlmClient | None, judge: bool = True) -> None:
        self.client = client
        self.judge = judge

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def advise(self, db: Session, tenant_id: str, evidence: dict) -> Advice:
        if self.client is None:
            return standard_advice(evidence, "llm_disabled")
        key = signature(evidence, self.client.model)
        row = db.scalar(select(AdviceCache).where(AdviceCache.tenant_id == tenant_id, AdviceCache.signature == key))
        if row is not None:
            return Advice(SOURCE_LLM, **row.payload, model=row.model, cached=True)
        try:
            with tenant_scope(tenant_id):  # an external model only for the tenants the guard allows
                advice = self._write_and_check(evidence)
        except (LlmError, Rejected) as exc:
            log.warning("advice fell back: %s", exc)
            return standard_advice(evidence, str(exc))
        payload = {"headline": advice["headline"], "steps": advice["steps"], "why": advice["why"]}
        db.add(AdviceCache(tenant_id=tenant_id, signature=key, lang=evidence["lang"], model=self.client.model, payload=payload))
        try:
            db.commit()
        except IntegrityError:  # another request stored the same evidence first; theirs is just as good
            db.rollback()
        return Advice(SOURCE_LLM, **payload, model=self.client.model)

    def _write_and_check(self, evidence: dict) -> dict:
        assert self.client is not None
        advice = parse_advice(self.client.generate_json(WRITER_SYSTEM, writer_prompt(evidence)))
        verify(advice, evidence)
        if self.judge:
            self._judge(evidence, advice)
        return advice

    def _judge(self, evidence: dict, advice: dict) -> None:
        assert self.client is not None
        try:
            verdict = json.loads(self.client.generate_json(JUDGE_SYSTEM, judge_prompt(evidence, advice)))
        except ValueError:
            raise Rejected("judge answer not json") from None
        if not isinstance(verdict, dict) or verdict.get("grounded") is not True:
            raise Rejected("judge: not grounded")
