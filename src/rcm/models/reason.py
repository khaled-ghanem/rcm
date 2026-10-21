"""Reason model: for a line that is likely to be cut, which kind of reason is it, and which CHI sub-code?

Families are the CHI code prefixes MN (medical necessity), SE (supporting evidence), CV (coverage),
BE (billing / pricing) and AD (administrative). The model is trained only on cut lines that carry a
CHI code, so it answers "if this is cut, why?" and is only shown for flagged lines.

Classes are sub-codes ("MN-1-1"): one class per code with at least `min_subcode_support` training
lines, and one "<FAMILY>-other" class for the rest of the family, so a rare code never gets a class it
cannot learn. The family probability is the sum of its classes, which is steadier than any single code.
The API reports the family when it reaches REASON_MIN_P and the sub-code only when that code alone does.
Probabilities are not calibrated. No target encoding is used (cut lines alone would make it degenerate),
so the pipeline needs no OOF.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score, log_loss, precision_recall_fscore_support

from rcm.data.dataset import Partitions
from rcm.features.pipeline import FeaturePipeline
from rcm.features.spec import GROUP_CLINICAL, GROUP_CORE, GROUP_PRICE, GROUP_REQUEST
from rcm.models.lgbm import train_booster
from rcm.models.registry import Registry, RegistryError

MODEL_NAME = "reason"
FAMILIES = ("MN", "SE", "CV", "BE", "AD")
# Cut reasons the line itself can explain. `history_dependent` (needs the member's earlier visits or
# spend), `free_text_only` and `no_reason` are never trained on: the model cannot learn what the line
# does not contain. The group must agree with the family, so lines with mixed codes are left out.
GROUP_FOR_FAMILY = {
    "MN": "medical_necessity", "SE": "documentation", "CV": "coverage_billing_admin",
    "BE": "coverage_billing_admin", "AD": "coverage_billing_admin",
}
HISTORY_GROUP = "history_dependent"
REASON_GROUPS = (GROUP_CORE, GROUP_CLINICAL, GROUP_REQUEST, GROUP_PRICE)
REASON_MIN_P = 0.4
FAMILY_TARGET_PRECISION = 0.6  # a family is shown only above the probability where its precision on calib reaches this
FAMILY_MIN_SHOWN = 30  # ... and only if that many calib lines were shown at the chosen probability
CODE_TARGET_PRECISION = 0.5  # same rule for a sub-code: shown only above the probability where it is right this often on calib
CODE_MIN_SHOWN = 30
PROBABILITY_GRID = tuple(round(0.30 + 0.05 * i, 2) for i in range(14))  # 0.30 ... 0.95
NEVER = float("inf")  # threshold of a family the model cannot report reliably
MIN_SUBCODE_SUPPORT = 300  # training lines a sub-code needs to get its own class
OTHER_SUFFIX = "-other"
MIN_TRAIN_ROWS = 200
DEFAULT_REASON_SEEDS = (42, 43, 44)
REASON_PARAMS: dict[str, Any] = {"num_leaves": 31, "min_data_in_leaf": 50, "max_rounds": 1000}


class ReasonTrainingError(RuntimeError):
    pass


def family_of(label: str) -> str:
    """'MN-1-1' and 'MN-other' both belong to family 'MN'."""
    return label.split("-", 1)[0]


def is_other(label: str) -> bool:
    return label.endswith(OTHER_SUFFIX)


def reason_labels(frame: pd.DataFrame, kept_codes: set[str] | frozenset[str]) -> pd.Series:
    """Class label per row: the line's first CHI code when it has its own class, else '<FAMILY>-other'."""
    family = frame["chi_family"].astype("object")
    code = frame["chi_code"].astype("object") if "chi_code" in frame else pd.Series(None, index=frame.index, dtype=object)
    other = family.map(lambda f: f"{f}{OTHER_SUFFIX}" if isinstance(f, str) else None)
    return code.where(code.isin(kept_codes), other)


@dataclass
class ReasonModel:
    pipeline: FeaturePipeline
    boosters: list[lgb.Booster]
    classes: tuple[str, ...]  # class labels, in the order of the booster output columns
    params: dict[str, Any]
    seeds: tuple[int, ...]
    family_min_p: dict[str, float] = field(default_factory=dict)  # per-family reporting probability, from calib
    code_min_p: dict[str, float] = field(default_factory=dict)  # per-sub-code reporting probability, from calib

    def threshold_for(self, family: str) -> float:
        """Lowest family probability at which `family` is shown (never lower than REASON_MIN_P; inf: never shown)."""
        return max(REASON_MIN_P, self.family_min_p.get(family, REASON_MIN_P))

    def code_threshold_for(self, code: str) -> float:
        """Lowest probability at which the sub-code `code` is shown (never lower than REASON_MIN_P; inf: never shown)."""
        return max(REASON_MIN_P, self.code_min_p.get(code, REASON_MIN_P))

    def best_code(self, proba: pd.DataFrame, family: pd.Series) -> tuple[pd.Series, pd.Series]:
        """The most likely sub-code inside each row's family, and its probability.

        None / NaN where the row has no family, or the family has no sub-code class of its own (only '-other').
        """
        code = pd.Series(None, index=proba.index, dtype=object)
        code_p = pd.Series(np.nan, index=proba.index, dtype=float)
        for fam in family.dropna().unique():
            codes = [c for c in self.classes if family_of(c) == fam and not is_other(c)]
            if not codes:
                continue
            rows = (family == fam).to_numpy()
            code[rows] = proba.loc[rows, codes].idxmax(axis=1)
            code_p[rows] = proba.loc[rows, codes].max(axis=1)
        return code, code_p

    def reported(self, family: pd.Series, probability: pd.Series) -> pd.Series:
        """True where the top family reaches its own threshold."""
        limits = family.map(self.threshold_for).astype(float)
        return (probability >= limits).fillna(False)

    @property
    def kept_codes(self) -> frozenset[str]:
        return frozenset(c for c in self.classes if not is_other(c))

    def predict_proba(self, frame: pd.DataFrame) -> pd.DataFrame:
        """One column per class label (see `classes`); rows sum to 1."""
        if len(frame) == 0:
            return pd.DataFrame(0.0, index=frame.index, columns=list(self.classes))
        features = self.pipeline.transform(frame)
        raw = np.mean([b.predict(features, num_iteration=b.best_iteration) for b in self.boosters], axis=0)
        return pd.DataFrame(raw, index=frame.index, columns=list(self.classes))

    def family_proba(self, frame: pd.DataFrame) -> pd.DataFrame:
        """One column per family in FAMILIES (0 for a family the model never saw), rows sum to 1."""
        proba = self.predict_proba(frame)
        out = pd.DataFrame(0.0, index=frame.index, columns=list(FAMILIES))
        for label in self.classes:
            out[family_of(label)] += proba[label].to_numpy()
        return out

    def top(self, frame: pd.DataFrame) -> pd.DataFrame:
        """Columns reason_family / reason_p (family, None below REASON_MIN_P) and reason_code / reason_code_p.

        reason_code is the most likely sub-code of the reported family; it is None when the family is not
        reported, when the best class is the family's '-other' bucket, or when it alone is below REASON_MIN_P.
        """
        columns = ["reason_family", "reason_p", "reason_code", "reason_code_p"]
        if len(frame) == 0:
            return pd.DataFrame({c: pd.Series(dtype=object if c in ("reason_family", "reason_code") else float) for c in columns})
        families = self.family_proba(frame)
        proba = self.predict_proba(frame)
        family_p = families.max(axis=1)
        best = families.idxmax(axis=1)
        family = best.where(self.reported(best, family_p), None)
        code, code_p = self.best_code(proba, family)
        limits = code.map(lambda c: self.code_threshold_for(c) if isinstance(c, str) else np.inf).astype(float)
        shown = code_p >= limits
        code, code_p = code.where(shown, None), code_p.where(shown)
        return pd.DataFrame(
            {"reason_family": family.astype(object), "reason_p": family_p, "reason_code": code.astype(object), "reason_code_p": code_p},
            index=frame.index,
        )


def reason_rows(frame: pd.DataFrame) -> pd.DataFrame:
    """Cut lines with a family label the line can explain (see GROUP_FOR_FAMILY): the only rows used."""
    expected_group = frame["chi_family"].map(GROUP_FOR_FAMILY)
    return frame.loc[frame["y_cut"].eq(1) & expected_group.notna() & expected_group.eq(frame["reason_group"])]


def cut_reason_shares(frame: pd.DataFrame) -> dict[str, float]:
    """Share of cut lines per reason group. `history_dependent` is the part this model can never explain."""
    cuts = frame.loc[frame["y_cut"].eq(1), "reason_group"]
    return {str(k): float(v) for k, v in cuts.value_counts(normalize=True).items()} if len(cuts) else {}


def _targets(frame: pd.DataFrame, classes: tuple[str, ...]) -> pd.Series:
    """Integer class index per row (NaN for a label that is not a class)."""
    kept = frozenset(c for c in classes if not is_other(c))
    return reason_labels(frame, kept).map({c: i for i, c in enumerate(classes)})


def class_weights(labels: pd.Series, power: float) -> np.ndarray | None:
    """Per-row weights (n / (classes * class_count)) ** power, scaled to mean 1. power 0 gives None (no weighting).

    0.5 is the square root of the "balanced" weights: rare reasons count more without letting a handful of rows dominate.
    """
    if power <= 0:
        return None
    counts = labels.map(labels.value_counts()).to_numpy(dtype=float)
    weights = (len(labels) / (labels.nunique() * counts)) ** power
    return weights / weights.mean()


def family_thresholds(model: ReasonModel, calib: pd.DataFrame) -> dict[str, float]:
    """Per family, the smallest probability from PROBABILITY_GRID at which the lines shown as that family are right
    at least FAMILY_TARGET_PRECISION of the time on `calib` (with at least FAMILY_MIN_SHOWN lines), else NEVER."""
    rows = reason_rows(calib)
    families = sorted({family_of(c) for c in model.classes})
    rows = rows.loc[rows["chi_family"].isin(families)]
    if rows.empty:
        return {f: NEVER for f in families}
    probabilities = model.family_proba(rows)
    best, top = probabilities.idxmax(axis=1), probabilities.max(axis=1)
    truth = rows["chi_family"]
    out: dict[str, float] = {}
    for family in families:
        out[family] = NEVER
        for limit in PROBABILITY_GRID:
            shown = (best == family) & (top >= limit)
            if shown.sum() >= FAMILY_MIN_SHOWN and (truth[shown] == family).mean() >= FAMILY_TARGET_PRECISION:
                out[family] = limit
                break
    return out


def code_thresholds(model: ReasonModel, calib: pd.DataFrame) -> dict[str, float]:
    """Per sub-code, the smallest probability from PROBABILITY_GRID at which the lines shown with that code are right
    at least CODE_TARGET_PRECISION of the time on `calib` (with at least CODE_MIN_SHOWN lines), else NEVER.

    "Shown" follows `top()`: the best sub-code of the line's most likely family.
    """
    rows = reason_rows(calib)
    rows = rows.loc[rows["chi_family"].isin({family_of(c) for c in model.classes})]
    out = {c: NEVER for c in model.classes if not is_other(c)}
    if rows.empty:
        return out
    family_p = model.family_proba(rows)
    candidate, candidate_p = model.best_code(model.predict_proba(rows), family_p.idxmax(axis=1))
    truth = reason_labels(rows, model.kept_codes)
    for code in out:
        for limit in PROBABILITY_GRID:
            shown = (candidate == code) & (candidate_p >= limit)
            if shown.sum() >= CODE_MIN_SHOWN and (truth[shown] == code).mean() >= CODE_TARGET_PRECISION:
                out[code] = limit
                break
    return out


def train_reason(
    partitions: Partitions, params: dict[str, Any] | None = None, seeds: tuple[int, ...] = DEFAULT_REASON_SEEDS,
    min_subcode_support: int = MIN_SUBCODE_SUPPORT, weight_power: float = 0.0,
) -> tuple[ReasonModel, dict[str, Any]]:
    fit_rows, calib_rows = reason_rows(partitions.fit), reason_rows(partitions.calib)
    if len(fit_rows) < MIN_TRAIN_ROWS or len(calib_rows) == 0:
        raise ReasonTrainingError(
            f"Not enough cut lines with a reason code (fit={len(fit_rows)}, calib={len(calib_rows)}); need >= {MIN_TRAIN_ROWS} in fit"
        )
    code_counts = fit_rows["chi_code"].value_counts() if "chi_code" in fit_rows else pd.Series(dtype=int)
    kept = frozenset(code_counts.index[code_counts >= min_subcode_support])
    fit_labels = reason_labels(fit_rows, kept)
    counts = fit_labels.value_counts()
    classes = tuple(sorted(counts.index))
    if len({family_of(c) for c in classes}) < 2:
        raise ReasonTrainingError("Fewer than two reason families in the training data")
    calib_labels = reason_labels(calib_rows, kept)
    calib_rows = calib_rows.loc[calib_labels.isin(classes)]
    pipeline = FeaturePipeline(REASON_GROUPS).fit(partitions.fit, partitions.fit["y_cut"])
    x_fit, x_calib = pipeline.transform(fit_rows), pipeline.transform(calib_rows)
    merged = {**REASON_PARAMS, **(params or {})}
    objective = {"objective": "multiclass", "metric": "multi_logloss", "num_class": len(classes)}
    weights = class_weights(fit_labels, weight_power)
    boosters = [
        train_booster(x_fit, _targets(fit_rows, classes), x_calib, _targets(calib_rows, classes), merged, seed, objective, weights)
        for seed in seeds
    ]
    model = ReasonModel(pipeline, boosters, classes, merged, tuple(seeds))
    model.family_min_p = family_thresholds(model, partitions.calib)
    model.code_min_p = code_thresholds(model, partitions.calib)
    metrics = evaluate_reason(model, partitions.valid)
    metrics["family_min_p"] = {f: (None if v == NEVER else v) for f, v in model.family_min_p.items()}
    metrics["code_min_p"] = {c: (None if v == NEVER else v) for c, v in model.code_min_p.items()}
    metrics["weight_power"] = float(weight_power)
    metrics["train_rows"] = {"fit": int(len(fit_rows)), "calib": int(len(calib_rows))}
    metrics["class_counts_fit"] = {c: int(counts.get(c, 0)) for c in classes}
    metrics["min_subcode_support"] = int(min_subcode_support)
    return model, metrics


def _per_class(truth: np.ndarray, predicted: np.ndarray, labels: list[str], key: str) -> list[dict[str, Any]]:
    precision, recall, f1, support = precision_recall_fscore_support(truth, predicted, labels=labels, zero_division=0)
    return [
        {key: label, "precision": float(p), "recall": float(r), "f1": float(f), "support": int(n)}
        for label, p, r, f, n in zip(labels, precision, recall, f1, support, strict=True)
    ]


def evaluate_reason(model: ReasonModel, frame: pd.DataFrame) -> dict[str, Any]:
    """Family-level and sub-code-level quality on cut lines the line itself can explain.

    Family numbers (accuracy, macro-F1, log loss, per family) are against a majority-class baseline.
    `per_code` has one row per class: precision, recall and support of that sub-code (or '<FAMILY>-other').
    """
    families_known = sorted({family_of(c) for c in model.classes})
    rows = reason_rows(frame)
    rows = rows.loc[rows["chi_family"].isin(families_known)]
    if len(rows) == 0:
        return {"n": 0}
    proba = model.predict_proba(rows)
    family_p = model.family_proba(rows)[families_known]  # sklearn expects lexicographic label order
    truth = rows["chi_family"].to_numpy()
    predicted = family_p.idxmax(axis=1).to_numpy()
    majority = pd.Series(truth).value_counts().idxmax()
    confident = model.reported(family_p.idxmax(axis=1), family_p.max(axis=1)).to_numpy()
    shares = cut_reason_shares(frame)
    coded = {k: v for k, v in shares.items() if k not in ("free_text_only", "no_reason", "not_cut")}
    coded_total = sum(coded.values())
    truth_code = reason_labels(rows, model.kept_codes)
    in_classes = truth_code.isin(model.classes).to_numpy()
    classes = sorted(model.classes)
    code_pred = proba[classes].idxmax(axis=1).to_numpy()
    top_code_p = proba[classes].max(axis=1).to_numpy()
    code_limits = np.array([NEVER if is_other(c) else model.code_threshold_for(c) for c in code_pred])
    code_confident = in_classes & (top_code_p >= code_limits)
    code_truth = truth_code.to_numpy(dtype=object)
    return {
        "per_family": _per_class(truth, predicted, families_known, "family"),
        "per_code": _per_class(code_truth[in_classes], code_pred[in_classes], classes, "code") if in_classes.any() else [],
        "cut_reason_shares": shares,
        "history_dependent_share_of_coded_cuts": coded.get(HISTORY_GROUP, 0.0) / coded_total if coded_total else float("nan"),
        "n": int(len(rows)),
        "accuracy": float(accuracy_score(truth, predicted)),
        "macro_f1": float(f1_score(truth, predicted, average="macro", labels=families_known, zero_division=0)),
        "log_loss": float(log_loss(truth, family_p.to_numpy(), labels=families_known)),
        "majority_class": str(majority),
        "majority_accuracy": float((truth == majority).mean()),
        "reported_share": float(confident.mean()),
        "accuracy_when_reported": float((truth[confident] == predicted[confident]).mean()) if confident.any() else float("nan"),
        "code_accuracy": float((code_truth[in_classes] == code_pred[in_classes]).mean()) if in_classes.any() else float("nan"),
        "code_reported_share": float(code_confident.mean()),
        "code_accuracy_when_reported": (
            float((code_truth[code_confident] == code_pred[code_confident]).mean()) if code_confident.any() else float("nan")
        ),
    }


def save_reason(registry: Registry, model: ReasonModel, metrics: dict[str, Any], version: str | None = None) -> str:
    version, target = registry.create_version_dir(MODEL_NAME, version)
    joblib.dump(model.boosters, target / "boosters.joblib")
    model.pipeline.save(target / "feature_pipeline")
    (target / "metrics.json").write_text(json.dumps(metrics, indent=2, default=float), "utf-8")
    metadata = {
        "model_name": MODEL_NAME, "version": version, "classes": list(model.classes), "params": model.params,
        "seeds": list(model.seeds), "family_min_p": {f: (None if v == NEVER else v) for f, v in model.family_min_p.items()},
        "code_min_p": {c: (None if v == NEVER else v) for c, v in model.code_min_p.items()},
        "feature_names": model.pipeline.columns, "created_at": datetime.now(UTC).isoformat(),
    }
    (target / "metadata.json").write_text(json.dumps(metadata, indent=2), "utf-8")
    registry.set_alias(MODEL_NAME, version, "latest")
    return version


def load_reason(registry: Registry, version_or_alias: str = "production") -> ReasonModel:
    """Raises RegistryError when no reason model exists; callers treat that as "feature not available"."""
    folder = registry.version_dir(MODEL_NAME, version_or_alias)
    metadata = json.loads((folder / "metadata.json").read_text("utf-8"))
    pipeline = FeaturePipeline.load(folder / "feature_pipeline")
    if pipeline.columns != metadata["feature_names"]:
        raise RegistryError(f"{MODEL_NAME}/{folder.name}: feature list differs from the current spec")
    return ReasonModel(
        pipeline, joblib.load(folder / "boosters.joblib"), tuple(metadata["classes"]), metadata["params"], tuple(metadata["seeds"]),
        {f: (NEVER if v is None else float(v)) for f, v in metadata.get("family_min_p", {}).items()},
        {c: (NEVER if v is None else float(v)) for c, v in metadata.get("code_min_p", {}).items()},
    )
