"""Score the real valid and test_no_clinical months and write an evaluation report.

Usage: python ml/evaluate_holdout.py [--clean data/processed/claims_clean.parquet] [--alias production]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rcm.config import get_settings
from rcm.data.dataset import make_partitions, read_clean
from rcm.logging import configure_logging, get_logger
from rcm.models.evaluation import evaluate_partition, render_markdown, render_reason_section
from rcm.models.predict import Predictor
from rcm.models.reason import evaluate_reason, load_reason
from rcm.models.registry import Registry, RegistryError

log = get_logger("evaluate_holdout")


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", default=str(s.clean_data_path))
    ap.add_argument("--registry", default=str(s.registry_dir))
    ap.add_argument("--alias", default="production")
    ap.add_argument("--out", default=str(s.reports_dir / "holdout_report.md"))
    ap.add_argument("--boot", type=int, default=200)
    args = ap.parse_args(argv)
    configure_logging(s.log_level)

    registry = Registry(args.registry)
    predictor = Predictor(registry.load("full", args.alias), registry.load("no_clinical", args.alias))
    parts = make_partitions(read_clean(args.clean))
    results = {
        name: evaluate_partition(predictor, frame, fit=parts.fit, n_boot=args.boot)
        for name, frame in (("valid", parts.valid), ("test_no_clinical", parts.test_no_clinical))
    }
    try:
        reason = evaluate_reason(load_reason(registry, args.alias), parts.valid)
    except (RegistryError, FileNotFoundError):
        reason = None
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = render_markdown(results, predictor.full.version)
    if reason:
        text += render_reason_section(reason)
        results["reason_model"] = reason
    out.write_text(text, encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(results, indent=2, default=float), encoding="utf-8")
    log.info("wrote %s", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
