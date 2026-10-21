"""Measure the shipped rules and propose candidates. Usage: python ml/mine_rules.py [--clean ...] [--rules rules/rules.yaml]

Writes rules/candidates.yaml (never loaded by the engine) and docs/reports/rule_mining.md.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from rcm.config import get_settings
from rcm.data.dataset import make_partitions, read_clean
from rcm.data.file_checks import add_file_checks
from rcm.data.member_key import add_repeat_features
from rcm.logging import configure_logging, get_logger
from rcm.models.predict import Predictor
from rcm.models.registry import Registry, RegistryError
from rcm.rules.engine import RuleSet
from rcm.rules.mining import annotate_overlap, candidates_yaml, evaluate_rules, mine_candidates, render_report

log = get_logger("mine_rules")


def run(clean: pd.DataFrame, ruleset: RuleSet, target: str = "y_cut", predictor: Predictor | None = None) -> tuple[list[dict], list[dict]]:
    parts = make_partitions(clean)
    valid = add_repeat_features(add_file_checks(parts.valid))
    fit = pd.concat([parts.fit, parts.calib])
    candidates = mine_candidates(fit, parts.valid, target)
    if predictor is not None:  # how much of each candidate the trained model already alerts on
        candidates = annotate_overlap(candidates, parts.valid, predictor.alert_flags(parts.valid, predictor.predict_frame(parts.valid)), target)
    return evaluate_rules(ruleset, valid, target), candidates


def load_predictor(registry_dir: str, alias: str) -> Predictor | None:
    try:
        registry = Registry(registry_dir)
        return Predictor(registry.load("full", alias), registry.load("no_clinical", alias))
    except (RegistryError, FileNotFoundError):
        log.warning("no trained model under alias '%s': the report will not show the overlap with model alerts", alias)
        return None


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", default=str(s.clean_data_path))
    ap.add_argument("--rules", default="rules/rules.yaml")
    ap.add_argument("--candidates", default="rules/candidates.yaml")
    ap.add_argument("--report", default=str(s.reports_dir / "rule_mining.md"))
    ap.add_argument("--registry", default=str(s.registry_dir))
    ap.add_argument("--alias", default="production")
    ap.add_argument("--target", default="y_cut", choices=["y_cut", "y_rej"])
    args = ap.parse_args(argv)
    configure_logging(s.log_level)
    evaluated, candidates = run(read_clean(args.clean), RuleSet.from_yaml(args.rules), args.target, load_predictor(args.registry, args.alias))
    for path, text in ((args.candidates, candidates_yaml(candidates, args.target)), (args.report, render_report(evaluated, candidates, args.target))):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")
    log.info("wrote %s and %s (%d candidates)", args.candidates, args.report, len(candidates))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
