"""Sprint 4's specialty paths and the card library (docs/services/recovery.md, C25, C26, C27, C31): a dental line asks
for the tooth and its finding, a reserve antibiotic for proof of infection, an ICU day for intensive care; a medicine's
quantity is checked against what its prescription covers; the SFDA answer says "not checked" until a list is loaded;
the thirty draft cards match their services and not their neighbours, and stay unused until a clinician approves one."""

from datetime import date

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool

from rcm.db.session import create_schema, make_session_factory
from rcm.db.world_models import CriteriaCard, CriteriaCardVersion
from rcm.recovery_agent import cards, days, links, pharmacy, reviewer, router, sufficiency
from rcm.recovery_agent.tools import CaseView, Evidence, ItemView


def item(name, category="", codes=("MN-1-1",), quantity=1.0, approved_qty=0.0, details=None, amount=900.0):
    decision = {"round": 1, "outcome": "denied", "approved_qty": approved_qty, "approved_amount": 0.0,
                "reason_codes": list(codes), "remark": "", "info_request": None, "decided_on": date(2026, 10, 20)}
    view = ItemView(1, "X-1", name, category, quantity, amount, amount, [decision])
    if details:
        view.details = details
    return view


def case(i, encounter="outpatient"):
    return CaseView("C-1", "BUPA", "M", encounter, "DENTAL", date(2026, 10, 10), date(2026, 10, 12), [], [], [], [i], [],
                    Evidence("claim:C-1", "claim", "Claim C-1."))


def found(request, text, name):
    return sufficiency.assess(request, [("p1", text)], name)


# ---- C26: dental ---------------------------------------------------------------------------------------------------------
def test_a_dental_line_asks_for_the_tooth_and_what_was_found_on_it():
    rct = item("ROOT CANAL TREATMENT MOLAR", "DENTAL")
    assert router.service_kind(rct) == router.DENTAL
    request = router.request_for("MN-1-1", rct, case(rct))
    assert request.doc_type == "dental_chart" and request.groups == (("tooth",), ("dental_finding",))
    assert "radiology_report" in request.alternatives and request.label("ar").startswith("ارفع سجل الأسنان")
    enough = found(request, "Tooth 36: deep caries reaching the pulp, tender to percussion. RCT started.", rct.service_name)
    assert enough.sufficient and {q.key for q in enough.found} >= {"tooth", "dental_finding"}
    negative = found(request, "Tooth 36 examined: no caries, not tender to percussion. Patient requests RCT.",
                     rct.service_name)
    assert not negative.sufficient and negative.missing == ["dental_finding"]  # findings denied are not findings
    arabic = found(request, "السن رقم 46: تسوس عميق مع ألم عند الطرق.", rct.service_name)
    assert arabic.sufficient
    # a number that names no tooth in the FDI system does not identify the tooth (67 and 88 used to pass)
    for wrong in ("Tooth 67: deep caries reaching the pulp, tender to percussion.", "#88 deep caries, tender to percussion.",
                  "السن رقم 67: تسوس عميق مع ألم عند الطرق."):
        no_tooth = found(request, wrong, rct.service_name)
        assert not no_tooth.sufficient and no_tooth.missing == ["tooth"], wrong
    primary = found(request, "Tooth 55: deep caries reaching the pulp, tender to percussion.", rct.service_name)
    assert primary.sufficient


# ---- C25: pharmacy ---------------------------------------------------------------------------------------------------------
def test_a_reserve_antibiotic_asks_for_proof_of_infection_even_in_a_stay():
    mero = item("MEROPENEM 1 GM VIAL", "PHARMACY")
    for encounter in ("outpatient", "inpatient"):
        request = router.request_for("MN-1-1", mero, case(mero, encounter))
        assert request.doc_type == "lab_result" and request.groups == (("infection",),)
    request = router.request_for("MN-1-1", mero, case(mero))
    assert found(request, "Blood culture grew Klebsiella pneumoniae (ESBL), sensitive to meropenem.",
                 mero.service_name).sufficient
    assert found(request, "WBC 18.4 x10^9/L and CRP 210 mg/L on admission.", mero.service_name).sufficient
    assert not found(request, "Fever 38.4. Started meropenem empirically.", mero.service_name).sufficient
    assert not found(request, "Blood culture: no growth after 48 hours.", mero.service_name).sufficient
    amoxicillin = item("AMOXICILLIN 500 MG CAPSULES", "PHARMACY")
    assert router.request_for("MN-1-1", amoxicillin, case(amoxicillin)).groups == (("indication",),)  # not reserve


def test_the_prescription_is_read_for_what_it_covers():
    assert pharmacy.read_sig("Augmentin 1 g: 1 tab BID x 7 days.").covers == 14
    assert pharmacy.read_sig("Metformin 500 mg 1 tab twice daily for 3 months.").covers == 180
    assert pharmacy.read_sig("قرص واحد مرتين يوميا لمدة 10 أيام.").covers == 20
    assert pharmacy.read_sig("Omeprazole 20 mg once daily.") is None  # no duration: nothing is claimed
    rx = [("p1", "Diagnosis: acute sinusitis.\nAugmentin 1 g: 1 tab BID x 7 days.")]
    assert pharmacy.check(14, rx)["status"] == pharmacy.COVERED
    more = pharmacy.check(30, rx)
    assert more["status"] == pharmacy.MORE and more["covers"] == 14 and more["quote"] == "Augmentin 1 g: 1 tab BID x 7 days."
    assert pharmacy.check(16, rx, pack=2)["status"] == pharmacy.COVERED  # a pack is not split
    assert pharmacy.check(14, [("p1", "Augmentin as directed.")])["status"] == pharmacy.UNREADABLE
    assert pharmacy.supply(60, 30) == {"quantity": 60, "days_supply": 30, "per_day": 2.0}
    assert pharmacy.supply(60, None) is None


def test_a_quantity_denial_asks_for_the_prescription_and_sfda_is_never_guessed():
    tabs = item("AUGMENTIN 1 GM TABLETS", "PHARMACY", codes=("CV-4-3",), quantity=30)
    request = router.request_for("CV-4-3", tabs, case(tabs))
    assert request.doc_type == "prescription" and request.groups == (("quantity",),)
    answer = pharmacy.SFDA.check("X-1", "AUGMENTIN 1 GM TABLETS", ["J01.9"])
    assert answer.status == "not_checked" and "not loaded" in answer.en and "غير محمّلة" in answer.ar


# ---- C27: intensive care days -------------------------------------------------------------------------------------------------
def test_an_icu_day_is_argued_only_by_intensive_care():
    icu = item("ICU BED DAY", "ACCOMMODATION", quantity=4, approved_qty=2)
    request = router.request_for("MN-1-1", icu, case(icu, "inpatient"))
    assert request.doc_type == "daily_notes" and request.groups == (("icu_care",),) and len(request.days) == 2
    assert "intensive care" in request.why_en and "العناية المركزة" in request.why_ar
    cut = [days.Day(n, date.fromisoformat(d)) for n, d in request.days]
    notes = [("p1", "Day 3: on noradrenaline 0.08 mcg/kg/min, MAP 66.\nDay 4: off inotropes, on IV ceftriaxone, "
                    "stable, for transfer to the ward.")]
    rows = days.assess(notes, cut, "icu_care")
    assert [r["status"] for r in rows] == ["met", "not_found"]  # an IV antibiotic is ward care, not ICU care
    assert [r["status"] for r in days.assess(notes, cut)] == ["met", "met"]  # as a ward day both were acute
    i = sufficiency.Item("C-1", 1, "X-1", "ICU BED DAY", None, "MN-1-1", 1800.0, "2026-10-10", "BUPA")
    query = days.cdi_query(i, rows, "ICU notes")
    assert "intensive care on: day 4" in query["en"] and "عناية مركزة" in query["ar"]
    asked = links.questions([], rows)
    assert asked[1]["icu"] and "intensive care" in asked[1]["en"] and "الرعاية المركزة" in asked[1]["ar"]
    ward = item("WARD BED DAY", "ACCOMMODATION", quantity=4, approved_qty=2)
    assert router.request_for("MN-1-1", ward, case(ward, "inpatient")).groups == (("acute_day",),)


# ---- C31: the card library ---------------------------------------------------------------------------------------------------------
HITS = {  # service name, kind -> the card it must take
    ("ADALIMUMAB 40MG/0.4ML PEN", "medication"): "biologics",
    ("CEFTRIAXONE 1 GM IV VIAL", "medication"): "iv-antibiotics",
    ("ROOT CANAL TREATMENT - MOLAR", "dental"): "dental-root-canal",
    ("PORCELAIN FUSED TO METAL CROWN", "dental"): "dental-crowns",
    ("ICU BED DAY", "other"): "icu-days",
    ("WARD BED DAY", "other"): "ward-days",
    ("MRI BRAIN WITH CONTRAST", "imaging"): "mri-brain",
    ("MRI SHOULDER RIGHT", "imaging"): "mri-shoulder",
    ("CT CHEST HIGH RESOLUTION", "imaging"): "ct-chest",
    ("ULTRASOUND ABDOMEN COMPLETE", "imaging"): "ultrasound-abdomen",
    ("ECHOCARDIOGRAPHY TRANSTHORACIC", "test"): "echocardiography",
    ("UPPER GI ENDOSCOPY (OGD)", "test"): "upper-endoscopy",
    ("COLONOSCOPY DIAGNOSTIC", "test"): "colonoscopy",
    ("POLYSOMNOGRAPHY (SLEEP STUDY)", "test"): "sleep-study",
    ("NERVE CONDUCTION STUDY UPPER LIMBS", "test"): "nerve-conduction",
    ("HOLTER MONITOR 24 HOURS", "test"): "holter",
    ("SERUM FERRITIN", "lab"): "iron-studies",
    ("VITAMIN B12 LEVEL", "lab"): "vitamin-b12",
    ("PSA TOTAL", "lab"): "psa",
    ("SPECIFIC IGE FOOD PANEL", "lab"): "allergy-tests",
}
NEAR_MISSES = (  # neighbours that must not take the card
    ("CROWN LENGTHENING", "dental"), ("IRON SUCROSE 100MG INJECTION", "medication"), ("CT HEAD", "imaging"),
    ("MRI KNEE", "imaging"), ("ICU CONSULTATION", "consultation"), ("AMOXICILLIN 500 MG CAPSULES", "medication"),
    ("X-RAY CHEST PA", "imaging"), ("STATUS REVIEW", "other"), ("DENTAL SCALING", "dental"),
)


def _first(name, kind):
    return next((d["key"] for d in cards.DRAFTS if cards._matches(d["match"], name, kind)), None)


def test_thirty_drafts_in_both_languages_with_criteria_the_readers_can_find():
    assert len(cards.DRAFTS) == 30 and len({d["key"] for d in cards.DRAFTS}) == 30
    for d in cards.DRAFTS:
        keys = [c["key"] for c in d["criteria"]]
        assert len(keys) == len(set(keys)) and d["title_ar"] and d["title_en"]
        assert all(k in keys for g in d["groups"] for k in g), d["key"]
        for c in d["criteria"]:
            assert c["type"] in cards.TYPES and c["ar"] and c["en"] and c["evidence_ar"] and c["evidence_en"], d["key"]
            readable = c["type"] in sufficiency.DETECT or c["type"] in ("indication", "vitals", "service_named")
            assert c["type"] == cards.DIAGNOSIS or readable, c["type"]


def test_each_card_takes_its_services_and_not_their_neighbours():
    for (name, kind), key in HITS.items():
        assert _first(name, kind) == key, name
    for name, kind in NEAR_MISSES:
        assert _first(name, kind) in (None, "ct-head", "mri-knee"), name  # a neighbour may have its own card
    assert _first("CROWN LENGTHENING", "dental") is None and _first("ICU CONSULTATION", "consultation") is None


@pytest.fixture()
def sessions():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    create_schema(engine)
    return make_session_factory(engine)


def test_a_revised_library_draft_becomes_a_new_draft_and_an_approved_card_is_never_touched(sessions, monkeypatch):
    assert cards.seed_library(sessions) == 30 and cards.seed_library(sessions) == 0
    with sessions() as db:  # a clinician approved the vitamin D card
        card = db.scalar(select(CriteriaCard).where(CriteriaCard.key == "vitamin-d"))
        db.scalar(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id)).status = "approved"
        db.commit()
    revised = tuple({**d, "groups": [*d["groups"], ["history"]]} if d["key"] in ("psa", "vitamin-d") else d
                    for d in cards.DRAFTS)
    monkeypatch.setattr(cards, "DRAFTS", revised)
    assert cards.seed_library(sessions) == 1  # psa gets version 2; the approved vitamin D card stays as it is
    with sessions() as db:
        def versions(key):
            card = db.scalar(select(CriteriaCard).where(CriteriaCard.key == key))
            return [(v.number, v.status) for v in db.scalars(select(CriteriaCardVersion).where(
                CriteriaCardVersion.card_id == card.id).order_by(CriteriaCardVersion.number))]
        assert versions("psa") == [(1, "draft"), (2, "draft")] and versions("vitamin-d") == [(1, "approved")]
    assert cards.seed_library(sessions) == 0


def test_a_draft_card_changes_nothing_a_hospital_sees(sessions):
    cards.seed_library(sessions)
    request = router.DocRequest("dental_chart", "", "", (("tooth",), ("dental_finding",)))
    with sessions() as db:
        shown = cards.choose(db, "h1", "ROOT CANAL TREATMENT - MOLAR", "dental", "BUPA", request)
        shadow = cards.choose(db, "h1", "ROOT CANAL TREATMENT - MOLAR", "dental", "BUPA", request, active_only=False)
    assert shown.key == "generic" and shadow.key == "dental-root-canal" and shadow.status == "draft"
    text = [("p1", "Tooth 36: irreversible pulpitis, lingering pain to cold, tender to percussion.")]
    review = reviewer.review(shadow, text, "ROOT CANAL TREATMENT - MOLAR", (None,), (), [], 900.0, 100.0)
    assert review["verdict"] == reviewer.APPEAL_READY  # the draft reads the paper in shadow, never as the standard
