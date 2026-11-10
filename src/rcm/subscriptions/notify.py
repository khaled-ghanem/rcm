"""Reminders before and after a subscription ends: 30, 14, 7 and 1 days before, when the grace days start, and when
it has expired. Each goes once per subscription end date (`subscription_notices`), to the tenant's admins who have an
e-mail address and to Teriaq's owner (RCM_OWNER_EMAIL), in English and Arabic.

    python -m rcm.subscriptions.notify [--today 2026-11-01] [--dry-run]     # daily (cron or the platform's timer)

A missed day does not lose a reminder: the one for the window the date falls in goes out on the next run. Mail goes
through Amazon SES when RCM_MAIL_FROM is set (the instance role needs ses:SendEmail), else it is only logged (counts,
never addresses).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.config.settings import secret_value
from rcm.db.models import Subscription, SubscriptionNotice, Tenant, UserAccount
from rcm.logging import configure_logging, get_logger
from rcm.subscriptions.access import state_of

log = get_logger("rcm.subscriptions")

BEFORE = (1, 7, 14, 30)  # days before the end date, smallest first
NAMES = {
    "recovery": ("Denial Recovery", "استرداد المرفوضات"),
    "prior_auth": ("Prior Authorization Check", "فحص الموافقات المسبقة"),
    "claims": ("Claim Check", "فحص المطالبات"),
    "documentation": ("Clinical Documentation & Coding", "التوثيق والترميز الطبي"),
    "insights": ("Denial Insights", "تحليلات الرفض"),
}


@dataclass(frozen=True)
class Notice:
    tenant_id: str
    tenant_name: str
    service: str
    kind: str
    ends_on: date
    days_left: int


def due_kind(days_left: int, state: str) -> str | None:
    """Which reminder the date falls in: d30 for 15-30 days left, d14 for 8-14, d7 for 2-7, d1 for the last day."""
    if state == "grace":
        return "grace"
    if state == "expired":
        return "expired"
    if state not in ("active", "trial") or days_left > BEFORE[-1]:
        return None
    for limit in BEFORE:
        if days_left <= limit:
            return f"d{limit}"
    return None


def due_notices(db: Session, today: date) -> list[Notice]:
    sent = {(n.tenant_id, n.service, n.kind, n.ends_on) for n in db.scalars(select(SubscriptionNotice)).all()}
    names = {t.id: t.name for t in db.scalars(select(Tenant)).all()}
    out = []
    for row in db.scalars(select(Subscription).order_by(Subscription.tenant_id, Subscription.service)).all():
        access = state_of(row, today)
        kind = due_kind((row.ends_on - today).days, access.state)
        if kind and (row.tenant_id, row.service, kind, row.ends_on) not in sent:
            out.append(Notice(row.tenant_id, names.get(row.tenant_id, row.tenant_id), row.service, kind, row.ends_on,
                              (row.ends_on - today).days))
    return out


def message(n: Notice, contact: str, app_url: str) -> tuple[str, str]:
    """The subject and the text of a reminder, English then Arabic."""
    en, ar = NAMES.get(n.service, (n.service, n.service))
    day = n.ends_on.isoformat()
    if n.kind == "grace":
        subject = f"Teriaq: {en} has ended, read-only until renewal | ترياق: انتهى اشتراك {ar}"
        what_en = (f"The subscription to {en} for {n.tenant_name} ended on {day}. For the grace days you can still view "
                   "and export your work, but not change anything.")
        what_ar = (f"انتهى اشتراك {n.tenant_name} في خدمة {ar} في {day}. خلال أيام السماح يمكنكم عرض العمل وتصديره، "
                   "دون إجراء أي تغيير.")
    elif n.kind == "expired":
        subject = f"Teriaq: {en} is now closed | ترياق: أُغلقت خدمة {ar}"
        what_en = f"The grace days for {en} at {n.tenant_name} are over; the service is closed until it is renewed."
        what_ar = f"انتهت أيام السماح لخدمة {ar} لدى {n.tenant_name}، وأُغلقت الخدمة حتى التجديد."
    else:
        subject = f"Teriaq: {en} ends in {n.days_left} days | ترياق: اشتراك {ar} ينتهي في {day}"
        what_en = f"The subscription to {en} for {n.tenant_name} ends on {day} ({n.days_left} days left)."
        what_ar = f"ينتهي اشتراك {n.tenant_name} في خدمة {ar} في {day} (الأيام المتبقية: {n.days_left})."
    renew_en = f"To renew, reply to this message or write to {contact}." if contact else "To renew, contact Teriaq."
    renew_ar = f"للتجديد، ردّوا على هذه الرسالة أو راسلونا على {contact}." if contact else "للتجديد، تواصلوا مع ترياق."
    link = f"\n{app_url}\n" if app_url else "\n"
    return subject, f"{what_en}\n{renew_en}{link}\n{what_ar}\n{renew_ar}{link}"


class LogMailer:
    """No mail service configured: say that a reminder would have gone (counts only)."""

    def send(self, to: list[str], subject: str, text: str) -> None:
        log.info("reminder not mailed (no RCM_MAIL_FROM): %d recipients", len(to))


class SesMailer:
    def __init__(self, sender: str, region: str | None) -> None:
        import boto3

        self.sender, self.client = sender, boto3.client("sesv2", region_name=region or None)

    def send(self, to: list[str], subject: str, text: str) -> None:
        self.client.send_email(FromEmailAddress=self.sender, Destination={"ToAddresses": to},
                               Content={"Simple": {"Subject": {"Data": subject, "Charset": "UTF-8"},
                                                   "Body": {"Text": {"Data": text, "Charset": "UTF-8"}}}})


def mailer_for(settings):
    return SesMailer(settings.mail_from, settings.aws_region) if settings.mail_from else LogMailer()


def run_once(sessions: sessionmaker[Session], settings, mailer=None, today: date | None = None,
             dry_run: bool = False) -> list[Notice]:
    """Send every reminder that is due today and record it; the notices sent (or that would be, on a dry run)."""
    today = today or datetime.now(UTC).date()
    mailer = mailer or mailer_for(settings)
    with sessions() as db:
        notices = due_notices(db, today)
        for n in notices:
            admins = db.scalars(select(UserAccount.email).where(
                UserAccount.tenant_id == n.tenant_id, UserAccount.role == "admin", UserAccount.active.is_(True),
                UserAccount.email.is_not(None))).all()
            to = sorted({a for a in admins if a} | ({settings.owner_email} if settings.owner_email else set()))
            if dry_run:
                continue
            if to:
                subject, text = message(n, settings.owner_email, settings.app_url)
                try:
                    mailer.send(to, subject, text)
                except Exception as exc:  # one failed address must not stop the others; retried tomorrow
                    log.error("reminder failed for %s/%s: %s", n.tenant_id, n.service, type(exc).__name__)
                    continue
            db.add(SubscriptionNotice(tenant_id=n.tenant_id, service=n.service, kind=n.kind, ends_on=n.ends_on,
                                      recipients=len(to)))
            db.commit()
    log.info("subscription reminders: %d due on %s%s", len(notices), today, " (dry run)" if dry_run else "")
    return notices


def main(argv: list[str] | None = None) -> int:
    from rcm.config import get_settings
    from rcm.db.session import create_schema, make_engine, make_session_factory, schema_profile

    ap = argparse.ArgumentParser(description="Send the subscription reminders that are due")
    ap.add_argument("--today", type=date.fromisoformat, default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    engine = make_engine(secret_value(settings.database_url))
    create_schema(engine, profile=schema_profile(settings))
    for n in run_once(make_session_factory(engine), settings, today=args.today, dry_run=args.dry_run):
        print(f"{n.tenant_id} {n.service} {n.kind} (ends {n.ends_on})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
