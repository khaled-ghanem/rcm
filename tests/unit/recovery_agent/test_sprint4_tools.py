"""Sprint 4's other tools: talking to the agent about a package and the organization's style guide (backlog 16), the
settlement dossier (C24), tables of benefits and the registration card (C20, C6), and staff time (C47)."""

import json
from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from rcm.db.session import create_schema, make_session_factory
from rcm.db.world_models import RecoveryChat, RecoveryPackage, WorkEvent
from rcm.recovery_agent import benefits, chat, desk, settlement, style

LETTER_EN = ("Claim C-1, BUPA. Service date 2026-10-10.\nItem 1: RAD1 MRI KNEE, SAR 900.00 denied (MN-1-1).\n"
             "- The approval PA-77 covers the service [1].\n"
             "Without agreement the matter goes to the CHI Conciliation and Settlement Center [2].\n\nEvidence:\n"
             "[1] Approval PA-77 for MRI KNEE, valid 2026-10-01 to 2026-10-31.\n[2] CHI Executive Regulation art. 90-15.")
LETTER_AR = ("المطالبة C-1، بوبا.\n- الموافقة PA-77 تغطي الخدمة [1].\nوعند عدم الاتفاق تُحال إلى مركز الصلح والتسويات [2].\n\n"
             "الأدلة:\n[1] الموافقة PA-77.\n[2] المادة 90-15.")
EVIDENCE = [{"id": "pa:PA-77", "kind": "approval", "summary": "Approval PA-77 for MRI KNEE, valid 2026-10-01 to 2026-10-31.",
             "data": {"pa_ref": "PA-77"}},
            {"id": "reg:90-15", "kind": "regulation", "summary": "CHI Executive Regulation art. 90-15.", "data": {}}]


@pytest.fixture()
def sessions():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    create_schema(engine)
    return make_session_factory(engine)


def _package(sessions, status="draft", payer="BUPA"):
    with sessions() as db:
        row = RecoveryPackage(tenant_id="h1", claim_ref="C-1", round=1, status=status, agent="playbook", payer=payer,
                              at_stake=900.0, priority=1.0, sending=True, created_by="prep",
                              body={"letter_en": LETTER_EN, "letter_ar": LETTER_AR, "evidence": EVIDENCE,
                                    "citations": ["pa:PA-77", "reg:90-15"]})
        db.add(row)
        db.commit()
        return row.id


# ---- the chat ----------------------------------------------------------------------------------------------------------
def test_a_command_is_done_by_the_rules_and_only_applied_when_the_person_accepts(sessions):
    pid = _package(sessions)
    answer, run = chat.post(sessions, "h1", pid, "prep", "احذف النقطة 2", model=False)
    assert not run and answer["status"] == "proposed" and "[2]" not in answer["proposal"]["letter_en"]
    assert "Settlement Center" not in answer["proposal"]["letter_en"].split("Evidence:")[1]
    assert answer["proposal"]["citations"] == ["pa:PA-77"]
    with sessions() as db:
        assert db.get(RecoveryPackage, pid).body["letter_en"] == LETTER_EN  # nothing changed yet
        chat.decide(db, "h1", answer["id"], "prep", "apply")
        body = db.get(RecoveryPackage, pid).body
    assert "[2]" not in body["letter_en"] and body["letter_en_agent"] == LETTER_EN and body["citations"] == ["pa:PA-77"]
    lines, _ = chat.post(sessions, "h1", pid, "prep", "remove the lines about settlement center", model=False)
    assert lines["status"] in ("proposed", "done")
    missing, _ = chat.post(sessions, "h1", pid, "prep", "remove point 7", model=False)
    assert missing["status"] == "done" and "no point [7]" in missing["text_en"]


def test_a_question_is_answered_from_the_evidence_or_says_not_found(sessions):
    pid = _package(sessions)
    yes, _ = chat.post(sessions, "h1", pid, "prep", "اتأكد إن الموافقة سارية يوم الخدمة", model=False)
    assert yes["kind"] == "answer" and yes["evidence"][0]["id"] == "pa:PA-77" and yes["evidence"][0]["n"] == 1
    no, _ = chat.post(sessions, "h1", pid, "prep", "Is there a referral letter from the GP?", model=False)
    assert no["evidence"] == [] and "Not found" in no["text_en"] and "غير موجود" in no["text_ar"]
    later, _ = chat.post(sessions, "h1", pid, "prep", "make it shorter and firmer", model=False)
    assert later["kind"] == "answer" and "not set up" in later["text_en"]  # no model here: said plainly


class FakeModel:
    model = "fake"

    def __init__(self, answer):
        self.answer = answer

    def generate_json(self, system, prompt, schema=None):
        assert "PA-77" in prompt and "make it shorter" in prompt
        return json.dumps(self.answer)


def test_a_rewording_is_kept_only_when_the_verifier_passes_it(sessions):
    pid = _package(sessions)
    msg, run = chat.post(sessions, "h1", pid, "prep", "make it shorter", model=True)
    assert run and msg["status"] == "working"
    chat.rewrite(sessions, "h1", msg["id"], FakeModel({"letter_en": "Claim C-1: approval PA-77 covers MRI KNEE [1].",
                                                       "letter_ar": "المطالبة C-1: الموافقة PA-77 تغطي الخدمة [1]."}))
    with sessions() as db:
        assert db.get(RecoveryChat, msg["id"]).status == "proposed"
    bad, _ = chat.post(sessions, "h1", pid, "prep", "make it shorter", model=True)
    chat.rewrite(sessions, "h1", bad["id"], FakeModel({"letter_en": "Pay SAR 12,500 under approval PA-99 now.",
                                                       "letter_ar": "ادفعوا 12500."}))
    with sessions() as db:
        row = db.get(RecoveryChat, bad["id"])
        assert row.status == "failed" and "PA-99" in row.body["text_en"]
    with sessions() as db:  # a package already approved does not change
        db.get(RecoveryPackage, pid).status = "approved"
        db.commit()
        with pytest.raises(chat.ChatError):
            chat.decide(db, "h1", msg["id"], "prep", "apply")


# ---- the style guide -------------------------------------------------------------------------------------------------------
def test_the_guide_shapes_letters_and_learns_only_by_proposal(sessions):
    with pytest.raises(style.StyleError):
        style.clean({"closing_en": "Call 0555 123 456"})
    with sessions() as db:
        draft = style.save_draft(db, "h1", {"salutation_en": "Dear claims team,", "closing_ar": "مع التحية",
                                            "payers": {"bupa": ["Settlement Center"]}}, "admin")
        assert style.active(db, "h1") is None  # a draft is not used
        style.activate(db, "h1", draft["number"], "admin")
        guide = style.active(db, "h1")
    shaped = style.apply(LETTER_EN, guide, "BUPA", "en")
    assert shaped.startswith("Dear claims team,") and "goes to the CHI Conciliation" not in shaped
    assert "[2] CHI Executive Regulation" in shaped  # the evidence list stays whole
    assert "goes to the CHI Conciliation" in style.apply(LETTER_EN, guide, "TAWUNIYA", "en")
    for _ in range(3):  # three letters to BUPA approved without the settlement line
        pid = _package(sessions, status="approved")
        with sessions() as db:
            row = db.get(RecoveryPackage, pid)
            row.body = {**row.body, "letter_en_agent": LETTER_EN,
                        "letter_en": LETTER_EN.replace("Without agreement the matter goes to the CHI Conciliation and "
                                                       "Settlement Center [2].\n", "")}
            db.commit()
    with sessions() as db:
        suggested = style.suggestions(db, "h1")
    assert suggested and suggested[0]["payer"] == "BUPA" and "Settlement Center" in suggested[0]["drop"]


# ---- the settlement dossier -------------------------------------------------------------------------------------------------
ROWS = [{"payer": "BUPA", "claim": "C-1", "item": 1, "service": "RAD1 MRI KNEE", "code": "MN-1-1", "amount": 900.0,
         "rounds": 1, "answer": "MN-1-1", "decided": "2026-10-20"},
        {"payer": "BUPA", "claim": "C-2", "item": 1, "service": "LAB1 CBC", "code": "BE-1-4", "amount": 120.0,
         "rounds": 2, "answer": "BE-1-4", "decided": "2026-10-21"}]


def test_the_committee_settles_lines_and_an_approval_holds_only_for_the_lines_approved(sessions):
    with sessions() as db:
        settlement.record_committee(db, "h1", "C-2", 1, "agreed_paid", date(2026, 10, 25), 120.0, "fin")
        rows = settlement.for_center(settlement.with_committee(ROWS, settlement.committee(db, "h1")))
        assert [r["claim"] for r in rows] == ["C-1"]
        record = settlement.approve(db, "h1", "BUPA", rows, "fin")
        assert settlement.is_approved(record, rows) and record["amount"] == 900.0
        assert not settlement.is_approved(record, settlement.with_committee(ROWS, {}))  # a new line: approve again
        with pytest.raises(settlement.SettlementError):
            settlement.record_committee(db, "h1", "C-1", 1, "maybe", date(2026, 10, 25), None, "fin")
    page = settlement.dossier(rows, {"BUPA": record}, "en")
    assert "Approved by fin" in page and "C-1" in page and "C-2" not in page
    draft = settlement.dossier(rows, {}, "ar")
    assert "مسودة" in draft and 'dir="rtl"' in draft


# ---- tables of benefits and the registration card ------------------------------------------------------------------------
def test_a_table_of_benefits_is_read_for_the_line_and_asked_only_where_it_pays(sessions):
    rows = benefits.parse(pd.DataFrame({"Benefit": ["Physiotherapy sessions", "Dental"], "Limit": ["12", "SAR 2,000"],
                                        "Period": ["per year", "per year"]}))
    assert rows[0]["benefit"] == "Physiotherapy sessions" and rows[0]["limit"] == "12"
    with pytest.raises(benefits.BenefitError):
        benefits.parse(pd.DataFrame({"Name": ["x"]}))
    with sessions() as db:
        benefits.save(db, "h1", "bupa", "A", rows, "bupa_a.xlsx", "admin")
        on_file = benefits.tables(db, "h1")
    assert benefits.for_line(on_file, "BUPA", "PHYSIOTHERAPY SESSION 45 MIN")[0]["limit"] == "12"
    assert benefits.for_line(on_file, "TAWUNIYA", "PHYSIOTHERAPY SESSION") == []
    lines = [{"payer": "TAWUNIYA", "code": "CV-1-8", "at_stake": 3000.0}, {"payer": "TAWUNIYA", "code": "CV-3-1",
             "at_stake": 2500.0}, {"payer": "BUPA", "code": "CV-1-8", "at_stake": 9000.0},
             {"payer": "MEDGULF", "code": "CV-1-8", "at_stake": 400.0},
             {"payer": "MEDGULF", "code": "CV-1-1", "at_stake": 700.0, "meaning_en": "out of network"}]
    assert benefits.needed(lines, on_file) == [{"payer": "TAWUNIYA", "lines": 2, "at_stake": 5500.0}]
    cells = benefits.eligibility(lines)
    assert cells == [{"payer": "MEDGULF", "code": "CV-1-1", "lines": 1, "at_stake": 700.0,
                      "meaning_en": "out of network", "meaning_ar": None}]
    page = benefits.card(cells, "en")
    assert "network" in page and "C-" not in page  # aggregates only, no claim


# ---- staff time --------------------------------------------------------------------------------------------------------------
def test_staff_time_runs_from_opening_to_approval_capped_per_claim(sessions):
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    with sessions() as db:
        db.add_all([WorkEvent(tenant_id="h1", user_id="a", kind="opened", claim_ref="C-1", at=t0),
                    WorkEvent(tenant_id="h1", user_id="a", kind="approved", claim_ref="C-1", at=t0 + timedelta(minutes=30)),
                    WorkEvent(tenant_id="h1", user_id="b", kind="opened", claim_ref="C-2", at=t0),
                    WorkEvent(tenant_id="h1", user_id="b", kind="approved", claim_ref="C-2", at=t0 + timedelta(days=1)),
                    WorkEvent(tenant_id="h1", user_id="b", kind="opened", claim_ref="C-3", at=t0)])
        db.commit()
        staff = desk.staff_time(db, "h1", recovered=5000.0)
    assert staff["claims"] == 2 and staff["hours"] == 2.5 and staff["hours_per_1000_sar"] == 0.5
    assert "at most 2" in staff["method_en"] and staff["method_ar"]
