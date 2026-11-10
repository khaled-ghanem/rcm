"""Who sees what (docs/ARCHITECTURE.md, "Access model"): roles per service, branch admins, subscriptions by branch, four eyes, prices."""

from datetime import date

import pytest

from rcm.claims.service import ClaimsService
from rcm.config.settings import secret_value
from rcm.db.models import Site, Subscription, Tenant, UserAccount
from rcm.db.world_models import Claim, ClaimDecision, ClaimItem
from rcm.platform.accounts import create_account
from rcm.platform.identity import create_token
from rcm.subscriptions.access import clear_cache

PASSWORD = "correct horse battery"
HEAD = ("claim_ref,payer,member_id,service_date,submitted_on,service_code,service_name,quantity,unit_price,outcome,"
        "approved_amount,reason_codes,decided_on\n")


def claims(*refs: str) -> str:
    return HEAD + "".join(f"{r},BUPA,M-{r},2025-03-01,2025-03-03,LAB1,HBA1C,1,120,denied,0,BE-1-4,2025-03-15\n" for r in refs)


@pytest.fixture()
def org(client, settings, monkeypatch):
    """Al Noor: two branches, recovery + claims bought for one branch, and people with different roles."""
    client.app.state.claims = ClaimsService(client.app.state.sessions, None, secret_value(settings.hash_secret))
    monkeypatch.setattr(client.app.state.settings, "platform_tenant", "teriaq")
    clear_cache()
    with client.app.state.sessions() as db:
        db.add(Tenant(id="noor", name="Al Noor", config_json={}))
        north, south = Site(tenant_id="noor", name="North", created_by="t"), Site(tenant_id="noor", name="South", created_by="t")
        db.add_all([north, south])
        db.flush()
        for service in ("recovery", "claims", "documentation"):
            db.add(Subscription(tenant_id="noor", service=service, starts_on=date(2026, 1, 1), ends_on=date(2027, 12, 31)))
        people = {
            "boss": ("admin", None, None),
            "nadia": ("branch_admin", [north.id], {"recovery": "approver"}),
            "prep": ("operator", [north.id], {"recovery": "preparer", "claims": "user"}),
            "appr": ("operator", None, {"recovery": "approver", "claims": "viewer"}),
            "look": ("operator", None, {"recovery": "viewer"}),
            "doc": ("operator", None, {"documentation": "coder"}),
            "old": ("operator", None, None),  # made before service roles: the top role of every service
            "south.staff": ("operator", [south.id], {"claims": "user"}),
        }
        for name, (role, sites, service_roles) in people.items():
            row = create_account(db, tenant_id="noor", username=name, password=PASSWORD, role=role, created_by="t")
            row.sites, row.service_roles = sites, service_roles
        db.commit()
        ids = {"north": north.id, "south": south.id}
    clear_cache()

    def who(name):
        role = people[name][0] if name in people else "admin"
        return {"Authorization": "Bearer " + create_token(secret_value(settings.jwt_secret), name, "noor", role,
                                                         console="admin" if role in ("admin", "branch_admin") else "app")}
    return client, ids, who


def test_a_role_in_a_service_decides_what_one_may_do_there(org):
    client, _, who = org
    approve = "/v1/recovery/packages/999/approve"
    refused = client.post(approve, headers=who("prep"))
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "service_role"
    assert client.post(approve, headers=who("appr")).status_code == 404  # allowed in: the package does not exist
    assert client.post(approve, headers=who("old")).status_code == 404  # an older operator keeps the top role
    assert client.get("/v1/recovery/queue", headers=who("look")).status_code == 200
    assert client.post("/v1/recovery/claims/C-1/prepare", headers=who("look")).json()["error"]["code"] == "service_role"
    assert client.get("/v1/claims", headers=who("look")).status_code == 200  # the claims data feeds recovery too
    nothing = client.get("/v1/dictation/encounters", headers=who("prep"))
    assert nothing.status_code == 403 and nothing.json()["error"]["code"] == "service_not_assigned"
    coder = client.post("/v1/dictation/encounters/abc/approve-and-predict", headers=who("doc"), json={})
    assert coder.json()["error"]["code"] == "service_role"  # a clinician approves the codes, not a coder
    me = client.get("/v1/me", headers=who("prep")).json()
    assert me["products"] == ["recovery", "claims"] and me["service_roles"] == {"recovery": "preparer", "claims": "user"}
    assert client.get("/v1/me", headers=who("boss")).json()["service_roles"]["recovery"] == "approver"


def test_a_branch_admin_manages_the_staff_of_their_branches_only(org):
    client, ids, who = org
    nadia = who("nadia")
    names = sorted(u["username"] for u in client.get("/v1/admin/users", headers=nadia).json()["users"])
    assert names == ["nadia", "prep"]  # her branch's staff, and herself
    sites = client.get("/v1/admin/sites", headers=nadia).json()["sites"]
    assert [s["name"] for s in sites] == ["North"]
    ok = client.post("/v1/admin/invitations", headers=nadia, json={
        "email": "new@noor.example", "role": "operator", "sites": [ids["north"]], "service_roles": {"claims": "user"}})
    assert ok.status_code == 201 and ok.json()["invitation"]["service_roles"] == {"claims": "user"}
    for body in ({"email": "a@noor.example", "role": "admin", "sites": [ids["north"]]},
                 {"email": "b@noor.example", "role": "operator", "sites": [ids["south"]]},
                 {"email": "c@noor.example", "role": "operator"}):
        refused = client.post("/v1/admin/invitations", headers=nadia, json=body)
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "branch_scope", body
    with client.app.state.sessions() as db:
        accounts = {r.username: r.id for r in db.query(UserAccount).filter_by(tenant_id="noor")}
    assert client.put(f"/v1/admin/users/{accounts['south.staff']}", headers=nadia, json={"active": False}).status_code == 404
    assert client.put(f"/v1/admin/users/{accounts['boss']}", headers=nadia, json={"active": False}).status_code == 404
    up = client.put(f"/v1/admin/users/{accounts['prep']}", headers=nadia, json={"role": "admin"})
    assert up.status_code == 403
    roles = client.put(f"/v1/admin/users/{accounts['prep']}", headers=nadia,
                       json={"service_roles": {"recovery": "approver", "claims": "user"}})
    assert roles.status_code == 200 and roles.json()["service_roles"]["recovery"] == "approver"
    for path in ("/v1/admin/sso", "/v1/admin/api-keys"):
        assert client.get(path, headers=nadia).status_code == 403
    assert client.put("/v1/admin/settings/network", headers=nadia, json={"mode": "off"}).status_code == 403
    login = client.post("/v1/auth/login", json={"username": "nadia", "password": PASSWORD, "console": "admin"})
    assert login.status_code == 200 and login.json()["console"] == "admin"


def test_a_service_bought_for_some_branches_covers_only_those(org):
    client, ids, who = org
    owner = {"Authorization": "Bearer " + create_token(secret_value(client.app.state.settings.jwt_secret), "khaled", "teriaq", "admin",
                                                       console="admin")}
    terms = {"starts_on": "2026-01-01", "ends_on": "2027-12-31", "sites_limit": 1, "monthly_price": 4500, "billing": "annual"}
    for service in ("claims", "recovery"):
        assert client.put(f"/v1/owner/tenants/noor/services/{service}", headers=owner, json=terms).status_code == 200
    boss = who("boss")
    view = client.get("/v1/admin/subscription", headers=boss).json()
    claims_row = next(s for s in view["services"] if s["service"] == "claims")
    assert claims_row["sites_limit"] == 1 and claims_row["covered"] == [ids["north"]] and claims_row["monthly_price"] == 4500
    up = client.post("/v1/claims/upload", params={"kind": "claims", "site_id": ids["south"]}, headers=boss,
                     files={"file": ("c.csv", claims("S-1").encode(), "text/csv")})
    assert up.status_code == 403 and up.json()["error"]["code"] == "site_scope"  # South is not bought
    assert client.post("/v1/claims/upload", params={"kind": "claims"}, headers=boss,
                       files={"file": ("c.csv", claims("N-1").encode(), "text/csv")}).status_code == 201  # the one branch
    too_many = client.put("/v1/admin/subscription/claims/sites", headers=boss, json={"site_ids": [ids["north"], ids["south"]]})
    assert too_many.status_code == 409 and too_many.json()["error"]["code"] == "sites_limit"
    moved = client.put("/v1/admin/subscription/claims/sites", headers=boss, json={"site_ids": [ids["south"]]})
    assert next(s for s in moved.json()["services"] if s["service"] == "claims")["covered"] == [ids["south"]]
    assert client.put("/v1/admin/subscription/claims/sites", headers=who("nadia"), json={"site_ids": []}).status_code == 403
    assert len(client.get("/v1/me/sites", headers=boss).json()["sites"]) == 2  # documentation still covers both


def test_the_organization_may_ask_for_four_eyes(org):
    client, _, who = org
    with client.app.state.sessions() as db:
        for n in (1, 2):
            claim = Claim(tenant_id="noor", claim_ref=f"C-{n}", member_key="m", payer="BUPA", encounter_type="outpatient",
                          service_date=date(2025, 3, 1), submitted_on=date(2025, 3, 3), origin="uploaded")
            db.add(claim)
            db.flush()
            db.add(ClaimItem(claim_id=claim.id, seq=1, service_code="TEST-CONSULT", quantity=1, unit_price=100, amount=100,
                             invoice_no=f"INV-{n}"))
            db.add(ClaimDecision(claim_id=claim.id, item_seq=1, round=1, outcome="denied", approved_amount=0,
                                 reason_codes=["273"], decided_on=date(2025, 3, 4)))
        db.commit()
    first, second = [client.app.state.recovery.prepare("noor", f"C-{n}", "appr") for n in (1, 2)]
    checks = [{"item_seq": 1, "source_reference": "synthetic-HIS-record", "change": "Restore the missing diagnosis field from its source", "confirmed": True}]
    assert client.post(f"/v1/recovery/packages/{first['id']}/approve", json={"version": first["version"], "correction_reviews": checks}, headers=who("appr")).status_code == 200
    assert client.put("/v1/admin/settings/recovery", headers=who("boss"), json={"four_eyes": True}).status_code == 200
    own = client.post(f"/v1/recovery/packages/{second['id']}/approve", json={"version": second["version"], "correction_reviews": checks}, headers=who("appr"))
    assert own.status_code == 409 and own.json()["error"]["code"] == "four_eyes"
    assert client.post(f"/v1/recovery/packages/{second['id']}/approve", json={"version": second["version"], "correction_reviews": checks}, headers=who("old")).status_code == 200
    assert client.put("/v1/admin/settings/recovery", headers=who("nadia"), json={"four_eyes": False}).status_code == 403


def test_the_owner_prices_a_selection_and_names_the_kind(org):
    client, _, _ = org
    owner = {"Authorization": "Bearer " + create_token(secret_value(client.app.state.settings.jwt_secret), "khaled", "teriaq", "admin",
                                                       console="admin")}
    bad = client.put("/v1/owner/pricing", headers=owner, json={"prices": {"claims": -5}})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_pricing"
    book = client.put("/v1/owner/pricing", headers=owner, json={"prices": {"recovery": 3000, "claims": 2000}}).json()
    assert book["bundle"][0] == [2, 10.0] and book["annual"] == 15.0
    q = client.post("/v1/owner/pricing/quote", headers=owner,
                    json={"selection": {"recovery": 2, "claims": 1}, "billing": "monthly"}).json()
    assert q["net_monthly"] == pytest.approx((3000 + 2700 + 2000) * 0.9) and q["bundle_pct"] == 10
    assert client.post("/v1/owner/pricing/quote", headers=owner,
                       json={"selection": {"documentation": 1}}).json()["error"]["code"] == "invalid_pricing"
    client.put("/v1/owner/pricing", headers=owner,
               json={"prices": {"recovery": 3000, "claims": 2000, "insights": 1000}, "offers": {"recover": 10}})
    offer = client.post("/v1/owner/pricing/quote", headers=owner, json={"offer": "recover", "branches": 1}).json()
    assert offer["offer"] == "recover" and [line["service"] for line in offer["lines"]] == ["recovery", "insights"]
    assert offer["net_monthly"] == round(3000 * 0.9 * 0.9) + round(1000 * 0.9 * 0.9)  # bundle 10%, then the offer's 10%
    assert client.post("/v1/owner/pricing/quote", headers=owner, json={}).json()["error"]["code"] == "invalid_pricing"
    changed = client.put("/v1/owner/tenants/noor", headers=owner, json={"kind": "medical_complex"})
    assert changed.json()["kind"] == "medical_complex"
    assert client.get("/v1/owner/pricing", headers={"Authorization": org[2]("boss")["Authorization"]}).status_code == 403
