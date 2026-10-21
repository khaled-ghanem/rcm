"""Search LightGBM parameters with Optuna, without touching the `valid` months.

Usage: python ml/tune.py [--trials 30] [--timeout 1800]
Then:  make train PARAMS=models/tuning/best_params.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rcm.config import get_settings
from rcm.data.dataset import make_partitions, read_clean
from rcm.logging import configure_logging, get_logger
from rcm.models.tuning import MIN_IMPROVEMENT, tune

log = get_logger("tune")


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", default=str(s.clean_data_path))
    ap.add_argument("--out", default="models/tuning/best_params.json")
    ap.add_argument("--trials", type=int, default=30)
    ap.add_argument("--timeout", type=float, default=None, help="stop searching after this many seconds")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args(argv)
    configure_logging(s.log_level)

    partitions = make_partitions(read_clean(args.clean))
    result = tune(partitions, args.trials, args.timeout, args.seed)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result.best_params, indent=2), encoding="utf-8")
    out.with_suffix(".report.json").write_text(json.dumps({
        "trials": result.n_trials, "baseline_pr_auc": result.baseline_value, "best_pr_auc": result.best_value,
        "improvement": result.improvement, "worth_using": result.worth_using, "min_improvement": MIN_IMPROVEMENT,
    }, indent=2), encoding="utf-8")
    log.info("baseline %.4f -> best %.4f (%+.4f) after %d trials; worth using: %s",
             result.baseline_value, result.best_value, result.improvement, result.n_trials, result.worth_using)
    if not result.worth_using:
        log.info("The default parameters are as good as anything found; keep them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
