"""Threshold trade-off table for the no_clinical model (no retraining).

Usage: python ml/threshold_tradeoff.py [--model no_clinical] [--targets 0.65 0.70 0.75]
Writes docs/reports/threshold_tradeoff.md. Choose a target from the numbers; nothing here changes production.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from rcm.config import get_settings
from rcm.data.dataset import make_partitions, read_clean
from rcm.logging import configure_logging, get_logger
from rcm.models.predict import Predictor
from rcm.models.registry import Registry
from rcm.models.tradeoff import DEFAULT_TARGETS, Slice, render_tradeoff, tradeoff_table

log = get_logger("threshold_tradeoff")


def _slice(predictor: Predictor, frame, model: str) -> Slice:
    preds = predictor.predict_frame(frame)
    mask = (preds["model_used"] == model).to_numpy()
    return Slice(
        frame["y_cut"].to_numpy()[mask], preds["p_cut"].to_numpy()[mask],
        np.nan_to_num(frame["request_amount"].to_numpy(dtype=float)[mask]),
    )


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", default=str(s.clean_data_path))
    ap.add_argument("--registry", default=str(s.registry_dir))
    ap.add_argument("--alias", default="production")
    ap.add_argument("--model", default="no_clinical", choices=["full", "no_clinical"])
    ap.add_argument("--targets", type=float, nargs="+", default=list(DEFAULT_TARGETS))
    ap.add_argument("--out", default=str(s.reports_dir / "threshold_tradeoff.md"))
    args = ap.parse_args(argv)
    configure_logging(s.log_level)

    registry = Registry(args.registry)
    predictor = Predictor(registry.load("full", args.alias), registry.load("no_clinical", args.alias))
    loaded = predictor.no_clinical if args.model == "no_clinical" else predictor.full
    parts = make_partitions(read_clean(args.clean))
    calib = _slice(predictor, parts.calib, args.model)
    evaluation = {"valid": _slice(predictor, parts.valid, args.model), "test_no_clinical": _slice(predictor, parts.test_no_clinical, args.model)}
    rows = tradeoff_table(calib, evaluation, loaded.cost, tuple(args.targets))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_tradeoff(rows, args.model, loaded.cost), encoding="utf-8")
    log.info("wrote %s", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
