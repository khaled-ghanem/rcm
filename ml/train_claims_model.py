"""Train the decomposed claims-denial model on a synthetic world and report it.

    python ml/train_claims_model.py                 # newest standard world under data/world

Contexts are computed with the same tools the API uses (a temporary database holding the visible world), so training
and serving read the same facts. Train on every split except `test`; report on `test`. Writes
models/registry/claims/<version>/ and docs/reports/claims_model.md.
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from rcm.claims.context import HistoryStats, build_context
from rcm.claims.model import HEADS, frame, labels, train
from rcm.claims.scrubber import HIGH, scrub
from rcm.config import get_settings
from rcm.logging import configure_logging, get_logger
from rcm.recovery_agent.evaluation.harness import EVAL_TENANT, environment
from rcm.recovery_agent.tools import Toolbox
from rcm.world.bundle import load_world
from rcm.world.synthetic import split_of

log = get_logger("train_claims_model")


def build_frame(world, folder: Path) -> pd.DataFrame:
    sessions = environment(world, folder)
    tools = Toolbox(sessions, EVAL_TENANT)
    history = HistoryStats(tools)
    parts = []
    for claim in world.claims:
        case = tools.get_case(claim.claim_ref)
        contexts = build_context(tools, case, history=history)
        df = frame(contexts)
        problems = scrub(contexts)
        df["high_flag"] = [any(p.seq == c.seq and p.severity == HIGH for p in problems) for c in contexts]
        cut_head = [labels(i.decisions) for i in case.items]
        df["cut"] = [c for c, _h in cut_head]
        df["head"] = [h for _c, h in cut_head]
        df["split"] = split_of(world.world_id, claim.claim_ref)
        parts.append(df)
    sessions.kw["bind"].dispose()
    return pd.concat(parts, ignore_index=True)


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--world", default=None)
    ap.add_argument("--report", default=str(s.reports_dir / "claims_model.md"))
    args = ap.parse_args(argv)
    configure_logging(s.log_level)
    root = s.data_dir / "world"
    folder = Path(args.world) if args.world else sorted(
        (p for p in root.iterdir() if (p / "world.json.gz").exists() and not p.name.endswith("-hard")),
        key=lambda p: p.stat().st_mtime)[-1]
    world = load_world(folder)
    with tempfile.TemporaryDirectory(prefix="rcm-claims-") as tmp:
        df = build_frame(world, Path(tmp))
    test = (df["split"] == "test").to_numpy()
    model = train(df, ~test, test, {"world": world.world_id, "items": int(len(df))})
    path = model.save(s.registry_dir)
    flagged = df.loc[test, "high_flag"].to_numpy()
    cut = df.loc[test, "cut"].to_numpy()
    scrub_metrics = {"precision": round(float(cut[flagged].mean()), 4) if flagged.any() else None,
                     "recall": round(float(flagged[cut == 1].mean()), 4) if (cut == 1).any() else None,
                     "flagged_share": round(float(flagged.mean()), 4)}
    m = model.metrics
    lines = [f"# Claims denial model {model.version}", "",
             f"Trained on world `{world.world_id}` ({len(df)} items; test split {int(test.sum())} items, cut rate "
             f"{m['combined']['test_cut_rate']:.1%}). Heads see only mechanism columns (claims/context.py); P(cut) = 1 - "
             "product of (1 - head risk). Synthetic labels: these numbers show the architecture learns the mechanisms, "
             "not how well it will do on a client's claims; retrain on the client's answered claims.", "",
             "| head | columns | provenance | train denials | test denials | test ROC-AUC | test PR-AUC |",
             "|---|---|---|---|---|---|---|"]
    for name, x in m["heads"].items():
        lines.append(f"| {name} | {', '.join(HEADS[name]['columns'])} | {x['provenance']} | {x['train_positives']} | "
                     f"{x['test_positives']} | {x['test_auc']} | {x['test_pr_auc']} |")
    lines += ["", "| model | test ROC-AUC | test PR-AUC |", "|---|---|---|",
              f"| decomposed (heads combined) | {m['combined']['test_auc']} | {m['combined']['test_pr_auc']} |",
              f"| one model on every column | {m['single_model']['test_auc']} | {m['single_model']['test_pr_auc']} |", "",
              f"Scrubber high-severity flags on test: precision {scrub_metrics['precision']}, recall {scrub_metrics['recall']}, "
              f"{scrub_metrics['flagged_share']:.1%} of items flagged.", "",
              "Payer errors (a wrong denial of a clean claim) are random in the world, so no head can predict them; "
              "that is the ceiling the numbers stay under."]
    Path(args.report).write_text("\n".join(lines) + "\n", "utf-8")
    log.info("claims model %s saved to %s; combined test ROC-AUC %s; report %s", model.version, path,
             m["combined"]["test_auc"], args.report)
    np.seterr(all="ignore")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
