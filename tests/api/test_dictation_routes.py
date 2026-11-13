import gzip
import json

import pytest
from sqlalchemy import select, text

from rcm.codes.sbs import catalog
from rcm.db.dictation_models import ClinicalDictationEncounter, DictationSample
from rcm.dictation.form import NOT_DOCUMENTED, SECTIONS

TEXT = "مريض 54 سنة بـ severe chest pain من ساعتين، الضغط 160/95، التشخيص unstable angina، طلبنا ECG، أعطيناه Aspirin 300mg."
FORM = {"chief_complaint": "Severe chest pain for 2 hours.", "history_of_present_illness": NOT_DOCUMENTED,
        "physical_examination": "BP 160/95.", "investigations_and_labs": "Electrocardiogram requested.",
        "treatment_plan": "Aspirin 300mg."}


class FakeClient:
    model = "fake-qwen"

    def generate_json(self, system, prompt, schema=None):
        if "necessity" in system:
            return json.dumps({"note": "Severe chest pain for 2 hours with BP 160/95 supports the request."})
        return json.dumps({"clinical_form": FORM, "diagnoses": ["Unstable angina"], "procedures": ["Electrocardiogram"]})


class FakeTranscriber:
    def __init__(self):
        self.paths = []

    def transcribe(self, path, language=None, **_):
        self.paths.append(path)
        return {"text": TEXT, "language": "ar", "duration_s": 12.5}


@pytest.fixture()
def dictation(client, tmp_path):
    icd = tmp_path / "icd.json.gz"
    with gzip.open(icd, "wt", encoding="utf-8") as f:
        json.dump({"meta": {"origin": "test", "edition": "test"}, "codes": [
            {"code": "I20.0", "description": "Unstable angina", "parent": "I20", "assignable": True},
            {"code": "I20", "description": "Angina pectoris", "parent": None, "assignable": False}]}, f)
    client.app.state.settings.icd_catalog_path = icd
    service = client.app.state.dictation
    service.client, service.transcriber = FakeClient(), FakeTranscriber()
    return service


def process(client, token, **form):
    data = {"text": TEXT, "payer": "BUPA ARABIA", "department": "CARDIOLOGY", "member_id": "MRN-778812", **form}
    return client.post("/v1/dictation/process", data=data, headers=token())


def test_text_becomes_a_coded_form_with_nothing_approved(client, token, dictation):
    res = process(client, token)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["status"] == "draft" and body["structured_by"] == "fake-qwen" and body["has_member"]
    assert set(body["clinical_form"]) == set(SECTIONS)
    dx = body["suggested_diagnoses"][0]["suggestions"][0]
    assert dx["code"] == "I20.0" and dx["code_type"] == "ICD-10-AM" and dx["doctor_approved"] is False
    assert dx["official_english_description"] == "Unstable angina"
    assert body["suggested_procedures"][0]["suggestions"][0]["code_type"] == "SBS"
    assert "history_of_present_illness" not in body["verification"]["needs_review"]
    with client.app.state.sessions() as db:
        row = db.get(ClinicalDictationEncounter, body["encounter_id"])
        assert row.member_id and "778812" not in row.member_id  # an HMAC, never the id
        raw = str(db.execute(text("SELECT member_id FROM clinical_dictation_encounters")).fetchall())
        assert "MRN" not in raw
    listed = client.get("/v1/dictation/encounters", headers=token("viewer")).json()["encounters"]
    assert [e["encounter_id"] for e in listed] == [body["encounter_id"]]
    assert client.get(f"/v1/dictation/encounters/{body['encounter_id']}", headers=token("viewer", tenant="other")).status_code == 404


def test_audio_is_stored_encrypted_and_transcribed(client, token, dictation, monkeypatch):
    from cryptography.fernet import Fernet

    from rcm.config import get_settings
    from rcm.platform.sealing import MAGIC

    monkeypatch.setattr(get_settings(), "data_key", Fernet.generate_key().decode())
    files = {"file": ("visit.wav", b"RIFF-fake-audio", "audio/wav")}
    res = client.post("/v1/dictation/process", files=files, data={"payer": "BUPA ARABIA"}, headers=token())
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["audio_stored"] and body["transcription"] == TEXT and body["duration_s"] == 12.5
    store = client.app.state.store
    key = f"uploads/doctor_audio/demo/{body['encounter_id']}.wav"
    assert store.get_bytes(key).startswith(MAGIC)
    assert not any(__import__("pathlib").Path(p).exists() for p in dictation.transcriber.paths)  # the plain copy is gone
    bad = client.post("/v1/dictation/process", files={"file": ("x.exe", b"MZ", "application/octet-stream")}, headers=token())
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_dictation"
    assert client.post("/v1/dictation/process", data={"text": TEXT}, headers=token("viewer")).status_code == 403


def test_approve_and_predict_runs_the_pre_submission_check(client, token, dictation):
    encounter = process(client, token).json()["encounter_id"]
    sbs = next(iter(catalog().codes))
    url = f"/v1/dictation/encounters/{encounter}/approve-and-predict"
    body = {"clinical_form": FORM, "diagnoses": ["I20.0"], "procedures": [{"code": sbs, "quantity": 1, "amount": 250}],
            "payer": "BUPA ARABIA", "department": "CARDIOLOGY", "age_years": 54}
    res = client.post(url, json=body, headers=token())
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["status"] == "checked" and out["approved"]["diagnoses"][0]["doctor_approved"] is True
    line = out["check"]["lines"][0]
    assert line["code"] == sbs and line["light"] in ("green", "yellow", "red", "grey")
    assert out["verification"]["gaps"] == [] or all(g["text_ar"] for g in out["verification"]["gaps"])
    if out["denial_risk_score"] is not None and out["denial_risk_score"] >= 0.5:
        assert out["necessity_note"]["source"] in ("model", "template")
    assert client.post(url, json={**body, "diagnoses": ["I20"]}, headers=token()).json()["error"]["code"] == "invalid_dictation"
    assert client.post(url, json={**body, "procedures": [{"code": "99999-99-99"}]}, headers=token()).status_code == 422


def test_admins_upload_real_dictations_to_measure_on(client, token, dictation):
    csv = ("ref,transcript,chief_complaint,physical_examination,treatment_plan,icd_codes,procedures\n"
           f"R1,\"{TEXT}\",Chest pain for 2 hours,BP 160/95,Aspirin 300mg,I20.0,ECG\n"
           "R2,عيانة عندها dysuria من 3 أيام,Dysuria for 3 days,,Nitrofurantoin,n30.0,\n").encode()
    files = {"file": ("samples.csv", csv, "text/csv")}
    assert client.post("/v1/dictation/samples/upload", files=files, headers=token()).status_code == 403  # admin only
    res = client.post("/v1/dictation/samples/upload", files=files, headers=token("admin"))
    assert res.status_code == 201 and res.json()["loaded"] == 2
    again = client.post("/v1/dictation/samples/upload", files=files, headers=token("admin"))
    assert again.json()["error"]["code"] == "invalid_upload"  # already loaded without replace
    assert client.get("/v1/dictation/samples", headers=token()).json()["by_origin"] == {"uploaded": 2}
    with client.app.state.sessions() as db:
        r2 = db.scalar(select(DictationSample).where(DictationSample.ref == "R2"))
        assert r2.checks["icd"] == ["N30.0"] and "physical_examination" in r2.checks["missing"]
        assert "3" in r2.checks["facts"]


def test_on_a_cpu_server_dictations_and_notes_run_in_the_background(client, token, dictation, monkeypatch):
    from datetime import UTC, datetime, timedelta

    monkeypatch.setattr(client.app.state.settings, "dictation_async", True)
    res = process(client, token)
    assert res.status_code == 202, res.text
    assert res.json()["status"] == "processing" and res.json()["clinical_form"] is None
    encounter = res.json()["encounter_id"]
    url = f"/v1/dictation/encounters/{encounter}"
    done = client.get(url, headers=token("viewer")).json()  # the test client runs the background task before this
    assert done["status"] == "draft" and done["suggested_diagnoses"][0]["suggestions"][0]["code"] == "I20.0"

    # a risky check answers at once with the note pending; the background task writes it
    sbs = next(iter(catalog().codes))
    monkeypatch.setattr(dictation, "_check", lambda *a, **k: {"lines": [{"code": sbs}], "risk": 0.8})
    body = {"clinical_form": FORM, "diagnoses": ["I20.0"], "procedures": [{"code": sbs, "amount": 250}],
            "payer": "BUPA ARABIA"}
    checked = client.post(f"{url}/approve-and-predict", json=body, headers=token())
    assert checked.status_code == 200 and checked.json()["necessity_note"]["source"] == "pending"
    note = client.get(url, headers=token("viewer")).json()["necessity_note"]
    assert note["source"] == "model" and "160/95" in note["text"]

    # an encounter whose process stopped (a restart) is reported as failed, not left processing
    with client.app.state.sessions() as db:
        row = db.get(ClinicalDictationEncounter, encounter)
        row.status, row.created_at = "processing", datetime.now(UTC) - timedelta(hours=1)
        db.commit()
    stale = client.get(url, headers=token("viewer")).json()
    assert stale["status"] == "failed" and "interrupted" in stale["verification"]["error"]


def test_a_recording_that_cannot_be_read_fails_with_a_reason(client, token, dictation, monkeypatch):
    class Deaf:
        def transcribe(self, path, language=None, **_):
            return {"text": "", "language": None, "duration_s": 1.0}

    dictation.transcriber = Deaf()
    monkeypatch.setattr(client.app.state.settings, "dictation_async", True)
    res = client.post("/v1/dictation/process", files={"file": ("visit.wav", b"RIFF", "audio/wav")}, headers=token())
    assert res.status_code == 202
    failed = client.get(f"/v1/dictation/encounters/{res.json()['encounter_id']}", headers=token("viewer")).json()
    assert failed["status"] == "failed" and failed["verification"]["error"] == "nothing could be heard in the recording"


class MixedTranscriber:
    """A code-switched recording: lowercase "bid", a tooth said in words, an unsure English term."""

    said = "المريض عنده chest pain، هنديله 500 mg po bid، وسن ستة عشر فيه تسوس"
    calls: list = []

    def transcribe(self, path, language=None, **options):
        MixedTranscriber.calls.append(options)
        return {"text": self.said, "language": "ar", "duration_s": 6.0,
                "words": [{"text": "chest", "start": 0.8, "end": 1.1, "probability": 0.04},
                          {"text": "pain", "start": 1.1, "end": 1.4, "probability": 0.9}]}


def test_a_recording_is_reviewed_timed_and_told_the_department_and_typed_text_is_never_changed(client, token, dictation):
    dictation.transcriber = MixedTranscriber()
    MixedTranscriber.calls = []
    files = {"file": ("visit.webm", b"\x1aE\xdf\xa3audio", "audio/webm")}
    res = client.post("/v1/dictation/process", files=files, data={"department": "Dental clinic"}, headers=token())
    assert res.status_code == 201, res.text
    body = res.json()
    assert "500 mg PO BID" in body["transcription"] and "سن 16" in body["transcription"]
    assert {c["kind"] for c in body["corrections"]} == {"abbreviation_case", "tooth_number"}
    assert body["low_confidence"] == [{"text": "chest", "start": 0.8, "end": 1.1, "probability": 0.04}]
    assert set(body["timings"]) == {"stt_s", "structure_s"} and body["stage"] is None
    assert "caries" in MixedTranscriber.calls[0]["hotwords"] and MixedTranscriber.calls[0]["prompt"]
    with client.app.state.sessions() as db:  # the review is clinical text: in the encrypted column, never the plain one
        row = db.get(ClinicalDictationEncounter, body["encounter_id"])
        assert "corrections" not in (row.verification_json or {}) and "low_confidence" not in (row.verification_json or {})
        plain = str(db.execute(text("SELECT verification_json FROM clinical_dictation_encounters")).fetchall())
        assert "chest" not in plain and "سن" not in plain
    typed = client.post("/v1/dictation/process", data={"text": "500 mg po bid"}, headers=token()).json()
    assert typed["transcription"] == "500 mg po bid" and typed["corrections"] == [] and typed["timings"] == {
        "structure_s": typed["timings"]["structure_s"]}
    assert client.get(f"/v1/dictation/encounters/{body['encounter_id']}", headers=token("viewer", tenant="other")).status_code == 404


def test_in_the_background_the_transcript_is_readable_while_the_form_is_being_written(client, token, dictation, monkeypatch):
    dictation.transcriber = MixedTranscriber()
    monkeypatch.setattr(client.app.state.settings, "dictation_async", True)
    seen: dict = {}
    real = dictation.client.generate_json

    def look_then_answer(system, prompt, schema=None):  # the form step: what does the page see at this moment?
        if "necessity" not in system and not seen:
            listed = dictation.list(token_tenant, 5)
            seen.update(dictation.get(token_tenant, listed[0]["encounter_id"]))
        return real(system, prompt, schema)

    token_tenant = "demo"
    monkeypatch.setattr(dictation.client, "generate_json", look_then_answer)
    files = {"file": ("visit.webm", b"\x1aE\xdf\xa3audio", "audio/webm")}
    res = client.post("/v1/dictation/process", files=files, headers=token())
    assert res.status_code == 202 and res.json()["stage"] == "transcribing"
    assert seen["status"] == "processing" and seen["stage"] == "structuring" and seen["clinical_form"] is None
    assert "500 mg PO BID" in seen["transcription"] and seen["timings"]["stt_s"] >= 0
    done = client.get(f"/v1/dictation/encounters/{res.json()['encounter_id']}", headers=token("viewer")).json()
    assert done["status"] == "draft" and done["stage"] is None and done["clinical_form"]
