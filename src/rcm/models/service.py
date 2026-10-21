"""ScoringService: the one scoring path used by the API, the Excel batch worker and the adapters."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pandas as pd

from rcm.adapters.canonical import CanonicalRequest, to_raw_frame
from rcm.api.schemas import (
    DataNoteOut,
    ExplanationOut,
    Factor,
    LineResult,
    ModelInfo,
    RuleFired,
    ScoreResponse,
)
from rcm.data.claims_parser import ClaimsParseError, clean_claims
from rcm.data.file_checks import add_file_checks
from rcm.data.member_key import add_repeat_features
from rcm.data.name_mapping import MAPPED_FROM_COLUMNS, apply_name_mapping, unresolved_names
from rcm.decision.composer import compose
from rcm.explain.notes import build_notes
from rcm.explain.templates import explain_line
from rcm.logging import get_logger
from rcm.models.explain_model import top_factors
from rcm.models.predict import Predictor, route_lines
from rcm.models.reason import ReasonModel, load_reason
from rcm.models.reference import (
    DEFAULT_OUTLIER_CUT_BOOST,
    NAME_FIELDS,
    NOVEL_COLUMNS,
    ReferenceProfile,
    apply_outlier_penalty,
)
from rcm.models.registry import Registry, RegistryError
from rcm.rules.engine import RuleSet

log = get_logger(__name__)
BATCH_WARNING_SHARE = 0.8
BATCH_WARNING_TEXT = "clinical fields are missing for most lines; reduced model used"
MAX_RECORDED_NAME_CHARS = 200

# (tenant_id, {(field, name): lines}) -> None. Called for every scored frame that has unseen names.
NoveltySink = Callable[[str, Counter], None]


class ScoringService:
    def __init__(
        self,
        registry: Registry,
        rules_path: str | Path | None,
        alias: str = "production",
        outlier_cut_boost: float = DEFAULT_OUTLIER_CUT_BOOST,
        novelty_sink: NoveltySink | None = None,
    ) -> None:
        self.registry = registry
        self.rules_path = rules_path
        self.alias = alias
        self.outlier_cut_boost = outlier_cut_boost
        self.novelty_sink = novelty_sink
        self.reference: ReferenceProfile | None = None
        self.reason: ReasonModel | None = None
        self.reload()

    def reload(self) -> None:
        """Load everything first, then swap, so a failed reload leaves the old model serving."""
        full = self.registry.load("full", self.alias)
        reduced = self.registry.load("no_clinical", self.alias)
        rules = RuleSet.from_yaml(self.rules_path) if self.rules_path else RuleSet.empty()
        try:
            reason = load_reason(self.registry, self.alias)
        except (RegistryError, FileNotFoundError):
            reason = None  # optional: without it reason_family comes from rules only
        self.reason = reason
        self.reference = full.reference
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

    def prepare(self, raw: pd.DataFrame, aliases: Mapping[str, Mapping[str, str]] | None = None) -> pd.DataFrame:
        """Clean a raw frame for scoring. Clinical fields the caller supplied are always trusted.

        Names are matched to the training vocabulary (see rcm.data.name_mapping): the tenant's saved
        `aliases` and formatting-only matches are applied, similar-looking names never are.

        `defect_months` describes the TRAINING export (months where ICD/text/age were not captured); it
        must not erase data a user typed today. A line with no ICD and no text is routed to the reduced
        model by `route_lines`, whatever its date.
        """
        clean, _ = clean_claims(raw, date_order="MDY", service_map=self.service_map, trust_clinical=True)
        clean = add_file_checks(apply_name_mapping(clean, self.reference, aliases))
        return add_repeat_features(clean, raw)

    def score_clean(self, clean: pd.DataFrame, tenant_id: str = "") -> pd.DataFrame:
        """Predictions, alert flags, rules and the composed decision for a cleaned frame.

        The result also carries the reference checks (novel_*, implausible_*, ...) and, when a reason
        model is loaded, reason_family / reason_p for the lines that ended up yellow or red.
        """
        checks = self.reference.check(clean) if self.reference is not None else None
        preds = self.predictor.predict_frame(clean)
        if checks is not None:
            preds = apply_outlier_penalty(preds, checks["outlier_any"], self.outlier_cut_boost)
        alert = self.predictor.alert_flags(clean, preds)
        fired = self.rules.evaluate(clean)
        decision = compose(
            preds, alert, fired, self.rules, self.predictor.p_cut_min, checks,
            line_p_cut_min=self.predictor.line_p_cut_min(clean, preds), internal=self._internal_frame(clean),
        )
        scored = preds.join(decision)
        if checks is not None:
            scored = scored.join(checks)
            self._record_novelty(tenant_id, clean, checks)
        return scored.join(self._reason_for(clean, scored))

    def _reason_for(self, clean: pd.DataFrame, scored: pd.DataFrame) -> pd.DataFrame:
        """Reason family per line. A fired rule names its own family (reason_p stays NaN); only flagged,
        assessed lines with no rule ask the reason model, so a model guess never contradicts a rule."""
        out = pd.DataFrame(
            {
                "reason_family": pd.Series(None, index=scored.index, dtype=object), "reason_p": float("nan"),
                "reason_code": pd.Series(None, index=scored.index, dtype=object),
            },
            index=scored.index,
        )
        by_rule = self.rules.by_id()
        for index, ids in scored["rules_fired"].items():
            if ids:
                out.at[index, "reason_family"] = by_rule[ids[0]].family
                out.at[index, "reason_code"] = by_rule[ids[0]].chi_code
        if self.reason is None:
            return out
        ask = scored["light"].isin(["yellow", "red"]) & scored["assessment"].eq("scored") & scored["rules_fired"].map(len).eq(0)
        flagged = scored.index[ask]
        if len(flagged):
            top = self.reason.top(clean.loc[flagged])
            out.loc[flagged, "reason_family"] = top["reason_family"].to_numpy(dtype=object)
            out.loc[flagged, "reason_p"] = top["reason_p"].to_numpy()
            out.loc[flagged, "reason_code"] = top["reason_code"].to_numpy(dtype=object)
        return out

    def _record_novelty(self, tenant_id: str, clean: pd.DataFrame, checks: pd.DataFrame) -> None:
        """Tell the sink which unseen names appeared. A failing sink must never break scoring."""
        if self.novelty_sink is None or not tenant_id or not checks["novel_any"].any():
            return
        counts: Counter = Counter()
        for name, column in NAME_FIELDS.items():
            for value in clean.loc[checks[f"novel_{name}"], column].astype(str):
                counts[(name, value[:MAX_RECORDED_NAME_CHARS])] += 1
        try:
            self.novelty_sink(tenant_id, counts)
        except Exception as exc:
            log.error("novelty sink failed: %s", type(exc).__name__)

    def _internal_frame(self, clean: pd.DataFrame) -> pd.DataFrame:
        """Which lines belong to a hospital-internal payer, and how often that payer was approved in the past.

        A payer counts as internal when the training profile knows it as one, or the cleaner typed it as internal
        (then the approval rate is unknown and the line is simply not scored).
        """
        known = self.reference.internal_payers if self.reference is not None else {}
        payer = clean["payer"].astype(str)
        by_type = clean["payer_type"].eq("internal") if "payer_type" in clean else pd.Series(False, index=clean.index)
        return pd.DataFrame({
            "is_internal": payer.isin(known) | by_type,
            "approval_rate": payer.map({k: v["approval_rate"] for k, v in known.items()}).astype(float),
        }, index=clean.index)

    def _factors(self, clean: pd.DataFrame, scored: pd.DataFrame, lang: str) -> dict:
        out: dict = {}
        needs_factors = (scored["light"].isin(["yellow", "red"]) | scored["borderline"]) & scored["assessment"].eq("scored")
        flagged = scored.index[needs_factors]
        full = self.predictor.full
        use_full = scored["model_used"] == "full"
        for label, loaded in (("full", full), ("no_clinical", self.predictor.no_clinical)):
            idx = flagged.intersection(scored.index[use_full if label == "full" else ~use_full])
            if len(idx):
                feats = loaded.model.pipeline.transform(clean.loc[idx])
                for i, items in zip(idx, top_factors(loaded.model, feats, k=3, lang=lang, context=clean.loc[idx]), strict=True):
                    out[i] = items
        return out

    def _to_results(self, line_ids: list[str], clean: pd.DataFrame, scored: pd.DataFrame, lang: str) -> list[LineResult]:
        by_rule = self.rules.by_id()
        factors = self._factors(clean, scored, lang)
        results = []
        for position, line_id in enumerate(line_ids):
            row = scored.iloc[position]
            fired = [RuleFired(id=i, action=by_rule[i].action, family=by_rule[i].family, message=by_rule[i].message_for(lang))
                     for i in row["rules_fired"]]
            top = [Factor(label=f["label"], detail=f.get("detail"), direction=f["direction"]) for f in factors.get(scored.index[position], [])]
            family = row["reason_family"] if isinstance(row["reason_family"], str) else None
            assessed = row["assessment"] == "scored"
            notes = self._notes(clean.iloc[position], scored.iloc[position], lang)
            explanation = explain_line(
                row["light"], float(row["p_cut"]) if assessed else None, [f.model_dump() for f in top],
                [r.model_dump() for r in fired], family, row["confidence"], row["clinical_quality"],
                clean["service_category"].iloc[position], lang, row["assessment"], bool(row["borderline"]),
                row["reason_code"] if isinstance(row["reason_code"], str) else None,
                bool(row["internal_account"]), float(row["internal_approval_rate"]),
            )
            results.append(LineResult(
                line_id=line_id, light=row["light"], assessment=row["assessment"], borderline=bool(row["borderline"]),
                p_approved=float(row["p_approved"]) if assessed else None, p_partial=float(row["p_partial"]) if assessed else None,
                p_reject=float(row["p_reject"]) if assessed else None, p_cut=float(row["p_cut"]) if assessed else None,
                confidence=row["confidence"], reason_family=family,
                reason_code=row["reason_code"] if isinstance(row["reason_code"], str) else None,
                reason_p=None if fired or family is None or pd.isna(row["reason_p"]) else float(row["reason_p"]),
                data_notes=[DataNoteOut(**n.__dict__) for n in notes],
                model_used=row["model_used"], clinical_quality=row["clinical_quality"], rules_fired=fired,
                actions=explanation.next_steps, top_factors=top,
                explanation=ExplanationOut(**explanation.__dict__),
            ))
        return results

    def _notes(self, line: pd.Series, scored_line: pd.Series, lang: str) -> list:
        mapped = any(line.get(column) for column in MAPPED_FROM_COLUMNS)
        if self.reference is None or not (mapped or scored_line.get("novel_any") or scored_line.get("outlier_any")):
            return []
        return build_notes(line, scored_line, self.reference, lang)

    def _all_grey(self, request: CanonicalRequest, error: str, started: float, lang: str = "en") -> ScoreResponse:
        lines = [LineResult(line_id=ln.line_id, light="grey", error=error) for ln in request.lines]
        return ScoreResponse(
            tenant_id=request.tenant_id, lang=lang, model=self.model_info,
            latency_ms=(time.perf_counter() - started) * 1000, lines=lines,
        )

    def score_request(
        self, request: CanonicalRequest, lang: str = "en", aliases: Mapping[str, Mapping[str, str]] | None = None
    ) -> ScoreResponse:
        started = time.perf_counter()
        raw, _ = to_raw_frame(request)
        try:
            clean = self.prepare(raw, aliases)
        except ClaimsParseError as exc:
            log.warning("normalization failed: %s", type(exc).__name__)
            return self._all_grey(request, "could not normalize the request", started, lang)
        scored = self.score_clean(clean, request.tenant_id)
        results = self._to_results([ln.line_id for ln in request.lines], clean, scored, lang)
        _, quality = route_lines(clean)
        no_clinical_share = float((quality != "ok").mean())
        warning = BATCH_WARNING_TEXT if len(clean) > 1 and no_clinical_share > BATCH_WARNING_SHARE else None
        return ScoreResponse(
            tenant_id=request.tenant_id, lang=lang, model=self.model_info, batch_warning=warning,
            latency_ms=(time.perf_counter() - started) * 1000, lines=results,
        )

    def mapping_report(self, raw: pd.DataFrame, aliases: Mapping[str, Mapping[str, str]] | None = None) -> dict:
        """What an operator must decide before scoring a file: the names that are still unknown.

        `matched_lines` counts lines whose names were matched automatically (saved alias or formatting only).
        """
        clean = self.prepare(raw, aliases)
        matched = clean[list(MAPPED_FROM_COLUMNS)].ne("").any(axis=1)
        unresolved = unresolved_names(clean, self.reference, aliases) if self.reference is not None else []
        return {"total_lines": int(len(clean)), "matched_lines": int(matched.sum()), "unresolved": unresolved}

    def score_frame(
        self, raw: pd.DataFrame, tenant_id: str = "", lang: str = "en", aliases: Mapping[str, Mapping[str, str]] | None = None,
        extra_langs: Sequence[str] = (),
    ) -> pd.DataFrame:
        """Batch path for the Excel worker: raw frame in, the scored frame (aligned with raw) out.

        `data_notes` is in `lang`; each language in `extra_langs` adds a `data_notes_<lang>` column.
        """""
        clean = self.prepare(raw, aliases)
        scored = self.score_clean(clean, tenant_id)
        columns = ["p_approved", "p_partial", "p_reject", "p_cut", "model_used", "clinical_quality", "light", "confidence",
                   "rules_fired", "reason_family", "reason_code", "reason_p", "borderline", "assessment", *NOVEL_COLUMNS]
        out = clean.join(scored[columns])
        out["data_notes"] = self.notes_text(clean, scored, lang)
        for other in extra_langs:
            out[f"data_notes_{other}"] = self.notes_text(clean, scored, other)
        return out

    def notes_text(self, clean: pd.DataFrame, scored: pd.DataFrame, lang: str) -> list[str]:
        """One text of data notes per line ('' when none). Only lines that can have a note are looked at."""
        mapped = clean[list(MAPPED_FROM_COLUMNS)].ne("").any(axis=1).to_numpy()
        flagged = scored.get("novel_any", pd.Series(False, index=scored.index)).fillna(False).astype(bool).to_numpy()
        outlier = scored.get("outlier_any", pd.Series(False, index=scored.index)).fillna(False).astype(bool).to_numpy()
        texts = [""] * len(clean)
        for i in (mapped | flagged | outlier).nonzero()[0]:
            texts[i] = " ".join(n.message for n in self._notes(clean.iloc[i], scored.iloc[i], lang))
        return texts
