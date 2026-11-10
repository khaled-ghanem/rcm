"""The claims physician's desk end to end (docs/services/recovery.md, "The claims physician's desk"): who decides what (C8), the treating
doctor's link and PIN (C9, C35, C43, C44), the escalation bar and the medical director's report (C41), the inpatient
days (C27), the criteria cards (C31, C36), the reviewer's labels (C51), the scorecard (C47), the prevention report
(C50) and the validation month (C49)."""

import io
from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from rcm.config.settings import secret_value
from rcm.db.models import Tenant
from rcm.db.world_models import ClinicianLink
from rcm.platform.accounts import create_account
from rcm.platform.identity import create_token
from rcm.recovery_agent import cards
from rcm.recovery_agent.evaluation import bench
from rcm.subscriptions.access import clear_cache

PASSWORD = "correct horse battery"


@pytest.fixture()
def noor(client, settings, monkeypatch, tmp_path):
    """Al Noor with the test set uploaded as a hospital uploads it, and its people: an administrator, the recovery
    approver (the specialist desk's head), the claims physician, a preparer and a viewer; and Teriaq's owner."""
    monkeypatch.setattr(client.app.state.settings, "platform_tenant", "teriaq")
    clear_cache()
    people = {"boss": ("admin", None), "spec": ("operator", {"recovery": "approver"}),
              "doc": ("operator", {"recovery": "physician"}), "prep": ("operator", {"recovery": "preparer"}),
              "look": ("operator", {"recovery": "viewer"})}
    with client.app.state.sessions() as db:
        db.add(Tenant(id="noor", name="Al Noor", config_json={}))
        db.add(Tenant(id="teriaq", name="Teriaq", config_json={}))
        for name, (role, service_roles) in people.items():
            create_account(db, tenant_id="noor", username=name, password=PASSWORD, role=role,
                           created_by="t").service_roles = service_roles
        create_account(db, tenant_id="teriaq", username="owner", password=PASSWORD, role="admin", created_by="t")
        db.commit()
    clear_cache()

    def who(name):
        tenant = "teriaq" if name == "owner" else "noor"
        role = "admin" if name in ("boss", "owner") else "operator"
        return {"Authorization": "Bearer " + create_token(secret_value(settings.jwt_secret), name, tenant, role,
                                                         console="admin" if name in ("boss", "owner") else "app")}

    bench.export_files(tmp_path)
    for kind, name in (("claims", "1_claims.csv"), ("approvals", "2_approvals.csv"), ("coverage", "3_coverage.csv")):
        r = client.post("/v1/claims/upload", params={"kind": kind}, headers=who("boss"),
                        files={"file": (name, (tmp_path / name).read_bytes(), "text/csv")})
        assert r.status_code == 201, r.text
    refs = {c.key: bench.claim_ref(i) for i, c in enumerate(bench.CASES, start=1)}
    return who, refs


def _paper(client, who, ref, key):
    content, name, media = bench.paper_file(bench.papers()[key][1])
    r = client.post(f"/v1/recovery/claims/{ref}/items/1/evaluate", headers=who("doc"), files={"file": (name, content, media)})
    assert r.status_code == 200, r.text
    return r.json()


def test_each_desk_decides_its_own_lines_and_packages(client, noor):
    who, refs = noor
    assert client.get("/v1/recovery/triage", headers=who("doc")).json()["desks"] == ["physician"]
    assert client.get("/v1/recovery/triage", headers=who("spec")).json()["desks"] == ["specialist"]
    assert client.get("/v1/recovery/triage", headers=who("boss")).json()["desks"] == ["physician", "specialist"]
    # a specialist's package (a field to fix and resend): the approver decides it, the physician cannot
    fix = client.post(f"/v1/recovery/claims/{refs['nphies-error']}/prepare", headers=who("prep")).json()
    refused = client.post(f"/v1/recovery/packages/{fix['id']}/approve", json={}, headers=who("doc"))
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "desk_role"
    assert client.post(f"/v1/recovery/packages/{fix['id']}/approve", json={}, headers=who("prep")).json()["error"]["code"] == "service_role"
    approved = client.post(f"/v1/recovery/packages/{fix['id']}/approve", json={"version": fix["version"],
                           "correction_reviews": [{"item_seq": 1, "source_reference": "synthetic-HIS-reference",
                            "change": "Restore the rejected field from the original source", "confirmed": True}]}, headers=who("spec")).json()
    assert approved["status"] == "approved"
    sent = client.post(f"/v1/recovery/packages/{fix['id']}/sent", json={"version": approved["version"]}, headers=who("prep"))
    assert sent.status_code == 200 and sent.json()["status"] == "sent"
    assert sent.json()["reviewed_by"] == "spec"
    # a clinical appeal: only the claims physician decides it
    reading = _paper(client, who, refs["mn-procedure"], "mn-procedure-enough")
    assert reading["sufficient"] and reading["review"]["card"]["key"] == "generic" and reading["paper"]
    appeal = client.post(f"/v1/recovery/claims/{refs['mn-procedure']}/prepare", headers=who("prep")).json()
    no = client.post(f"/v1/recovery/packages/{appeal['id']}/approve", json={}, headers=who("spec"))
    assert no.status_code == 403 and no.json()["error"]["code"] == "desk_role"
    assert client.post(f"/v1/recovery/packages/{appeal['id']}/approve", json={"version": appeal["version"]}, headers=who("doc")).json()["status"] == "approved"
    paper = client.get(f"/v1/recovery/claims/{refs['mn-procedure']}/items/1/paper", headers=who("look")).json()
    assert paper["sections"] and paper["quotes"]  # the split screen: the paper's text with what was quoted
    # the physician confirms a clinical denial is right; the approver cannot write off a clinical line
    line = [{"claim_ref": refs["mn-lab"], "item_seq": 1}]
    assert client.post("/v1/recovery/lines/valid", json={"lines": line}, headers=who("spec")).json() == {"done": 0, "skipped": 1}
    assert client.post("/v1/recovery/lines/valid", json={"lines": line}, headers=who("doc")).json()["done"] == 1


def test_the_treating_doctor_answers_from_a_link_and_the_physician_takes_the_late_entry(client, noor):
    who, refs = noor
    ref = refs["mn-scan-clinic"]
    reading = _paper(client, who, ref, "mn-scan-clinic-no-reason")
    assert not reading["sufficient"] and reading["review"]["verdict"] == "ask_doctor"
    asked = client.post(f"/v1/recovery/claims/{ref}/items/1/links", json={}, headers=who("doc"))
    assert asked.status_code == 201, asked.text
    made = asked.json()
    assert made["clinician"] == bench.DOCTORS["ORTHOPEDICS"] and len(made["pin"]) == 6 and made["path"].startswith("/ask/")
    token = made["path"].split("/")[-1]
    # before the PIN: nothing of the visit
    peek = client.get(f"/v1/ask/{token}").json()
    assert peek["state"] == "open" and set(peek) == {"state", "expires_at"}
    wrong = client.post(f"/v1/ask/{token}/open", json={"pin": "000000" if made["pin"] != "000000" else "111111"})
    assert wrong.status_code == 403 and wrong.json()["error"]["code"] == "wrong_pin"
    card = client.post(f"/v1/ask/{token}/open", json={"pin": made["pin"]}).json()
    assert card["visit"]["mrn"].startswith("MRN-") and card["visit"]["doctor"] == bench.DOCTORS["ORTHOPEDICS"]
    assert card["note"] and [q["type"] for q in card["questions"]] == ["indication"]
    assert card["questions"][0]["choices"] == ["present", "absent", "not_assessed", "other"]
    answer = {"pin": made["pin"], "answers": [{"key": "indication", "choice": "present",
                                               "words": "persistent knee pain for 8 weeks despite physiotherapy"}]}
    assert client.post(f"/v1/ask/{token}/answer", json=answer).json() == {"answered": True, "addendum": True}
    again = client.post(f"/v1/ask/{token}/answer", json=answer)
    assert again.status_code == 409 and again.json()["error"]["code"] == "link_answered"  # it answers once
    links = client.get(f"/v1/recovery/claims/{ref}/items/1/links", headers=who("look")).json()["links"]
    assert links[0]["state"] == "answered" and "late entry" in links[0]["answer"]["addendum"]["en"]
    # the physician takes it only once copied into the medical record; the approver never
    first = links[0]["id"]
    assert client.post(f"/v1/recovery/links/{first}/take", json={"emr_confirmed": True}, headers=who("spec")).status_code == 403
    no_emr = client.post(f"/v1/recovery/links/{first}/take", json={}, headers=who("doc"))
    assert no_emr.status_code == 422 and no_emr.json()["error"]["code"] == "emr_required"
    took = client.post(f"/v1/recovery/links/{first}/take", json={"emr_confirmed": True}, headers=who("doc")).json()
    assert took["sufficient"] and took["addendum_link"] == first and "addendum" in took["title"]
    row = client.get(f"/v1/recovery/triage?q={ref}", headers=who("look")).json()["lines"][0]
    assert row["bucket"] == "ready" and row["query"]["state"] == "used"


def test_a_doctor_who_did_not_assess_it_closes_the_line_and_five_wrong_pins_lock_the_link(client, noor, settings):
    who, refs = noor
    ref = refs["mn-lab"]
    made = client.post(f"/v1/recovery/claims/{ref}/items/1/links",
                       json={"clinician": {"name": "Dr. New Doctor", "department": "INTERNAL MEDICINE", "phone": "0550000000"}},
                       headers=who("prep")).json()
    token = made["path"].split("/")[-1]
    none = client.post(f"/v1/ask/{token}/answer", json={"pin": made["pin"], "none_assessed": True})
    assert none.json() == {"answered": True, "addendum": False}
    link = client.get(f"/v1/recovery/claims/{ref}/items/1/links", headers=who("doc")).json()["links"][0]
    assert client.post(f"/v1/recovery/links/{link['id']}/take", json={"emr_confirmed": True},
                       headers=who("doc")).json()["error"]["code"] == "link_state"
    assert client.post(f"/v1/recovery/links/{link['id']}/close", headers=who("doc")).json()["done"] == 1
    decided = client.get(f"/v1/recovery/triage?q={ref}", headers=who("look")).json()["lines"][0]
    assert decided["state"]["state"] == "written_off" and "not assessed" in decided["state"]["reason"]
    directory = client.get("/v1/recovery/clinicians", headers=who("look")).json()["clinicians"]
    assert any(c["name"] == "Dr. New Doctor" and c["has_contact"] for c in directory)
    # a fresh link, five wrong PINs: locked
    other = client.post(f"/v1/recovery/claims/{refs['mn-medicine']}/items/1/links", json={}, headers=who("doc")).json()
    tok = other["path"].split("/")[-1]
    bad = "000000" if other["pin"] != "000000" else "111111"
    codes = [client.post(f"/v1/ask/{tok}/open", json={"pin": bad}).json()["error"]["code"] for _ in range(5)]
    assert codes == ["wrong_pin"] * 4 + ["link_locked"]
    locked = client.post(f"/v1/ask/{tok}/open", json={"pin": other["pin"]})
    assert locked.status_code == 423 and locked.json()["error"]["code"] == "link_locked"  # even the right PIN now
    assert client.get("/v1/ask/not-a-real-token").status_code == 404


def test_the_escalation_bar_and_the_medical_directors_report(client, noor):
    who, refs = noor
    made = client.post(f"/v1/recovery/claims/{refs['mn-emergency']}/items/1/links", json={}, headers=who("doc")).json()
    with client.app.state.sessions() as db:  # asked 50 hours ago and not answered: overdue
        db.get(ClinicianLink, made["id"]).created_at = datetime.now(UTC) - timedelta(hours=50)
        db.commit()
    page = client.get("/v1/recovery/triage?queue=physician&view=escalation", headers=who("doc")).json()
    assert page["summary"]["escalation"]["overdue"] == 1
    assert page["lines"][0]["claim_ref"] == refs["mn-emergency"] and page["lines"][0]["query"]["overdue"]
    book = pd.ExcelFile(io.BytesIO(client.get("/v1/recovery/queries.xlsx", headers=who("look")).content))
    assert book.sheet_names == ["By department", "Lines"]
    assert book.parse("By department")["Unanswered over 48 h"].sum() == 1
    client.put("/v1/me/departments", json={"departments": ["EMERGENCY"]}, headers=who("doc"))
    mine = client.get("/v1/recovery/triage?queue=physician&mine=true", headers=who("doc")).json()["lines"]
    assert mine and {x["department"] for x in mine} == {"EMERGENCY"}


def test_stay_days_are_argued_day_by_day(client, noor):
    who, refs = noor
    ref = refs["ward-days"]
    line = client.get(f"/v1/recovery/triage?q={ref}", headers=who("look")).json()["lines"][0]
    assert line["request"]["doc_type"] == "daily_notes" and [d["day"] for d in line["request"]["days"]] == [4, 5]
    thin = _paper(client, who, ref, "ward-days-thin")
    assert not thin["sufficient"] and "day 4" in thin["cdi_query"]["en"]
    full = _paper(client, who, ref, "ward-days-notes")
    assert full["sufficient"] and [d["status"] for d in full["days"]] == ["met", "met"]
    assert "Day 4" in full["justification"]["en"] and "SAR 900.00" in full["justification"]["en"] and not full["unsupported"]


def test_cards_the_payers_conditions_and_the_reviewers_labels(client, noor):
    who, refs = noor
    assert client.get("/v1/recovery/cards", headers=who("look")).status_code == 403
    assert client.get("/v1/recovery/cards", headers=who("spec")).status_code == 403
    listed = client.get("/v1/recovery/cards", headers=who("doc")).json()["cards"]
    assert len(listed) == len(cards.DRAFTS) and all(c["shared"] and c["versions"][0]["status"] == "draft" for c in listed)
    shared = client.post("/v1/recovery/cards/mri-lumbar/versions/1/approve", json={"reviewer": "Dr. X"}, headers=who("doc"))
    assert shared.status_code == 403 and shared.json()["error"]["code"] == "shared_card"
    card = {"key": "knee-xray", "title_en": "Knee X-ray", "title_ar": "أشعة الركبة", "words": [["X-RAY", "XRAY"], ["KNEE"]],
            "criteria": [{"key": "indication", "type": "indication", "en": "why", "ar": "لماذا"}]}
    assert client.post("/v1/recovery/cards", json=card, headers=who("spec")).status_code == 403
    assert client.post("/v1/recovery/cards", json=card, headers=who("doc")).status_code == 201
    no_sources = client.post("/v1/recovery/cards/knee-xray/versions/1/approve", json={"reviewer": "Dr. Lama"}, headers=who("doc"))
    assert no_sources.status_code == 409 and "sources" in no_sources.json()["error"]["message"]
    v2 = client.post("/v1/recovery/cards/knee-xray/versions", headers=who("doc"),
                     json={"criteria": card["criteria"], "sources": [{"title": "Our imaging policy", "read_on": "2026-11-01"}]})
    assert v2.json()["version"] == 2
    assert client.post("/v1/recovery/cards/knee-xray/versions/2/approve", json={"reviewer": "Dr. Lama"},
                       headers=who("doc")).json()["status"] == "approved"
    assert client.post("/v1/recovery/cards/knee-xray/versions/2/activate", headers=who("doc")).json()["status"] == "active"
    cond = client.post("/v1/recovery/cards/vitamin-d/payer-criteria", headers=who("doc"), json={
        "payer": "TAWUNIYA", "kind": "diagnosis", "text": "Vitamin D only with osteoporosis or CKD", "codes": ["M81", "N18"],
        "source": "TAWUNIYA remark, October"})
    assert cond.status_code == 201
    assert client.get("/v1/recovery/cards/vitamin-d", headers=who("look")).status_code == 403
    got = client.get("/v1/recovery/cards/vitamin-d", headers=who("doc")).json()
    assert got["payer_criteria"][0]["codes"] == ["M81", "N18"]
    # the reviewer in a supervised pilot: the physician's verdict beside the reviewer's
    assert client.put("/v1/admin/settings/recovery", json={"reviewer": "supervised"}, headers=who("boss")).json()["reviewer"] == "supervised"
    _paper(client, who, refs["mn-lab"], "mn-lab-vague")
    assert client.post(f"/v1/recovery/claims/{refs['mn-lab']}/items/1/label", json={"verdict": "ask"},
                       headers=who("spec")).status_code == 403
    labelled = client.post(f"/v1/recovery/claims/{refs['mn-lab']}/items/1/label", json={"verdict": "ask"}, headers=who("doc"))
    assert labelled.status_code == 201 and labelled.json() == {"reviewer": "ask_doctor", "physician": "ask"}
    score = client.get("/v1/recovery/scorecard", headers=who("look")).json()
    assert score["reviewer"]["labels"] == 1 and score["reviewer"]["agreed"] == 1
    assert set(score["categories"]) == {"fast_cash", "clinical", "contract"}


def test_the_prevention_report_and_who_sees_it_by_doctor(client, noor):
    who, _refs = noor
    teams = client.get("/v1/recovery/prevention?by=team", headers=who("look")).json()["groups"]
    assert teams and teams[0]["at_stake"] >= teams[-1]["at_stake"] and teams[0]["codes"]
    assert client.get("/v1/recovery/prevention?by=doctor", headers=who("spec")).status_code == 403
    doctors = client.get("/v1/recovery/prevention?by=doctor", headers=who("doc")).json()["groups"]
    assert {g["key"] for g in doctors} >= {bench.DOCTORS["ORTHOPEDICS"]}
    book = pd.ExcelFile(io.BytesIO(client.get("/v1/recovery/prevention.xlsx?lang=ar", headers=who("boss")).content))
    assert book.sheet_names == ["حسب الفريق", "حسب القسم", "حسب الطبيب"]


def test_a_validation_month_works_its_payers_and_is_deleted_when_it_ends(client, noor):
    who, _refs = noor
    pilot = {"payers": ["BUPA"], "starts_on": "2026-11-01", "ends_on": "2026-11-30"}
    assert client.put("/v1/owner/tenants/noor/pilot", json=pilot, headers=who("boss")).status_code == 403  # owner only
    assert client.put("/v1/owner/tenants/noor/pilot", json=pilot, headers=who("owner")).json()["payers"] == ["BUPA"]
    page = client.get("/v1/recovery/triage", headers=who("look")).json()
    assert page["total"] > 0 and set(page["payers"]) == {"BUPA"} and page["settings"]["pilot"]["ends_on"] == "2026-11-30"
    wrong = client.post("/v1/owner/tenants/noor/pilot/purge", json={"confirm": "nope"}, headers=who("owner"))
    assert wrong.status_code == 422
    gone = client.post("/v1/owner/tenants/noor/pilot/purge", json={"confirm": "noor"}, headers=who("owner")).json()
    assert gone["deleted"]["claims"] == len(bench.CASES) + 1  # with the duplicate's paid twin
    after = client.get("/v1/recovery/triage", headers=who("look")).json()
    assert after["total"] == 0 and after["settings"]["pilot"] is None
