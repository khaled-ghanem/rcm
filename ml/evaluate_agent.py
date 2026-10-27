"""Measure recovery agents on a synthetic world against the simulated payer, and apply the release gate.

    python ml/evaluate_agent.py                       # newest standard + hard worlds, test split, vs the baselines
    python ml/evaluate_agent.py --split dev --limit 200

Writes docs/reports/agent_evaluation.md (and .json). Iterate on `dev`; decide on `test`; open `sealed` rarely.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

from rcm.config import get_settings
from rcm.logging import configure_logging, get_logger
from rcm.recovery_agent.agent import PlaybookAgent
from rcm.recovery_agent.evaluation.baselines import AppealAllAgent, NoActionAgent
from rcm.recovery_agent.evaluation.harness import EvalConfig, run_evaluation
from rcm.recovery_agent.evaluation.metrics import gate, render, summarize
from rcm.recovery_agent.factory import agent_factory, model_clients
from rcm.world.bundle import load_world

log = get_logger("evaluate_agent")
AGENTS = {"playbook": PlaybookAgent, "appeal-all": AppealAllAgent, "no-action": NoActionAgent}
# "hybrid" (playbook + language model) is added in main() when a model is usable (the local Qwen, or a named provider)


def newest_worlds(root: Path) -> list[Path]:
    """The newest standard world and the newest hard world under `root`."""
    folders = sorted((p for p in root.iterdir() if (p / "world.json.gz").exists()), key=lambda p: p.stat().st_mtime)
    if not folders:
        raise SystemExit(f"no world under {root}; run `make world` first")
    standard = [p for p in folders if not p.name.endswith("-hard")]
    hard = [p for p in folders if p.name.endswith("-hard")]
    return [x[-1] for x in (standard, hard) if x]


def evaluate(folder: Path, split: str, agents: list[str], config: EvalConfig) -> dict[str, dict]:
    world = load_world(folder)
    out = {}
    for name in agents:
        out[name] = summarize(world, run_evaluation(world, AGENTS[name], config))
        m = out[name]["money"]
        log.info("%s %s: recovered %.0f of %.0f recoverable SAR (%.1f%%), invented %d", folder.name, name, m["recovered"],
                 m["recoverable"], 100 * (m["recovery_rate"] or 0), out[name]["safety"]["invented_statements"])
    return out


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--world", default=None, help="one world folder (default: the newest standard and hard worlds)")
    ap.add_argument("--split", default="test", choices=["dev", "test", "sealed", "all"])
    ap.add_argument("--agents", default="playbook,appeal-all,no-action")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--no-staff", action="store_true", help="nobody completes the agent's tasks between rounds")
    ap.add_argument("--out", default=str(s.reports_dir / "agent_evaluation.md"))
    args = ap.parse_args(argv)
    configure_logging(s.log_level)
    folders = [Path(args.world)] if args.world else newest_worlds(s.data_dir / "world")
    if "hybrid" in args.agents.split(","):
        reader, _writer = model_clients(s)
        if reader is None:
            raise SystemExit("the hybrid agent needs a language model: the local GGUF (RCM_LLM_GGUF_PATH), a model server, or a provider key")
        AGENTS["hybrid"] = agent_factory(s)
    split = None if args.split == "all" else args.split
    config = EvalConfig(split=split, max_rounds=args.rounds, limit=args.limit, staff=not args.no_staff)
    agents = args.agents.split(",")
    lines = [f"# Recovery agent evaluation (split {args.split})", "",
             f"Every case of the split is handled for up to {args.rounds} rounds against the simulated payer "
             "(`rcm/recovery_agent/evaluation/payer.py`), which refuses a first complete appeal with some probability, so "
             "persistence and escalation count. "
             + ("Nobody completes the agent's tasks. " if args.no_staff else
                f"Between rounds the hospital team completes {config.staff_completion:.0%} of the agent's tasks (portal "
                "lookups for approvals, contract uploads, clinician addenda that restate what the record already holds). ")
             + "The baseline column is the old way: one generic appeal for every denial.", "",
             "The standard world has clean records; the hard world writes 30% of justifications in clinician shorthand "
             "and leaves 30% of unreferenced approvals out of the hospital system. Both are synthetic: the playbooks know "
             "the denial mechanisms they were built for, so these numbers are an upper bound for real data and a "
             "regression test, not a forecast.", ""]
    report: dict = {}
    for folder in folders:
        summaries = evaluate(folder, args.split, agents, config)
        if "playbook" in agents and not args.no_staff:
            alone = evaluate(folder, args.split, ["playbook"], replace(config, staff=False))["playbook"]
            alone["agent"] = "playbook-v1 (agent alone, no staff)"
            summaries["playbook-alone"] = alone
        report[folder.name] = summaries
        baseline = summaries.get("appeal-all") or summaries.get("no-action")
        lines += [f"# World {folder.name}", ""]
        for summary in summaries.values():
            lines.append(render(summary, baseline if baseline is not summary else None))
        if "playbook" in summaries and baseline is not None:
            ok, reasons = gate(summaries["playbook"], baseline)
            lines += ["### Release gate", "", "PASS" if ok else "FAIL: " + "; ".join(reasons), ""]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(lines), "utf-8")
    Path(args.out).with_suffix(".json").write_text(json.dumps(report, indent=1, default=str), "utf-8")
    log.info("wrote %s", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
