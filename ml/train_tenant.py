"""Train a hospital's own models and compare them with the general model on the hospital's latest months.

Usage:
    python ml/train_tenant.py --tenant doha-clinic --raw /secure/doha_history.csv [--promote] [--keep]
    python ml/train_tenant.py --tenant doha-clinic --clean data/tenants/doha-clinic/claims_clean.parquet

The labelled history (requests with the payers' answers, the same layout as the general export) is cleaned into
`data/tenants/<tenant>/` (deleted afterwards unless --keep: it holds patient-level fields), the full, no-clinical and
reason models are trained on it and registered under `candidate@<tenant>`, and both the candidate and the general
`production` model score the hospital's held-out months (the `valid` split). The report goes to
`<registry>/tenants/<tenant>/report-<version>.json`; with --promote the candidate serves the hospital only when it
passes the gate (rcm.models.tenant_models.judge). The owner can also promote or roll back from the console.
"""

from __future__ import annotations

import argparse
import gc
import json
import shutil
from pathlib import Path

from rcm.config import get_settings
from rcm.data.claims_parser import save_service_code_map
from rcm.data.dataset import clean_raw_file, make_partitions, read_clean
from rcm.features.spec import DEFAULT_GROUPS, NO_CLINICAL_GROUPS
from rcm.logging import configure_logging, get_logger
from rcm.models import metrics as M
from rcm.models.build import build_model
from rcm.models.predict import Predictor
from rcm.models.reason import MODEL_NAME as REASON_NAME
from rcm.models.reason import ReasonTrainingError, save_reason, train_reason
from rcm.models.reference import internal_payer_stats
from rcm.models.registry import Registry
from rcm.models.tenant_models import Gate, alias, new_report, promote, write_report
from rcm.models.thresholds import CostConfig

log = get_logger("train_tenant")
TRAINING_DROP = ("chief_complains", "icd_text")
SCORED = ("pr_auc", "roc_auc", "ece", "recall_at_p70", "lift_top_decile")


def _metrics(predictor: Predictor, frame) -> dict[str, float]:
    p = predictor.predict_frame(frame)["p_cut"].to_numpy()
    full = M.evaluate_binary(frame["y_cut"].to_numpy(), p)
    return {k: float(full[k]) for k in SCORED}


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tenant", required=True)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--raw", help="the hospital's labelled export (CSV / Excel), cleaned here")
    src.add_argument("--clean", help="an already cleaned parquet (with service_code_map.json beside it)")
    ap.add_argument("--registry", default=str(s.registry_dir))
    ap.add_argument("--costs", default="ml/configs/costs.yaml")
    ap.add_argument("--params", default=None, help="JSON file with LightGBM params (from tuning)")
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--general", default="production", help="the general model's alias to compare with")
    ap.add_argument("--promote", action="store_true", help="serve the candidate if it passes the gate")
    ap.add_argument("--keep", action="store_true", help="keep the cleaned history (patient-level) after training")
    ap.add_argument("--min-lines", type=int, default=Gate.min_lines)
    ap.add_argument("--min-gain", type=float, default=Gate.min_gain)
    args = ap.parse_args(argv)
    configure_logging(s.log_level)
    tenant = args.tenant.strip().lower()
    registry = Registry(args.registry)
    work = Path(s.data_dir) / "tenants" / tenant
    if args.raw:
        work.mkdir(parents=True, exist_ok=True)
        clean_path = work / "claims_clean.parquet"
        _, issues = clean_raw_file(args.raw, str(clean_path))
        save_service_code_map(issues.get("service_code_map", {}), str(clean_path.with_name("service_code_map.json")))
    else:
        clean_path = Path(args.clean)
    try:
        return _train(args, tenant, registry, clean_path)
    finally:
        if args.raw and not args.keep:
            shutil.rmtree(work, ignore_errors=True)  # the cleaned history holds patient-level fields
            log.info("removed the cleaned history of %s", tenant)


def _train(args, tenant: str, registry: Registry, clean_path: Path) -> int:
    clean = read_clean(str(clean_path), drop=TRAINING_DROP)
    partitions = make_partitions(clean)
    internal_stats = internal_payer_stats(clean)
    service_map = json.loads(clean_path.with_name("service_code_map.json").read_text())
    defect_months = sorted(clean.loc[clean["clinical_defect"], "event_month"].dropna().unique())
    del clean
    gc.collect()
    log.info("%s partitions: fit=%d calib=%d valid=%d", tenant, len(partitions.fit), len(partitions.calib), len(partitions.valid))
    cost = CostConfig.from_yaml(args.costs)
    params = json.loads(Path(args.params).read_text()) if args.params else {}
    seeds = tuple(range(42, 42 + args.seeds))
    latest = {m: registry.aliases(m).get("latest") for m in ("full", "no_clinical", REASON_NAME)}
    candidate: dict[str, str] = {}
    loaded = {}
    for name, groups in (("full", DEFAULT_GROUPS), ("no_clinical", NO_CLINICAL_GROUPS)):
        loaded[name] = build_model(name, partitions, groups, registry, cost, service_map, defect_months, params, seeds,
                                   internal_stats=internal_stats)
        registry.set_alias(name, loaded[name].version, alias(tenant, "candidate"))
        candidate[name] = loaded[name].version
        gc.collect()
    try:
        reason, reason_metrics = train_reason(partitions, None, seeds[:3], weight_power=0.5)
        candidate[REASON_NAME] = save_reason(registry, reason, reason_metrics)
        registry.set_alias(REASON_NAME, candidate[REASON_NAME], alias(tenant, "candidate"))
    except ReasonTrainingError as exc:
        log.warning("reason model skipped for %s: %s", tenant, exc)
    for model, version in latest.items():  # a hospital's model never becomes the general "latest"
        if version:
            registry.set_alias(model, version, "latest")

    valid = partitions.valid
    general = Predictor(registry.load("full", args.general), registry.load("no_clinical", args.general))
    gen_metrics = _metrics(general, valid)
    cand_metrics = _metrics(Predictor(loaded["full"], loaded["no_clinical"]), valid)
    report = new_report(tenant, candidate, {"full": general.full.version, "no_clinical": general.no_clinical.version},
                        int(len(valid)), cand_metrics, gen_metrics, Gate(min_lines=args.min_lines, min_gain=args.min_gain))
    path = write_report(registry, tenant, report)
    log.info("%s: candidate PR-AUC %.4f vs general %.4f on %d lines; gate %s %s; report %s", tenant,
             cand_metrics["pr_auc"], gen_metrics["pr_auc"], len(valid), "passed" if report["passed"] else "failed",
             report["reasons"], path)
    if args.promote and report["passed"]:
        promote(registry, tenant)
        log.info("%s now served by its own models (production@%s)", tenant, tenant)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
