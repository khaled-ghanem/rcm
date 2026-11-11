"""Alert conditions recover automatically; acknowledging an alert does not declare the system healthy."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update

from rcm.config.settings import SERVICE_PROFILES
from rcm.control.models import Alert, Customer, Deployment, EntitlementPull, Invoice, Notification
from rcm.db.models import PlatformSetting
from rcm.platform.metering.service import utc
from rcm.platform.sql import insert_for


def evaluate(db, at: datetime | None = None) -> None:
    # Serialize evaluation across the worker and concurrent dashboard requests.
    db.execute(insert_for(db, PlatformSetting).values(key="control_alert_evaluation", value={}, updated_by="system").on_conflict_do_nothing())
    db.execute(update(PlatformSetting).where(PlatformSetting.key == "control_alert_evaluation").values(value=PlatformSetting.value))
    at = at or datetime.now(UTC)
    wanted: dict[str, tuple[str | None, str, str, dict]] = {}

    def add(node: str | None, code: str, severity: str, detail: dict, subject: str = "") -> None:
        wanted[f"{node or 'finance'}:{code}:{subject}"] = (node, code, severity, detail)

    for node in db.scalars(select(Deployment).where(Deployment.enabled.is_(True))):
        age = (at - utc(node.last_seen or node.created_at)).total_seconds()
        if age > 300:
            add(node.id, "heartbeat_missing", "critical" if age > 900 else "warning", {"age_seconds": int(age)})
        data = node.snapshot or {}
        host, database, backup = data.get("host", {}), data.get("database", {}), data.get("backup", {})
        if data and not data.get("api_ready"):
            add(node.id, "api_unavailable", "critical", {})
        for metric, warning, critical in (("disk_percent", 85, 95), ("memory_percent", 90, 97)):
            value = host.get(metric)
            if value is not None and value >= warning:
                add(node.id, metric, "critical" if value >= critical else "warning", {"percent": value})
        if database and not database.get("reachable"):
            add(node.id, "database_unavailable", "critical", {})
        if node.environment == "production" and data:
            last = backup.get("last_success")
            hours = (at - datetime.fromisoformat(last)).total_seconds() / 3600 if last else None
            if hours is None or hours > 26:
                add(node.id, "backup_overdue", "critical" if hours is None or hours > 48 else "warning",
                    {"age_hours": None if hours is None else round(hours, 1)})
            if backup.get("state") == "failed":
                add(node.id, "backup_failed", "critical", {})
            if backup.get("replica_copies", 0) == 0:
                add(node.id, "backup_replica_missing", "warning", {})
            restored = backup.get("last_restore_verified")
            if not restored or (at - datetime.fromisoformat(restored)).days > 30:
                add(node.id, "restore_unverified", "warning", {})
        # A single-service deployment pulls its entitlements every minute. The demo pulls its demo keys the same way
        # once it has been switched to Control's keys (its first pull): from then on a silent demo is told, because a
        # key revoked here only stops working there when the pull arrives.
        pull = db.get(EntitlementPull, node.id)
        demo = node.product == "suite" and node.environment == "demo" and pull is not None
        if node.product in SERVICE_PROFILES or demo:
            silent = (at - utc(pull.pulled_at if pull else node.created_at)).total_seconds()
            if silent > 300:
                add(node.id, "entitlements_not_pulled", "critical" if silent > 3600 else "warning",
                    {"age_seconds": int(silent)})
        requests, errors = data.get("requests", 0), data.get("errors", 0)
        if requests >= 20 and errors / requests >= .05:
            add(node.id, "api_error_rate", "critical", {"requests": requests, "errors": errors})
        if data.get("stale_reservations", 0) > 0:
            add(node.id, "stale_reservations", "warning", {"count": data["stale_reservations"]})
    for customer in db.scalars(select(Customer)):
        if customer.privacy.get("overdue", 0):
            add(customer.deployment_id, "privacy_overdue", "warning", {"count": customer.privacy["overdue"]}, customer.id)
        for usage in customer.usage.get("services", []):
            if (usage.get("period") or customer.usage.get("period")) != at.strftime("%Y-%m"):
                continue
            limit = usage.get("monthly_limit")
            used = usage.get("used", 0) + usage.get("reserved", 0)
            subject = customer.id + ":" + usage["service"]
            if limit is None:
                continue
            if used > limit:  # past the plan: still served up to 105%, the overage is billed (decision 2026-11-10)
                add(customer.deployment_id, "monthly_overage", "critical" if used * 100 > limit * 105 else "warning",
                    {"service": usage["service"], "used": used, "limit": limit,
                     "overage": max(usage.get("overage", 0), used - limit)}, subject)
            elif limit > 0 and used >= limit * .8:
                add(customer.deployment_id, "api_quota", "warning", {"service": usage["service"], "used": used,
                                                                    "limit": limit}, subject)
    # a deployment on the main server with no successful restore drill in 30 days (rcm.control.data)
    from rcm.control.data import overdue

    for name, days in overdue(db, at).items():
        add(None, "restore_drill_overdue", "warning", {"deployment": name, "days": days}, name)
    for invoice in db.scalars(select(Invoice).where(Invoice.state == "issued", Invoice.due_on < at.date(),
                                                   Invoice.collected_minor < Invoice.amount_minor)):
        add(None, "invoice_overdue", "warning", {"invoice_id": invoice.id,
            "outstanding_minor": invoice.amount_minor - invoice.collected_minor}, invoice.id)
    existing = {row.fingerprint: row for row in db.scalars(select(Alert))}
    for fingerprint, (node, code, severity, detail) in wanted.items():
        row = existing.get(fingerprint)
        changed = row is None or row.state == "resolved" or row.severity != severity
        if row is None:
            row = Alert(fingerprint=fingerprint, deployment_id=node, code=code, severity=severity, first_seen=at)
            db.add(row)
        if row.state == "resolved":
            row.acknowledged_by, row.acknowledged_at = None, None
        row.state, row.severity, row.last_seen, row.detail, row.resolved_at = "open", severity, at, detail, None
        if changed:
            db.add(Notification(fingerprint=fingerprint, payload={"code": code, "severity": severity,
                                "deployment_id": node, "state": "open", "occurred_at": at.isoformat()}, next_attempt=at))
    for fingerprint, row in existing.items():
        if fingerprint not in wanted and row.state != "resolved":
            row.state, row.resolved_at = "resolved", at
            db.add(Notification(fingerprint=fingerprint, payload={"code": row.code, "severity": row.severity,
                                "deployment_id": row.deployment_id, "state": "resolved", "occurred_at": at.isoformat()},
                                next_attempt=at))
