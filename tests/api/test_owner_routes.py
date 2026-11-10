from datetime import UTC, datetime, timedelta

import pytest

from rcm.config.settings import secret_value
from rcm.platform.identity import create_token
from rcm.subscriptions.access import clear_cache

TODAY = datetime.now(UTC).date()


def days(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


def bearer(settings, user, tenant, role="admin", console="app"):
    return {"Authorization": "Bearer " + create_token(secret_value(settings.jwt_secret), user, tenant, role, 60, console=console)}


@pytest.fixture()
def owner(client, settings, monkeypatch):
    monkeypatch.setattr(client.app.state.settings, "platform_tenant", "teriaq")
    clear_cache()
    yield bearer(settings, "khaled", "teriaq", console="admin")
    clear_cache()


def new_hospital(client, owner, services):
    body = {"id": "doha-clinic", "name": "Doha Clinic", "services": services,
            "admin": {"username": "doha.admin", "display_name": "Dr. Admin", "email": "admin@doha.example",
                      "password": "a long admin password"}}
    res = client.post("/v1/owner/tenants", json=body, headers=owner)
    assert res.status_code == 201, res.text
    return res.json()


def test_only_the_owner_console_manages_hospitals(client, settings, owner):
    assert client.get("/v1/owner/tenants", headers=owner).status_code == 200
    # an admin of a hospital, or the platform admin outside the admin sign-in, is not the owner
    assert client.get("/v1/owner/tenants", headers=bearer(settings, "a", "demo", console="admin")).json()["error"]["code"] == "not_owner"
    assert client.get("/v1/owner/tenants", headers=bearer(settings, "khaled", "teriaq")).json()["error"]["code"] == "not_owner"
    me = client.get("/v1/me", headers=owner).json()
    assert me["platform_owner"] is True


def test_a_hospital_gets_only_the_services_it_subscribes_to(client, settings, owner):
    made = new_hospital(client, owner, [
        {"service": "claims", "starts_on": days(-10), "ends_on": days(300), "seats": 5, "note": "INV-2026-001"},
        {"service": "documentation", "starts_on": days(5), "ends_on": days(400)},  # not started yet
    ])
    assert [(s["service"], s["state"]) for s in made["services"]] == [("claims", "active"), ("documentation", "scheduled")]
    assert [{k: a[k] for k in ("username", "display_name", "has_email", "mfa")} for a in made["admins"]] == [
        {"username": "doha.admin", "display_name": "Dr. Admin", "has_email": True, "mfa": False}]
    staff = bearer(settings, "doha.admin", "doha-clinic", role="admin")
    me = client.get("/v1/me", headers=staff).json()
    assert me["products"] == ["claims"]
    assert {s["service"]: s["state"] for s in me["subscriptions"]} == {"claims": "active", "documentation": "scheduled"}
    assert client.get("/v1/claims", headers=staff).status_code == 200
    assert client.get("/v1/recovery/queue", headers=staff).json()["error"]["code"] == "service_not_subscribed"
    assert client.get("/v1/dictation/encounters", headers=staff).json()["error"]["code"] == "service_not_subscribed"
    # a legacy tenant without subscriptions keeps everything
    assert client.get("/v1/recovery/queue", headers=bearer(settings, "u", "demo", role="operator")).status_code == 200


def test_after_the_end_date_the_service_is_read_only_then_closed(client, settings, owner):
    new_hospital(client, owner, [{"service": "claims", "starts_on": days(-400), "ends_on": days(-3), "grace_days": 14}])
    staff = bearer(settings, "doha.admin", "doha-clinic", role="admin")
    assert client.get("/v1/claims", headers=staff).status_code == 200  # grace: still visible
    res = client.post("/v1/claims/check", json={"claim_ref": "x", "items": []}, headers=staff)
    assert res.json()["error"]["code"] == "subscription_read_only"
    assert res.status_code == 402
    res = client.put("/v1/owner/tenants/doha-clinic/services/claims", headers=owner,
                     json={"starts_on": days(-400), "ends_on": days(-30), "grace_days": 14})
    assert res.json()["state"] == "expired"
    res = client.get("/v1/claims", headers=staff)
    assert res.status_code == 402 and res.json()["error"]["code"] == "subscription_expired"
    assert client.get("/v1/me", headers=staff).json()["products"] == []
    # renewed: open again at once
    client.put("/v1/owner/tenants/doha-clinic/services/claims", headers=owner, json={"starts_on": days(-400), "ends_on": days(365)})
    assert client.get("/v1/claims", headers=staff).status_code == 200
    client.put("/v1/owner/tenants/doha-clinic/services/claims", headers=owner,
               json={"starts_on": days(-400), "ends_on": days(365), "suspended": True})
    assert client.get("/v1/claims", headers=staff).json()["error"]["code"] == "subscription_suspended"
    assert client.delete("/v1/owner/tenants/doha-clinic/services/claims", headers=owner).status_code == 204
    assert client.get("/v1/claims", headers=staff).status_code == 200  # no rows left: a legacy tenant again


def test_the_hospital_admin_gives_people_services_within_the_seats(client, settings, owner):
    new_hospital(client, owner, [
        {"service": "claims", "starts_on": days(-1), "ends_on": days(300), "seats": 2},
        {"service": "recovery", "starts_on": days(-1), "ends_on": days(300)},
    ])
    admin = bearer(settings, "doha.admin", "doha-clinic", console="admin")
    body = {"username": "coder1", "role": "operator", "password": "a long temporary one", "services": ["recovery"]}
    made = client.post("/v1/admin/users", json=body, headers=admin)
    assert made.status_code == 201, made.text
    assert made.json()["services"] == ["recovery"]
    coder = bearer(settings, "coder1", "doha-clinic", role="operator")
    assert client.get("/v1/me", headers=coder).json()["products"] == ["recovery"]
    assert client.get("/v1/recovery/queue", headers=coder).status_code == 200
    assert client.post("/v1/claims/check", json={"claim_ref": "x", "items": []},
                       headers=coder).json()["error"]["code"] == "service_not_assigned"
    # a service the hospital does not have cannot be given
    bad = client.post("/v1/admin/users", json={**body, "username": "x2", "services": ["insights"]}, headers=admin)
    assert bad.status_code == 422
    # claims allows two people: the admin (all services) and one more
    ok = client.post("/v1/admin/users", json={**body, "username": "coder2", "services": ["claims"]}, headers=admin)
    assert ok.status_code == 201
    full = client.post("/v1/admin/users", json={**body, "username": "coder3", "services": ["claims"]}, headers=admin)
    assert full.status_code == 409 and full.json()["error"]["code"] == "seats_full"
    users = {u["username"]: u for u in client.get("/v1/admin/users", headers=admin).json()["users"]}
    assert "coder3" not in users and users["doha.admin"]["email"] == "admin@doha.example"


def test_the_owner_lists_hospitals_and_runs_the_reminders(client, settings, owner):
    new_hospital(client, owner, [{"service": "claims", "starts_on": days(-300), "ends_on": days(6)}])
    listed = {t["id"]: t for t in client.get("/v1/owner/tenants", headers=owner).json()["tenants"]}
    doha = listed["doha-clinic"]
    assert doha["legacy"] is False and doha["services"][0]["days_left"] == 6 and doha["people"] == 1
    assert doha["usage"] == {"files": 0, "claims": 0, "packages": 0, "dictations": 0}
    dry = client.post("/v1/owner/reminders/run", json={"dry_run": True}, headers=owner).json()
    assert dry["due"] == [{"tenant_id": "doha-clinic", "service": "claims", "kind": "d7", "ends_on": days(6)}]
    assert client.post("/v1/owner/reminders/run", json={}, headers=owner).json()["due"][0]["kind"] == "d7"
    assert client.post("/v1/owner/reminders/run", json={}, headers=owner).json()["due"] == []  # sent once
    bad = client.post("/v1/owner/tenants", headers=owner, json={"id": "Bad Id!", "name": "x",
                      "admin": {"username": "abc", "password": "a long admin password"}})
    assert bad.status_code == 422


def test_the_owner_promotes_a_hospital_model_only_when_it_beat_the_general_one(client, settings, owner, monkeypatch,
                                                                                registry_with_models, tmp_path):
    import shutil

    from rcm.models.registry import Registry
    from rcm.models.tenant_models import new_report, write_report

    root = tmp_path / "reg"
    shutil.copytree(registry_with_models.root, root)
    reg = Registry(root)
    for name in ("full", "no_clinical"):
        shutil.copytree(root / name / reg.resolve(name, "latest"), root / name / "own-doha")
        reg.set_alias(name, "own-doha", "candidate@doha-clinic")
    monkeypatch.setattr(client.app.state.service, "registry", reg)  # never touch the session's registry
    new_hospital(client, owner, [{"service": "prior_auth", "starts_on": days(-1), "ends_on": days(300)}])

    weak = new_report("doha-clinic", {"full": "own-doha", "no_clinical": "own-doha"}, {"full": "g"}, 9000,
                      {"pr_auc": 0.60, "ece": 0.02}, {"pr_auc": 0.61, "ece": 0.02})
    write_report(reg, "doha-clinic", weak)
    res = client.post("/v1/owner/tenants/doha-clinic/model/promote", headers=owner)
    assert res.status_code == 409 and res.json()["error"]["code"] == "gate_failed"
    listed = {t["id"]: t for t in client.get("/v1/owner/tenants", headers=owner).json()["tenants"]}
    assert listed["doha-clinic"]["model"] == {"own": False, "version": None, "candidate": True, "passed": False}

    strong = new_report("doha-clinic", weak["candidate"], weak["general"], 9000,
                        {"pr_auc": 0.70, "ece": 0.02}, {"pr_auc": 0.61, "ece": 0.02})
    write_report(reg, "doha-clinic", strong)  # the same candidate compared again: it replaces the report
    res = client.post("/v1/owner/tenants/doha-clinic/model/promote", headers=owner)
    assert res.status_code == 200, res.text
    assert res.json()["own"] and res.json()["production"] == {"full": "own-doha", "no_clinical": "own-doha"}
    assert client.app.state.service.models_for("doha-clinic").key == "production@doha-clinic"
    back = client.post("/v1/owner/tenants/doha-clinic/model/rollback", headers=owner).json()
    assert back["own"] is False
    assert client.app.state.service.models_for("doha-clinic").key == client.app.state.service.alias  # the general model
