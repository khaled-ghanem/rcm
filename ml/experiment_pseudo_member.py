"""Offline experiment: does a pseudo member key + 14-day repeat history improve the model?

Usage: python ml/experiment_pseudo_member.py [--clean data/processed/claims_clean.parquet] [--boot 200]

It writes docs/reports/pseudo_member_experiment.md and .json. Read the verdict section:
the idea is worth a history store only if the gain on the later months is clearly above zero
(the 95% interval of the delta excludes 0) AND the key covers most of the months you will serve.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from rcm.config import get_settings
from rcm.data.dataset import make_partitions, read_clean
from rcm.logging import configure_logging, get_logger
from rcm.models.pseudo_member import (
    FEATURE_NAMES,
    KEY_COLUMNS,
    evaluate_feature_gain,
    key_diagnostics,
    pseudo_member_key,
    repeat_features,
    verdict,
)

log = get_logger("pseudo_member")
VARIANTS = {
    "proposed (company, grade, age, department)": KEY_COLUMNS,
    "plus policy id": (*KEY_COLUMNS, "company_policy_id"),
}


def coverage_by_month(clean: pd.DataFrame, key: pd.Series) -> list[dict]:
    table = pd.DataFrame({"month": clean["event_month"], "known": key.notna()}).groupby("month")["known"].agg(["mean", "size"])
    return [{"event_month": m, "key_coverage": float(r["mean"]), "lines": int(r["size"])} for m, r in table.iterrows()]


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", default=str(s.clean_data_path))
    ap.add_argument("--out", default=str(s.reports_dir / "pseudo_member_experiment.md"))
    ap.add_argument("--boot", type=int, default=200)
    args = ap.parse_args(argv)
    configure_logging(s.log_level)

    clean = read_clean(args.clean)
    partitions = make_partitions(clean)
    results: dict[str, dict] = {}
    for name, columns in VARIANTS.items():
        key = pseudo_member_key(clean, columns)
        features = repeat_features(clean, key)
        gain = evaluate_feature_gain(partitions, features[list(FEATURE_NAMES)], n_boot=args.boot)
        results[name] = {"key": key_diagnostics(clean, key), "coverage_by_month": coverage_by_month(clean, key), "gain": gain}
        log.info("%s: pr_auc delta %.4f", name, gain["pr_auc"]["delta"])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(results), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(results, indent=2, default=float), encoding="utf-8")
    log.info("wrote %s", out)
    return 0


def render(results: dict[str, dict]) -> str:
    lines = ["# Pseudo member key experiment\n"]
    for name, res in results.items():
        gain, diag = res["gain"], res["key"]
        lo, hi = gain["pr_auc"]["ci95"]
        lines.append(f"\n## {name}\n")
        lines.append(f"- key coverage: {diag.get('key_coverage', 0):.1%}; keys: {diag.get('n_keys', 0):,}; "
                     f"requests per key median {diag.get('requests_per_key_median', float('nan')):.1f}, "
                     f"p95 {diag.get('requests_per_key_p95', float('nan')):.1f}")
        lines.append(f"- valid rows that have the feature: {gain['valid_rows_with_feature']:.1%}")
        lines.append(f"- PR-AUC {gain['pr_auc']['base']:.4f} -> {gain['pr_auc']['with_feature']:.4f} "
                     f"(delta {gain['pr_auc']['delta']:+.4f}, 95% CI {lo:+.4f} to {hi:+.4f})")
        r = gain["recall_at_p70"]
        lines.append(f"- recall at precision 0.7: {r['base']:.3f} -> {r['with_feature']:.3f} (delta {r['delta']:+.3f})")
        for name_, sub in gain.get("subsets", {}).items():
            lines.append(f"- recall at the precision-0.7 operating point, {name_} lines (n={sub['n']:,}): "
                         f"{sub['recall_base']:.3f} -> {sub['recall_with_feature']:.3f} (delta {sub['delta']:+.3f})")
        dead = [m["event_month"] for m in res["coverage_by_month"] if m["key_coverage"] < 0.05 and m["lines"] >= 1000]
        if dead:
            lines.append(f"- WARNING: the key cannot be built in {', '.join(dead)} (key coverage under 5%). "
                         "Age is empty in those months, so the feature would not work on current data.")
        lines.append(f"- verdict: {verdict(gain)}")
        lines.append("\nKey coverage by month:\n\n| month | lines | key coverage |\n|---|---|---|")
        lines += [f"| {m['event_month']} | {m['lines']:,} | {m['key_coverage']:.1%} |" for m in res["coverage_by_month"]]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
