"""Each branch's own data (rcm.admin.branches; docs/ARCHITECTURE.md, "Tenants and branches")."""

import io

import pytest

from rcm.claims.service import ClaimsService
from rcm.config.settings import secret_value
from rcm.data.claims_parser import read_raw
from rcm.db.models import Batch, Site, Tenant
from rcm.outcomes.store import batch_files
from rcm.platform.accounts import create_account
from rcm.platform.identity import create_token

PASSWORD = "correct horse battery"
HEAD = ("claim_ref,payer,member_id,service_date,submitted_on,service_code,service_name,quantity,unit_price,outcome,"
        "approved_amount,reason_codes,decided_on\n")


def claims(*refs: str) -> str:
    return HEAD + "".join(f"{r},BUPA,M-{r},2025-03-01,2025-03-03,LAB1,HBA1C,1,120,denied,0,BE-1-4,2025-03-15\n" for r in refs)


@pytest.fixture()
def hospital(client, settings):
    client.app.state.claims = ClaimsService(client.app.state.sessions, None, secret_value(settings.hash_secret))
    with client.app.state.sessions() as db:
        db.add(Tenant(id="h1", name="Al Noor", config_json={}))
        north, south = Site(tenant_id="h1", name="North", created_by="t"), Site(tenant_id="h1", name="South", created_by="t")
        db.add_all([north, south])
        db.flush()
        for name, role, sites in (("nora", "operator", [north.id]), ("sam", "operator", [north.id, south.id]),
                                  ("boss", "admin", [north.id])):
            create_account(db, tenant_id="h1", username=name, password=PASSWORD, role=role, created_by="t").sites = sites
        create_account(db, tenant_id="h1", username="all.staff", password=PASSWORD, role="operator", created_by="t")
        db.commit()
        ids = {"north": north.id, "south": south.id}

    def who(name, role="operator"):
        return {"Authorization": "Bearer " + create_token(secret_value(settings.jwt_secret), name, "h1", role)}

    return client, ids, who


def upload(client, headers, text, **params):
    return client.post("/v1/claims/upload", params={"kind": "claims", **params},
                       files={"file": ("c.csv", text.encode(), "text/csv")}, headers=headers)


def test_claims_belong_to_the_branch_they_were_uploaded_for(hospital):
    client, ids, who = hospital
    nora, sam, boss, staff = who("nora"), who("sam"), who("boss", "admin"), who("all.staff")
    assert upload(client, nora, claims("N-1", "N-2")).status_code == 201  # her only branch, without asking
    assert upload(client, sam, claims("S-1")).json()["error"]["code"] == "site_required"  # two branches: choose
    assert upload(client, sam, claims("S-1"), site_id=ids["south"]).status_code == 201
    refused = upload(client, nora, claims("X-1"), site_id=ids["south"])
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "site_scope"
    assert upload(client, staff, claims("H-1")).status_code == 201  # all branches: the whole hospital's

    def refs(headers, **params):
        return sorted(c["claim_ref"] for c in client.get("/v1/claims", headers=headers, params=params).json()["claims"])

    assert refs(nora) == ["N-1", "N-2"]
    assert refs(sam) == ["N-1", "N-2", "S-1"]
    assert refs(boss) == ["H-1", "N-1", "N-2", "S-1"]  # an administrator sees the whole hospital
    assert refs(boss, site=ids["south"]) == ["S-1"]  # ... and can look at one branch
    assert client.get("/v1/claims", headers=nora, params={"site": ids["south"]}).status_code == 403
    assert client.get("/v1/claims/S-1", headers=nora).status_code == 404  # another branch's claim does not exist for her
    assert client.get("/v1/claims/N-1", headers=nora).status_code == 200
    replace = upload(client, nora, claims("S-1"), replace="true")
    assert replace.json()["error"]["code"] == "invalid_upload" and "another branch" in replace.json()["error"]["message"]


def test_the_recovery_queue_is_the_branchs_own(hospital):
    client, ids, who = hospital
    upload(client, who("nora"), claims("N-1"))
    upload(client, who("sam"), claims("S-1", "S-2"), site_id=ids["south"])
    queue = client.get("/v1/recovery/queue", headers=who("nora")).json()
    assert [c["claim_ref"] for c in queue["claims"]] == ["N-1"] and queue["total"] == 1
    assert queue["claims"][0]["site_id"] == ids["north"]
    assert client.get("/v1/recovery/queue", headers=who("boss", "admin")).json()["total"] == 3
    assert client.post("/v1/recovery/claims/S-1/prepare", headers=who("nora")).status_code == 404
    patterns = client.get("/v1/recovery/patterns", headers=who("nora")).json()["patterns"]
    assert patterns == [{"payer": "BUPA", "payer_ar": "بوبا العربية", "reason_code": "BE-1-4",
                         "at_stake": 120.0}]  # only her branch's money


def test_files_of_requests_and_their_insights_follow_the_branch(hospital, synthetic_csv, tmp_path):
    client, ids, who = hospital
    buf = io.BytesIO()
    read_raw(str(synthetic_csv), nrows=30).to_excel(buf, index=False)
    up = client.post("/v1/batches", files={"file": ("r.xlsx", buf.getvalue(), "application/octet-stream")}, headers=who("nora"))
    assert up.status_code == 202 and up.json()["site_id"] == ids["north"]
    with client.app.state.sessions() as db:
        db.add_all([Batch(id="b-south", tenant_id="h1", filename="s.xlsx", created_by="sam", kind="audit", site_id=ids["south"]),
                    Batch(id="b-all", tenant_id="h1", filename="a.xlsx", created_by="x", kind="audit")])
        db.commit()
    mine = [b["batch_id"] for b in client.get("/v1/batches", headers=who("nora")).json()["batches"]]
    assert mine == [up.json()["batch_id"]]
    assert client.get("/v1/batches/b-south", headers=who("nora")).status_code == 404
    assert client.get("/v1/batches/b-south", headers=who("sam")).status_code == 200
    every = {b["batch_id"] for b in client.get("/v1/batches", headers=who("boss", "admin")).json()["batches"]}
    assert every == {up.json()["batch_id"], "b-south", "b-all"}
    with client.app.state.sessions() as db:  # the Insights read only the answers of the branches in reach
        for batch_id, site in (("a-north", ids["north"]), ("a-south", ids["south"])):
            db.add(Batch(id=batch_id, tenant_id="h1", filename=f"{batch_id}.xlsx", created_by="x", kind="adjudicated",
                         status="done", site_id=site))
            (tmp_path / f"{batch_id}_outcomes.parquet").write_bytes(b"x")
        db.commit()
        north_only = batch_files(db, "h1", tmp_path, sites=frozenset([ids["north"]]))
        assert [f[0] for f in north_only] == ["a-north"]
        assert len(batch_files(db, "h1", tmp_path)) == 2


def test_each_person_learns_the_branches_they_see(hospital):
    client, ids, who = hospital
    assert client.get("/v1/me/sites", headers=who("nora")).json() == {
        "all": False, "whole": False, "sites": [{"id": ids["north"], "name": "North", "city": ""}]}
    sam = client.get("/v1/me/sites", headers=who("sam")).json()
    assert sam["all"] is False and [s["name"] for s in sam["sites"]] == ["North", "South"]
    boss = client.get("/v1/me/sites", headers=who("boss", "admin")).json()
    assert boss["all"] is True and boss["whole"] is True and len(boss["sites"]) == 2
