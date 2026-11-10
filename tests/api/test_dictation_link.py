from datetime import UTC, date, datetime

from rcm.config.settings import secret_value
from rcm.db.dictation_models import APPROVED, DRAFT, ClinicalDictationEncounter
from rcm.db.world_models import Claim, ClaimDecision, ClaimDocument
from rcm.platform.hashing import hash_identifier

FORM = {"chief_complaint": "Chest pain for two hours.", "history_of_present_illness": "Pain on exertion, radiating to the left arm.",
        "physical_examination": "Not documented", "investigations_and_labs": "ECG ordered.", "treatment_plan": "Admit for observation."}
DX = [{"code": "I20.0", "code_type": "ICD-10-AM", "official_english_description": "Unstable angina", "doctor_approved": True}]


def seed(client, settings, tenant="h1"):
    member = hash_identifier("MRN-77", f"{secret_value(settings.hash_secret)}:{tenant}")
    with client.app.state.sessions() as db:
        for ref, day in (("CLM-1", date(2026, 10, 20)), ("CLM-2", date(2026, 9, 1))):
            db.add(Claim(tenant_id=tenant, claim_ref=ref, member_key=member, payer="BUPA", encounter_type="emergency",
                         service_date=day, submitted_on=day, diagnoses=[], pa_refs=[], attachments=[], origin="uploaded"))
        db.add(Claim(tenant_id=tenant, claim_ref="CLM-OTHER", member_key="someone-else", payer="BUPA", encounter_type="outpatient",
                     service_date=date(2026, 10, 20), submitted_on=date(2026, 10, 20), diagnoses=[], pa_refs=[], attachments=[],
                     origin="uploaded"))
        db.flush()
        answered = db.query(Claim).filter_by(claim_ref="CLM-2").one()
        db.add(ClaimDecision(claim_id=answered.id, round=1, item_seq=1, outcome="denied", approved_amount=0.0,
                             reason_codes=["MN-1-1"], decided_on=date(2026, 9, 20)))
        for enc, status in (("E-ok", APPROVED), ("E-draft", DRAFT)):
            db.add(ClinicalDictationEncounter(encounter_id=enc, tenant_id=tenant, member_id=member, status=status,
                                              clinical_form_json=FORM, approved_codes_json={"diagnoses": DX, "procedures": []},
                                              created_by="dr", created_at=datetime(2026, 10, 20, 9, tzinfo=UTC),
                                              approved_at=datetime(2026, 10, 20, 10, tzinfo=UTC)))
        db.commit()


def test_an_approved_dictation_joins_the_patients_claim_as_evidence(client, settings, token):
    seed(client, settings)
    h = token("operator", "h1")
    offered = client.get("/v1/dictation/encounters/E-ok/claims", headers=h).json()["claims"]
    assert [c["claim_ref"] for c in offered] == ["CLM-1", "CLM-2"]  # the patient's only, the nearest date first
    assert offered[1]["answered"] is True and offered[0]["has_note"] is False

    res = client.post("/v1/dictation/encounters/E-ok/link", json={"claim_ref": "CLM-1"}, headers=h)
    assert res.status_code == 200, res.text
    assert res.json() == {"claim_ref": "CLM-1", "doc_ref": "DOC-CLM-1-D1", "sections": 5, "attached": True}
    with client.app.state.sessions() as db:
        doc = db.query(ClaimDocument).filter_by(doc_ref="DOC-CLM-1-D1").one()
        headings = [s["heading"] for s in doc.sections]
        assert headings == ["Chief complaint", "History of present illness", "Investigations and labs", "Treatment plan",
                            "Diagnoses approved by the doctor"]  # "Not documented" is never a section
        assert "I20.0 Unstable angina" in doc.sections[-1]["text"]
        claim = db.query(Claim).filter_by(claim_ref="CLM-1").one()
        assert claim.attachments == ["DOC-CLM-1-D1"] and claim.diagnoses == []  # the claim as submitted is untouched
    assert client.get("/v1/dictation/encounters/E-ok", headers=h).json()["claim_ref"] == "CLM-1"

    # an answered claim keeps the note on file (an appeal may send it), not as sent with the claim
    later = client.post("/v1/dictation/encounters/E-ok/link", json={"claim_ref": "CLM-2"}, headers=h).json()
    assert later["attached"] is False


def test_only_an_approved_form_and_a_real_claim_can_be_linked(client, settings, token):
    seed(client, settings)
    h = token("operator", "h1")
    assert client.post("/v1/dictation/encounters/E-draft/link", json={"claim_ref": "CLM-1"},
                       headers=h).json()["error"]["code"] == "not_approved"
    assert client.post("/v1/dictation/encounters/E-ok/link", json={"claim_ref": "NOPE"},
                       headers=h).json()["error"]["code"] == "claim_not_found"
    assert client.get("/v1/dictation/encounters/E-missing/claims", headers=h).status_code == 404
    assert client.post("/v1/dictation/encounters/E-ok/link", json={"claim_ref": "CLM-1"},
                       headers=token("viewer", "h1")).status_code == 403
