"""A demo key's own trial space: uploads allowed and kept for the owner, one key never sees another's space."""

import io
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from rcm.api import demo_trials
from rcm.api.app import create_app
from rcm.db.models import AuditLog, DemoInvite, Tenant, TrialFile
from rcm.platform.accounts import create_account
from rcm.platform.clinical_text import external_allowed

PASSWORD = "correct horse battery"
CSV = "Claim No,Service Description\nC-1,TEST LINE\n".encode()


@pytest.fixture()
def demo(settings, service):
    settings = settings.model_copy(update={"demo_tenant": "sandbox"})
    client = TestClient(create_app(settings, service), raise_server_exceptions=False)
    with client.app.state.sessions() as db:
        create_account(db, tenant_id="demo", username="owner.k", password=PASSWORD, role="admin", created_by="t")
        create_account(db, tenant_id="demo", username="ops.k", password=PASSWORD, role="operator", created_by="t")
        create_account(db, tenant_id="other", username="other.admin", password=PASSWORD, role="admin", created_by="t")
        db.commit()
    return client


def bearer(res):
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def admin(client, username="owner.k"):
    return bearer(client.post("/v1/auth/login", json={"username": username, "password": PASSWORD, "console": "admin"}))


def key(client, name="Dr. Lina", organization="KLIMA"):
    return client.post("/v1/admin/demo-invites", json={"name": name, "organization": organization},
                       headers=admin(client)).json()


def upload(client, headers, name="claims.csv"):
    return client.post("/v1/claims/upload/preview", files={"file": (name, CSV, "text/csv")}, headers=headers)


def kept(client, tenant=None):
    with client.app.state.sessions() as db:
        query = db.query(TrialFile)
        return query.filter(TrialFile.tenant_id == tenant).all() if tenant else query.all()


def test_the_own_space_is_private_keeps_its_uploads_and_the_sample_stays_as_today(demo):
    lina, sami = key(demo), key(demo, name="Sami", organization="Elsewhere")
    own_a = bearer(demo.post("/v1/auth/demo", json={"key": lina["key"], "space": "own"}))
    own_b = bearer(demo.post("/v1/auth/demo", json={"key": sami["key"], "space": "own"}))
    sample = bearer(demo.post("/v1/auth/demo", json={"key": lina["key"]}))

    me_a, me_b, me_s = (demo.get("/v1/me", headers=h).json() for h in (own_a, own_b, sample))
    assert me_a["tenant_id"] == f"trial-{lina['id']}" and me_a["trial_space"] is True
    assert me_b["tenant_id"] == f"trial-{sami['id']}" != me_a["tenant_id"]
    assert me_s["tenant_id"] == "sandbox" and me_s["trial_space"] is False
    assert me_a["products"]  # every service of the demo, without a subscription row

    upload(demo, own_a, "lina.csv")
    upload(demo, sample, "shared.csv")  # the shared demo keeps nothing
    assert [f.filename for f in kept(demo)] == ["lina.csv"]
    assert kept(demo, me_a["tenant_id"])[0].service == "claims" and not kept(demo, me_b["tenant_id"])

    # what one key stored is not visible from the other key's space, nor from the shared demo
    for other in (own_b, sample):
        assert demo.get("/v1/claims", headers=other).json().get("claims", []) == [] or \
            all(c.get("tenant_id") != me_a["tenant_id"] for c in demo.get("/v1/claims", headers=other).json()["claims"])


def test_the_owner_lists_and_downloads_a_keys_files_and_nobody_else_can(demo):
    lina = key(demo)
    own = bearer(demo.post("/v1/auth/demo", json={"key": lina["key"], "space": "own"}))
    upload(demo, own, "first.csv")
    upload(demo, own, "second.csv")
    owner = admin(demo)
    files = demo.get(f"/v1/admin/demo-invites/{lina['id']}/files", headers=owner).json()["files"]
    assert sorted(f["filename"] for f in files) == ["first.csv", "second.csv"]

    one = demo.get(f"/v1/admin/demo-invites/{lina['id']}/files/{files[0]['id']}", headers=owner)
    assert one.status_code == 200 and one.content == CSV
    every = demo.get(f"/v1/admin/demo-invites/{lina['id']}/files/all", headers=owner)
    assert every.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(every.content)).namelist()
    assert len(names) == 2 and all(n.startswith("claims/") for n in names)

    assert demo.get(f"/v1/admin/demo-invites/{lina['id']}/files", headers=admin(demo, "other.admin")).status_code == 404
    ops = bearer(demo.post("/v1/auth/login", json={"username": "ops.k", "password": PASSWORD}))
    assert demo.get(f"/v1/admin/demo-invites/{lina['id']}/files", headers=ops).status_code == 403
    assert demo.get(f"/v1/admin/demo-invites/{lina['id']}/files", headers=own).status_code == 403
    with demo.app.state.sessions() as db:
        audits = db.query(AuditLog).filter(AuditLog.action == "demo_trial_files_downloaded").all()
        assert len(audits) == 2 and all("csv" not in str(a.detail) for a in audits)


def test_a_trial_space_is_a_real_tenant_for_the_clinical_text_guard(demo):
    settings = demo.app.state.settings
    assert external_allowed(settings, "sandbox") and not external_allowed(settings, "trial-1")


def test_a_trial_space_is_purged_some_days_after_its_key_ends(demo):
    old, new = key(demo, name="Old"), key(demo, name="New")
    for made in (old, new):
        upload(demo, bearer(demo.post("/v1/auth/demo", json={"key": made["key"], "space": "own"})))
    settings, sessions = demo.app.state.settings, demo.app.state.sessions
    with sessions() as db:
        db.get(DemoInvite, old["id"]).expires_at = datetime.now(UTC) - timedelta(days=settings.demo_trial_keep_days + 1)
        db.commit()
    assert demo_trials.folder(settings, f"trial-{old['id']}").exists()

    assert demo_trials.purge_expired(settings, sessions) == [f"trial-{old['id']}"]
    assert not kept(demo, f"trial-{old['id']}") and kept(demo, f"trial-{new['id']}")
    assert not demo_trials.folder(settings, f"trial-{old['id']}").exists()
    with sessions() as db:
        assert db.get(Tenant, f"trial-{new['id']}") is not None
    assert demo_trials.purge_expired(settings, sessions) == []
