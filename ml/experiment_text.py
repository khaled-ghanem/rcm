"""Offline experiment: do complaint-text features (TF-IDF + SVD) improve the cut model on the later months?

Usage: python ml/experiment_text.py [--clean data/processed/claims_clean.parquet] [--boot 200]
Writes docs/reports/text_experiment.md. Add "text" to the model groups only if the verdict says it helps.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from rcm.config import get_settings
from rcm.data.dataset import make_partitions, read_clean
from rcm.features.blocks.text import TextBlock
from rcm.logging import configure_logging, get_logger
from rcm.models.pseudo_member import evaluate_feature_gain

log = get_logger("text_experiment")
MIN_PRACTICAL_GAIN = 0.003


def verdict(gain: dict) -> str:
    low, delta = gain["pr_auc"]["ci95"][0], gain["pr_auc"]["delta"]
    if low > 0 and delta >= MIN_PRACTICAL_GAIN:
        return "accept: add the text group to the full model"
    if low > 0:
        return "statistically positive but too small to justify the extra complexity"
    return "reject: not shown to help on valid"


def render(gain: dict) -> str:
    lo, hi = gain["pr_auc"]["ci95"]
    r = gain["recall_at_p70"]
    return "\n".join([
        "# Text features experiment\n",
        f"- valid lines with text features: {gain['valid_rows_with_feature']:.1%}",
        f"- PR-AUC {gain['pr_auc']['base']:.4f} -> {gain['pr_auc']['with_feature']:.4f} "
        f"(delta {gain['pr_auc']['delta']:+.4f}, 95% CI {lo:+.4f} to {hi:+.4f})",
        f"- recall at precision 0.7: {r['base']:.3f} -> {r['with_feature']:.3f} (delta {r['delta']:+.3f})",
        f"- verdict: {verdict(gain)}\n",
    ])


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", default=str(s.clean_data_path))
    ap.add_argument("--out", default=str(s.reports_dir / "text_experiment.md"))
    ap.add_argument("--boot", type=int, default=200)
    args = ap.parse_args(argv)
    configure_logging(s.log_level)
    parts = make_partitions(read_clean(args.clean))
    block = TextBlock().fit(parts.fit, parts.fit["y_cut"])  # label-free, fitted on fit only
    extra = pd.concat([block.transform(p) for p in (parts.fit, parts.calib, parts.valid)])
    gain = evaluate_feature_gain(parts, extra, n_boot=args.boot)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(gain), encoding="utf-8")
    log.info("wrote %s: %s", out, verdict(gain))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
