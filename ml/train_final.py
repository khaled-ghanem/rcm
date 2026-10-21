"""Train the full and no-clinical models on the cleaned data and register them.

Usage: python ml/train_final.py [--clean data/processed/claims_clean.parquet] [--registry models/registry]
"""

from __future__ import annotations

import argparse
import gc
import json
from pathlib import Path

from rcm.config import get_settings
from rcm.data.dataset import make_partitions, read_clean
from rcm.features.spec import DEFAULT_GROUPS, NO_CLINICAL_GROUPS
from rcm.logging import configure_logging, get_logger
from rcm.models.build import build_model
from rcm.models.reason import MODEL_NAME as REASON_NAME
from rcm.models.reason import ReasonTrainingError, save_reason, train_reason
from rcm.models.reference import internal_payer_stats
from rcm.models.registry import Registry
from rcm.models.thresholds import CostConfig

log = get_logger("train_final")
TRAINING_DROP = ("chief_complains", "icd_text")


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", default=str(s.clean_data_path))
    ap.add_argument("--registry", default=str(s.registry_dir))
    ap.add_argument("--costs", default="ml/configs/costs.yaml")
    ap.add_argument("--params", default=None, help="JSON file with LightGBM params (from tuning)")
    ap.add_argument("--alias", default="production", help="alias to point at the new full and no-clinical versions")
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--reason-weight-power", type=float, default=0.5,
                    help="class weighting of the reason model: 0 none, 0.5 square-root balanced (see ml/experiment_reason_weights.py)")
    args = ap.parse_args(argv)
    configure_logging(s.log_level)
    log.info("loading %s", args.clean)

    clean = read_clean(args.clean, drop=TRAINING_DROP)  # raw complaint/diagnosis text is not a default model input
    partitions = make_partitions(clean)
    internal_stats = internal_payer_stats(clean)  # internal payers never reach the partitions
    log.info("internal payers: %s", {k: f"{v['approval_rate']:.1%} of {v['n']:,}" for k, v in internal_stats.items()})
    registry = Registry(args.registry)
    cost = CostConfig.from_yaml(args.costs)
    params = json.loads(Path(args.params).read_text()) if args.params else {}
    service_map = json.loads(Path(args.clean).with_name("service_code_map.json").read_text())
    defect_months = sorted(clean.loc[clean["clinical_defect"], "event_month"].dropna().unique())
    seeds = tuple(range(42, 42 + args.seeds))
    del clean  # the partitions hold what training needs; on 1.8M lines the full frame is several GB of text
    gc.collect()
    log.info("partitions ready: fit=%d calib=%d valid=%d", len(partitions.fit), len(partitions.calib), len(partitions.valid))
    for name, groups in (("full", DEFAULT_GROUPS), ("no_clinical", NO_CLINICAL_GROUPS)):
        loaded = build_model(
            name, partitions, groups, registry, cost, service_map, defect_months, params, seeds, internal_stats=internal_stats
        )
        valid = loaded.metrics.get("valid", {}).get("cut", {})
        log.info("%s %s valid PR-AUC=%.4f ECE=%.4f", name, loaded.version, valid.get("pr_auc", float("nan")), valid.get("ece", float("nan")))
        registry.set_alias(name, loaded.version, args.alias)
        gc.collect()
    try:
        reason, reason_metrics = train_reason(partitions, None, seeds[:3], weight_power=args.reason_weight_power)
        version = save_reason(registry, reason, reason_metrics)
        registry.set_alias(REASON_NAME, version, args.alias)
        log.info("reason %s accuracy=%.3f (majority %.3f) macro-F1=%.3f on %d cut lines", version,
                 reason_metrics.get("accuracy", float("nan")), reason_metrics.get("majority_accuracy", float("nan")),
                 reason_metrics.get("macro_f1", float("nan")), reason_metrics.get("n", 0))
    except ReasonTrainingError as exc:
        log.warning("reason model skipped: %s", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
