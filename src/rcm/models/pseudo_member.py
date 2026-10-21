"""Offline experiment: can a pseudo member key recover "the same patient came back" signals?

The export has no member id. The proposal is to hash CompanyName + Grade + Age + department into a
pseudo key and count how often it reappears within 14 days. This module builds that feature and the
diagnostics needed to judge it honestly. It is NOT part of the serving model: at serving time there is
no history store, so the feature could not be computed. Only if the experiment shows a real gain on
the temporal hold-out is a history store worth building.

Rules that keep the experiment honest:
* the feature for a line looks only at lines of EARLIER requests (never the same request, never later);
* the model is fit on the earlier months and judged on the later ones (the usual Partitions);
* the key's collision rate is reported, because a key shared by many different people is noise.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from rcm.data.dataset import Partitions
from rcm.data.member_key import (  # noqa: F401  (re-exported: the experiment and its tests import them from here)
    FEATURE_NAMES,
    KEY_COLUMNS,
    REPEAT_WINDOW_DAYS,
    pseudo_member_key,
    repeat_features,
)
from rcm.features.blocks.common import request_groups
from rcm.features.pipeline import FeaturePipeline
from rcm.features.spec import DEFAULT_GROUPS
from rcm.models import metrics as M
from rcm.models.lgbm import mean_predict, train_head

MIN_PRACTICAL_GAIN = 0.005  # PR-AUC; a smaller gain is not worth a history store even if statistically positive
MIN_SUBSET_RECALL_GAIN = 0.05
MIN_SUBSET_LINES = 200
OPERATING_PRECISION = 0.7
HISTORY_GROUP = "history_dependent"


def key_diagnostics(frame: pd.DataFrame, key: pd.Series) -> dict[str, Any]:
    """How trustworthy is the key? Many requests per key over a long time means many people share it."""
    known = key.notna()
    if not known.any():
        return {"key_coverage": 0.0}
    per_key = pd.DataFrame({"key": key[known], "req": frame.loc[known, "request_key"]}).groupby("key")["req"].nunique()
    return {
        "key_coverage": float(known.mean()),
        "n_keys": int(len(per_key)),
        "requests_per_key_median": float(per_key.median()),
        "requests_per_key_p95": float(per_key.quantile(0.95)),
        "share_of_keys_with_one_request": float((per_key == 1).mean()),
    }


def evaluate_feature_gain(
    partitions: Partitions,
    extra: pd.DataFrame,
    params: dict[str, Any] | None = None,
    seeds: tuple[int, ...] = (42, 43),
    n_boot: int = 200,
    extra_subsets: dict[str, np.ndarray] | None = None,
) -> dict[str, Any]:
    """Train the cut head with and without `extra` (extra columns, indexed like the partitions) and compare on valid.

    Same pipeline, params and seeds for both, so the only difference is the extra columns.
    `extra_subsets` maps a name to a boolean mask over the valid rows; recall inside each is reported too.
    """
    params = params or {}
    fit, calib, valid = partitions.fit, partitions.calib, partitions.valid
    pipeline = FeaturePipeline(DEFAULT_GROUPS)
    matrices = {"fit": pipeline.fit_transform(fit, fit["y_cut"]), "calib": pipeline.transform(calib), "valid": pipeline.transform(valid)}

    def run(with_extra: bool) -> np.ndarray:
        x = {k: (v.join(extra.reindex(v.index)) if with_extra else v) for k, v in matrices.items()}
        boosters = [train_head(x["fit"], fit["y_cut"], x["calib"], calib["y_cut"], params, seed) for seed in seeds]
        return mean_predict(boosters, x["valid"])

    p_base, p_new = run(False), run(True)
    y = valid["y_cut"].to_numpy()
    groups = request_groups(valid).to_numpy()
    result: dict[str, Any] = {"n_valid": int(len(valid)), "extra_columns": list(extra.columns)}
    for name, metric in (
        ("pr_auc", M.pr_auc), ("recall_at_p70", lambda a, b: M.recall_at_precision(a, b, 0.7)),
    ):
        delta, low, high = M.paired_bootstrap_delta(y, p_new, p_base, groups, metric, n_boot=n_boot)
        result[name] = {"base": float(metric(y, p_base)), "with_feature": float(metric(y, p_new)), "delta": delta, "ci95": [low, high]}
    coverage = extra.reindex(valid.index).notna().all(axis=1)
    result["valid_rows_with_feature"] = float(coverage.mean())
    result["subsets"] = subset_recalls(valid, p_base, p_new, coverage.to_numpy(), extra_subsets)
    return result


def subset_recalls(
    valid: pd.DataFrame, p_base: np.ndarray, p_new: np.ndarray, has_key: np.ndarray,
    extra_masks: dict[str, np.ndarray] | None = None,
) -> dict[str, Any]:
    """Recall inside subsets at the SAME operating point (the score that gives precision 0.7 over all valid lines).

    `history_dependent` is where a member history should help: cuts caused by repeat visits, refills, limits.
    A small overall gain can hide a large gain there, so it is measured on its own.
    """
    y = valid["y_cut"].to_numpy()
    masks = {"key_available": has_key & (y == 1)}
    if "reason_group" in valid:
        masks[HISTORY_GROUP] = (valid["reason_group"] == HISTORY_GROUP).to_numpy()
    for name, mask in (extra_masks or {}).items():
        masks[name] = np.asarray(mask, dtype=bool)
    out: dict[str, Any] = {}
    for name, mask in masks.items():
        n = int(mask.sum())
        entry: dict[str, Any] = {"n": n}
        for label, scores in (("recall_base", p_base), ("recall_with_feature", p_new)):
            threshold = M.threshold_at_precision(y, scores, OPERATING_PRECISION)
            entry[label] = float((scores[mask] >= threshold).mean()) if n and not np.isnan(threshold) else float("nan")
        entry["delta"] = entry["recall_with_feature"] - entry["recall_base"]
        out[name] = entry
    return out


def verdict(gain: dict[str, Any]) -> str:
    """Plain-language decision. Statistical significance alone is not enough: the gain must be worth the build."""
    low = gain["pr_auc"]["ci95"][0]
    delta = gain["pr_auc"]["delta"]
    history = gain.get("subsets", {}).get(HISTORY_GROUP, {})
    history_gain = history.get("delta", float("nan"))
    if low > 0 and delta >= MIN_PRACTICAL_GAIN:
        return "worth a history store"
    if history.get("n", 0) >= MIN_SUBSET_LINES and history_gain >= MIN_SUBSET_RECALL_GAIN:
        return "worth testing a history store for history-dependent cuts only"
    if low > 0:
        return "statistically positive but too small to justify a history store"
    return "not shown to help on the later months"
