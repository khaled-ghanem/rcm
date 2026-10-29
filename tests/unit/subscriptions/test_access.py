from datetime import UTC, date, datetime

from rcm.db.models import Subscription, SubscriptionNotice, Tenant, UserAccount
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.subscriptions.access import legacy_services, services_for, state_of
from rcm.subscriptions.notify import due_kind, message, run_once

D = date.fromisoformat


def sub(**kw) -> Subscription:
    base = dict(tenant_id="h1", service="claims", plan="standard", starts_on=D("2026-01-01"), ends_on=D("2026-12-31"),
                grace_days=14, seats=None, suspended_at=None)
    return Subscription(**{**base, **kw})


def test_a_subscription_moves_from_scheduled_to_active_to_grace_to_expired():
    row = sub()
    assert state_of(row, D("2025-12-31")).state == "scheduled"
    assert state_of(row, D("2026-06-01")).state == "active"
    assert state_of(row, D("2026-12-31")).state == "active"  # the end date is included
    grace = state_of(row, D("2027-01-05"))
    assert grace.state == "grace" and grace.read_only and grace.usable and grace.grace_until == D("2027-01-14")
    assert state_of(row, D("2027-01-15")).state == "expired"
    assert state_of(sub(plan="trial"), D("2026-06-01")).state == "trial"
    assert state_of(sub(suspended_at=datetime.now(UTC)), D("2026-06-01")).state == "suspended"


def test_every_route_belongs_to_its_service_and_shared_ones_to_several():
    assert services_for("GET", "/v1/recovery/queue") == {"recovery"}
    assert services_for("POST", "/v1/claims/check") == {"claims"}
    assert services_for("POST", "/v1/claims/C1/check") == {"claims"}
    assert services_for("GET", "/v1/claims") == {"claims", "recovery"}  # the claims data feeds recovery too
    assert services_for("POST", "/v1/dictation/process") == {"documentation"}
    assert services_for("GET", "/v1/outcomes/intelligence") == {"insights"}
    assert services_for("PUT", "/v1/outcomes/recovery/status") == {"recovery"}
    assert services_for("POST", "/v1/score") == {"prior_auth"}
    assert services_for("GET", "/v1/batches/b1/lines") == {"prior_auth", "insights"}
    for open_path in ("/v1/me", "/v1/admin/users", "/v1/owner/tenants", "/v1/auth/login", "/v1/site"):
        assert services_for("GET", open_path) is None
    assert legacy_services({"products": ["claims"]}) == ["recovery", "claims"]
    assert legacy_services(None) == ["recovery", "prior_auth", "claims", "documentation", "insights"]


def test_the_reminder_is_the_one_for_the_window_the_date_falls_in():
    assert due_kind(45, "active") is None
    assert [due_kind(d, "active") for d in (30, 15, 14, 8, 7, 2, 1, 0)] == ["d30", "d30", "d14", "d14", "d7", "d7", "d1", "d1"]
    assert due_kind(-3, "grace") == "grace" and due_kind(-30, "expired") == "expired"
    assert due_kind(5, "suspended") is None and due_kind(5, "trial") == "d7"


class Settings:
    owner_email, app_url, mail_from, aws_region = "owner@teriaq.example", "https://app.teriaq.example", "", None


class Outbox:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, text):
        self.sent.append((to, subject, text))


def test_reminders_go_once_to_the_admins_and_the_owner_in_both_languages(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'n.db'}")
    create_schema(engine)
    sessions = make_session_factory(engine)
    with sessions() as db:
        db.add(Tenant(id="h1", name="Doha Clinic"))
        db.add(sub(ends_on=D("2026-11-05")))
        db.add(sub(service="recovery", ends_on=D("2027-06-30")))  # far from its end: nothing yet
        for name, role, email in (("boss", "admin", "boss@h1.example"), ("nurse", "operator", "n@h1.example"),
                                  ("noemail", "admin", None)):
            db.add(UserAccount(tenant_id="h1", username=name, display_name=name, role=role, password_hash="x",
                               created_by="t", email=email))
        db.commit()
    outbox = Outbox()
    due = run_once(sessions, Settings(), outbox, today=D("2026-10-30"))
    assert [(n.service, n.kind) for n in due] == [("claims", "d7")]
    to, subject, text = outbox.sent[0]
    assert to == ["boss@h1.example", "owner@teriaq.example"]  # admins with an address, and the owner; not the nurse
    assert "ends in 6 days" in subject and "ينتهي" in subject and "Doha Clinic" in text and "للتجديد" in text
    assert run_once(sessions, Settings(), outbox, today=D("2026-10-31")) == []  # once per window
    run_once(sessions, Settings(), outbox, today=D("2026-11-05"))
    run_once(sessions, Settings(), outbox, today=D("2026-11-06"))
    with sessions() as db:
        kinds = [n.kind for n in db.query(SubscriptionNotice).order_by(SubscriptionNotice.id)]
    assert kinds == ["d7", "d1", "grace"]
    assert "read-only" in message(due[0].__class__("h1", "Doha Clinic", "claims", "grace", D("2026-11-05"), -1), "", "")[0]
