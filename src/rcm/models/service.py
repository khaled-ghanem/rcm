"""ScoringService: the one scoring path used by the API, the Excel batch worker and the adapters."""

from __future__ import annotations

import time
from pathlib import Path

import pandas as pd

from rcm.adapters.canonical import CanonicalRequest, to_raw_frame
from rcm.api.schemas import (
    ExplanationOut,
    Factor,
    LineResult,
    ModelInfo,
    RuleFired,
    ScoreResponse,
)
from rcm.data.claims_parser import ClaimsParseError, clean_claims
from rcm.decision.composer import compose
from rcm.explain.templates import explain_line
from rcm.logging import get_logger
from rcm.models.explain_model import top_factors
from rcm.models.predict import Predictor, route_lines
from rcm.models.registry import Registry
from rcm.rules.engine import RuleSet

log = get_logger(__name__)
BATCH_WARNING_SHARE = 0.8
BATCH_WARNING_TEXT = "clinical fields are missing for most lines; reduced model used"
CLINICAL_COLUMNS = ("icd_primary", "icd_category", "age", "chief_complains", "chief_len")


class ScoringService:
    def __init__(self, registry: Registry, rules_path: str | Path | None, alias: str = "production") -> None:
        self.registry = registry
        self.rules_path = rules_path
        self.alias = alias
        self.reload()

    def reload(self) -> None:
        """Load everything first, then swap, so a failed reload leaves the old model serving."""
        full = self.registry.load("full", self.alias)
        reduced = self.registry.load("no_clinical", self.alias)
        rules = RuleSet.from_yaml(self.rules_path) if self.rules_path else RuleSet.empty()
        self.predictor = Predictor(full, reduced)
        self.rules = rules
        self.defect_months = set(full.metadata["defect_months"])
        self.service_map = full.service_code_map
        self.model_info = ModelInfo(
            name="rcm", version=full.version, rules_version=rules.version, normalizer_version=full.metadata["normalizer_version"]
        )

    @property
    def ready(self) -> bool:
        return self.predictor is not None

    def _apply_known_defects(self, clean: pd.DataFrame) -> pd.DataFrame:
        in_defect = clean["event_month"].isin(self.defect_months)
        clean = clean.copy()
        clean["clinical_defect"] = clean["clinical_defect"].astype(bool) | in_defect
        for col in CLINICAL_COLUMNS:
            clean[col] = clean[col].where(~clean["clinical_defect"])
        return clean

    def prepare(self, raw: pd.DataFrame) -> pd.DataFrame:
        clean, _ = clean_claims(raw, date_order="MDY", service_map=self.service_map)
        return self._apply_known_defects(clean)

    def score_clean(self, clean: pd.DataFrame) -> pd.DataFrame:
        """Predictions, alert flags, rules and the composed decision for a cleaned frame."""
        preds = self.predictor.predict_frame(clean)
        alert = self.predictor.alert_flags(clean, preds)
        fired = self.rules.evaluate(clean)
        decision = compose(preds, alert, fired, self.rules, self.predictor.p_cut_min)
        return preds.join(decision)

    def _factors(self, clean: pd.DataFrame, scored: pd.DataFrame) -> dict:
        out: dict = {}
        flagged = scored.index[scored["light"].isin(["yellow", "red"])]
        full = self.predictor.full
        use_full = scored["model_used"] == "full"
        for label, loaded in (("full", full), ("no_clinical", self.predictor.no_clinical)):
            idx = flagged.intersection(scored.index[use_full if label == "full" else ~use_full])
            if len(idx):
                feats = loaded.model.pipeline.transform(clean.loc[idx])
                for i, items in zip(idx, top_factors(loaded.model, feats, k=3), strict=True):
                    out[i] = items
        return out

    def _to_results(self, line_ids: list[str], clean: pd.DataFrame, scored: pd.DataFrame) -> list[LineResult]:
        by_rule = self.rules.by_id()
        factors = self._factors(clean, scored)
        results = []
        for position, line_id in enumerate(line_ids):
            row = scored.iloc[position]
            fired = [RuleFired(id=i, action=by_rule[i].action, family=by_rule[i].family, message=by_rule[i].message)
                     for i in row["rules_fired"]]
            top = [Factor(label=f["label"], direction=f["direction"]) for f in factors.get(scored.index[position], [])]
            explanation = explain_line(
                row["light"], float(row["p_cut"]), [f.model_dump() for f in top], [r.model_dump() for r in fired],
                fired[0].family if fired else None, row["confidence"], row["clinical_quality"],
            )
            results.append(LineResult(
                line_id=line_id, light=row["light"], p_approved=float(row["p_approved"]), p_partial=float(row["p_partial"]),
                p_reject=float(row["p_reject"]), p_cut=float(row["p_cut"]), confidence=row["confidence"],
                model_used=row["model_used"], clinical_quality=row["clinical_quality"], rules_fired=fired,
                actions=explanation.next_steps, top_factors=top,
                explanation=ExplanationOut(**explanation.__dict__),
            ))
        return results

    def _all_grey(self, request: CanonicalRequest, error: str, started: float) -> ScoreResponse:
        lines = [LineResult(line_id=ln.line_id, light="grey", error=error) for ln in request.lines]
        return ScoreResponse(
            tenant_id=request.tenant_id, model=self.model_info, latency_ms=(time.perf_counter() - started) * 1000,
            lines=lines,
        )

    def score_request(self, request: CanonicalRequest) -> ScoreResponse:
        started = time.perf_counter()
        raw, _ = to_raw_frame(request)
        try:
            clean = self.prepare(raw)
        except ClaimsParseError as exc:
            log.warning("normalization failed: %s", type(exc).__name__)
            return self._all_grey(request, "could not normalize the request", started)
        scored = self.score_clean(clean)
        results = self._to_results([ln.line_id for ln in request.lines], clean, scored)
        _, quality = route_lines(clean)
        no_clinical_share = float((quality != "ok").mean())
        warning = BATCH_WARNING_TEXT if len(clean) > 1 and no_clinical_share > BATCH_WARNING_SHARE else None
        return ScoreResponse(
            tenant_id=request.tenant_id, model=self.model_info, batch_warning=warning,
            latency_ms=(time.perf_counter() - started) * 1000, lines=results,
        )

    def score_frame(self, raw: pd.DataFrame) -> pd.DataFrame:
        """Batch path for the Excel worker: raw frame in, the scored frame (aligned with raw) out."""
        clean = self.prepare(raw)
        scored = self.score_clean(clean)
        return clean.join(scored[["p_approved", "p_partial", "p_reject", "p_cut", "model_used", "clinical_quality", "light", "confidence", "rules_fired"]])



