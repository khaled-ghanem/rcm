"""Each deployment's data as Control sees it: its backup copies, its restore drills and organization purges.

Control holds no clinical data: what reaches it is the last `RESULT {json}` line of an action of
scripts/server/teriaq-action, read here strictly (names of a fixed shape, integers, booleans, times) and refused whole
when anything else is in it. So a backup listing keeps names, sizes and times; a drill keeps its backup's name, ok or
not, its duration, and every table's row count in the copy and live; a purge receipt keeps counts per table.
The steps themselves go through rcm.control.server; `record` is called when one of these actions ends.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Depends, FastAPI, Request
from sqlalchemy import func, select

from rcm.control.models import (
    BackupListing,
    Organization,
    PurgeReceipt,
    RestoreDrill,
    ServerAction,
    ServiceSubscription,
)
from rcm.control.schemas import PurgeIn
from rcm.control.service import audit
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.identity import User, require_owner

DRILL_DAYS = 30
NAME = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class Unreadable(ValueError):
    """A result line that is missing or holds anything but names, counts and times."""


def _int(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise Unreadable("count")
    return value


def _name(value: Any) -> str:
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise Unreadable("name")
    return value


def result(output: str, kind: str) -> dict:
    """The action's last `RESULT {json}` line of the given kind."""
    lines = [line[len("RESULT "):] for line in output.splitlines() if line.startswith("RESULT ")]
    if not lines:
        raise Unreadable("missing")
    try:
        body = json.loads(lines[-1])
    except ValueError:
        raise Unreadable("json") from None
    if not isinstance(body, dict) or body.get("kind") != kind:
        raise Unreadable("kind")
    return body


def backups_of(body: dict) -> list[dict]:
    files = body.get("files")
    if not isinstance(files, list) or len(files) > 200:
        raise Unreadable("files")
    return [{"name": _name(f.get("name")), "bytes": _int(f.get("bytes")), "time": _int(f.get("time"))}
            for f in files if isinstance(f, dict)]


def drill_of(body: dict) -> dict:
    tables = body.get("tables")
    if not isinstance(tables, dict) or len(tables) > 400 or not isinstance(body.get("ok"), bool):
        raise Unreadable("tables")
    counts = {}
    for table, pair in tables.items():
        if not isinstance(pair, list) or len(pair) != 2:
            raise Unreadable("pair")
        counts[_name(table)] = [None if v is None else _int(v) for v in pair]
    integrity = body.get("integrity")
    return {"backup": _name(body.get("backup")), "ok": body["ok"], "seconds": _int(body.get("seconds")),
            "integrity": integrity[:40] if isinstance(integrity, str) else "",
            "missing": [_name(m) for m in body.get("missing") or []], "tables": counts}


def _day(value: Any) -> str:
    if not isinstance(value, str) or not DAY.fullmatch(value):
        raise Unreadable("day")
    return value


def purge_of(body: dict, tenant: str) -> dict:
    """A purge receipt from the deployment: counts per table, files, and the backups that still hold the tenant."""
    tables, files = body.get("tables"), body.get("files")
    if body.get("tenant") != tenant or body.get("dry_run") is not False or not isinstance(tables, dict) \
            or len(tables) > 400 or not isinstance(files, dict):
        raise Unreadable("receipt")
    backups, host = body.get("backups") or [], body.get("host_backups") or []
    if not isinstance(backups, list) or not isinstance(host, list) or len(backups) + len(host) > 400:
        raise Unreadable("backups")
    return {"tables": {_name(k): _int(v) for k, v in tables.items()}, "rows": _int(body.get("rows")),
            "files": {k: _int(files.get(k)) for k in ("found", "removed", "failed")},
            "backups": [{"name": _name(b.get("name")), "made": _day(b.get("made")), "ages_out": _day(b.get("ages_out"))}
                        for b in backups if isinstance(b, dict)],
            "host_backups": [{"name": _name(b.get("name")), "time": _int(b.get("time"))} for b in host if isinstance(b, dict)]}


def _purged(app: FastAPI, action_id: str, actor: str, output: str, status: str, at: datetime) -> None:
    with app.state.sessions.begin() as db:
        receipt = db.scalar(select(PurgeReceipt).where(PurgeReceipt.action_id == action_id))
        if receipt is None or receipt.status != "running":
            return
        try:
            found = purge_of(result(output, "purge"), receipt.tenant_id) if output else None
        except Unreadable:
            found = None
        receipt.completed_at = at
        if found is None or status != "success":
            receipt.status = "failed"
            audit(db, actor, "organization_purge_failed", receipt.id, {"deployment": receipt.deployment,
                  "tenant_id": receipt.tenant_id, "status": status, "receipt": found is not None})
            return
        for name, value in found.items():
            setattr(receipt, name, value)
        receipt.status = "done"
        audit(db, actor, "organization_purged", receipt.id, {
            "deployment": receipt.deployment, "tenant_id": receipt.tenant_id, "rows": found["rows"],
            "tables": len(found["tables"]), "files_removed": found["files"]["removed"],
            "files_failed": found["files"]["failed"], "backups_holding": len(found["backups"]) + len(found["host_backups"])})


def record(app: FastAPI, deployment: str, action: str, action_id: str, actor: str, output: str,
           status: str = "success") -> None:
    """Keep what a backups, backup, restore-drill or purge-org action found; an unreadable result is audited by its
    kind only."""
    at = datetime.now(UTC)
    if action == "purge-org":
        _purged(app, action_id, actor, output, status, at)
        return
    if not output:
        return
    try:
        if action in ("backups", "backup"):
            files = backups_of(result(output, "backups"))
            with app.state.sessions.begin() as db:
                row = db.get(BackupListing, deployment)
                if row is None:
                    db.add(BackupListing(deployment=deployment, files=files, listed_at=at))
                else:
                    row.files, row.listed_at = files, at
        elif action == "restore-drill":
            drill = drill_of(result(output, "restore_drill"))
            with app.state.sessions.begin() as db:
                db.add(RestoreDrill(deployment=deployment, action_id=action_id, at=at, requested_by=actor, **drill))
                audit(db, actor, "restore_drill_recorded", deployment,
                      {"deployment": deployment, "backup": drill["backup"], "ok": drill["ok"], "seconds": drill["seconds"]})
    except Unreadable as exc:
        with app.state.sessions.begin() as db:
            audit(db, actor, "server_result_unreadable", action_id, {"action": action, "deployment": deployment,
                                                                    "problem": str(exc)})


def _drill(row: RestoreDrill | None) -> dict | None:
    if row is None:
        return None
    return json_safe({"at": row.at, "backup": row.backup, "ok": row.ok, "seconds": row.seconds,
                      "integrity": row.integrity, "tables": len(row.tables), "missing": row.missing,
                      "rows": sum(v[0] or 0 for v in row.tables.values()),
                      "live_rows": sum(v[1] or 0 for v in row.tables.values())})


def overdue(db, at: datetime) -> dict[str, int | None]:
    """Each deployment Control acts on with no successful drill in 30 days: days since the last one (None: never).
    A deployment younger than 30 days in Control (its first action) is not yet due."""
    first = dict(db.execute(select(ServerAction.deployment, func.min(ServerAction.requested_at))
                            .group_by(ServerAction.deployment)).all())
    last_ok = dict(db.execute(select(RestoreDrill.deployment, func.max(RestoreDrill.at)).where(RestoreDrill.ok.is_(True))
                              .group_by(RestoreDrill.deployment)).all())
    due = {}
    for name, since in first.items():
        good = last_ok.get(name)
        reference = _aware(good) if good else _aware(since)
        if at - reference > timedelta(days=DRILL_DAYS):
            due[name] = (at - _aware(good)).days if good else None
    return due


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def receipt(row: PurgeReceipt) -> dict:
    return json_safe({c.name: getattr(row, c.name) for c in row.__table__.columns})


def register_data_routes(app: FastAPI) -> None:
    @app.post("/v1/control/server/purges", status_code=202)
    def purge_organization(body: PurgeIn, request: Request, user: User = Depends(require_owner)):
        """Purge one organization's data from one deployment: its name typed again and a reason; the receipt (counts
        only) is kept here once the deployment answers. Refused while the organization still subscribes to that
        service: the next entitlement pull would bring it back."""
        from rcm.control.server import actionable, send
        from rcm.control.slots import SLOTS

        with request.app.state.sessions() as db:
            if body.deployment not in actionable(db, request.app.state.settings):
                raise ApiError(422, "unknown_deployment", "No such deployment on the server")
            org = db.scalar(select(Organization).where(Organization.tenant_id == body.tenant_id))
            if org is None:
                raise ApiError(404, "not_found", "No organization with this tenant id in Control")
            if org.name.strip().casefold() != body.organization_name.strip().casefold():
                raise ApiError(422, "name_mismatch", "Type the organization's name exactly as Control shows it")
            if body.deployment in SLOTS and db.scalar(select(ServiceSubscription.id).where(
                    ServiceSubscription.organization_id == org.id, ServiceSubscription.service == body.deployment,
                    ServiceSubscription.status.in_(("trial", "active"))).limit(1)):
                raise ApiError(409, "subscription_active", "End the organization's subscription to this service first")
            org_id, org_name = org.id, org.name
        action = send(request.app, user.user_id, body.deployment, "purge-org", tenant=body.tenant_id)
        with request.app.state.sessions.begin() as db:
            row = PurgeReceipt(deployment=body.deployment, tenant_id=body.tenant_id, organization_id=org_id,
                               organization_name=org_name, reason=body.reason, action_id=action["id"],
                               requested_by=user.user_id)
            db.add(row)
            db.flush()
            audit(db, user.user_id, "organization_purge_requested", row.id, {
                "deployment": body.deployment, "tenant_id": body.tenant_id, "reason": body.reason})
            return receipt(row)

    @app.get("/v1/control/server/purges")
    def purge_receipts(request: Request, user: User = Depends(require_owner)):
        with request.app.state.sessions() as db:
            rows = db.scalars(select(PurgeReceipt).order_by(PurgeReceipt.requested_at.desc()).limit(100)).all()
            return {"receipts": [receipt(r) for r in rows]}

    @app.get("/v1/control/server/data")
    def deployment_data(request: Request, user: User = Depends(require_owner)):
        """Per deployment: its backup copies, its last drill and its last successful drill."""
        from rcm.control.server import actionable

        with request.app.state.sessions() as db:
            names = actionable(db, request.app.state.settings)
            out = []
            for name in names:
                listing = db.get(BackupListing, name)
                last = db.scalar(select(RestoreDrill).where(RestoreDrill.deployment == name)
                                 .order_by(RestoreDrill.at.desc()).limit(1))
                good = db.scalar(select(RestoreDrill).where(RestoreDrill.deployment == name, RestoreDrill.ok.is_(True))
                                 .order_by(RestoreDrill.at.desc()).limit(1))
                out.append({"name": name, "backups": listing.files if listing else None,
                            "listed_at": json_safe(listing.listed_at) if listing else None,
                            "last_drill": _drill(last), "last_ok_drill": _drill(good)})
            return {"deployments": out, "drill_days": DRILL_DAYS}
