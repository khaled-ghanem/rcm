"""Build the synthetic claims world from the cleaned export, check it, save its folder and write it to a sandbox tenant.

    python ml/build_world.py                                   # 6000 claims, seed 7, tenant "sandbox"
    python ml/build_world.py --claims 20000 --seed 3 --no-db   # a bigger world, files only

The folder (data/world/<world_id>/) holds the whole world with its answer key; the tenant gets only what the recovery
agent may read. A world that fails a consistency check is not written anywhere except its validation report.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from rcm.config import get_settings
from rcm.config.settings import secret_value
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.logging import configure_logging, get_logger
from rcm.world import kb
from rcm.world.base import BasePopulation
from rcm.world.bundle import save_world
from rcm.world.checks import check_world
from rcm.world.report import build_report, render_markdown
from rcm.world.synthetic import WorldConfig, generate_world, post_billing

log = get_logger("build_world")


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--source", default=str(s.clean_data_path))
    ap.add_argument("--claims", type=int, default=WorldConfig.claims)
    ap.add_argument("--seed", type=int, default=WorldConfig.seed)
    ap.add_argument("--tenant", default="sandbox")
    ap.add_argument("--out", default=str(s.data_dir / "world"))
    ap.add_argument("--database-url", default=None, help="default: RCM_DATABASE_URL")
    ap.add_argument("--no-db", action="store_true", help="write the folder only")
    ap.add_argument("--hard", action="store_true",
                    help="hard mode: 30%% of justifications in clinician shorthand, 30%% of unreferenced approvals not on file")
    ap.add_argument("--post-billing", action="store_true",
                    help="the after-billing mix: more billing, approval-link, price and document defects, less medical "
                         "necessity (uncalibrated, docs/services/recovery.md, C1)")
    ap.add_argument("--report-copy", default=str(s.reports_dir / "world_validation.md"),
                    help="also copy the validation report here ('' for none)")
    args = ap.parse_args(argv)
    configure_logging(s.log_level)
    base = BasePopulation.from_parquet(args.source)
    log.info("base: %d requests, %d lines, payers %s", len(base.requests), len(base.lines), ", ".join(base.payers))
    hard = {"shorthand_share": 0.3, "pa_visible_share": 0.7} if args.hard else {}
    config = (post_billing(seed=args.seed, claims=args.claims, **hard) if args.post_billing
              else WorldConfig(seed=args.seed, claims=args.claims, **hard))
    world = generate_world(base, config)
    problems = check_world(world)
    report = build_report(world, base.real, problems)
    markdown = render_markdown(report)
    if problems:
        folder = Path(args.out) / world.world_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "validation.md").write_text(markdown, "utf-8")
        log.error("world %s failed %d consistency checks (see %s); nothing written", world.world_id, len(problems), folder)
        return 1
    written: dict = {}
    if not args.no_db:
        engine = make_engine(args.database_url or secret_value(s.database_url))
        create_schema(engine)
        sessions = make_session_factory(engine)
        kb.seed_official(sessions)
        written = kb.write_world(sessions, world, args.tenant)
    folder = save_world(world, Path(args.out), report, markdown, written)
    if args.report_copy:
        Path(args.report_copy).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report_copy).write_text(markdown, "utf-8")
    size = report["size"]
    log.info("world %s: %d claims, %d cases (%s), folder %s%s", world.world_id, size["claims"], size["cases"],
             size["cases_by_split"], folder, f", tenant {args.tenant}" if written else "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
