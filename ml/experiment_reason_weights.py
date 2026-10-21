"""Offline experiment: does class weighting help the reason model on valid?

Usage: python ml/experiment_reason_weights.py [--clean data/processed/claims_clean.parquet]
Trains the reason model with weight power 0 (none), 0.5 (square-root balanced) and 1 (fully balanced), with the same
seeds and params, and writes docs/reports/reason_weights_experiment.md. Weighting is accepted (train with
`--reason-weight-power 0.5`) only if macro-F1 rises by at least MIN_GAIN and the precision of the reasons that are
shown does not fall by more than MAX_PRECISION_LOSS.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rcm.config import get_settings
from rcm.data.dataset import make_partitions, read_clean
from rcm.logging import configure_logging, get_logger
from rcm.models.reason import DEFAULT_REASON_SEEDS, train_reason

log = get_logger("reason_weights")
POWERS = (0.0, 0.5, 1.0)
MIN_GAIN = 0.01
MAX_PRECISION_LOSS = 0.02


def verdict(base: dict, other: dict) -> str:
    gain = other["macro_f1"] - base["macro_f1"]
    loss = base["accuracy_when_reported"] - other["accuracy_when_reported"]
    if gain >= MIN_GAIN and loss <= MAX_PRECISION_LOSS:
        return "accept"
    return "reject" if gain < MIN_GAIN else "reject (shown reasons got less precise)"


def render(results: dict[float, dict]) -> str:
    base = results[0.0]
    lines = ["# Reason model class weights\n",
             "| weight power | accuracy | macro-F1 | shown share | accuracy when shown | verdict vs none |", "|---|---|---|---|---|---|"]
    for power, m in results.items():
        lines.append(f"| {power} | {m['accuracy']:.3f} | {m['macro_f1']:.3f} | {m['reported_share']:.3f} | "
                     f"{m['accuracy_when_reported']:.3f} | {'-' if power == 0 else verdict(base, m)} |")
    lines.append("\nPer family recall (all lines, not only shown ones):\n")
    families = [r["family"] for r in base["per_family"]]
    lines += ["| family | " + " | ".join(f"power {p}" for p in results) + " |", "|---|" + "---|" * len(results)]
    for family in families:
        cells = []
        for m in results.values():
            row = next((r for r in m["per_family"] if r["family"] == family), None)
            cells.append(f"P {row['precision']:.2f} / R {row['recall']:.2f}" if row else "-")
        lines.append(f"| {family} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", default=str(s.clean_data_path))
    ap.add_argument("--out", default=str(s.reports_dir / "reason_weights_experiment.md"))
    args = ap.parse_args(argv)
    configure_logging(s.log_level)
    parts = make_partitions(read_clean(args.clean, drop=("chief_complains", "icd_text")))
    results = {}
    for power in POWERS:
        _, metrics = train_reason(parts, None, DEFAULT_REASON_SEEDS, weight_power=power)
        results[power] = metrics
        log.info("power %.1f: macro-F1 %.3f accuracy when shown %.3f", power, metrics["macro_f1"], metrics["accuracy_when_reported"])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(results), encoding="utf-8")
    log.info("wrote %s", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
