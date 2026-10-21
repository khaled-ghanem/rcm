"""Offline experiment: does a supervised text model (out-of-fold scores) help the cut model, especially for medical necessity?

Usage: python ml/experiment_text_supervised.py [--clean data/processed/claims_clean.parquet] [--boot 200]
Writes docs/reports/text_supervised_experiment.md. Nothing in production changes; add the two scores as features only if
the verdict says so (rules in `verdict`).
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd

from rcm.config import get_settings
from rcm.data.dataset import Partitions, make_partitions, read_clean
from rcm.logging import configure_logging, get_logger
from rcm.models import metrics as M
from rcm.models.pseudo_member import evaluate_feature_gain
from rcm.models.text_supervised import COLUMNS, peak_gb, text_scores

log = get_logger("text_supervised_experiment")
# Long text columns nothing here reads: left on disk, they are several GB on 1.8M lines.
TRAINING_DROP = ("chief_complains", "icd_text")  # same as ml/train_final.py: read separately, below
UNUSED_TEXT = ("reason_text", "remarks_norm", "rejection_reason_norm", "payer_text", "grade_text", "age_text")
MN_SUBSET = "mn_cuts"
MIN_MN_LINES = 200
MIN_MN_RECALL_GAIN = 0.02  # recall of medical-necessity cuts at the same operating point
MAX_PR_AUC_LOSS = 0.002  # the overall PR-AUC may not drop by more than this (lower end of the 95% interval)
MIN_PR_AUC_GAIN = 0.003


def verdict(gain: dict[str, Any]) -> str:
    low, delta = gain["pr_auc"]["ci95"][0], gain["pr_auc"]["delta"]
    mn = gain["subsets"].get(MN_SUBSET, {})
    mn_gain = mn.get("delta", float("nan"))
    if low > 0 and delta >= MIN_PR_AUC_GAIN:
        return "accept: add both text scores to the full model (overall PR-AUC gain)"
    if mn.get("n", 0) >= MIN_MN_LINES and mn_gain >= MIN_MN_RECALL_GAIN and low >= -MAX_PR_AUC_LOSS:
        return "accept: add both text scores to the full model (medical-necessity recall gain, overall PR-AUC not hurt)"
    if low > 0:
        return "statistically positive but too small to justify the extra model"
    return "reject: not shown to help on valid"


def standalone(extra, valid) -> dict[str, float]:
    """How good the text scores are alone (no other feature), on valid rows that have text."""
    scores = extra.reindex(valid.index)
    has = scores[COLUMNS["cut"]].notna().to_numpy()
    out = {"valid_rows_with_text": float(has.mean()), "base_rate_cut": float(valid["y_cut"].mean())}
    if has.any():
        y = valid["y_cut"].to_numpy()[has]
        out["pr_auc_cut_score_alone"] = float(M.pr_auc(y, scores[COLUMNS["cut"]].to_numpy()[has]))
        out["base_rate_cut_where_text"] = float(y.mean())
        mn = ((valid["y_cut"] == 1) & (valid["chi_family"] == "MN")).to_numpy()[has].astype(float)
        out["pr_auc_mn_score_on_mn"] = float(M.pr_auc(mn, scores[COLUMNS["mn"]].to_numpy()[has]))
        out["base_rate_mn"] = float(mn.mean())
    return out


def render(gain: dict[str, Any], alone: dict[str, float]) -> str:
    lo, hi = gain["pr_auc"]["ci95"]
    r = gain["recall_at_p70"]
    lines = [
        "# Supervised text model experiment\n",
        f"- valid lines with the text scores: {gain['valid_rows_with_feature']:.1%}",
        f"- PR-AUC {gain['pr_auc']['base']:.4f} -> {gain['pr_auc']['with_feature']:.4f} "
        f"(delta {gain['pr_auc']['delta']:+.4f}, 95% CI {lo:+.4f} to {hi:+.4f})",
        f"- recall at precision 0.7: {r['base']:.3f} -> {r['with_feature']:.3f} (delta {r['delta']:+.3f})",
    ]
    for name, entry in gain["subsets"].items():
        lines.append(f"- recall inside `{name}` (n={entry['n']:,}): {entry['recall_base']:.3f} -> "
                     f"{entry['recall_with_feature']:.3f} (delta {entry['delta']:+.3f})")
    lines += ["", "Text scores alone (no other feature):"]
    lines += [f"- {k}: {v:.4f}" for k, v in alone.items()]
    lines += ["", f"**Verdict: {verdict(gain)}**\n",
              "Scores of the fit rows are out-of-fold (time blocks, requests kept whole); calib and valid rows are scored by a "
              "model fitted on all fit rows. Rules: accept on overall PR-AUC gain >= "
              f"{MIN_PR_AUC_GAIN}, or on medical-necessity recall gain >= {MIN_MN_RECALL_GAIN} with the overall PR-AUC not "
              f"lower by more than {MAX_PR_AUC_LOSS}."]
    return "\n".join(lines)


TEXT_COLUMNS = ("icd_text", "chief_complains", "service_name", "clinical_defect", "event_dt", "request_key")
KEPT_FROM_PARTITIONS = ("y_cut", "chi_family", "event_dt", "request_key", "clinical_defect")


def load_text_partitions(path: str, parts: Partitions) -> Partitions:
    """The same rows as `parts`, but holding only what the text model reads.

    The main partitions are read WITHOUT the long text columns (as `make train` does), and the text columns are read on
    their own into a small frame: the two never sit in memory together, and nothing is dropped. Row order and index are
    the same in both reads, so rows match by index.
    """
    if str(path).lower().endswith(".parquet"):
        import pyarrow.parquet as pq

        text = pd.read_parquet(path, columns=[c for c in TEXT_COLUMNS if c in pq.read_schema(path).names])
    else:
        text = pd.read_csv(path, usecols=lambda c: c in TEXT_COLUMNS)

    def take(frame: pd.DataFrame) -> pd.DataFrame:
        part = text.loc[frame.index, [c for c in TEXT_COLUMNS if c in text and c not in KEPT_FROM_PARTITIONS]]
        return part.join(frame[[c for c in KEPT_FROM_PARTITIONS if c in frame]])

    return Partitions(fit=take(parts.fit), calib=take(parts.calib), valid=take(parts.valid), test_no_clinical=parts.test_no_clinical.iloc[0:0])


def _stage_prepare(clean: str, work: Path) -> None:
    """Child process 1: the text and labels of the partitions, written to disk. Its memory is returned when it exits."""
    parts = make_partitions(read_clean(clean, drop=(*UNUSED_TEXT, *TRAINING_DROP)))
    log.info("main partitions loaded, peak memory %.1f GB", peak_gb())
    text_parts = load_text_partitions(clean, parts)
    parts.valid[["y_cut", "chi_family"]].to_parquet(work / "valid_labels.parquet")
    for name in ("fit", "calib", "valid"):
        getattr(text_parts, name).to_parquet(work / f"text_{name}.parquet")
    log.info("text columns written, peak memory %.1f GB", peak_gb())


def _stage_scores(work: Path) -> None:
    """Child process 2: fit the text models and write the scores. Nothing else is in memory."""
    frames = {name: pd.read_parquet(work / f"text_{name}.parquet") for name in ("fit", "calib", "valid")}
    log.info("text columns read, peak memory %.1f GB; scoring text (out-of-fold on fit)", peak_gb())
    text_parts = Partitions(frames["fit"], frames["calib"], frames["valid"], frames["valid"].iloc[0:0])
    text_scores(text_parts).to_parquet(work / "scores.parquet")


def _run_stage(stage: str, clean: str, work: Path) -> None:
    """Run one stage in its own Python process, so the operating system takes all of its memory back when it ends."""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    root = Path(__file__).resolve().parents[1]
    subprocess.run(
        [sys.executable, "-m", "ml.experiment_text_supervised", "--stage", stage, "--clean", clean, "--work", str(work)],
        check=True, cwd=root, env=env,
    )


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", default=str(s.clean_data_path))
    ap.add_argument("--out", default=str(s.reports_dir / "text_supervised_experiment.md"))
    ap.add_argument("--boot", type=int, default=200)
    ap.add_argument("--stage", choices=["prepare", "scores"], help="internal: run one stage of the experiment")
    ap.add_argument("--work", help="internal: folder shared by the stages")
    args = ap.parse_args(argv)
    configure_logging(s.log_level)
    if args.stage == "prepare":
        _stage_prepare(args.clean, Path(args.work))
        return 0
    if args.stage == "scores":
        _stage_scores(Path(args.work))
        return 0
    with tempfile.TemporaryDirectory(prefix="text_supervised_") as folder:
        work = Path(folder)
        _run_stage("prepare", args.clean, work)
        _run_stage("scores", args.clean, work)
        extra = pd.read_parquet(work / "scores.parquet")
        valid_labels = pd.read_parquet(work / "valid_labels.parquet")
    parts = make_partitions(read_clean(args.clean, drop=(*UNUSED_TEXT, *TRAINING_DROP)))
    mn_mask = ((parts.valid["y_cut"] == 1) & (parts.valid["chi_family"] == "MN")).to_numpy()
    log.info("text scores ready, peak memory %.1f GB; training the comparison models", peak_gb())
    gain = evaluate_feature_gain(parts, extra, n_boot=args.boot, extra_subsets={MN_SUBSET: mn_mask})
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(gain, standalone(extra, valid_labels)), encoding="utf-8")
    log.info("wrote %s: %s", out, verdict(gain))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
