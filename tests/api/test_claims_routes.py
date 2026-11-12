import importlib.util
import json
from pathlib import Path

import pytest

from rcm.claims.service import ClaimsService
from rcm.config.settings import secret_value
from rcm.world import kb
from rcm.world.base import BasePopulation
from rcm.world.synthetic import WorldConfig, generate_world

_spec = importlib.util.spec_from_file_location("world_fixtures", Path(__file__).parents[1] / "unit" / "world" / "conftest.py")
_fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixtures)

CLAIMS = ("claim_ref,payer,member_id,service_date,submitted_on,service_code,service_name,quantity,unit_price,outcome,"
          "approved_amount,reason_codes,decided_on\n"
          "C-1,BUPA,M-1,2025-03-01,2025-03-03,LAB1,HBA1C,1,120,denied,0,BE-1-4,2025-03-15\n"
          "C-2,BUPA,M-1,2025-04-01,,LAB2,LIPID PROFILE,1,400,,,,\n")
APPROVALS = "pa_ref,member_id,payer,service_code,approved_qty,decided_on,valid_until\nPA-1,M-1,BUPA,LAB1,1,2025-02-27,2025-03-30\n"


@pytest.fixture()
def app_client(client, settings):
    """The app with a claims service that has no model, whatever the local registry holds."""
    client.app.state.claims = ClaimsService(client.app.state.sessions, None, secret_value(settings.hash_secret))
    return client


def upload(client, headers, kind, text, name="f.csv", **params):
    return client.post("/v1/claims/upload", params={"kind": kind, **params}, files={"file": (name, text.encode(), "text/csv")},
                       headers=headers)


def test_load_list_check_and_delete(app_client, token):
    viewer, operator, admin = token("viewer", "h1"), token("operator", "h1"), token("admin", "h1")
    assert upload(app_client, viewer, "claims", CLAIMS).status_code == 403
    r = upload(app_client, operator, "claims", CLAIMS)
    assert r.status_code == 201 and r.json() == {"kind": "claims", "claims": 2, "items": 2, "replaced": 0}
    again = upload(app_client, operator, "claims", CLAIMS).json()  # the same sheet again: merged, nothing doubled
    assert (again["claims"], again["items"], again["unchanged"]) == (0, 0, 2)
    assert upload(app_client, operator, "claims", CLAIMS, replace="true").json()["replaced"] == 2
    assert upload(app_client, operator, "approvals", APPROVALS).json() == {"kind": "approvals", "approvals": 1}

    listed = app_client.get("/v1/claims", headers=viewer).json()
    assert listed["total"] == 2 and {c["state"] for c in listed["claims"]} == {"cut", "draft"}
    assert app_client.get("/v1/claims?state=draft", headers=viewer).json()["claims"][0]["claim_ref"] == "C-2"
    assert app_client.get("/v1/claims", headers=token("viewer", "other")).json()["total"] == 0  # tenant-scoped

    detail = app_client.get("/v1/claims/C-1", headers=viewer).json()
    assert detail["items"][0]["decisions"][0]["reason_codes"] == ["BE-1-4"] and "member_key" not in detail

    report = app_client.post("/v1/claims/C-1/check", headers=viewer).json()
    assert report["verdict"] == "fix" and report["as_of"] == "2025-03-03"
    assert report["fix_first"][0]["code"] == "BE-1-4" and "PA-1" in report["fix_first"][0]["text_en"]
    assert report["items"][0]["outcome"]["outcome"] == "denied" and report["model"] is None

    doc = app_client.post("/v1/claims/C-2/documents", headers=operator,
                          json={"doc_type": "clinical_note", "title": "Note", "text": "History\nFatigue.\n\nPlan\nLipids."})
    assert doc.status_code == 201 and doc.json()["sections"] == 2
    assert app_client.get("/v1/claims/C-2", headers=viewer).json()["documents"][0]["attached"] is True

    assert app_client.delete("/v1/claims/C-2", headers=operator).status_code == 403
    assert app_client.delete("/v1/claims/C-2", headers=admin).status_code == 204
    assert app_client.get("/v1/claims/C-2", headers=viewer).status_code == 404
    assert app_client.post("/v1/claims/C-404/check", headers=viewer).json()["error"]["code"] == "not_found"


def test_check_a_json_claim(app_client, token):
    operator, viewer = token("operator", "h1"), token("viewer", "h1")
    upload(app_client, operator, "approvals", APPROVALS)
    claim = {"payer": "Bupa Arabia", "member_id": "M-1", "service_date": "2025-03-01", "submitted_on": "2025-03-02",
             "items": [{"service_code": "LAB1", "service_name": "HBA1C", "quantity": 1, "unit_price": 120}]}
    r = app_client.post("/v1/claims/check", json=claim, headers=viewer)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["stored"] is False and body["verdict"] == "fix" and body["items"][0]["facts"]["pa_available"] == ["PA-1"]
    assert app_client.get("/v1/claims", headers=viewer).json()["total"] == 0  # nothing stored
    fixed = app_client.post("/v1/claims/check", json=claim | {"pa_refs": ["PA-1"]}, headers=viewer).json()
    assert fixed["verdict"] == "ready" and fixed["fix_first"] == []
    twice = claim | {"items": [claim["items"][0] | {"seq": 1}] * 2}
    assert app_client.post("/v1/claims/check", json=twice, headers=viewer).status_code == 422  # two items numbered 1
    by_position = claim | {"items": claim["items"] * 2}  # unnumbered items are numbered in order
    assert [i["seq"] for i in app_client.post("/v1/claims/check", json=by_position, headers=viewer).json()["items"]] == [1, 2]
    no_price = claim | {"items": [{"service_code": "LAB1", "quantity": 1}]}
    assert app_client.post("/v1/claims/check", json=no_price, headers=viewer).status_code == 422


def test_a_dental_line_is_checked_for_its_tooth_and_surfaces(app_client, token):
    """The tooth and surfaces a hospital system sends with a dental line: an FDI number that names no tooth, and more
    additional surfaces than the record lists, are coding problems to fix before the claim goes."""
    viewer = token("viewer", "h1")
    line = {"service_code": "D1", "service_name": "COMPOSITE FILLING", "sbs_code": "97521-02-00", "quantity": 3,
            "unit_price": 100, "surface": "MOD"}
    claim = {"payer": "Bupa Arabia", "service_date": "2026-02-01", "submitted_on": "2026-02-02",
             "items": [line | {"tooth": "19"}, line | {"tooth": "36"}, line | {"tooth": "36", "quantity": 2}]}
    r = app_client.post("/v1/claims/check", json=claim, headers=viewer)
    assert r.status_code == 200, r.text
    wrong_tooth, too_many, fine = (
        [p for p in item["problems"] if p["code"] == "CODING"] for item in r.json()["items"])
    assert len(wrong_tooth) == 1 and wrong_tooth[0]["text_en"].startswith("19 is not an FDI tooth number")
    assert len(too_many) == 1 and "at most 2 more" in too_many[0]["text_en"] and too_many[0]["text_ar"]
    assert fine == [] and r.json()["verdict"] in ("review", "fix")
    long = claim | {"items": [line | {"tooth": "3" * 41}]}
    assert app_client.post("/v1/claims/check", json=long, headers=viewer).status_code == 422


def test_bad_files_and_the_sandbox(app_client, token):
    operator = token("operator", "sandbox")
    base = BasePopulation.from_frame(_fixtures.make_clean_frame(400), source={"path": "synthetic test frame"})
    kb.write_world(app_client.app.state.sessions, generate_world(base, WorldConfig(seed=3, claims=60)), "sandbox")
    r = upload(app_client, operator, "claims", CLAIMS)
    assert r.status_code == 409 and r.json()["error"]["code"] == "sandbox_tenant"
    h1 = token("operator", "h1")
    bad = upload(app_client, h1, "claims", CLAIMS.replace("2025-03-01", "01/03/2025"))
    assert bad.status_code == 422 and "row 2" in bad.json()["error"]["message"]
    assert upload(app_client, h1, "claims", CLAIMS, name="claims.pdf").status_code == 422
    assert upload(app_client, h1, "coverage", "member_id,payer\nM-1,BUPA\n").json()["error"]["message"].startswith("missing column")
    # a stored sandbox claim can still be checked (read-only)
    ref = app_client.get("/v1/claims?state=cut&limit=1", headers=token("viewer", "sandbox")).json()["claims"][0]["claim_ref"]
    assert app_client.post(f"/v1/claims/{ref}/check", headers=token("viewer", "sandbox")).status_code == 200
    assert app_client.delete(f"/v1/claims/{ref}", headers=token("admin", "sandbox")).status_code == 409


def test_nphies_answers_and_information_requests_land_on_the_claims_on_file(app_client, token):
    """The payers' FHIR messages (tests/data/nphies, the published IG examples) instead of a CSV of answers."""
    import json

    from unit.adapters.test_nphies_messages import denied_variant, raw

    operator = token("operator", "h1")
    claims = ("claim_ref,payer,member_id,service_date,service_code,service_name,quantity,unit_price,item_seq,outcome,"
              "approved_amount,reason_codes,decided_on\n"
              "req_3085,BUPA,M-9,2023-12-01,S1,ADMISSION,1,5000,1,,,,\nreq_3085,BUPA,M-9,2023-12-01,S2,CBC,1,300,2,,,,\n"
              "req_1188070,BUPA,M-9,2023-12-02,S3,MRI,1,900,1,denied,0,SE-1-6,2023-12-05\n")
    assert upload(app_client, operator, "claims", claims).status_code == 201

    def nphies(content: bytes, who=operator):
        return app_client.post("/v1/claims/upload", params={"kind": "nphies"}, headers=who,
                               files={"file": ("answers.json", content, "application/fhir+json")})

    assert nphies(raw("claim-response.json"), token("viewer", "h1")).status_code == 403
    first = nphies(json.dumps(denied_variant()).encode()).json()
    assert first["answers"] == 2 and first["claims_not_on_file"] == 0
    claim = app_client.get("/v1/claims/req_3085", headers=operator).json()
    decision = claim["items"][1]["decisions"][0]
    assert (decision["outcome"], decision["approved_amount"], decision["reason_codes"]) == ("denied", 0.0, ["MN-1-1"])
    assert decision["remark"] == "Not medically justified as documented." and decision["decided_on"] == "2023-12-06"
    again = nphies(json.dumps(denied_variant()).encode()).json()
    assert again["answers"] == 0 and again["already_stored"] == 2  # the same file twice stores nothing twice
    # the payer asks for information about req_1188070, whose item it denied: the request lands on that item
    held = nphies(raw("communication-request.json")).json()
    assert held["information_requests"] == 1 and held["not_answers"] == {}
    item = app_client.get("/v1/claims/req_1188070", headers=operator).json()["items"][0]
    assert item["decisions"][0]["info_request"].startswith("Please provide an updated lab report")
    unknown = nphies(raw("claim-response.json").replace(b"req_3085", b"req_unknown")).json()
    assert unknown["claims_not_on_file"] == 1 and unknown["examples_not_on_file"] == ["req_unknown"]
    bad = nphies(b"not json")
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_upload"


WASEEL = ("Claim Numbr,Insurer,Patient Name,File No,DOS,Service Code,Description,Qty,Gross Amount,Net Paid,Status,"
          "Rejection Reason\n"
          "W-1,BUPA,X Y,40912,03/04/2025,RAD1,MRI KNEE,1,1800,0,Rejected,MN-1-1 not justified\n")


def test_any_sheet_loads_through_the_column_mapper_and_its_layout_is_remembered(client, token):
    operator = token("operator", "h-map")
    files = {"file": ("waseel.csv", WASEEL.encode(), "text/csv")}
    needed = client.post("/v1/claims/upload", params={"kind": "claims"}, headers=operator, files=files)
    assert needed.status_code == 422 and needed.json()["error"]["code"] == "mapping_needed"
    proposal = needed.json()["error"]["details"][0]
    assert proposal["guessed"] == ["claim_ref"] and proposal["date_order"] == "ambiguous"

    preview = client.post("/v1/claims/upload/preview", params={"kind": "claims"}, headers=operator, files=files).json()
    assert preview["dropped"] == ["Patient Name"] and preview["rows"] == 1 and preview["sample"][0]["mrn"] == "40•••"
    assert "X Y" not in str(preview)
    assert client.post("/v1/claims/upload/preview", params={"kind": "claims"}, headers=token("viewer", "h-map"),
                       files=files).status_code == 403

    fields = {**preview["mapping"]}
    done = client.post("/v1/claims/upload", params={"kind": "claims"}, headers=operator, files=files,
                       data={"fields": json.dumps(fields), "date_order": "MDY", "profile_name": "Waseel rejections"})
    assert done.status_code == 201, done.text
    assert done.json()["claims"] == 1 and done.json()["mapped"]["date_order"] == "MDY"
    claim = client.get("/v1/claims/W-1", headers=operator).json()
    assert claim["service_date"] == "2025-03-04" and claim["items"][0]["decisions"][0]["reason_codes"] == ["MN-1-1"]

    again = client.post("/v1/claims/upload/preview", params={"kind": "claims"}, headers=operator, files=files).json()
    assert again["profile"] == "Waseel rejections" and again["ready"] is True
    reload = client.post("/v1/claims/upload", params={"kind": "claims", "replace": "true"}, headers=operator, files=files)
    assert reload.status_code == 201 and reload.json()["replaced"] == 1  # the saved layout, no question
    bad = client.post("/v1/claims/upload", params={"kind": "claims"}, headers=operator, files=files,
                      data={"fields": "not json"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_upload"
