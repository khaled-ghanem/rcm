"""Train the full and no-clinical models on the cleaned data and register them.

Usage: python ml/train_final.py [--clean data/processed/claims_clean.parquet] [--registry models/registry]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from rcm.config import get_settings
from rcm.data.dataset import make_partitions, read_clean
from rcm.features.spec import DEFAULT_GROUPS, NO_CLINICAL_GROUPS
from rcm.logging import configure_logging, get_logger
from rcm.models.build import build_model
from rcm.models.registry import Registry
from rcm.models.thresholds import CostConfig

log = get_logger("train_final")


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", default=str(s.clean_data_path))
    ap.add_argument("--registry", default=str(s.registry_dir))
    ap.add_argument("--costs", default="ml/configs/costs.yaml")
    ap.add_argument("--params", default=None, help="JSON file with LightGBM params (from tuning)")
    ap.add_argument("--alias", default="production", help="alias to point at the new full and no-clinical versions")
    ap.add_argument("--seeds", type=int, default=5)
    args = ap.parse_args(argv)
    configure_logging(s.log_level)

    clean = read_clean(args.clean)
    partitions = make_partitions(clean)
    registry = Registry(args.registry)
    cost = CostConfig.from_yaml(args.costs)
    params = json.loads(Path(args.params).read_text()) if args.params else {}
    service_map = json.loads(Path(args.clean).with_name("service_code_map.json").read_text())
    defect_months = sorted(clean.loc[clean["clinical_defect"], "event_month"].dropna().unique())
    seeds = tuple(range(42, 42 + args.seeds))
    for name, groups in (("full", DEFAULT_GROUPS), ("no_clinical", NO_CLINICAL_GROUPS)):
        loaded = build_model(name, partitions, groups, registry, cost, service_map, defect_months, params, seeds)
        valid = loaded.metrics.get("valid", {}).get("cut", {})
        log.info("%s %s valid PR-AUC=%.4f ECE=%.4f", name, loaded.version, valid.get("pr_auc", float("nan")), valid.get("ece", float("nan")))
        registry.set_alias(name, loaded.version, args.alias)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
