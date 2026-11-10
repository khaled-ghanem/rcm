"""ScoringService: the one scoring path used by the API, the Excel batch worker and the adapters."""

from __future__ import annotations

import json
import threading
import time
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import pandas as pd

from rcm.adapters.canonical import CanonicalRequest, to_raw_frame
from rcm.data.claims_parser import ClaimsParseError, clean_claims
from rcm.data.file_checks import add_file_checks
from rcm.data.member_key import add_repeat_features
from rcm.data.name_mapping import MAPPED_FROM_COLUMNS, apply_name_mapping, unresolved_names
from rcm.data.national_checks import add_national_checks, apply_payer_thresholds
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
from rcm.models.schemas import (
    DataNoteOut,
    ExplanationOut,
    Factor,
    LineResult,
    ModelInfo,
    RuleFired,
    ScoreResponse,
)
from rcm.rules.engine import RuleSet

if TYPE_CHECKING:
    from rcm.db.member_history import MemberHistory

log = get_logger(__name__)
BATCH_WARNING_SHARE = 0.8
BATCH_WARNING_TEXT = "clinical fields are missing for most lines; reduced model used"
MAX_RECORDED_NAME_CHARS = 200

# (tenant_id, {(field, name): lines}) -> None. Called for every scored frame that has unseen names.
NoveltySink = Callable[[str, Counter], None]
# tenant_id -> the tenant's active rules (rcm.rules.store.RuleStore.active_ruleset). None: the rules file for everyone.
RuleSource = Callable[[str], RuleSet]
# tenant_id -> {payer: prior-authorization threshold SAR} from the tenant's knowledge base (rcm.world.kb)
ThresholdSource = Callable[[str], dict[str, float]]

ALIAS_CHECK_SECONDS = 60.0  # how often a hospital's own-model alias is looked up again


def tenant_alias(tenant_id: str, base: str = "production") -> str:
    """The registry alias of a hospital's own models (docs/services/prior_auth.md): `production@<tenant>`."""
    return f"{base}@{tenant_id}"


@dataclass
class ModelSet:
    """Everything one model version brings to scoring: the predictor, its reference profile, the reason model, the
    service map and the training export's defect months. The general set serves every hospital without its own."""

    key: str
    predictor: Predictor
    reference: ReferenceProfile | None
    reason: ReasonModel | None
    service_map: dict[str, str]
    defect_months: set[str]
    model_info: ModelInfo


# The model set of the call in progress (a hospital's own, or the general one). A context variable, so concurrent
# calls for different hospitals (threads, background batches) never see each other's.
_ACTIVE: ContextVar[ModelSet | None] = ContextVar("rcm_model_set", default=None)



def _lang(lang: str) -> Literal["en", "ar"]:
    """The response's language: one of the two the app speaks (anything else answers in English)."""
    return cast(Literal["en", "ar"], lang if lang in ("en", "ar") else "en")

class ScoringService:
    def __init__(
        self,
        registry: Registry,
        rules_path: str | Path | None,
        alias: str = "production",
        outlier_cut_boost: float = DEFAULT_OUTLIER_CUT_BOOST,
        novelty_sink: NoveltySink | None = None,
        rule_source: RuleSource | None = None,
        threshold_source: ThresholdSource | None = None,
        member_history: MemberHistory | None = None,
        tenant_models_max: int = 2,
    ) -> None:
        self.registry = registry
        self.rules_path = rules_path
        self.alias = alias
        self.outlier_cut_boost = outlier_cut_boost
        self.novelty_sink = novelty_sink
        self.rule_source = rule_source
        self.threshold_source = threshold_source
        self.member_history = member_history
        self.tenant_models_max = max(0, tenant_models_max)
        self._tenant_sets: OrderedDict[str, ModelSet] = OrderedDict()
        self._own_alias: tuple[float, set[str]] = (0.0, set())
        self._lock = threading.Lock()
        self.reload()

    def reload(self) -> None:
        """Load everything first, then swap, so a failed reload leaves the old model serving. The hospitals' own
        models are loaded again when next asked for."""
        general = self._load_set(self.alias)
        rules = RuleSet.from_yaml(self.rules_path) if self.rules_path else RuleSet.empty()
        general.model_info.rules_version = rules.version
        self._global = general
        self.rules = rules
        with self._lock:
            self._tenant_sets.clear()
            self._own_alias = (0.0, set())

    def _load_set(self, alias: str) -> ModelSet:
        full = self.registry.load("full", alias)
        reduced = self.registry.load("no_clinical", alias)
        try:
            reason = load_reason(self.registry, alias)
        except (RegistryError, FileNotFoundError):
            reason = None  # optional: without it reason_family comes from rules only
        rules_version = self.rules.version if hasattr(self, "rules") else ""
        info = ModelInfo(name="rcm", version=full.version, rules_version=rules_version,
                         normalizer_version=full.metadata["normalizer_version"])
        return ModelSet(alias, Predictor(full, reduced), full.reference, reason, full.service_code_map,
                        set(full.metadata["defect_months"]), info)

    # The model of the call in progress; the general set outside one. Setters change the general set (tests).
    def _set(self) -> ModelSet:
        return _ACTIVE.get() or self._global

    @property
    def predictor(self) -> Predictor:
        return self._set().predictor

    @predictor.setter
    def predictor(self, value: Predictor) -> None:
        self._global.predictor = value

    @property
    def reference(self) -> ReferenceProfile | None:
        return self._set().reference

    @reference.setter
    def reference(self, value: ReferenceProfile | None) -> None:
        self._global.reference = value

    @property
    def reason(self) -> ReasonModel | None:
        return self._set().reason

    @property
    def service_map(self) -> dict[str, str]:
        return self._set().service_map

    @property
    def defect_months(self) -> set[str]:
        return self._set().defect_months

    @property
    def model_info(self) -> ModelInfo:
        return self._set().model_info

    def has_own_model(self, tenant_id: str) -> bool:
        """Whether the hospital has models of its own (`production@<tenant>` on both heads), looked up once a minute."""
        if not tenant_id or self.tenant_models_max == 0:
            return False
        now = time.monotonic()
        checked, own = self._own_alias
        if now - checked > ALIAS_CHECK_SECONDS:
            try:
                both = set(self.registry.aliases("full")) & set(self.registry.aliases("no_clinical"))
                own = {a.split("@", 1)[1] for a in both if a.startswith("production@")}
            except Exception as exc:
                log.error("own-model aliases not read: %s", type(exc).__name__)
                own = set()
            self._own_alias = (now, own)
        return tenant_id in own

    def models_for(self, tenant_id: str) -> ModelSet:
        """The hospital's own models when it has them (a few kept loaded, the least used dropped first), else the
        general ones. A hospital model that fails to load falls back to the general one: scoring never stops."""
        if not self.has_own_model(tenant_id):
            return self._global
        with self._lock:
            hit = self._tenant_sets.get(tenant_id)
            if hit is not None:
                self._tenant_sets.move_to_end(tenant_id)
                return hit
        try:
            loaded = self._load_set(tenant_alias(tenant_id))
        except Exception as exc:
            log.error("hospital model not loaded, the general one serves: %s", type(exc).__name__)
            return self._global
        with self._lock:
            self._tenant_sets[tenant_id] = loaded
            while len(self._tenant_sets) > self.tenant_models_max:
                self._tenant_sets.popitem(last=False)
        return loaded

    def forget_tenant(self, tenant_id: str) -> None:
        """Drop a hospital's loaded model and the alias lookup (after a promotion or a rollback)."""
        with self._lock:
            self._tenant_sets.pop(tenant_id, None)
            self._own_alias = (0.0, set())

    @contextmanager
    def for_tenant(self, tenant_id: str) -> Iterator[ModelSet]:
        """Score with the hospital's model set for the duration of the block (a nested block keeps the outer one)."""
        current = _ACTIVE.get()
        if current is not None:
            yield current
            return
        chosen = self.models_for(tenant_id)
        token = _ACTIVE.set(chosen)
        try:
            yield chosen
        finally:
            _ACTIVE.reset(token)

    @property
    def ready(self) -> bool:
        return self._global.predictor is not None

    def rules_for(self, tenant_id: str) -> RuleSet:
        """The tenant's active rules. Without a rule source (or a tenant) every tenant gets the rules file.

        If the rule source fails, scoring carries on with the rules file and the failure is logged: the model's
        estimate never depends on the rules database being reachable.
        """
        if self.rule_source is None or not tenant_id:
            return self.rules
        try:
            return self.rule_source(tenant_id)
        except Exception as exc:
            log.error("tenant rules not available, using the rules file: %s", type(exc).__name__)
            return self.rules

    def info_for(self, rules: RuleSet) -> ModelInfo:
        return self.model_info.model_copy(update={"rules_version": rules.version})

    def prepare(self, raw: pd.DataFrame, aliases: Mapping[str, Mapping[str, str]] | None = None,
                tenant_id: str = "") -> pd.DataFrame:
        """Clean a raw frame for scoring. Clinical fields the caller supplied are always trusted.

        Names are matched to the training vocabulary (see rcm.data.name_mapping): the tenant's saved
        `aliases` and formatting-only matches are applied, similar-looking names never are.

        `defect_months` describes the TRAINING export (months where ICD/text/age were not captured); it
        must not erase data a user typed today. A line with no ICD and no text is routed to the reduced
        model by `route_lines`, whatever its date.

        With a tenant and a member history, the repeat features also count the tenant's earlier requests.
        """
        with self.for_tenant(tenant_id):
            clean, _ = clean_claims(raw, date_order="MDY", service_map=self.service_map, trust_clinical=True)
            clean = add_national_checks(add_file_checks(apply_name_mapping(clean, self.reference, aliases)))
            clean = add_repeat_features(clean, raw)
            if self.member_history is not None and tenant_id:
                try:
                    clean = self.member_history.apply(clean, raw, tenant_id)
                except Exception as exc:  # the one-file features stay; scoring never waits on the history store
                    log.error("member history not read: %s", type(exc).__name__)
            return clean

    def remember(self, clean: pd.DataFrame, raw: pd.DataFrame | None, tenant_id: str) -> None:
        """Keep the scored lines' (member, service, date) for the tenant's later requests."""
        if self.member_history is None or not tenant_id:
            return
        try:
            self.member_history.record(clean, raw, tenant_id)
        except Exception as exc:
            log.error("member history not written: %s", type(exc).__name__)

    def thresholds_for(self, tenant_id: str) -> dict[str, float]:
        """The tenant's payer thresholds for prior authorization; none when unknown or unreachable (never guessed)."""
        if self.threshold_source is None or not tenant_id:
            return {}
        try:
            return self.threshold_source(tenant_id)
        except Exception as exc:
            log.error("payer thresholds not available: %s", type(exc).__name__)
            return {}

    def score_clean(self, clean: pd.DataFrame, tenant_id: str = "", rules: RuleSet | None = None) -> pd.DataFrame:
        """Predictions, alert flags, rules and the composed decision for a cleaned frame.

        The result also carries the reference checks (novel_*, implausible_*, ...) and, when a reason
        model is loaded, reason_family / reason_p for the lines that ended up yellow or red.
        `rules` defaults to the tenant's active rules.
        """
        with self.for_tenant(tenant_id):
            rules = rules if rules is not None else self.rules_for(tenant_id)
            if "request_pa_category" in clean.columns:
                clean = apply_payer_thresholds(clean, self.thresholds_for(tenant_id))
            checks = self.reference.check(clean) if self.reference is not None else None
            preds = self.predictor.predict_frame(clean)
            if checks is not None:
                preds = apply_outlier_penalty(preds, checks["outlier_any"], self.outlier_cut_boost)
            alert = self.predictor.alert_flags(clean, preds)
            fired = rules.evaluate(clean)
            decision = compose(
                preds, alert, fired, rules, self.predictor.p_cut_min, checks,
                line_p_cut_min=self.predictor.line_p_cut_min(clean, preds), internal=self._internal_frame(clean),
            )
            scored = preds.join(decision)
            if checks is not None:
                scored = scored.join(checks)
                self._record_novelty(tenant_id, clean, checks)
            return scored.join(self._reason_for(clean, scored, rules))

    @staticmethod
    def _light_rules(ids: list[str], by_rule: Mapping) -> list[str]:
        """The fired rules that set the light (soft and hard). Info rules are notes only."""
        return [i for i in ids if i in by_rule and by_rule[i].affects_light]

    def _reason_for(self, clean: pd.DataFrame, scored: pd.DataFrame, rules: RuleSet) -> pd.DataFrame:
        """Reason family per line. A fired soft/hard rule names its own family (reason_p stays NaN); only flagged,
        assessed lines with no such rule ask the reason model, so a model guess never contradicts a rule."""
        out = pd.DataFrame(
            {
                "reason_family": pd.Series(None, index=scored.index, dtype=object), "reason_p": float("nan"),
                "reason_code": pd.Series(None, index=scored.index, dtype=object),
            },
            index=scored.index,
        )
        by_rule = rules.by_id()
        light = scored["rules_fired"].map(lambda ids: self._light_rules(ids, by_rule))
        for index, ids in light.items():
            if ids:
                out.at[index, "reason_family"] = by_rule[ids[0]].family
                out.at[index, "reason_code"] = by_rule[ids[0]].chi_code
        if self.reason is None:
            return out
        ask = scored["light"].isin(["yellow", "red"]) & scored["assessment"].eq("scored") & light.map(len).eq(0)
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

    def _to_results(self, line_ids: list[str], clean: pd.DataFrame, scored: pd.DataFrame, lang: str, rules: RuleSet) -> list[LineResult]:
        by_rule = rules.by_id()
        factors = self._factors(clean, scored, lang)
        results = []
        for position, line_id in enumerate(line_ids):
            row = scored.iloc[position]
            fired = [RuleFired(id=i, action=by_rule[i].action, family=by_rule[i].family, message=by_rule[i].message_for(lang))
                     for i in row["rules_fired"]]
            light_fired = self._light_rules(row["rules_fired"], by_rule)
            top = [Factor(label=f["label"], detail=f.get("detail"), direction=f["direction"], kind=f["kind"]) for f in factors.get(scored.index[position], [])]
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
                reason_p=None if light_fired or family is None or pd.isna(row["reason_p"]) else float(row["reason_p"]),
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

    def _all_grey(self, request: CanonicalRequest, error: str, started: float, lang: str, rules: RuleSet) -> ScoreResponse:
        lines = [LineResult(line_id=ln.line_id, light="grey", error=error) for ln in request.lines]
        return ScoreResponse(
            tenant_id=request.tenant_id, lang=_lang(lang), model=self.info_for(rules),
            latency_ms=(time.perf_counter() - started) * 1000, lines=lines,
        )

    def score_request(
        self, request: CanonicalRequest, lang: str = "en", aliases: Mapping[str, Mapping[str, str]] | None = None
    ) -> ScoreResponse:
        with self.for_tenant(request.tenant_id):
            started = time.perf_counter()
            rules = self.rules_for(request.tenant_id)
            raw, _ = to_raw_frame(request)
            try:
                clean = self.prepare(raw, aliases, request.tenant_id)
            except ClaimsParseError as exc:
                log.warning("normalization failed: %s", type(exc).__name__)
                return self._all_grey(request, "could not normalize the request", started, lang, rules)
            scored = self.score_clean(clean, request.tenant_id, rules)
            self.remember(clean, raw, request.tenant_id)
            results = self._to_results([ln.line_id for ln in request.lines], clean, scored, lang, rules)
            _, quality = route_lines(clean)
            no_clinical_share = float((quality != "ok").mean())
            warning = BATCH_WARNING_TEXT if len(clean) > 1 and no_clinical_share > BATCH_WARNING_SHARE else None
            return ScoreResponse(
                tenant_id=request.tenant_id, lang=_lang(lang), model=self.info_for(rules), batch_warning=warning,
                latency_ms=(time.perf_counter() - started) * 1000, lines=results,
            )

    def mapping_report(self, raw: pd.DataFrame, aliases: Mapping[str, Mapping[str, str]] | None = None,
                       tenant_id: str = "") -> dict:
        """What an operator must decide before scoring a file: the names that are still unknown.

        `matched_lines` counts lines whose names were matched automatically (saved alias or formatting only).
        """
        with self.for_tenant(tenant_id):
            clean = self.prepare(raw, aliases, tenant_id)
            matched = clean[list(MAPPED_FROM_COLUMNS)].ne("").any(axis=1)
            unresolved = unresolved_names(clean, self.reference, aliases) if self.reference is not None else []
            return {"total_lines": int(len(clean)), "matched_lines": int(matched.sum()), "unresolved": unresolved}

    def score_frame(
        self, raw: pd.DataFrame, tenant_id: str = "", lang: str = "en", aliases: Mapping[str, Mapping[str, str]] | None = None,
        extra_langs: Sequence[str] = (), rules: RuleSet | None = None,
    ) -> pd.DataFrame:
        """Batch path for the Excel worker: raw frame in, the scored frame (aligned with raw) out.

        `data_notes` is in `lang`; each language in `extra_langs` adds a `data_notes_<lang>` column.
        `rules` defaults to the tenant's active rules (pass them to keep one rule set for a whole file).
        """
        with self.for_tenant(tenant_id):
            clean = self.prepare(raw, aliases, tenant_id)
            scored = self.score_clean(clean, tenant_id, rules)
            self.remember(clean, raw, tenant_id)
            columns = ["p_approved", "p_partial", "p_reject", "p_cut", "model_used", "clinical_quality", "light", "confidence",
                       "rules_fired", "reason_family", "reason_code", "reason_p", "borderline", "assessment",
                       "internal_account", "internal_approval_rate", "outlier_any", *NOVEL_COLUMNS]
            out = clean.join(scored[columns])
            out["data_notes"] = self.notes_text(clean, scored, lang)
            for other in extra_langs:
                out[f"data_notes_{other}"] = self.notes_text(clean, scored, other)
            for code in dict.fromkeys([lang, *extra_langs]):  # the model's top factors per flagged line, in each language
                by_line = self._factors(clean, scored, code)
                out[f"factors_{code}"] = [json.dumps(by_line.get(i, []), ensure_ascii=False) for i in scored.index]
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
