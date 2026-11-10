"""A hospital's history uploads and the training of its own model (docs/services/prior_auth.md).

The hospital's admin, or Teriaq's owner on its behalf, uploads a labelled history (the same layout as the general
export: requests with the payers' answers). The file is checked (its columns), counted, and kept encrypted
(batch.storage) until the owner starts the training. Training runs `ml/train_tenant.py` in a child process (one at a
time, low priority), which cleans, trains, compares with the general model and writes the report; the file and its
decrypted copy are deleted whatever the outcome. The owner then promotes the candidate if it passed the gate.
"""

from __future__ import annotations

import csv
import io
import os
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from rcm.batch.storage import read_file, remove_file, write_file
from rcm.db.models import AuditLog, TrainingRun
from rcm.logging import get_logger
from rcm.models.registry import Registry
from rcm.models.tenant_models import latest_report

log = get_logger("training")

MAX_BYTES = 200 * 1024 * 1024
# a labelled history: the requests and the payers' answers (the cleaner needs the rest it finds)
REQUIRED = ("VisitDateTime", "CategoryName", "ServiceCode", "RequestAmount", "LastStatus")
SCRIPT = Path(__file__).resolve().parents[3] / "ml" / "train_tenant.py"
_busy = threading.Lock()


class UploadError(ValueError):
    pass


def _header_and_rows(name: str, content: bytes) -> tuple[list[str], int]:
    if name.lower().endswith(".csv"):
        text = content.decode("utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(text))
        header = next(reader, [])
        return [h.strip() for h in header], sum(1 for row in reader if any(cell.strip() for cell in row))
    from openpyxl import load_workbook

    sheet = load_workbook(io.BytesIO(content), read_only=True).worksheets[0]
    rows = sheet.iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows, ())]
    return header, sum(1 for row in rows if any(cell not in (None, "") for cell in row))


def save_upload(db: Session, data_dir: Path, tenant_id: str, filename: str, content: bytes,
                uploaded_by: str) -> TrainingRun:
    name = Path(filename or "history.csv").name
    if not name.lower().endswith((".csv", ".xlsx")):
        raise UploadError("The history is a CSV or an Excel (.xlsx) file.")
    if not content or len(content) > MAX_BYTES:
        raise UploadError("The file is empty or larger than 200 MB.")
    try:
        header, rows = _header_and_rows(name, content)
    except Exception as exc:  # a broken file: say so, never echo its content
        raise UploadError("The file could not be read.") from exc
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        raise UploadError(f"The history needs these columns: {', '.join(missing)}.")
    if rows < 100:
        raise UploadError("The history has fewer than 100 lines.")
    folder = Path(data_dir) / "tenants" / tenant_id / "history"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}{Path(name).suffix.lower()}"
    write_file(path, content)  # encrypted with RCM_DATA_KEY when set
    run = TrainingRun(tenant_id=tenant_id, uploaded_by=uploaded_by, filename=name[:255], file_key=str(path), rows=rows)
    db.add(run)
    db.flush()
    db.add(AuditLog(tenant_id=tenant_id, user_id=uploaded_by, action="history_uploaded", object_type="training_run",
                    object_id=str(run.id), detail={"rows": rows}))
    return run


def report_summary(report: dict | None) -> dict | None:
    """What the consoles show of a comparison: the gate's verdict and the headline numbers, no rows."""
    if not report:
        return None
    keys = ("pr_auc", "roc_auc", "ece", "lift_top_decile")
    return {"passed": bool(report.get("passed")), "reasons": report.get("reasons", []),
            "held_out_lines": report.get("held_out_lines"), "candidate": report.get("candidate", {}).get("full"),
            "candidate_metrics": {k: report.get("candidate_metrics", {}).get(k) for k in keys},
            "general_metrics": {k: report.get("general_metrics", {}).get(k) for k in keys}}


def run_payload(run: TrainingRun) -> dict:
    return {"id": run.id, "filename": run.filename, "rows": run.rows, "status": run.status,
            "uploaded_by": run.uploaded_by, "created_at": run.created_at, "started_at": run.started_at,
            "finished_at": run.finished_at, "error": run.error, "report": run.report}


def _train(tenant_id: str, raw: Path, registry: Path) -> int:
    nice = (lambda: os.nice(10)) if hasattr(os, "nice") else None
    done = subprocess.run([sys.executable, str(SCRIPT), "--tenant", tenant_id, "--raw", str(raw),
                           "--registry", str(registry)], cwd=SCRIPT.parents[1], preexec_fn=nice,  # noqa: PLW1509
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return done.returncode


def start(sessions: sessionmaker[Session], run_id: int, started_by: str, registry_dir: Path,
          trainer: Callable[[str, Path, Path], int] = _train, wait: bool = False) -> None:
    """Start training on an uploaded history (one at a time). Raises RuntimeError when one is already running."""
    if not _busy.acquire(blocking=False):
        raise RuntimeError("a training is already running")
    try:
        with sessions() as db:
            run = db.get(TrainingRun, run_id)
            if run is None or run.status != "uploaded" or not run.file_key:
                raise LookupError("no history waiting to be trained")
            run.status, run.started_at = "training", datetime.now(UTC)
            db.add(AuditLog(tenant_id=run.tenant_id, user_id=started_by, action="training_started",
                            object_type="training_run", object_id=str(run.id)))
            db.commit()
            tenant_id, encrypted = run.tenant_id, Path(run.file_key)
    except Exception:
        _busy.release()
        raise
    worker = threading.Thread(target=_work, args=(sessions, run_id, tenant_id, encrypted, Path(registry_dir), trainer),
                              daemon=True)
    worker.start()
    if wait:
        worker.join()


def _work(sessions, run_id: int, tenant_id: str, encrypted: Path, registry_dir: Path, trainer) -> None:
    plain = encrypted.with_name(f"plain-{encrypted.name}")
    status, error = "failed", None
    try:
        plain.write_bytes(read_file(encrypted))
        code = trainer(tenant_id, plain, registry_dir)
        status, error = ("done", None) if code == 0 else ("failed", f"the training stopped (exit {code})")
    except Exception as exc:  # the type only: a message could carry data
        error = f"the training failed ({type(exc).__name__})"
    finally:
        plain.unlink(missing_ok=True)
        remove_file(encrypted)  # the history is never kept after a training
        try:
            report = report_summary(latest_report(Registry(registry_dir), tenant_id)) if status == "done" else None
            with sessions() as db:
                run = db.get(TrainingRun, run_id)
                if run is not None:
                    run.status, run.error, run.report = status, error, report
                    run.finished_at, run.file_key = datetime.now(UTC), None
                    db.add(AuditLog(tenant_id=tenant_id, user_id="teriaq:training", action=f"training_{status}",
                                    object_type="training_run", object_id=str(run_id)))
                    db.commit()
        finally:
            _busy.release()
        log.info("training run %s for %s: %s", run_id, tenant_id, status)


def discard(db: Session, run: TrainingRun, by: str) -> None:
    """Delete an uploaded history that will not be trained."""
    if run.file_key:
        remove_file(Path(run.file_key))
    run.file_key, run.status, run.finished_at = None, "discarded", datetime.now(UTC)
    db.add(AuditLog(tenant_id=run.tenant_id, user_id=by, action="history_discarded", object_type="training_run",
                    object_id=str(run.id)))
