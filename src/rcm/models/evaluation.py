"""Hold-out evaluation of a Predictor: metrics with intervals, calibration, alert policy, slices, baseline."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from rcm.data.privacy import MIN_CELL
from rcm.features.blocks.common import request_groups
from rcm.models import metrics as M
from rcm.models.predict import Predictor
from rcm.models.reason import MIN_SUBCODE_SUPPORT
from rcm.models.reference import CHECK_COLUMNS, ReferenceProfile
from rcm.models.thresholds import evaluate_policy

SLICE_COLUMNS = ("payer", "service_category", "event_month", "model_used", "clinical_quality")
BASELINE_SMOOTHING = 50.0


def service_rate_baseline(fit: pd.DataFrame, target: pd.DataFrame) -> pd.Series:
    """Smoothed historical cut rate per service_key: the simplest model the real one has to beat."""
    prior = float(fit["y_cut"].mean())
    stats = fit.groupby("service_key")["y_cut"].agg(["sum", "count"])
    rate = (stats["sum"] + BASELINE_SMOOTHING * prior) / (stats["count"] + BASELINE_SMOOTHING)
    return target["service_key"].map(rate).fillna(prior).astype(float)


def partial_cut_breakdown(frame: pd.DataFrame) -> dict[str, Any]:
    """Why partial lines were partial: the quantity was cut, or only the amount (price / co-pay) was.

    Diagnostic only, computed after the decision. It must never become a model feature because it
    is known only once the payer has answered.
    """
    partial = frame.loc[frame["y3"] == 1]
    if len(partial) == 0:
        return {"n_partial": 0}
    qty_cut = partial["qty_cut"].fillna(False).astype(bool)
    qty_known = partial["approved_qty"].notna() & partial["request_qty"].notna()
    kind = pd.Series("amount_only", index=partial.index)
    kind[qty_cut] = "quantity_cut"
    kind[~qty_known] = "unknown"
    shares = kind.value_counts(normalize=True).to_dict()
    by_category = (
        partial.assign(kind=kind).groupby("service_category")["kind"].value_counts().unstack(fill_value=0)
    )
    by_category = by_category.loc[by_category.sum(axis=1) >= MIN_CELL]
    return {
        "n_partial": int(len(partial)),
        "share": {k: float(v) for k, v in shares.items()},
        "by_service_category": by_category.reset_index().to_dict("records"),
    }


def flag_diagnostics(frame: pd.DataFrame, reference: ReferenceProfile, min_cell: int = MIN_CELL) -> list[dict[str, Any]]:
    """For each reference check: how many lines it flags and how those lines were actually cut.

    This is the evidence behind the outlier penalty: flagged lines should show a clearly higher cut rate.
    """
    checks = reference.check(frame)
    rows = []
    for column in CHECK_COLUMNS:
        flagged = checks[column].to_numpy()
        n = int(flagged.sum())
        if n < min_cell:
            continue
        y = frame["y_cut"].to_numpy()
        rows.append({
            "check": column, "n": n, "share": n / len(frame), "cut_rate_flagged": float(y[flagged].mean()),
            "cut_rate_unflagged": float(y[~flagged].mean()) if (~flagged).any() else float("nan"),
        })
    return rows


def _slice_table(frame: pd.DataFrame, column: str, min_cell: int) -> pd.DataFrame:
    """Per-slice metrics that are fair across slices with different base rates.

    PR-AUC alone is not comparable across slices: a payer whose lines are cut 30% of the time scores a higher PR-AUC
    than one cut 3% of the time with the same ranking quality. So each row also carries the base rate (`cut_rate`),
    `lift` (PR-AUC divided by the base rate; 1.0 is no better than chance) and, when the frame has an `alerted`
    column, how many alerts the policy raised and how many of them were real cuts.
    """
    has_alerts = "alerted" in frame
    rows = []
    for value, group in frame.groupby(column, dropna=False):
        if len(group) < min_cell:
            continue
        base = float(group["y_cut"].mean())
        pr_auc = M.pr_auc(group["y_cut"], group["p_cut"])
        row = {
            column: value, "n": len(group), "cut_rate": base, "mean_pred": group["p_cut"].mean(), "pr_auc": pr_auc,
            "lift": pr_auc / base if base > 0 else float("nan"),
        }
        if has_alerts:
            alerted = group["alerted"].to_numpy(dtype=bool)
            row["alerts"] = int(alerted.sum())
            row["alert_precision"] = float(group["y_cut"].to_numpy()[alerted].mean()) if alerted.any() else float("nan")
        rows.append(row)
    columns = [column, "n", "cut_rate", "mean_pred", "pr_auc", "lift"] + (["alerts", "alert_precision"] if has_alerts else [])
    return pd.DataFrame(rows, columns=columns)


def evaluate_partition(
    predictor: Predictor, frame: pd.DataFrame, fit: pd.DataFrame | None = None, min_cell: int = MIN_CELL, n_boot: int = 200
) -> dict[str, Any]:
    if len(frame) == 0:
        return {"n": 0}
    preds = predictor.predict_frame(frame)
    scored = frame.join(preds[["p_cut", "p_reject", "model_used", "clinical_quality"]])
    y, p = scored["y_cut"].to_numpy(), scored["p_cut"].to_numpy()
    groups = request_groups(scored).to_numpy()
    flags = predictor.alert_flags(frame, preds).to_numpy()
    scored["alerted"] = flags
    policy = {}
    for label, loaded in (("full", predictor.full), ("no_clinical", predictor.no_clinical)):
        mask = (scored["model_used"] == label).to_numpy()
        if mask.any():
            policy[label] = evaluate_policy(
                y[mask], p[mask], scored["request_amount"].to_numpy()[mask], loaded.cost, loaded.thresholds,
                payers=scored.loc[mask, "payer"] if "payer" in scored else None,
            ) | {"n": int(mask.sum())}
    result: dict[str, Any] = {
        "n": int(len(scored)),
        "cut_rate": float(y.mean()),
        "metrics": M.evaluate_binary(y, p),
        "pr_auc_ci": M.grouped_bootstrap_ci(y, p, groups, M.pr_auc, n_boot=n_boot),
        "recall_at_p70_ci": M.grouped_bootstrap_ci(
            y, p, groups, lambda a, b: M.recall_at_precision(a, b, 0.7), n_boot=n_boot
        ),
        "calibration": M.calibration_table(y, p).to_dict("records"),
        "alerted_share": float(flags.mean()),
        "policy": policy,
        "slices": {c: _slice_table(scored, c, min_cell).to_dict("records") for c in SLICE_COLUMNS if c in scored},
    }
    if fit is not None:
        base = service_rate_baseline(fit, scored)
        result["baseline_service_rate"] = {
            "pr_auc": M.pr_auc(y, base), "roc_auc": M.roc_auc(y, base), "recall_at_p70": M.recall_at_precision(y, base, 0.7),
        }
    if {"y3", "qty_cut", "approved_qty", "request_qty"} <= set(scored.columns):
        result["partial_breakdown"] = partial_cut_breakdown(scored)
    if predictor.full.reference is not None:
        result["flags"] = flag_diagnostics(scored, predictor.full.reference, min_cell)
    months = _slice_table(scored, "event_month", min_cell)
    result["monthly_pr_auc"] = months[["event_month", "n", "pr_auc"]].to_dict("records")
    return result


def _fmt(value: Any) -> str:
    if isinstance(value, float):
        return "-" if np.isnan(value) else f"{value:.3f}"
    return str(value)


def _md_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "_no rows above the minimum cell size_\n"
    cols = list(rows[0])
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += ["| " + " | ".join(_fmt(r[c]) for c in cols) + " |" for r in rows]
    return "\n".join(lines) + "\n"


def render_markdown(results: dict[str, dict[str, Any]], model_version: str) -> str:
    out = [f"# Hold-out evaluation\n\nModel version: `{model_version}`. Small cells (< {MIN_CELL} lines) are hidden.\n"]
    for name, res in results.items():
        out.append(f"\n## {name}\n")
        if res.get("n", 0) == 0:
            out.append("_empty partition_\n")
            continue
        m = res["metrics"]
        ci, rci = res["pr_auc_ci"], res["recall_at_p70_ci"]
        out.append(f"Lines: {res['n']:,}. Cut rate: {res['cut_rate']:.3f}. Alerted share: {res['alerted_share']:.3f}.\n")
        out.append(_md_table([{
            "pr_auc": m["pr_auc"], "pr_auc_95ci": f"{_fmt(ci[0])} to {_fmt(ci[1])}", "roc_auc": m["roc_auc"], "ece": m["ece"],
            "brier": m["brier"], "recall_at_p70": m["recall_at_p70"], "recall_p70_95ci": f"{_fmt(rci[0])} to {_fmt(rci[1])}",
            "lift_top_decile": m["lift_top_decile"],
        }]))
        if "baseline_service_rate" in res:
            out.append("\nBaseline (smoothed cut rate per service):\n\n" + _md_table([res["baseline_service_rate"]]))
        out.append("\nCalibration:\n\n" + _md_table(res["calibration"]))
        out.append("\nAlert policy by model:\n\n" + _md_table([{"model": k, **v} for k, v in res["policy"].items()]))
        if "flags" in res:
            out.append("\nReference checks (unseen names, implausible values) against what really happened:\n\n" + _md_table(res["flags"]))
        if res.get("partial_breakdown", {}).get("n_partial"):
            pb = res["partial_breakdown"]
            out.append(f"\nPartial lines: {pb['n_partial']:,}. Why they were partial (diagnostic, not a feature):\n\n")
            out.append(_md_table([pb["share"]]) + "\nBy service category (counts):\n\n" + _md_table(pb["by_service_category"]))
        out.append("\nPR-AUC by month (stability over time):\n\n" + _md_table(res["monthly_pr_auc"]))
        for column, rows in res["slices"].items():
            out.append(f"\nBy {column}:\n\n" + _md_table(rows))
    return "".join(out)


def render_reason_section(metrics: dict[str, Any]) -> str:
    """Markdown for the reason-family model: overall numbers, the ceiling set by history-dependent cuts, per family."""
    if not metrics or metrics.get("n", 0) == 0:
        return "\n## Reason family model\n\n_no evaluable lines_\n"
    overall = {k: v for k, v in metrics.items() if isinstance(v, (int, float, str))}
    ceiling = metrics.get("history_dependent_share_of_coded_cuts", float("nan"))
    out = ["\n## Reason family model (cut lines the line itself can explain, valid months)\n\n", _md_table([overall])]
    out.append(f"\nHistory-dependent codes are {_fmt(float(ceiling))} of the cut lines that carry a CHI code. The model never "
               "trains on them (they need the member's earlier visits or spend), so the line-level model can explain at most "
               "the rest.\n\nShare of cut lines by reason group:\n\n")
    out.append(_md_table([metrics["cut_reason_shares"]] if metrics.get("cut_reason_shares") else []))
    out.append("\nPer family:\n\n" + _md_table(metrics.get("per_family", [])))
    if metrics.get("per_code"):
        out.append(
            f"\nSub-codes: a code gets its own class with at least {metrics.get('min_subcode_support', MIN_SUBCODE_SUPPORT)} training lines, "
            "the rest of its family is '<FAMILY>-other'. A code is shown to users only when its own probability reaches the "
            f"reporting threshold (accuracy when shown: {_fmt(float(metrics.get('code_accuracy_when_reported', float('nan'))))}, "
            f"share of lines where a code is shown: {_fmt(float(metrics.get('code_reported_share', float('nan'))))}).\n\n"
            "Per sub-code:\n\n" + _md_table(metrics["per_code"])
        )
    return "".join(out)
