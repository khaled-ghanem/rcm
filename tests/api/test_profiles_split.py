"""One deployment per service: each profile publishes exactly its routes, starts only its own services, and refuses
another service's people and keys (docs/ARCHITECTURE.md, "Deployments and profiles").

The expected route sets below are the contract. A route added to the code fails here until it is placed in a set:
shared by every service, owned by one, or kept in the demo suite only.
"""

import gzip
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import ValidationError
from tests.api.test_batches import make_xlsx
from tests.api.test_dictation_routes import FORM, TEXT, FakeClient, FakeTranscriber

from rcm.api.app import create_app
from rcm.codes.sbs import catalog
from rcm.config import Settings
from rcm.config.settings import secret_value
from rcm.control.app import create_control_app
from rcm.db.models import ApiKey
from rcm.platform.identity import create_token, key_hash
from rcm.subscriptions.access import clear_cache

SHARED = {
    ("GET", "/healthz"), ("GET", "/readyz"), ("GET", "/v1/admin/api-keys"), ("POST", "/v1/admin/api-keys"),
    ("DELETE", "/v1/admin/api-keys/{key_id}"), ("GET", "/v1/admin/api-usage"), ("GET", "/v1/admin/audit"),
    ("GET", "/v1/admin/invitations"), ("POST", "/v1/admin/invitations"),
    ("DELETE", "/v1/admin/invitations/{invitation_id}"), ("GET", "/v1/admin/settings"),
    ("PUT", "/v1/admin/settings/mfa"), ("PUT", "/v1/admin/settings/network"),
    ("PUT", "/v1/admin/settings/support"), ("GET", "/v1/admin/sites"), ("POST", "/v1/admin/sites"),
    ("PUT", "/v1/admin/sites/{site_id}"), ("DELETE", "/v1/admin/sso"), ("GET", "/v1/admin/sso"),
    ("PUT", "/v1/admin/sso"), ("GET", "/v1/admin/subscription"),
    ("PUT", "/v1/admin/subscription/{service}/sites"), ("GET", "/v1/admin/support-sessions"),
    ("POST", "/v1/admin/support-sessions/{session_id}/end"), ("GET", "/v1/admin/users"),
    ("POST", "/v1/admin/users"), ("PUT", "/v1/admin/users/{account_id}"),
    ("POST", "/v1/admin/users/{account_id}/mfa/reset"), ("GET", "/v1/auth/invitations/{token}"),
    ("POST", "/v1/auth/invitations/{token}"), ("POST", "/v1/auth/login"), ("POST", "/v1/auth/logout"),
    ("POST", "/v1/auth/mfa"), ("POST", "/v1/auth/mfa/activate"), ("POST", "/v1/auth/mfa/setup"),
    ("GET", "/v1/auth/options"), ("POST", "/v1/auth/refresh"), ("GET", "/v1/auth/sso/callback"),
    ("POST", "/v1/auth/sso/start"), ("GET", "/v1/me"), ("GET", "/v1/me/mfa"), ("POST", "/v1/me/mfa/activate"),
    ("POST", "/v1/me/mfa/disable"), ("POST", "/v1/me/mfa/recovery-codes"), ("POST", "/v1/me/mfa/setup"),
    ("DELETE", "/v1/me/sessions"), ("GET", "/v1/me/sites"), ("DELETE", "/v1/me/trusted-browsers"),
    ("GET", "/v1/owner/audit"), ("GET", "/v1/owner/pricing"), ("PUT", "/v1/owner/pricing"),
    ("POST", "/v1/owner/pricing/quote"), ("POST", "/v1/owner/reminders/run"), ("GET", "/v1/owner/tenants"),
    ("POST", "/v1/owner/tenants"), ("GET", "/v1/owner/tenants/{tenant_id}"),
    ("PUT", "/v1/owner/tenants/{tenant_id}"), ("PUT", "/v1/owner/tenants/{tenant_id}/api-plans/{service}"),
    ("GET", "/v1/owner/tenants/{tenant_id}/api-usage"), ("GET", "/v1/owner/tenants/{tenant_id}/audit"),
    ("POST", "/v1/owner/tenants/{tenant_id}/invitations"),
    ("DELETE", "/v1/owner/tenants/{tenant_id}/invitations/{invitation_id}"),
    ("PUT", "/v1/owner/tenants/{tenant_id}/mfa"), ("PUT", "/v1/owner/tenants/{tenant_id}/network"),
    ("DELETE", "/v1/owner/tenants/{tenant_id}/services/{service}"),
    ("PUT", "/v1/owner/tenants/{tenant_id}/services/{service}"),
    ("POST", "/v1/owner/tenants/{tenant_id}/sites"), ("PUT", "/v1/owner/tenants/{tenant_id}/sites/{site_id}"),
    ("PUT", "/v1/owner/tenants/{tenant_id}/sso"), ("POST", "/v1/owner/tenants/{tenant_id}/support"),
    ("POST", "/v1/owner/tenants/{tenant_id}/support/{session_id}/end"),
    ("POST", "/v1/owner/tenants/{tenant_id}/users/{account_id}/mfa/reset"),
    ("PUT", "/v1/owner/tenants/{tenant_id}/workspace-owner"), ("GET", "/v1/privacy/policy"),
    ("PUT", "/v1/privacy/policy"), ("GET", "/v1/privacy/requests"), ("POST", "/v1/privacy/requests"),
    ("POST", "/v1/privacy/requests/{request_id}/approve"),
    ("POST", "/v1/privacy/requests/{request_id}/complete-erasure"),
    ("POST", "/v1/privacy/requests/{request_id}/complete-export"),
    ("POST", "/v1/privacy/requests/{request_id}/execute"),
    ("GET", "/v1/privacy/requests/{request_id}/export"), ("POST", "/v1/privacy/requests/{request_id}/verify"),
    ("GET", "/v1/site"), ("GET", "/v1/workspace"), ("POST", "/v1/workspace/claim-ownership"),
    ("GET", "/v1/workspace/members"), ("POST", "/v1/workspace/transfer"),
}

OWN_RECOVERY = {
    ("POST", "/v1/admin/kb/clauses/split"), ("GET", "/v1/admin/kb/contracts"),
    ("POST", "/v1/admin/kb/contracts"), ("DELETE", "/v1/admin/kb/contracts/{reference}"),
    ("GET", "/v1/admin/kb/contracts/{reference}"), ("POST", "/v1/admin/kb/contracts/{reference}/clauses"),
    ("POST", "/v1/admin/kb/contracts/{reference}/prices/upload"), ("GET", "/v1/admin/kb/payers"),
    ("PUT", "/v1/admin/kb/payers/{payer}"), ("GET", "/v1/admin/kb/regulations"),
    ("POST", "/v1/admin/kb/regulations"), ("GET", "/v1/admin/kb/summary"),
    ("PUT", "/v1/admin/settings/recovery"), ("GET", "/v1/ask/{token}"), ("POST", "/v1/ask/{token}/answer"),
    ("POST", "/v1/ask/{token}/open"), ("GET", "/v1/claims"), ("POST", "/v1/claims/upload"),
    ("POST", "/v1/claims/upload/preview"), ("DELETE", "/v1/claims/{claim_ref}"),
    ("GET", "/v1/claims/{claim_ref}"), ("POST", "/v1/claims/{claim_ref}/documents"),
    ("GET", "/v1/me/departments"), ("PUT", "/v1/me/departments"), ("GET", "/v1/me/payers"),
    ("PUT", "/v1/me/payers"), ("DELETE", "/v1/owner/tenants/{tenant_id}/pilot"),
    ("GET", "/v1/owner/tenants/{tenant_id}/pilot"), ("PUT", "/v1/owner/tenants/{tenant_id}/pilot"),
    ("POST", "/v1/owner/tenants/{tenant_id}/pilot/purge"), ("POST", "/v1/recovery/backtest"),
    ("POST", "/v1/recovery/batch/{action}"), ("GET", "/v1/recovery/bench"),
    ("GET", "/v1/recovery/bench/papers/{key}"), ("GET", "/v1/recovery/benefits"),
    ("POST", "/v1/recovery/benefits"), ("GET", "/v1/recovery/cards"), ("POST", "/v1/recovery/cards"),
    ("GET", "/v1/recovery/cards/{key}"), ("POST", "/v1/recovery/cards/{key}/payer-criteria"),
    ("POST", "/v1/recovery/cards/{key}/versions"),
    ("POST", "/v1/recovery/cards/{key}/versions/{number}/{action}"),
    ("POST", "/v1/recovery/chat/{message_id}/{action}"),
    ("POST", "/v1/recovery/claims/{claim_ref}/items/{seq}/approval"),
    ("POST", "/v1/recovery/claims/{claim_ref}/items/{seq}/evaluate"),
    ("POST", "/v1/recovery/claims/{claim_ref}/items/{seq}/label"),
    ("GET", "/v1/recovery/claims/{claim_ref}/items/{seq}/links"),
    ("POST", "/v1/recovery/claims/{claim_ref}/items/{seq}/links"),
    ("GET", "/v1/recovery/claims/{claim_ref}/items/{seq}/paper"),
    ("GET", "/v1/recovery/claims/{claim_ref}/items/{seq}/paper.pdf"),
    ("GET", "/v1/recovery/claims/{claim_ref}/items/{seq}/paper/original"),
    ("POST", "/v1/recovery/claims/{claim_ref}/prepare"),
    ("POST", "/v1/recovery/claims/{claim_ref}/responses"), ("GET", "/v1/recovery/clinicians"),
    ("POST", "/v1/recovery/clinicians"), ("PUT", "/v1/recovery/clinicians/{clinician_id}"),
    ("GET", "/v1/recovery/eligibility-card"), ("GET", "/v1/recovery/executive"),
    ("GET", "/v1/recovery/followup"), ("POST", "/v1/recovery/lines/{action}"),
    ("POST", "/v1/recovery/links/{link_id}/close"), ("POST", "/v1/recovery/links/{link_id}/revoke"),
    ("POST", "/v1/recovery/links/{link_id}/sheet-answer"), ("POST", "/v1/recovery/links/{link_id}/take"),
    ("GET", "/v1/recovery/needs"), ("POST", "/v1/recovery/needs/approvals"),
    ("GET", "/v1/recovery/needs/approvals.xlsx"), ("POST", "/v1/recovery/needs/prices"),
    ("GET", "/v1/recovery/needs/records.xlsx"), ("GET", "/v1/recovery/packages/{package_id}"),
    ("GET", "/v1/recovery/packages/{package_id}/chat"), ("POST", "/v1/recovery/packages/{package_id}/chat"),
    ("POST", "/v1/recovery/packages/{package_id}/{action}"), ("POST", "/v1/recovery/papers/bulk"),
    ("GET", "/v1/recovery/papers/bulk/{job}"), ("GET", "/v1/recovery/patterns"),
    ("POST", "/v1/recovery/patterns/act"), ("DELETE", "/v1/recovery/payer-criteria/{criterion_id}"),
    ("GET", "/v1/recovery/prevention"), ("GET", "/v1/recovery/prevention.xlsx"),
    ("GET", "/v1/recovery/queries.xlsx"), ("GET", "/v1/recovery/queue"), ("GET", "/v1/recovery/rounds"),
    ("POST", "/v1/recovery/rounds/read"), ("GET", "/v1/recovery/rounds/{clinician_id}/sheet"),
    ("GET", "/v1/recovery/scorecard"), ("GET", "/v1/recovery/settlement"),
    ("GET", "/v1/recovery/settlement.xlsx"), ("POST", "/v1/recovery/settlement/approve"),
    ("POST", "/v1/recovery/settlement/committee"), ("GET", "/v1/recovery/settlement/dossier"),
    ("GET", "/v1/recovery/style"), ("PUT", "/v1/recovery/style"),
    ("POST", "/v1/recovery/style/{number}/activate"), ("GET", "/v1/recovery/summary"),
    ("GET", "/v1/recovery/triage"), ("GET", "/v1/recovery/triage.xlsx"), ("POST", "/v1/recovery/work/opened"),
}

OWN_INSIGHTS = {
    ("GET", "/v1/batches"), ("POST", "/v1/batches"), ("GET", "/v1/batches/{batch_id}"),
    ("GET", "/v1/batches/{batch_id}/lines"), ("GET", "/v1/batches/{batch_id}/result"),
    ("GET", "/v1/batches/{batch_id}/summary"), ("GET", "/v1/outcomes/intelligence"),
    ("GET", "/v1/outcomes/lines"),
}

OWN_PRIOR_AUTH = {
    ("POST", "/v1/owner/tenants/{tenant_id}/api-keys/{prefix}/revoke"),
    ("POST", "/v1/admin/kb/clauses/split"), ("GET", "/v1/admin/kb/contracts"),
    ("POST", "/v1/admin/kb/contracts"), ("DELETE", "/v1/admin/kb/contracts/{reference}"),
    ("GET", "/v1/admin/kb/contracts/{reference}"), ("POST", "/v1/admin/kb/contracts/{reference}/clauses"),
    ("POST", "/v1/admin/kb/contracts/{reference}/prices/upload"), ("GET", "/v1/admin/kb/payers"),
    ("PUT", "/v1/admin/kb/payers/{payer}"), ("GET", "/v1/admin/kb/regulations"),
    ("POST", "/v1/admin/kb/regulations"), ("GET", "/v1/admin/kb/summary"),
    ("DELETE", "/v1/admin/member-history"), ("GET", "/v1/admin/member-history"), ("GET", "/v1/admin/model"),
    ("POST", "/v1/admin/model/history"), ("DELETE", "/v1/admin/model/runs/{run_id}"),
    ("POST", "/v1/admin/reload"), ("GET", "/v1/admin/rules"), ("POST", "/v1/admin/rules"),
    ("GET", "/v1/admin/rules/meta"), ("GET", "/v1/admin/rules/{key}"), ("PUT", "/v1/admin/rules/{key}/draft"),
    ("POST", "/v1/admin/rules/{key}/versions/{number}/measure"),
    ("POST", "/v1/admin/rules/{key}/versions/{number}/{action}"), ("GET", "/v1/codes/icd/{code}"),
    ("GET", "/v1/codes/sbs/search"), ("GET", "/v1/codes/sbs/{code}"), ("GET", "/v1/codes/search"),
    ("GET", "/v1/mapping"), ("PUT", "/v1/mapping"), ("POST", "/v1/mapping/check"),
    ("DELETE", "/v1/mapping/{alias_id}"), ("GET", "/v1/models"),
    ("POST", "/v1/owner/tenants/{tenant_id}/history"),
    ("DELETE", "/v1/owner/tenants/{tenant_id}/history/{run_id}"),
    ("GET", "/v1/owner/tenants/{tenant_id}/model"), ("POST", "/v1/owner/tenants/{tenant_id}/model/{action}"),
    ("POST", "/v1/owner/tenants/{tenant_id}/training"), ("GET", "/v1/reference/options"),
    ("GET", "/v1/review/names"), ("POST", "/v1/score"),
}

OWN_CLAIMS = {
    ("POST", "/v1/owner/tenants/{tenant_id}/api-keys/{prefix}/revoke"),
    ("POST", "/v1/admin/kb/clauses/split"), ("GET", "/v1/admin/kb/contracts"),
    ("POST", "/v1/admin/kb/contracts"), ("DELETE", "/v1/admin/kb/contracts/{reference}"),
    ("GET", "/v1/admin/kb/contracts/{reference}"), ("POST", "/v1/admin/kb/contracts/{reference}/clauses"),
    ("POST", "/v1/admin/kb/contracts/{reference}/prices/upload"), ("GET", "/v1/admin/kb/payers"),
    ("PUT", "/v1/admin/kb/payers/{payer}"), ("GET", "/v1/admin/kb/regulations"),
    ("POST", "/v1/admin/kb/regulations"), ("GET", "/v1/admin/kb/summary"), ("GET", "/v1/claims"),
    ("POST", "/v1/claims/check"), ("POST", "/v1/claims/upload"), ("POST", "/v1/claims/upload/preview"),
    ("DELETE", "/v1/claims/{claim_ref}"), ("GET", "/v1/claims/{claim_ref}"), ("GET", "/v1/codes/icd/{code}"),
    ("GET", "/v1/codes/mappings"), ("POST", "/v1/codes/mappings/suggest"),
    ("PUT", "/v1/codes/mappings/{internal_code}"), ("GET", "/v1/codes/sbs/search"),
    ("GET", "/v1/codes/sbs/{code}"), ("GET", "/v1/codes/search"),
}

OWN_DOCUMENTATION = {
    ("POST", "/v1/owner/tenants/{tenant_id}/api-keys/{prefix}/revoke"),
    ("GET", "/v1/codes/icd/{code}"), ("GET", "/v1/codes/sbs/search"), ("GET", "/v1/codes/sbs/{code}"),
    ("GET", "/v1/codes/search"), ("GET", "/v1/dictation/encounters"),
    ("GET", "/v1/dictation/encounters/{encounter_id}"),
    ("POST", "/v1/dictation/encounters/{encounter_id}/approve-and-predict"),
    ("POST", "/v1/dictation/process"), ("GET", "/v1/dictation/samples"),
    ("POST", "/v1/dictation/samples/upload"),
}

SUITE_ONLY = {
    ("GET", "/v1/admin/demo-invites"), ("POST", "/v1/admin/demo-invites"),
    ("DELETE", "/v1/admin/demo-invites/{invite_id}"), ("GET", "/v1/admin/demo-invites/dictations"),
    ("GET", "/v1/admin/demo-invites/{invite_id}/files"), ("GET", "/v1/admin/demo-invites/{invite_id}/files/all"),
    ("GET", "/v1/admin/demo-invites/{invite_id}/files/{file_id}"),
    ("POST", "/v1/auth/demo"),
    ("GET", "/v1/batches/{batch_id}/lines/{row}/advice"), ("PUT", "/v1/batches/{batch_id}/marks"),
    ("GET", "/v1/batches/{batch_id}/requests"), ("POST", "/v1/booking"),
    ("POST", "/v1/booking/paymob/notify"), ("GET", "/v1/booking/slots"), ("GET", "/v1/booking/{booking_id}"),
    ("POST", "/v1/booking/{booking_id}/approved"), ("POST", "/v1/booking/{booking_id}/confirm"),
    ("POST", "/v1/booking/{booking_id}/paymob-return"), ("POST", "/v1/booking/{booking_id}/release"),
    ("POST", "/v1/claims/{claim_ref}/check"), ("GET", "/v1/dictation/encounters/{encounter_id}/claims"),
    ("POST", "/v1/dictation/encounters/{encounter_id}/link"), ("GET", "/v1/outcomes/recovery/cases"),
    ("POST", "/v1/outcomes/recovery/letter"), ("PUT", "/v1/outcomes/recovery/status"),
    ("GET", "/v1/outcomes/recovery/summary"), ("POST", "/v1/site/visit"),
}

CONTROL = {
    ("GET", "/healthz"), ("GET", "/readyz"), ("POST", "/v1/auth/login"), ("POST", "/v1/auth/logout"),
    ("POST", "/v1/auth/mfa"), ("POST", "/v1/auth/mfa/activate"), ("POST", "/v1/auth/mfa/setup"),
    ("GET", "/v1/auth/options"), ("POST", "/v1/auth/refresh"), ("POST", "/v1/control/alerts/acknowledge"),
    ("GET", "/v1/control/audit"), ("POST", "/v1/control/contracts"),
    ("POST", "/v1/control/contracts/{contract_id}/cancel"), ("POST", "/v1/control/costs"),
    ("POST", "/v1/control/costs/{cost_id}/void"), ("GET", "/v1/control/customers"),
    ("POST", "/v1/control/deployments"), ("POST", "/v1/control/deployments/{deployment_id}/disable"),
    ("POST", "/v1/control/deployments/{deployment_id}/rotate-key"), ("GET", "/v1/control/finance"),
    ("POST", "/v1/control/ingest"), ("POST", "/v1/control/invoices"),
    ("POST", "/v1/control/invoices/{invoice_id}/payments"),
    ("POST", "/v1/control/invoices/{invoice_id}/void"), ("POST", "/v1/control/notifications/retry-failed"),
    ("GET", "/v1/control/overview"), ("GET", "/v1/control/usage"), ("GET", "/v1/me"), ("GET", "/v1/me/mfa"),
    ("POST", "/v1/me/mfa/activate"), ("POST", "/v1/me/mfa/disable"), ("POST", "/v1/me/mfa/recovery-codes"),
    ("POST", "/v1/me/mfa/setup"), ("DELETE", "/v1/me/sessions"), ("DELETE", "/v1/me/trusted-browsers"),
    ("GET", "/v1/site"),
    ("GET", "/v1/control/organizations"), ("POST", "/v1/control/organizations"),
    ("PUT", "/v1/control/organizations/{organization_id}"), ("GET", "/v1/control/subscriptions"),
    ("POST", "/v1/control/subscriptions"), ("PUT", "/v1/control/subscriptions/{subscription_id}"),
    ("GET", "/v1/control/api-keys"), ("POST", "/v1/control/api-keys"),
    ("POST", "/v1/control/api-keys/{key_id}/revoke"), ("GET", "/v1/control/entitlements"),
    ("GET", "/v1/control/demo-invites"), ("POST", "/v1/control/demo-invites"),
    ("POST", "/v1/control/demo-invites/{invite_id}/revoke"), ("GET", "/v1/control/demo-keys"),
    ("GET", "/v1/control/server/status"), ("POST", "/v1/control/server/start"), ("POST", "/v1/control/server/stop"),
    ("POST", "/v1/control/server/actions"), ("GET", "/v1/control/server/actions"),
    ("GET", "/v1/control/server/actions/{action_id}"), ("POST", "/v1/control/server/services/{service}/deploy"),
    ("POST", "/v1/control/server/services/{service}/retire"), ("POST", "/v1/control/enroll"),
    ("GET", "/v1/control/server/data"), ("POST", "/v1/control/server/purges"), ("GET", "/v1/control/server/purges"),
}
PRODUCTS = ("recovery", "insights", "prior_auth", "claims", "documentation")
OWN = {"recovery": OWN_RECOVERY, "insights": OWN_INSIGHTS, "prior_auth": OWN_PRIOR_AUTH, "claims": OWN_CLAIMS,
       "documentation": OWN_DOCUMENTATION}
EXPECTED = {**{p: SHARED | OWN[p] for p in PRODUCTS}, "control": CONTROL,
            "suite": SHARED | SUITE_ONLY | set().union(*OWN.values())}


@pytest.fixture()
def deployment(settings):
    made = []

    def make(profile, **updates):
        clear_cache()
        config = settings.model_copy(update={"product_profile": profile, "registry_dir": settings.data_dir / "none",
                                            **updates})
        if profile == "control":
            config = config.model_copy(update={"control_database_url": f"sqlite:///{settings.data_dir / 'c.db'}",
                                               "platform_tenant": "teriaq"})
            return create_control_app(config)
        app = create_app(config)
        made.append(app)
        return app

    yield make
    clear_cache()


def person(app, tenant="hospital", role="admin"):
    return {"Authorization": "Bearer " + create_token(secret_value(app.state.settings.jwt_secret), f"{role}-{tenant}", tenant, role)}


@pytest.mark.parametrize("profile", [*PRODUCTS, "suite", "control"])
def test_each_profile_publishes_exactly_its_routes(deployment, profile):
    app = deployment(profile)
    published = {(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in r.methods}
    assert published == EXPECTED[profile], (sorted(published - EXPECTED[profile]), sorted(EXPECTED[profile] - published))
    documented = {(m.upper(), path) for path, item in app.openapi()["paths"].items() for m in item}
    assert documented <= EXPECTED[profile], sorted(documented - EXPECTED[profile])


@pytest.mark.parametrize("profile,method,url,status", [
    ("prior_auth", "get", "/v1/recovery/triage", 404), ("prior_auth", "get", "/v1/batches", 404),
    ("documentation", "post", "/v1/score", 404), ("documentation", "post", "/v1/dictation/encounters/E1/link", 404),
    ("insights", "get", "/v1/outcomes/recovery/cases", 404), ("insights", "put", "/v1/batches/B1/marks", 404),
    ("claims", "post", "/v1/claims/C1/check", 404), ("claims", "post", "/v1/dictation/process", 404),
    # /v1/claims/{claim_ref} stays for GET and DELETE, so another method on it is 405, not 404
    ("recovery", "post", "/v1/claims/check", 405), ("recovery", "post", "/v1/score", 404),
])
def test_another_services_route_is_absent(deployment, profile, method, url, status):
    app = deployment(profile, platform_tenant="hospital")
    with TestClient(app) as client:
        assert getattr(client, method)(url, headers=person(app)).status_code == status


def test_a_hospital_account_is_refused_on_an_api_service_but_an_operator_is_not(deployment):
    app = deployment("prior_auth", platform_tenant="teriaq")
    with TestClient(app) as client:
        hospital = person(app, "hospital")
        for url in ("/v1/admin/rules", "/v1/mapping", "/v1/models"):
            refused = client.get(url, headers=hospital)
            assert refused.status_code == 403 and refused.json()["error"]["code"] == "operator_only", url
        assert client.post("/v1/score", headers=hospital, json={}).json()["error"]["code"] == "operator_only"
        # keys come from Control: a hospital's admin has nothing to do here, not even its keys
        for url in ("/v1/me", "/v1/admin/api-keys"):
            assert client.get(url, headers=hospital).json()["error"]["code"] == "operator_only", url
        assert client.get("/v1/admin/rules", headers=person(app, "teriaq")).status_code == 200


def test_the_same_account_works_on_the_recovery_service(deployment):
    app = deployment("recovery", platform_tenant="teriaq")
    with TestClient(app) as client:
        assert client.get("/v1/recovery/triage", headers=person(app, "hospital")).status_code == 200


def test_a_key_for_claims_is_refused_on_the_documentation_service(deployment):
    app = deployment("documentation")
    key = "tq_live_" + "k" * 32
    with app.state.sessions.begin() as db:
        db.add(ApiKey(tenant_id="hospital", name="HIS", prefix=key[:12], role="operator", services=["claims"],
                      expires_at=datetime.now(UTC) + timedelta(days=30), created_by="test",
                      key_hash=key_hash(key, secret_value(app.state.settings.hash_secret))))
    with TestClient(app) as client:
        refused = client.post("/v1/dictation/process", headers={"X-API-Key": key}, data={"text": TEXT})
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "api_key_scope"


@pytest.mark.parametrize("profile", [*PRODUCTS, "suite"])
def test_only_prior_auth_and_the_suite_load_the_prediction_model(deployment, monkeypatch, profile):
    started = []
    monkeypatch.setattr("rcm.api.app.ScoringService", lambda *a, **k: started.append(profile))
    deployment(profile)
    assert started == ([profile] if profile in {"prior_auth", "suite"} else [])


def test_insights_reads_an_answer_file_without_a_model(deployment, synthetic_csv, monkeypatch):
    monkeypatch.setattr("rcm.api.app.ScoringService", lambda *a, **k: pytest.fail("Insights loaded the model"))
    app = deployment("insights")
    assert app.state.service is None
    files = {"file": ("answers.xlsx", make_xlsx(synthetic_csv, 300), "application/octet-stream")}
    with TestClient(app) as client:
        made = client.post("/v1/batches?kind=adjudicated", files=files, headers=person(app))
        assert made.status_code == 202, made.text
        batch = client.get(f"/v1/batches/{made.json()['batch_id']}", headers=person(app)).json()
        assert batch["status"] == "done", batch
        assert client.get("/v1/outcomes/lines", headers=person(app)).json()["total"] > 0
        assert client.get("/v1/outcomes/intelligence", headers=person(app)).status_code == 200
        audit = client.post("/v1/batches", files=files, headers=person(app))
        assert audit.status_code == 403 and audit.json()["error"]["code"] == "service_unavailable"


def test_documentation_approves_without_a_prediction(deployment, monkeypatch, tmp_path):
    monkeypatch.setattr("rcm.api.app.ScoringService", lambda *a, **k: pytest.fail("Documentation loaded the model"))
    app = deployment("documentation", platform_tenant="hospital")
    icd = tmp_path / "icd.json.gz"
    with gzip.open(icd, "wt", encoding="utf-8") as f:
        json.dump({"meta": {"origin": "test", "edition": "test"}, "codes": [
            {"code": "I20.0", "description": "Unstable angina", "parent": None, "assignable": True}]}, f)
    app.state.settings.icd_catalog_path = icd
    app.state.dictation.client, app.state.dictation.transcriber = FakeClient(), FakeTranscriber()
    with TestClient(app) as client:
        made = client.post("/v1/dictation/process", headers=person(app), data={"text": TEXT, "payer": "BUPA ARABIA"})
        assert made.status_code == 201, made.text
        body = {"clinical_form": FORM, "diagnoses": ["I20.0"], "payer": "BUPA ARABIA",
                "procedures": [{"code": next(iter(catalog().codes)), "quantity": 1, "amount": 250}]}
        url = f"/v1/dictation/encounters/{made.json()['encounter_id']}/approve-and-predict"
        checked = client.post(url, headers=person(app), json=body)
        assert checked.status_code == 200, checked.text
        assert checked.json()["check"] == {"lines": [], "risk": None, "note": "not_assessed"}


def test_the_retired_prediction_profile_names_its_replacements(monkeypatch):
    with pytest.raises(ValidationError, match="prior_auth or claims"):
        Settings(_env_file=None, product_profile="prediction")
    monkeypatch.setenv("RCM_PRODUCT_PROFILE", "prediction")
    with pytest.raises(ValidationError, match="prior_auth or claims"):
        Settings(_env_file=None)
