"""The claims physician's desk (docs/services/recovery.md, "The claims physician's desk"): the patient-data scrubber (C28), the inpatient
days path (C27), the treating doctor's question and addendum (C9, C35, C43), the criteria cards (C31, C32, C36) and the
clinical reviewer (C33, C38)."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from rcm.db.session import create_schema, make_session_factory
from rcm.db.world_models import CriteriaCard, CriteriaCardVersion, PayerCriterion
from rcm.recovery_agent import cards, days, links, phi, reviewer, sufficiency
from rcm.recovery_agent.router import DocRequest
from rcm.subscriptions import roles


# ---- C28: what leaves the server is the clinical content, never the patient -------------------------------------------
def test_the_scrubber_takes_out_who_the_patient_is_and_keeps_the_medicine():
    note = ("Patient name: Ahmed Saleh Al-Harbi\nMRN 40017. National ID 1023456789, mobile 0551234567, a.harbi@mail.com.\n"
            "Seen on 14/10/2026 by Mr. Fahad Nasser. 45 years old, known diabetic (E11.9), HbA1c 9.1%.\n"
            "Back pain for 6 weeks despite physiotherapy; MRI lumbar spine requested on 2026-10-14.")
    s = phi.Scrubber(-30, {"mrn": "40017"})
    out = s.scrub(note)
    for gone in ("Ahmed", "40017", "1023456789", "0551234567", "a.harbi@mail.com", "Fahad", "14/10/2026", "2026-10-14",
                 "45 years"):
        assert gone not in out, gone
    for kept in ("E11.9", "HbA1c 9.1%", "6 weeks despite physiotherapy", "MRI lumbar spine"):
        assert kept in out, kept
    assert "14/09/2026" in out and "2026-09-14" in out  # the same shift through the case: intervals stay true
    assert "[AGE 45-49-1]" in out
    assert s.restore(out) == note  # and back, word for word, on the server


def test_restoring_never_moves_a_date_twice():
    """Two dates a month apart: the later one shifted back lands on the earlier's own text; one pass puts each back."""
    s = phi.Scrubber(-30, {})
    text = "Seen 2026-10-14, follow-up 2026-11-13."
    out = s.scrub(text)
    assert out == "Seen 2026-09-14, follow-up 2026-10-14."
    assert s.restore(out) == text


def test_the_shift_is_the_same_for_a_case_and_unknown_without_the_secret():
    assert phi.case_shift("C-1", "secret") == phi.case_shift("C-1", "secret")
    assert -80 <= phi.case_shift("C-1", "secret") <= -20
    assert {phi.case_shift(f"C-{i}", "secret") for i in range(30)} != {phi.case_shift("C-1", "secret")}


# ---- C27: days of a stay, argued day by day ------------------------------------------------------------------------------
def test_the_denied_days_are_the_last_ones_of_the_stay():
    cut = days.denied_days(date(2026, 10, 10), 5, 3, None)
    assert [(d.number, d.on) for d in cut] == [(4, date(2026, 10, 13)), (5, date(2026, 10, 14))]
    assert [d.on for d in days.denied_days(date(2026, 10, 10), 5, 3, {"admission_date": "2026-10-09"})] == [
        date(2026, 10, 12), date(2026, 10, 13)]
    assert days.denied_days(date(2026, 10, 10), 3, 3, None) == []
    assert days.is_bed_day("ACCOMMODATION", "WARD BED DAY") and not days.is_bed_day("LABORATORY", "CBC")


def test_each_denied_day_needs_a_sentence_of_that_day():
    cut = days.denied_days(date(2026, 10, 10), 5, 3, None)
    notes = [("p1", "Day 3: on IV fluids.\nDay 4: febrile overnight, temperature 38.6 C.\n"
                    "13/10/2026 crackles on the right base.\nDay 5: afebrile, comfortable, discharge planning.")]
    rows = days.assess(notes, cut)
    assert rows[0]["status"] == "met" and "38.6" in rows[0]["quote"]
    assert rows[1]["status"] == "not_found"  # "afebrile" is not a fever, and day 3's drip is not day 5's
    by_date = days.assess([("p1", "14/10/2026 08:00 Still on oxygen 2 L/min.\n2026-10-13: IV ceftriaxone continued.")], cut)
    assert [r["status"] for r in by_date] == ["met", "met"]
    i = sufficiency.Item("C-9", 1, "BED1", "WARD BED DAY", None, "MN-1-1", 1800.0, "2026-10-10", "BUPA")
    note = days.justification(i, by_date, 900.0, "Progress notes")
    assert "Day 4 (2026-10-13), SAR 900.00" in note["en"] and "SAR 1800.00" in note["en"]
    assert "اليوم 5" in note["ar"]
    query = days.cdi_query(i, rows, "Progress notes")
    assert "day 5 (2026-10-14)" in query["en"] and "day 4" not in query["en"]


# ---- C9, C35, C43: the treating doctor's question and the late entry -------------------------------------------------
def test_the_question_offers_balanced_choices_and_the_addendum_holds_only_the_doctors_words():
    asked = links.questions([{"key": "indication", "type": "indication"}, {"key": "exam", "type": "exam"}])
    assert [q["choices"] for q in asked] == [list(links.CHOICES)] * 2  # present / absent / not assessed / other
    with pytest.raises(links.LinkError):
        links.clean_answers(asked, [{"key": "indication", "choice": "present"}])  # present needs the finding
    with pytest.raises(links.LinkError):
        links.clean_answers(asked, [{"key": "nope", "choice": "absent"}])
    answers = links.clean_answers(asked, [
        {"key": "indication", "choice": "present", "words": "persistent radicular pain despite 6 weeks of physiotherapy"},
        {"key": "exam", "choice": "absent"}])
    visit = {"date": "2026-10-14", "service": "MRI LUMBAR SPINE", "service_code": "RAD-77"}
    today = date(2026, 11, 3)
    note = links.addendum(visit, answers, "", "Dr. Omar", today)
    assert note is not None
    assert "late entry" in note["en"] and "2026-10-14" in note["en"] and "Signed as a late entry on 2026-11-03" in note["en"]
    assert "MRI LUMBAR SPINE was ordered because persistent radicular pain despite 6 weeks" in note["en"]
    assert "Assessed at the visit and not present: the examination findings." in note["en"]
    assert links.unsupported(note["en"], visit, answers, "", "Dr. Omar", today) == []
    none = links.clean_answers(asked, [{"key": "indication", "choice": "not_assessed"}])
    assert links.addendum(visit, none, "", None, today) is None  # nothing present: no late entry at all


def test_the_addendum_is_read_by_the_paper_reader_like_any_note():
    asked = links.questions([{"key": "indication", "type": "indication"}])
    answers = links.clean_answers(asked, [{"key": "indication", "choice": "present",
                                          "words": "back pain for 8 weeks with no improvement despite physiotherapy"}])
    note = links.addendum({"date": "2026-10-14", "service": "MRI LUMBAR SPINE"}, answers, "", None, date(2026, 11, 3))
    request = DocRequest("opd_note", "", "", (("indication",),))
    a = sufficiency.assess(request, [("addendum", note["en"])], "MRI LUMBAR SPINE")
    assert a.sufficient and a.found[0].key == "indication"


def test_a_link_and_its_pin_are_kept_only_as_keyed_hashes():
    token, pin = links.new_token(), links.new_pin()
    digest = links.token_hash(token, "s" * 32)
    assert len(pin) == links.PIN_DIGITS and token not in digest
    stored = links.pin_hash(pin, digest, "s" * 32)
    assert links.pin_ok(pin, stored, digest, "s" * 32) and not links.pin_ok("000000" if pin != "000000" else "111111",
                                                                              stored, digest, "s" * 32)
    later = datetime.now(UTC) + timedelta(hours=1)
    assert links.state("open", later) == "open" and links.state("open", datetime.now(UTC) - timedelta(seconds=1)) == "expired"


# ---- C31, C32, C36: the criteria cards -------------------------------------------------------------------------------------
@pytest.fixture()
def sessions():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    create_schema(engine)
    return make_session_factory(engine)


REQUEST = DocRequest("opd_note", "", "", (("indication",), ("exam", "vitals")))


def test_drafts_are_seeded_once_and_never_used_until_a_named_clinician_approved_them(sessions):
    assert cards.seed_library(sessions) == len(cards.DRAFTS) and cards.seed_library(sessions) == 0
    with sessions() as db:
        chosen = cards.choose(db, "h1", "MRI LUMBAR SPINE WITHOUT CONTRAST", "imaging", "BUPA", REQUEST)
        assert chosen.key == "generic" and chosen.groups == [["indication"], ["exam", "vitals"]]
        shadow = cards.choose(db, "h1", "MRI LUMBAR SPINE WITHOUT CONTRAST", "imaging", "BUPA", REQUEST, active_only=False)
        assert shadow.key == "mri-lumbar" and shadow.status == "draft"  # the reviewer's shadow run only
        card = cards.card_row(db, "h1", "mri-lumbar")
        with pytest.raises(cards.CardError, match="sources"):
            cards.approve(db, card, 1, "dr", "Dr. Reviewer")  # a draft has no sources yet
        with pytest.raises(cards.CardError, match="approved"):
            cards.activate(db, card, 1)
        body = {**db.get(CriteriaCardVersion, 1).body, "sources": [{"title": "A clinician's citation", "read_on": "2026-11-01"}]}
        v2 = cards.new_version(db, card, body, "dr")
        with pytest.raises(cards.CardError, match="name"):
            cards.approve(db, card, v2.number, "dr", " ")
        cards.approve(db, card, v2.number, "dr", "Dr. Reviewer")
        cards.activate(db, card, v2.number)
        db.commit()
        used = cards.choose(db, "h1", "MRI LUMBAR SPINE WITHOUT CONTRAST", "imaging", "BUPA", REQUEST)
        assert (used.key, used.version, used.status) == ("mri-lumbar", 2, "active")
        assert cards.choose(db, "h1", "MRI KNEE", "imaging", "BUPA", REQUEST).key == "generic"
        with pytest.raises(cards.CardError, match="type"):
            cards.new_version(db, card, {"criteria": [{"key": "x", "type": "astrology"}]}, "dr")


def test_an_organizations_own_card_comes_before_the_library_and_a_payers_condition_rides_on_it(sessions):
    cards.seed_library(sessions)
    with sessions() as db:
        own = CriteriaCard(tenant_id="h1", key="vitd-ours", title_en="Our vitamin D", title_ar="فيتامين د",
                           match={"kinds": ["lab"], "all": [["VITAMIN D"]]}, created_by="dr")
        db.add(own)
        db.flush()
        db.add(CriteriaCardVersion(card_id=own.id, number=1, status="active", author="dr", body={
            "criteria": [{"key": "indication", "type": "indication", "en": "why", "ar": "لماذا"}],
            "groups": [["indication"]]}))
        db.add(PayerCriterion(tenant_id="h1", card_key="vitd-ours", payer="BUPA", kind="diagnosis",
                              text="BUPA: vitamin D only with osteoporosis or CKD", codes=["M81", "N18"],
                              source="BUPA circular", created_by="dr"))
        db.commit()
        chosen = cards.choose(db, "h1", "VITAMIN D (25-HYDROXY)", "lab", "BUPA", REQUEST)
        assert chosen.key == "vitd-ours" and chosen.payer[0]["codes"] == ["M81", "N18"]
        assert cards.choose(db, "h2", "VITAMIN D (25-HYDROXY)", "lab", "BUPA", REQUEST).key == "generic"  # not h2's


# ---- C33, C38: the reviewer ------------------------------------------------------------------------------------------------
LUMBAR = cards.Choice("mri-lumbar", 2, "active", "MRI of the lumbar spine", "رنين", [
    {"key": "indication", "type": "indication", "en": "why", "ar": "لماذا"},
    {"key": "red_flags", "type": "red_flags", "en": "a red flag", "ar": "علامة"},
    {"key": "failed_treatment", "type": "failed_treatment", "en": "failed treatment", "ar": "علاج"},
    {"key": "exam", "type": "exam", "en": "exam", "ar": "فحص"}],
    [["indication"], ["red_flags", "failed_treatment"], ["exam"]])
NAME = "MRI LUMBAR SPINE"


def test_the_crosswalk_reads_each_criterion_and_the_verdict_comes_from_rules():
    full = [("p1", "Low back pain for 8 weeks. No improvement despite physiotherapy. On examination: tenderness at L4-L5. "
                   "MRI lumbar spine is needed to rule out disc herniation given the failed treatment.")]
    findings = reviewer.crosswalk(LUMBAR, full, NAME, (), (), [])
    assert {f["key"]: f["status"] for f in findings} == {"indication": "met", "red_flags": "not_found",
                                                         "failed_treatment": "met", "exam": "met"}
    assert reviewer.verdict(LUMBAR, findings, 1200, 100) == reviewer.APPEAL_READY
    thin = [("p1", "Low back pain. No red flags. No neurological deficit. MRI lumbar spine requested.")]
    found = reviewer.crosswalk(LUMBAR, thin, NAME, (), (), [])
    assert {f["key"]: f["status"] for f in found}["red_flags"] == "not_met"  # the record says the opposite
    assert reviewer.verdict(LUMBAR, found, 1200, 100) == reviewer.ASK_DOCTOR  # failed treatment may still be added
    assert reviewer.verdict(LUMBAR, found, 60, 100) == reviewer.VALID_DENIAL  # below the floor: not worth asking
    refused = [("p1", "MRI lumbar spine not indicated at this stage.")]
    assert {f["key"]: f["status"] for f in reviewer.crosswalk(LUMBAR, refused, NAME, (), (), [])}["indication"] == "not_met"
    assert [m["key"] for m in reviewer.missing(LUMBAR, found)] == ["indication", "red_flags", "exam"]


def test_a_payers_diagnosis_condition_is_one_more_group():
    vitd = cards.Choice("vitamin-d", 1, "active", "Vitamin D", "فيتامين د",
                        [{"key": "indication", "type": "indication", "en": "why", "ar": "لماذا"}], [["indication"]],
                        payer=[{"id": 7, "kind": "diagnosis", "text": "osteoporosis or CKD", "codes": ["M81", "N18"],
                                "source": "circular"}])
    paper = [("p1", "VITAMIN D is needed because of fatigue and persistent bone pain despite rest.")]
    without = reviewer.crosswalk(vitd, paper, "VITAMIN D", (), (), ["E55.9"])
    assert reviewer.verdict(vitd, without, 300, 100) == reviewer.ASK_DOCTOR
    with_ckd = reviewer.crosswalk(vitd, paper, "VITAMIN D", (), (), ["N18.3"])
    assert with_ckd[-1]["status"] == "met" and with_ckd[-1]["quote"] == "N18.3"
    assert reviewer.verdict(vitd, with_ckd, 300, 100) == reviewer.APPEAL_READY


class FakeModel:
    model = "fake-strong"

    def __init__(self, answer: dict):
        self.answer, self.seen = answer, []

    def generate_json(self, system, prompt, schema):
        self.seen.append(prompt)
        return json.dumps(self.answer)


def test_the_models_reading_is_kept_only_word_for_word_and_never_sees_the_patient():
    paper = [("p1", "Patient name: Ahmed Saleh\nSeen 2026-10-14. Back pain for 8 weeks despite physiotherapy. "
                    "MRI lumbar spine is needed to exclude cord compression given new leg weakness.")]
    s = phi.Scrubber(-30, {})
    model = FakeModel({"findings": [
        {"criterion": "indication", "status": "met",
         "quote": "MRI lumbar spine is needed to exclude cord compression given new leg weakness."},
        {"criterion": "red_flags", "status": "met", "quote": "Severe night pain and weight loss."},  # not in the record
        {"criterion": "exam", "status": "not_found"}]})
    out = reviewer.review(LUMBAR, paper, NAME, (), (), [], 1500, 100, client=model, scrubber=s)
    assert "Ahmed" not in model.seen[0] and "2026-10-14" not in model.seen[0]
    m = {f["key"]: f for f in out["model"]["findings"]}
    assert m["indication"]["status"] == "met" and m["indication"]["by"] == "model"
    assert m["red_flags"]["status"] == "not_found" and out["model"]["dropped"] == 1  # an invented quote is dropped
    assert out["read_by"] == "rules" and out["model"]["read_by"] == "model:fake-strong"
    assert out["model"]["verdict"] in reviewer.VERDICTS


def test_agreement_is_the_share_of_lines_the_physician_judged_as_the_reviewer_did():
    got = reviewer.agreement([("appeal_ready", "agree"), ("ask_doctor", "valid"), ("valid_denial", "valid")])
    assert got == {"labels": 3, "agreed": 2, "rate": 0.667}
    assert reviewer.agreement([]) == {"labels": 0, "agreed": 0, "rate": None}


# ---- C8: the claims physician's desk ---------------------------------------------------------------------------------------
def test_each_desk_has_its_decider_and_older_accounts_keep_their_meaning():
    assert roles.desks("admin", None, None) == {"specialist", "physician"}
    assert roles.desks("operator", {"recovery": "physician"}, None) == {"physician"}
    assert roles.desks("operator", {"recovery": "approver"}, None) == {"specialist"}
    assert roles.desks("operator", {"recovery": "preparer"}, None) == frozenset()
    assert roles.desks("operator", None, None) == {"specialist", "physician"}  # made before service roles
    assert roles.desks("viewer", None, None) == frozenset()
    physician = roles.LEVELS["recovery"].index("physician")
    assert roles.needed("POST", "/v1/recovery/packages/9/approve", "recovery") == physician
    assert roles.needed("POST", "/v1/recovery/links/9/take", "recovery") == physician
    assert roles.needed("POST", "/v1/dictation/encounters/x/approve-and-predict", "documentation") == 2
