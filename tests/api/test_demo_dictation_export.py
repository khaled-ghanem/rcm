"""The owner downloads the dictations prospects made in the demo (a trial's follow-up), and nothing else."""

import csv
import io
from datetime import UTC, date, datetime, timedelta

import pytest

from rcm.db.dictation_models import ClinicalDictationEncounter
from rcm.db.models import AuditLog
from rcm.platform.accounts import create_account

PASSWORD = "correct horse battery"


@pytest.fixture()
def demo(client, monkeypatch):
    monkeypatch.setattr(client.app.state.settings, "demo_tenant", "sandbox")
    with client.app.state.sessions() as db:
        create_account(db, tenant_id="demo", username="owner.k", password=PASSWORD, role="admin", created_by="test")
        create_account(db, tenant_id="demo", username="ops.k", password=PASSWORD, role="operator", created_by="test")
        create_account(db, tenant_id="other", username="other.admin", password=PASSWORD, role="admin", created_by="t")
        db.commit()
    return client


def bearer(client, username, console="app"):
    res = client.post("/v1/auth/login", json={"username": username, "password": PASSWORD, "console": console})
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def encounter(db, n, created_by, tenant="sandbox", days_ago=0, text="مريض 54 سنة chest pain"):
    db.add(ClinicalDictationEncounter(
        encounter_id=f"enc-{n}", tenant_id=tenant, created_by=created_by, status="draft", language="ar",
        raw_transcription={"text": text}, clinical_form_json={"complaint": "chest pain"},
        suggested_diagnoses_json=[{"code": "R07.4"}], suggested_procedures_json=[{"code": "11700-00-00"}],
        created_at=datetime.now(UTC) - timedelta(days=days_ago)))


def rows(res):
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/csv") and res.text.startswith("﻿")
    return list(csv.DictReader(io.StringIO(res.text.lstrip("﻿"))))


def test_the_owner_downloads_only_their_keys_dictations_in_the_period(demo):
    admin = bearer(demo, "owner.k", console="admin")
    klima = demo.post("/v1/admin/demo-invites", json={"name": "Dr. Lina", "organization": "KLIMA"}, headers=admin).json()
    other = demo.post("/v1/admin/demo-invites", json={"name": "Someone"}, headers=admin).json()
    with demo.app.state.sessions() as db:
        encounter(db, 1, f"demo:{klima['prefix']}")
        encounter(db, 2, f"demo:{other['prefix']}")
        encounter(db, 3, f"demo:{klima['prefix']}", days_ago=40)  # outside the period
        encounter(db, 4, f"demo:{klima['prefix']}", tenant="real-hospital")  # never the demo's: never exported
        encounter(db, 5, "ops.k")  # made by a person, not a demo key
        db.commit()
    today = date.today()
    week = {"start": (today - timedelta(days=7)).isoformat(), "end": today.isoformat()}

    every = rows(demo.get("/v1/admin/demo-invites/dictations", params=week, headers=admin))
    assert sorted(r["person"] for r in every) == ["Dr. Lina", "Someone"]
    lina = rows(demo.get("/v1/admin/demo-invites/dictations", params={**week, "key": klima["prefix"]}, headers=admin))
    assert len(lina) == 1 and lina[0]["organization"] == "KLIMA" and lina[0]["dictation"] == "مريض 54 سنة chest pain"
    assert lina[0]["suggested_diagnoses"] == "R07.4" and "chest pain" in lina[0]["clinical_form"]

    with demo.app.state.sessions() as db:  # the audit says who downloaded which period, never the content
        entry = db.query(AuditLog).filter(AuditLog.action == "demo_dictations_exported").order_by(AuditLog.id.desc()).first()
        assert entry.detail == {**week, "rows": 1} and "chest" not in str(entry.detail)


def test_only_admins_of_the_keys_organization_and_only_on_a_demo(demo, monkeypatch):
    today = date.today().isoformat()
    period = {"start": today, "end": today}
    assert demo.get("/v1/admin/demo-invites/dictations", params=period,
                    headers=bearer(demo, "ops.k")).status_code == 403
    admin = bearer(demo, "owner.k", console="admin")
    made = demo.post("/v1/admin/demo-invites", json={"name": "Dr. Lina"}, headers=admin).json()
    with demo.app.state.sessions() as db:
        encounter(db, 6, f"demo:{made['prefix']}")
        db.commit()
    stranger = bearer(demo, "other.admin", console="admin")
    assert rows(demo.get("/v1/admin/demo-invites/dictations", params=period, headers=stranger)) == []
    bad = demo.get("/v1/admin/demo-invites/dictations", params={"start": today, "end": "2020-01-01"}, headers=admin)
    assert bad.json()["error"]["code"] == "bad_period"
    monkeypatch.setattr(demo.app.state.settings, "demo_tenant", "")
    assert demo.get("/v1/admin/demo-invites/dictations", params=period,
                    headers=admin).json()["error"]["code"] == "no_demo"
