"""Put the demo back to its first state (docs/OPERATIONS.md, "Stacks"): run nightly on the demo server.

    python ml/reset_demo.py [--tenant sandbox] [--claims 3000] [--keep-visits]

1. what visitors did in the demo tenant goes: files and their results, recovery packages, dictations, worklist
   marks, scored lines, the member history (the demo keys stay, so a prospect keeps access until the key expires);
2. a fresh synthetic export is made (ml/make_demo_export.py: no real hospital's rows), cleaned, and the claims world
   is built from it into the demo tenant (ml/build_world.py);
3. the two-stage intake's test cases (rcm.recovery_agent.evaluation.bench) are written beside the world, dated from
   today, so Denial Recovery always shows every bucket and has sample papers to read;
4. with --api (the demo's own API, which already holds the models), two sample files are sent the way a hospital
   sends them, so every service has something to show: the last 45 days as a requests file to check (the upload
   blanks the payers' answers) and the last six months as a payer answers file (the insights).

Refuses a tenant that holds uploaded (real) data: only a synthetic tenant is ever reset.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, select

from rcm.config.settings import secret_value

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ml.build_world import main as build_world  # noqa: E402
from ml.make_demo_export import main as make_export  # noqa: E402
from rcm.batch.storage import remove_file  # noqa: E402
from rcm.config import get_settings  # noqa: E402
from rcm.data.clean_cli import main as clean  # noqa: E402
from rcm.db.dictation_models import ClinicalDictationEncounter  # noqa: E402
from rcm.db.models import Batch, MemberEvent, ScoredLine, WorklistMark  # noqa: E402
from rcm.db.session import create_schema, make_engine, make_session_factory  # noqa: E402
from rcm.db.world_models import ORIGIN_UPLOADED, RecoveryPackage  # noqa: E402
from rcm.logging import configure_logging, get_logger  # noqa: E402
from rcm.platform.identity import create_token  # noqa: E402
from rcm.platform.sandbox import origins  # noqa: E402
from rcm.recovery_agent.evaluation.bench import write_bench  # noqa: E402

log = get_logger("reset_demo")


def clear_visits(sessions, tenant: str, batches_dir: Path) -> dict[str, int]:
    counts = {}
    with sessions() as db:
        if ORIGIN_UPLOADED in origins(db, tenant):
            raise SystemExit(f"{tenant} holds uploaded data: only a synthetic demo tenant is reset")
        for batch_id in db.scalars(select(Batch.id).where(Batch.tenant_id == tenant)).all():
            for suffix in ("_result.xlsx", "_summary.json", "_lines.parquet", "_outcomes.parquet", "_outcomes_summary.json"):
                with contextlib.suppress(Exception):  # a file already gone is fine
                    remove_file(batches_dir / f"{batch_id}{suffix}")
        for model in (WorklistMark, ScoredLine, MemberEvent, RecoveryPackage, ClinicalDictationEncounter, Batch):
            counts[model.__tablename__] = db.execute(delete(model).where(model.tenant_id == tenant)).rowcount or 0
        db.commit()
    return counts


REQUEST_DAYS, ANSWER_DAYS = 45, 183
REQUESTS_NAME, ANSWERS_NAME = "Demo requests to check (synthetic).csv", "Demo payer answers (synthetic).csv"


def sample_files(export: Path, today: datetime) -> tuple[bytes, bytes]:
    """(requests, answers) as CSV: the export's last 45 days and last six months, by visit date."""
    with export.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    header, body = rows[0], rows[1:]
    visit = header.index("VisitDateTime")

    def since(days: int) -> bytes:
        start = today - timedelta(days=days)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(header)
        writer.writerows(r for r in body if datetime.strptime(r[visit], "%m/%d/%Y %I:%M:%S %p") >= start)
        return out.getvalue().encode("utf-8")

    return since(REQUEST_DAYS), since(ANSWER_DAYS)


def send_files(api: str, secret: str, tenant: str, export: Path, wait_seconds: int = 600) -> list[str]:
    """Post the two sample files to the demo's API as a demo operator; the API scores them in the background."""
    import httpx

    deadline = time.monotonic() + wait_seconds
    while True:  # at the demo's start the API may still be loading its models
        try:
            if httpx.get(f"{api}/readyz", timeout=5).status_code == 200:
                break
        except httpx.HTTPError:
            pass
        if time.monotonic() > deadline:
            raise SystemExit("the demo API did not become ready")
        time.sleep(5)
    headers = {"Authorization": "Bearer " + create_token(secret, "demo-reset", tenant, "operator", minutes=30)}
    requests_csv, answers_csv = sample_files(export, datetime.now())
    made = []
    for name, content, kind in ((REQUESTS_NAME, requests_csv, "audit"), (ANSWERS_NAME, answers_csv, "adjudicated")):
        res = httpx.post(f"{api}/v1/batches", params={"kind": kind, "lang": "en"}, headers=headers,
                         files={"file": (name, content, "text/csv")}, timeout=120)
        res.raise_for_status()
        made.append(res.json()["batch_id"])
    return made


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tenant", default="sandbox")
    ap.add_argument("--claims", type=int, default=3000)
    ap.add_argument("--requests", type=int, default=12000)
    ap.add_argument("--keep-visits", action="store_true")
    ap.add_argument("--api", default=None, help="the demo API's address (e.g. http://api:8000): send the sample files")
    args = ap.parse_args(argv)
    s = get_settings()
    configure_logging(s.log_level)
    engine = make_engine(secret_value(s.database_url))
    create_schema(engine)
    sessions = make_session_factory(engine)
    if not args.keep_visits:
        log.info("cleared: %s", clear_visits(sessions, args.tenant, Path(s.data_dir) / "batches"))
    work = Path(s.data_dir) / "demo"
    export, cleaned = work / "demo_export.csv", work / "demo_clean.parquet"
    make_export(["--requests", str(args.requests), "--out", str(export)])
    clean(["--raw", str(export), "--out", str(cleaned)])
    code = build_world(["--source", str(cleaned), "--tenant", args.tenant, "--claims", str(args.claims),
                        "--out", str(work / "world"), "--report-copy", str(work / "world_validation.md")])
    if code == 0:
        log.info("test cases written: %s", write_bench(sessions, args.tenant))
    if code == 0 and args.api:
        log.info("sample files sent: %s", send_files(args.api.rstrip("/"), secret_value(s.jwt_secret), args.tenant, export))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
