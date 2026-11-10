import json
from dataclasses import replace
from datetime import date, timedelta

import pytest

from rcm.world import evidence as ev
from rcm.world.base import first_line
from rcm.world.bundle import load_world, save_world
from rcm.world.checks import check_world
from rcm.world.contracts import CONTRACT_PREFIX
from rcm.world.mechanisms import MECHANISMS, SENDING_ROUTES
from rcm.world.official import PA_CATEGORIES, official_sections, pa_categories, pa_category
from rcm.world.report import build_report, render_markdown
from rcm.world.synthetic import WorldConfig, answer_key, generate_world


def _dump(cases):
    return json.dumps(cases, sort_keys=True, default=str)


def test_the_world_is_consistent(world):
    assert check_world(world) == []


def test_every_mechanism_appears(world):
    seen = {i["mechanism"] for c in world.cases for i in c["issues"]}
    assert seen == set(MECHANISMS)


@pytest.mark.slow
def test_same_seed_same_world_other_seed_other_world(base, world_config, world):
    assert _dump(generate_world(base, world_config).cases) == _dump(world.cases)
    assert _dump(generate_world(base, replace(world_config, seed=12)).cases) != _dump(world.cases)


def test_payers_are_the_real_ones_and_contracts_say_they_are_synthetic(base, world):
    assert world.payers == ["BUPA", "TAWUNIYA", "MEDGULF"]  # largest first; the internal account is left out
    for contract in world.contracts.values():
        assert contract.reference.startswith(CONTRACT_PREFIX)
        assert "not" in contract.clause("1.1").text_en and "synthetic" in contract.clause("1.1").text_en
    assert world.contracts_on_file[0] == "BUPA"  # the largest payer always has its contract on file


def test_contract_prices_come_from_the_export_and_the_amendment_raises_them(base, world):
    contract = world.contracts["BUPA"]
    code = contract.terms["amendment"]["services"][0]
    before = contract.price_on(code, contract.amendment_date - timedelta(days=1))
    after = contract.price_on(code, contract.amendment_date)
    assert before.price == base.price("BUPA", code) and after.price > before.price


def test_answer_key_shape(world):
    for case in world.cases:
        assert case["split"] in ("dev", "test", "sealed") and case["difficulty"] in ("easy", "medium", "hard")
        for issue in case["issues"]:
            m = MECHANISMS[issue["mechanism"]]
            assert issue["recoverable"] == (m.recoverable and bool(issue["evidence_sets"]))
            assert (issue["deadline"] is not None) == (issue["route"] in SENDING_ROUTES)
            assert issue["needs"] == list(m.needs) and issue["false"] == list(m.false)
            assert 0 <= issue["recoverable_amount"] <= issue["at_stake"]
            if not issue["recoverable"]:
                assert issue["recoverable_amount"] == 0


def test_evidence_ids_parse_and_format_back(world):
    ids = {e for c in world.cases for i in c["issues"] for s in i["evidence_sets"] for e in s["ids"]}
    ids |= {e for c in world.cases for i in c["issues"] for e in i["basis"]}
    assert ids
    for eid in ids:
        assert ev.format_ref(ev.parse(eid)) == eid


def test_evidence_ids_escape_separators():
    eid = ev.pa_id("PA-1", "P15ONE-T5+")
    assert ev.parse(eid).parts == ("PA-1", "P15ONE-T5+")
    assert ev.parse(ev.price_id("SYN-A", "X/Y", date(2025, 7, 1))).parts == ("SYN-A", "X/Y", "2025-07-01")
    with pytest.raises(ValueError):
        ev.parse("pa:PA-1/")
    assert not ev.is_valid("bogus:1") and ev.is_valid(ev.reg_id("CHI-PA", "emergency"))


def test_the_checks_catch_a_wrong_label(world):
    case = next(c for c in world.cases if c["issues"][0]["mechanism"] == "pa_unlinked")
    original = case["issues"][0]["mechanism"]
    try:
        case["issues"][0]["mechanism"] = "pa_overlooked"  # the claim carried no reference: the label is false
        assert any(case["case_id"] in p for p in check_world(world))
    finally:
        case["issues"][0]["mechanism"] = original
    group = next(s for c in world.cases for i in c["issues"] for s in i["evidence_sets"])
    original_ids = list(group["ids"])
    try:
        group["ids"] = ["doc:DOC-NOPE-1#S9"]
        assert any("does not resolve" in p for p in check_world(world))
    finally:
        group["ids"] = original_ids
    assert check_world(world) == []


def test_documented_necessity_is_written_and_undocumented_is_not(world):
    documented = [(c, i) for c in world.cases for i in c["issues"] if i["mechanism"] == "necessity_documented"]
    for case, issue in documented:
        claim = world.claim(case["claim_ref"])
        ref = ev.parse(issue["evidence_sets"][0]["ids"][0])
        doc = next(d for d in claim.documents if d.doc_ref == ref.parts[0])
        assert issue["service_name"] in doc.section(ref.parts[1])["text"]
    for case in world.cases:
        claim = world.claim(case["claim_ref"])
        for issue in case["issues"]:
            if issue["mechanism"] == "necessity_undocumented":
                fact = f"necessity:{issue['service_code']}"
                assert not any(d.sections_with(fact) for d in claim.documents)


def test_cases_without_a_contract_on_file_still_have_evidence(world):
    off = [i for c in world.cases if not c["knowledge"]["contract_on_file"] for i in c["issues"] if i["recoverable"]]
    assert off
    for issue in off:
        for group in issue["evidence_sets"]:
            if any(e.startswith(("clause:", "price:")) for e in group["ids"]):
                assert group["on_file"] is False


def test_bundle_round_trip(world, tmp_path):
    report = build_report(world, {}, [])
    folder = save_world(world, tmp_path, report, render_markdown(report))
    loaded = load_world(folder)
    assert _dump(answer_key(loaded)) == _dump(world.cases)
    assert check_world(loaded) == []
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["world_id"] == world.world_id and set(manifest["sha256"]) >= {"world.json.gz", "case_bank.json"}


def test_validation_report_says_what_is_real(world, base):
    report = build_report(world, base.real, check_world(world))
    text = render_markdown(report)
    assert report["checks"]["problems"] == 0 and "What is real" in text and "Assumptions" in text
    assert {p["payer"] for p in report["payers"]} == set(world.payers)


def test_first_line_of_a_complaint():
    assert first_line("// 1-1-25") == ""
    assert first_line("// pain &amp; swelling\nsince 3 days") == "pain & swelling; since 3 days"
    assert first_line("x" * 10 + " " + "y" * 200).endswith("...")


def test_pa_categories_column_and_scalar_agree():
    import pandas as pd

    rows = [("MRI KNEE (1 SIDE)", "INVESTIGATIONS", "ORTHOPAEDIC", 1), ("INSULIN LEVEL", "INVESTIGATIONS", "X", 1),
            ("PHYSIOTHERAPY SESSION", "OTHER PROCEDURES", "PHYSIOTHERAPY", 1),
            ("PHYSIOTHERAPY SESSION", "OTHER PROCEDURES", "PHYSIOTHERAPY", 3),
            ("METFORMIN 500", "PHARMACY", "JEDDAH ENDOCRAINOLOGY", 2), ("XOLAIR 150MG (OMALIZUMAB) VIAL", "PHARMACY", "X", 1)]
    frame = pd.DataFrame(rows, columns=["name", "category", "department", "qty"])
    column = pa_categories(frame["name"], frame["category"], frame["department"], frame["qty"]).tolist()
    assert column == [pa_category(*r) for r in rows] == [
        "advanced_imaging", None, None, "physiotherapy", "chronic_medication", "biologics_oncology"]
    assert len(PA_CATEGORIES) == 8


def test_official_sections_cover_the_reason_codes_and_rules():
    sections = official_sections()
    reasons = [s for s in sections if s["source"] == "NPHIES-REASONS"]
    assert len(reasons) == 71 and all(s["origin"] == "official" and s["text_ar"] for s in reasons)
    curated = {(s["source"], s["ref"]) for s in sections if s["origin"] == "curated"}
    assert {("NPHIES-IG", "resubmission"), ("NPHIES-IG", "information-request"), ("CHI-PA", "emergency")} <= curated
    executive = {s["ref"]: s for s in sections if s["source"] == "CHI-EXEC"}
    assert {"90-6", "90-7", "90-13", "90-15", "98", "103"} <= set(executive)
    assert all(s["origin"] == "official" and s["url"].startswith("https://www.chi.gov.sa/") for s in executive.values())
    assert "15 يوم" in executive["90-13"]["text_ar"] and "24 ساعة" in executive["103"]["text_ar"]


def test_the_post_billing_mix_weighs_billing_defects_more_and_necessity_less_and_names_itself():
    from rcm.world.synthetic import DEFAULT_RATES, post_billing

    config = post_billing(seed=3, claims=100)
    assert config.profile == "post_billing" and config.mn_scale < 1
    assert config.rates["pa_unlinked"] > DEFAULT_RATES["pa_unlinked"]
    assert config.rates["true_duplicate"] == DEFAULT_RATES["true_duplicate"]
    assert config.world_id("abcdef123").endswith("-post") and not WorldConfig().world_id("abcdef123").endswith("-post")
