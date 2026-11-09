"""The two-stage intake: the document router, the sufficiency gate, the paper reader and the triage."""

import io
import zipfile
from datetime import date

import pandas as pd
import pytest

from rcm.db.world_models import RecoveryResolution
from rcm.recovery_agent import extract, router, sheet, sufficiency, triage
from rcm.recovery_agent.evaluation.truth import Truth
from rcm.recovery_agent.intake import DeniedItem, denied_items
from rcm.recovery_agent.playbooks import Finding, Investigator
from rcm.recovery_agent.tools import CaseView, DocView, Evidence, ItemView, Toolbox
from rcm.recovery_agent.types import ACTION_REVIEW

MRI = "MRI LUMBAR SPINE WITHOUT CONTRAST"


def item(name=MRI, code="RAD-1", category="RADIOLOGY", seq=1, outcome="denied", codes=("MN-1-1",), remark="",
         info=None, amount=900.0):
    decision = {"round": 1, "outcome": outcome, "approved_qty": 0, "approved_amount": 0.0, "reason_codes": list(codes),
                "remark": remark, "info_request": info, "decided_on": date(2025, 3, 10)}
    return ItemView(seq, code, name, category, 1.0, amount, amount, [decision])


def case(*items, encounter="outpatient", documents=()):
    return CaseView("C-1", "BUPA", "M", encounter, "ORTHO", date(2025, 3, 1), date(2025, 3, 3), [], [], [],
                    list(items or [item()]), list(documents), Evidence("claim:C-1", "claim", "Claim C-1."))


def note(text, doc_type="clinical_note", ref="DOC-1"):
    return DocView(ref, doc_type, "Clinic note", False, [{"ref": "S1", "heading": "Note", "text": text}])


# ---- stage 1: which paper ---------------------------------------------------------------------------------------------
def test_the_payers_own_words_name_the_paper_whatever_the_code():
    c = case()
    r = router.request_for("MN-1-1", c.items[0], c, remark="Please attach the ECG report")
    assert r.doc_type == "ecg" and r.named_by_payer
    assert r.label("en") == "Upload the ECG tracing and report only"
    assert r.label("ar") == "ارفع تخطيط القلب وتقريره فقط"
    assert router.DocRequest("contract", "", "", ()).label("en") == "Upload the payer contract (prices and exclusions) only"


def test_documentation_codes_ask_for_the_element_they_name():
    c = case()
    assert router.request_for("SE-1-1", c.items[0], c).groups == (("vitals",),)
    exam = router.request_for("SE-1-4", c.items[0], c)
    assert exam.doc_type == "opd_note" and exam.groups == (("exam",),)
    assert router.request_for("SE-1-6", c.items[0], c).doc_type == "radiology_report"
    assert router.request_for("SE-1-9", c.items[0], c).doc_type == "prescription"


def test_medical_necessity_asks_for_the_paper_of_the_visit_and_the_stated_reason():
    scan = case()
    r = router.request_for("MN-1-1", scan.items[0], scan)
    assert r.doc_type == "opd_note" and r.groups == (("indication",), ("exam", "vitals"))
    assert {x["key"]: x["required"] for x in r.as_dict()["look_for"]}["red_flags"] is False
    assert router.request_for("MN-1-1", scan.items[0], case(encounter="emergency")).doc_type == "er_note"
    assert router.request_for("MN-1-1", scan.items[0], case(encounter="inpatient")).doc_type == "discharge_summary"
    pill = item("PANTOZOL 40MG TAB X 30", "PH-1", "PHARMACY")
    m = router.request_for("MN-1-1", pill, case(pill))
    assert m.doc_type == "lab_result" and m.alternatives == ("opd_note",) and m.groups == (("indication",),)
    lab = item("HBA1C", "LAB-1", "LABORATORY")
    assert router.request_for("MN-1-1", lab, case(lab)).groups == (("indication",),)  # no exam needed for a lab test


def test_proof_of_service_and_the_approval_notice():
    surgery = item("ARTHROSCOPY KNEE", "OR-1", "SURGERY", codes=("BE-1-2",))
    assert router.request_for("BE-1-2", surgery, case(surgery)).doc_type == "operative_report"
    c = case()
    assert router.request_for("BE-1-4", c.items[0], c) is None  # an approval on file: nothing to ask
    notice = router.request_for("BE-1-4", c.items[0], c, approval_on_file=False)
    assert notice.doc_type == "prior_auth_response" and notice.groups == (("approval_number",), ("service_named",))
    assert router.request_for("CV-3-2", c.items[0], c).groups == (("change",),)  # only a change since the last one
    assert router.request_for("AD-3-2", c.items[0], c) is None  # "use the bundled code": no paper answers it


# ---- stage 2: is the paper enough ---------------------------------------------------------------------------------------
JUSTIFIED = ("Low back pain for 8 weeks despite physiotherapy, with numbness in the left leg. MRI LUMBAR SPINE is needed "
             "to assess nerve root compression. O/E: straight leg raise positive, tenderness L4-L5. BP 120/80 mmHg, "
             "pulse 72/min.")


def assess(text, request=None, service=MRI, others=()):
    c = case()
    request = request or router.request_for("MN-1-1", c.items[0], c)
    return sufficiency.assess(request, [("p1", text)], service, ("RAD-1",), others=others)


def test_a_justified_note_is_enough_and_every_quote_is_the_doctors_words():
    a = assess(JUSTIFIED)
    assert a.sufficient and not a.missing
    keys = {q.key for q in a.found}
    assert {"indication", "exam", "vitals", "duration", "red_flags", "failed_treatment"} <= keys
    assert all(q.text in JUSTIFIED for q in a.found if q.key != "indication")
    exam = next(q for q in a.found if q.key == "exam")
    assert exam.text.startswith("O/E:")  # the examination itself, not the history that mentions a finding word
    reason = next(q for q in a.found if q.key == "indication")
    assert reason.text == ("Low back pain for 8 weeks despite physiotherapy, with numbness in the left leg. MRI LUMBAR "
                           "SPINE is needed to assess nerve root compression.")


@pytest.mark.parametrize("text", [
    "Ordered: MRI LUMBAR SPINE WITHOUT CONTRAST. Focused examination as per complaint. BP 120/80 mmHg.",
    "Back pain. MRI LUMBAR SPINE requested to rule out pathology. O/E tender. BP 120/80 mmHg.",
    "No red flags, no numbness, no weight loss. MRI LUMBAR SPINE is not indicated at this stage. O/E tender.",
    "c/o low back pain for 2 weeks. O/E tenderness. BP 118/76 mmHg.",
])
def test_order_lines_vague_aims_and_pertinent_negatives_are_not_a_reason(text):
    a = assess(text)
    assert not a.sufficient and "indication" in a.missing


def test_a_reason_written_for_another_service_of_the_claim_is_not_this_ones():
    text = "Fever and productive cough for 5 days. X-RAY CHEST PA VIEW is needed to assess pneumonia. O/E crackles."
    assert not assess(text, others=("X-RAY CHEST PA VIEW",)).sufficient
    iron = item("IRON", "LAB-2", "LABORATORY")
    req = router.request_for("MN-1-1", iron, case(iron))
    decoy = "The last ferritin was 6 ng/mL (reference 30-400). TIBC (TOTAL IRON BINDING CAPACITY) is repeated to adjust treatment."
    assert not sufficiency.assess(req, [("p1", decoy)], "IRON", others=("TIBC (TOTAL IRON BINDING CAPACITY)",)).sufficient
    own = "The last serum iron was 20 ug/dL (reference 60-170). IRON is repeated to adjust treatment."
    assert sufficiency.assess(req, [("p1", own)], "IRON", others=("TIBC (TOTAL IRON BINDING CAPACITY)",)).sufficient


def test_decimals_do_not_split_a_sentence_and_arabic_negation_counts():
    parts = sufficiency.sentences([("p1", "First-line treatment did not reach the target (TSH 9.8 mIU/L). X is next.")])
    assert parts == [("p1", "First-line treatment did not reach the target (TSH 9.8 mIU/L)."), ("p1", "X is next.")]
    name = sufficiency.Name.of(MRI)
    assert not sufficiency._match("red_flags", "لا يوجد نزيف", name, ())
    assert sufficiency._match("red_flags", "يعاني من ضعف في الساق", name, ())
    assert sufficiency._match("red_flags", "Denies vomiting but has fever", name, ())
    assert not sufficiency._match("red_flags", "No fever, weight loss or night pain", name, ())
    assert not sufficiency._match("results", "c/o low back pain for 2 weeks", name, ())
    assert sufficiency._match("results", "HbA1c elevated at 9.1%", name, ())
    assert not sufficiency._match("approval_number", "Approval is required for this service", name, ())
    assert sufficiency._match("approval_number", "Approval No: PA-000123", name, ())


class FakeModel:
    model = "fake"

    def __init__(self, quotes):
        self.quotes = quotes

    def generate_json(self, system, prompt, schema):
        import json

        return json.dumps({"quotes": self.quotes})


def test_a_models_quote_is_kept_only_when_it_is_in_the_paper_word_for_word():
    text = "Seen today. Pain is severe at night and wakes him up. Exam deferred."
    model = FakeModel([{"element": "red_flags", "quote": "Pain is severe at night and wakes him up."},
                       {"element": "complaint", "quote": "Patient complains of severe pain"},  # not in the paper
                       {"element": "indication", "quote": "Seen today."}])  # does not name the service
    c = case()
    a = sufficiency.assess(router.request_for("MN-1-1", c.items[0], c), [("p1", text)], MRI, client=model)
    found = {q.key: q.text for q in a.found}
    assert found.get("red_flags") == "Pain is severe at night and wakes him up."
    assert "complaint" not in found and "indication" not in found and a.read_by == "rules+fake"


def facts():
    return sufficiency.Item("C-1", 1, "RAD-1", MRI, None, "MN-1-1", 900.0, "2025-03-01", "BUPA", "")


def test_the_doctor_is_asked_for_what_is_missing_and_told_nothing_is_sent_otherwise():
    c = case()
    req = router.request_for("MN-1-1", c.items[0], c)
    a = assess("c/o low back pain for 2 weeks. O/E tenderness. BP 118/76 mmHg.", req)
    q = sufficiency.cdi_query(facts(), req, a, "note.pdf")
    assert "C-1" in q["en"] and "item 1" in q["en"] and "why this service was needed" in q["en"]
    assert "addendum" in q["en"] and "nothing will be sent" in q["en"]
    assert "ملحق" in q["ar"] and "لن يُرسل شيء" in q["ar"] and "سبب الحاجة" in q["ar"]


def test_the_justification_has_four_parts_quotes_and_no_unsupported_numbers():
    c = case()
    req = router.request_for("MN-1-1", c.items[0], c)
    a = assess(JUSTIFIED, req)
    note = sufficiency.justification(facts(), req, a, "note.pdf", {"ref": "90-13"})
    en = note["en"]
    assert en.startswith("Re-adjudication request: claim C-1, item 1") and "MN-1-1" in en
    assert '"MRI LUMBAR SPINE is needed' in en or "MRI LUMBAR SPINE is needed" in en
    assert "article 90-13" in en and en.rstrip().endswith("pay SAR 900.00.")
    assert sufficiency.unsupported(en, facts(), a, {"ref": "90-13"}, "note.pdf") == []
    assert sufficiency.unsupported(en + " Pay 77777 by 2026-01-01.", facts(), a, {"ref": "90-13"}, "note.pdf") == [
        "77777", "2026-01-01"]
    assert "«" in note["ar"] and "نرجو إعادة تقييم البند 1" in note["ar"]
    assert f"\u2068RAD-1 {MRI}\u2069" in note["ar"]  # a Latin run inside Arabic keeps its own direction


def test_the_nphies_communication_is_a_clean_re_adjudication_request():
    comm = sufficiency.communication(facts(), "text", "note.pdf", "application/pdf")
    assert comm["resourceType"] == "Communication" and not any(k.startswith("_") for k in comm)
    assert comm["reasonCode"][0]["coding"][0]["code"] == "re-adjudication"
    assert comm["about"][0] == {"type": "Claim", "identifier": {"value": "C-1"}}
    assert comm["payload"][1]["contentAttachment"] == {"contentType": "application/pdf", "title": "note.pdf"}
    notes = sufficiency.communication_notes(facts())
    assert any("ClaimItemSequence" in n["en"] for n in notes) and all(n["ar"] for n in notes)
    assert any("basedOn" in n["en"] for n in sufficiency.communication_notes(facts(), solicited=True))


# ---- reading the uploaded file ------------------------------------------------------------------------------------------
def _pdf(text: str | None) -> bytes:
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode() if text else b""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def _docx(*paragraphs: str) -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
    return buffer.getvalue()


def test_text_word_and_pdf_papers_are_read_and_scans_are_refused():
    assert extract.sections_of(b"Patient complains of back pain.", "note.txt") == [
        ("p1", "Patient complains of back pain.")]
    arabic = "يشكو المريض من ألم أسفل الظهر منذ شهرين"
    assert extract.sections_of(arabic.encode("cp1256"), "note.txt")[0][1] == arabic
    assert extract.sections_of(("﻿" + arabic).encode("utf-8"), "note.txt")[0][1] == arabic
    assert extract.sections_of(_docx("History", "Back pain for 8 weeks."), "note.docx") == [
        ("p1", "History\nBack pain for 8 weeks.")]
    assert extract.sections_of(_pdf("Back pain for eight weeks despite physiotherapy"), "note.pdf") == [
        ("p1", "Back pain for eight weeks despite physiotherapy")]
    for content, name in ((_pdf(None), "scan.pdf"), (b"\xff\xd8\xff\xe0 jpeg", "scan.jpg"), (b"x" * 10, "a.txt"),
                          (b"PK not a zip", "a.docx"), (b"%PDF-1.4 broken", "a.pdf"), (b"data", "a.xlsx")):
        with pytest.raises(extract.Unreadable) as err:
            extract.sections_of(content, name)
        assert err.value.ar
    with pytest.raises(extract.Unreadable):
        extract.sections_of(b"x" * (extract.MAX_BYTES + 1), "big.txt")
    assert extract.content_type("A.PDF") == "application/pdf" and extract.content_type("x.bin") == "application/octet-stream"


# ---- the triage ---------------------------------------------------------------------------------------------------------
def test_technical_errors_coding_and_unknown_reasons_come_from_the_agents_finding():
    """The triage takes the investigator's finding as it is, so the list and the package say the same thing."""
    def sort(c, code):
        d = DeniedItem(c.items[0], code, "payer" if code else "none", 900.0, "", None)
        return triage.classify(c, d, Investigator(None, c).investigate(d))

    out = sort(case(item(codes=("1191",))), None)
    assert out["bucket"] == "review" and out["pathway"] == "fix_resend" and "1191" in out["summary_en"]
    assert "no letter" in out["fix_en"] and out["fix_ar"]
    out = sort(case(item(codes=("AD-1-2",))), "AD-1-2")
    assert out["bucket"] == "review" and out["pathway"] == "cancel_reissue" and "WI" in out["fix_en"] and out["fix_ar"]
    for code in ("SE-1-7", "CV-1-3"):  # the coder's fields, never a doctor's note
        assert sort(case(item(codes=(code,))), code)["pathway"] == "cancel_reissue"
    other = case(item(codes=("AD-3-2",)))
    d = DeniedItem(other.items[0], "AD-3-2", "payer", 900.0, "", None)
    assert triage.classify(other, d, Finding(ACTION_REVIEW, note="n", note_ar="ن"))["bucket"] == "review"
    assert triage.owner("1191") == "integration" and triage.owner("AD-1-2") == "coding" and triage.owner(None) == "payer"
    assert triage.owner("BE-1-4") == "approvals" and triage.owner("MN-1-1") == "documentation"


def test_a_claim_the_payer_paid_part_of_is_never_cancelled():
    """NPHIES reverses a cancelled claim's adjudication, paid items included; a partial approval is answered by a
    Communication for the unpaid item (the re-submission guide's own example)."""
    paid = item("CBC", "LAB-1", "LABORATORY", seq=2, outcome="approved", codes=())
    paid.decisions[0]["approved_amount"] = 80.0
    denied = item(codes=("AD-1-2",))
    c = case(denied, paid)
    assert c.paid_items == [2]
    d = DeniedItem(c.items[0], "AD-1-2", "payer", 900.0, "", None)
    finding = Investigator(None, c).investigate(d)
    assert finding.route == "justified_resubmission" and finding.corrections["no_cancel"] == [2]
    out = triage.classify(c, d, finding)
    assert out["pathway"] == "re_adjudication" and "not cancelled" in out["fix_en"] and "لا تُلغى" in out["fix_ar"]
    steps = sheet.action_sheet(c, [(d, finding)])
    text = " ".join(line["en"] for s in steps for line in s["lines"])
    assert [s["kind"] for s in steps] == ["re_adjudication"] and "Do not cancel claim C-1" in text
    assert "reasonCode WI" not in text and "Correction, item 1:" in text
    # the approval notice read in stage 2 says the same
    fix = triage.correction(c, 1, "PA-9", "notice.pdf")
    assert fix["cancel"] is False and "Do not cancel" in fix["en"] and "WI" not in fix["en"]
    assert triage.correction(case(item(codes=("BE-1-4",))), 1, "PA-9", "notice.pdf")["cancel"] is True


@pytest.fixture(scope="module")
def lines(agent_sessions, tenant):
    return triage.TriageService(agent_sessions).items(tenant)


def test_every_denied_item_lands_in_one_bucket_and_correct_denials_are_never_sent(agent_world, lines):
    issues = {(c["claim_ref"], i["item_seq"]): i for c in agent_world.cases for i in c["issues"]}
    assert lines and len({(x["claim_ref"], x["item_seq"]) for x in lines}) == len(lines)
    sending = {"re_adjudication", "cancel_reissue", "information_submission", "dispute", "settlement"}
    for x in lines:
        assert x["bucket"] in triage.BUCKETS and x["pathway"] in triage.PATHWAYS
        assert x["summary_en"] and x["summary_ar"]
        if x["bucket"] == "document":
            assert x["request"]["label_en"].startswith("Upload the ") and x["request"]["label_ar"].startswith("ارفع ")
        issue = issues.get((x["claim_ref"], x["item_seq"]))
        if issue is not None and not issue["recoverable"] and x["bucket"] == "ready":
            assert x["pathway"] not in sending, (x["claim_ref"], issue["mechanism"], x["pathway"])
    s = triage.summarize(lines)
    assert sum(b["items"] for b in s["buckets"].values()) == len(lines)
    assert round(sum(b["at_stake"] for b in s["buckets"].values()), 2) == s["at_stake"]
    assert {"ready", "document", "close"} <= {x["bucket"] for x in lines}


def test_the_gate_never_calls_an_unjustified_record_enough(agent_world, agent_sessions, tenant, lines):
    truth = Truth(agent_world)
    checked = 0
    for x in lines:
        if not (x["code"] or "").startswith("MN"):
            continue
        c = Toolbox(agent_sessions, tenant).get_case(x["claim_ref"])
        d = next(i for i in denied_items(c) if i.item.seq == x["item_seq"])
        req = router.request_for(d.code, d.item, c, d.remark, d.info_request)
        docs = router.on_file(req, c)
        if not docs:
            continue
        a = sufficiency.assess(req, [(s["ref"], s["text"]) for doc in docs for s in doc.sections], d.item.service_name,
                               (d.item.service_code,), others=tuple(i.service_name for i in c.items if i.seq != d.item.seq))
        claim, world_item = truth.items[(x["claim_ref"], x["item_seq"])]
        if a.sufficient:
            assert truth.is_true("necessity_documented", claim, world_item), (x["claim_ref"], [q.text for q in a.found])
        checked += 1
    assert checked >= 10


def test_a_synthetic_tenant_reads_the_paper_and_keeps_nothing(agent_sessions, tenant, lines):
    svc = triage.TriageService(agent_sessions)
    x = next(x for x in lines if x["bucket"] == "document" and x["request"]["doc_type"] != "contract")
    out = svc.evaluate(tenant, x["claim_ref"], x["item_seq"], "qa", sections=[("p1", "Seen in clinic.")], title="t.txt")
    assert out["stored"] is False and not out["sufficient"] and out["cdi_query"]["en"]
    with agent_sessions() as db:
        assert db.query(RecoveryResolution).count() == 0
    ready = next(x for x in lines if x["bucket"] == "ready")
    with pytest.raises(triage.NoPaperNeeded):
        svc.evaluate(tenant, ready["claim_ref"], ready["item_seq"], "qa", sections=[("p1", "x")])
    with pytest.raises(triage.NotDenied):
        svc.evaluate(tenant, "CLM-NOPE", 1, "qa", sections=[("p1", "x")])


def test_the_workbook_has_the_lines_justifications_and_queries_in_either_language(lines):
    rows = [*lines[:5], {**lines[0], "service_name": "=HYPERLINK(\"x\")", "resolution": {
        "sufficient": False, "cdi_query": {"en": "Query", "ar": "استفسار"}}}]
    book = pd.ExcelFile(io.BytesIO(triage.export(rows, "en")))
    assert book.sheet_names == ["Triage", "Justifications", "Doctor queries"]
    first = book.parse("Triage")
    assert len(first) == 6 and "Paper to upload" in first.columns
    assert not first["Service"].astype(str).str.startswith("=").any()
    assert book.parse("Doctor queries")["English"].tolist() == ["Query"]
    arabic = pd.ExcelFile(io.BytesIO(triage.export(rows, "ar")))
    assert arabic.sheet_names == ["الفرز", "التبريرات", "استفسارات الأطباء"] and "المستند المطلوب" in arabic.parse("الفرز").columns


def test_deadlines_follow_the_payer_window_and_stop_while_the_payer_holds_the_ball():
    c = case()
    windows = lambda payer, on: 15  # noqa: E731
    assert triage._deadline(windows, c, c.items[0], waiting=False) == date(2025, 3, 25)
    assert triage._deadline(windows, c, c.items[0], waiting=True) is None


def test_an_approval_number_is_read_from_the_notices_own_sentence():
    q = sufficiency.Quote("approval_number", "Approval No: PA-2025-00123 for MRI LUMBAR SPINE", "p1")
    assert triage._approval_number([q]) == "PA-2025-00123"
    assert triage._approval_number([sufficiency.Quote("complaint", "x", "p1")]) is None


# ---- the emergency playbook (BE-1-4 at an emergency visit) -------------------------------------------------------------
class _RecordOnly:
    """What the emergency playbook reads: the record's sections; no regulation or contract clause on file."""

    def section(self, doc, ref):
        from rcm.world import evidence as ev

        sec = next(s for s in doc.sections if s["ref"] == ref)
        return Evidence(ev.doc_id(doc.doc_ref, ref), "document", sec["text"],
                        {"doc_ref": doc.doc_ref, "doc_type": doc.doc_type, "section": ref, "text": sec["text"]})

    def regulation(self, source, article):
        return None

    def clauses(self, payer, on, kinds):
        return []


def test_an_emergency_is_named_after_its_document_and_speaks_for_its_item():
    """The emergency may be read in any document on file: the note names that one (not "the triage record") and only
    the item it answers, and an emergency visit's ordinary service stays with the specialist."""
    seen = note("Hemodynamically unstable on arrival, IV fluids started.")  # a clinic note, not a triage note
    c = case(item("CBC", "LAB-1", "LABORATORY", codes=("BE-1-4",)),
             item("XRAY CHEST", "RAD-2", "RADIOLOGY", seq=2, codes=("BE-1-4",)), encounter="emergency", documents=[seen])
    d = DeniedItem(c.items[1], "BE-1-4", "payer", 900.0, "", None)
    f = Investigator(_RecordOnly(), c).investigate(d)
    assert f.action == "appeal" and f.tasks == []
    assert "clinic visit note" in f.note and "(item 2)" in f.note and "[1, 2]" not in f.note
    assert "ملاحظات الطبيب في الزيارة" in f.note_ar and "سجل الفرز" not in f.note_ar and "(البند 2)" in f.note_ar
    out = triage.classify(c, d, f)
    assert out["bucket"] == "ready" and triage.queue_of(d.code, out["bucket"], f.action, f.tasks) == "specialist"


def test_a_planned_service_at_an_emergency_visit_is_the_claims_physicians_decision():
    """An impacted wisdom tooth taken out at an emergency visit: the visit was an emergency, but whether the
    extraction was its emergency care is a clinical judgement, so the line and its package go to the claims physician."""
    from rcm.recovery_agent import service
    from rcm.subscriptions import roles

    tooth = item("IMPACTED 3RD MOLAR SEVERE CASE", "FMDNTS0016", "DENTAL", codes=("BE-1-4",), amount=1768.0)
    triage_note = note("Triage CTAS 3 (urgent). Facial swelling and trismus.", doc_type="triage_note", ref="DOC-T")
    c = case(tooth, encounter="emergency", documents=[triage_note])
    d = DeniedItem(c.items[0], "BE-1-4", "payer", 1768.0, "", None)
    f = Investigator(_RecordOnly(), c).investigate(d)
    assert f.action == "appeal" and f.confidence == 0.6 and [t["kind"] for t in f.tasks] == ["emergency_care"]
    assert "emergency triage note" in f.note and "claims physician" in f.note and "طبيب التأمين" in f.note_ar
    out = triage.classify(c, d, f)
    assert out["bucket"] == "review" and triage.queue_of(d.code, out["bucket"], f.action, f.tasks) == "physician"
    appeal = {"action": "appeal", "reason_code": "BE-1-4"}
    assert service.package_desk({"actions": [appeal], "tasks": f.tasks}) == roles.PHYSICIAN_DESK
    assert service.package_desk({"actions": [appeal], "tasks": []}) == roles.SPECIALIST_DESK
