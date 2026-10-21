from datetime import datetime

import pytest

from rcm.adapters.canonical import CanonicalLine, CanonicalRequest, to_raw_frame
from rcm.models.service import ScoringService


@pytest.fixture(scope="module")
def service(registry_with_models):
    return ScoringService(registry_with_models, "rules/rules.yaml", alias="latest")


def line(i, **kw):
    base = dict(line_id=f"L{i}", request_id="R1", request_datetime=datetime(2025, 5, 3, 10, 0), payer="BUPA ARABIA - NCCI",
                service_category="Investigations", service_code="FMLAB-2023", service_name="CREATININE ( SERUM )",
                quantity=1, amount=67.25)
    base.update(kw)
    return CanonicalLine(**base)


def test_one_result_per_line_in_order(service):
    req = CanonicalRequest(tenant_id="t", lines=[line(1), line(2, service_code="FMLAB-2040"), line(3, request_id="R2")])
    out = service.score_request(req)
    assert [r.line_id for r in out.lines] == ["L1", "L2", "L3"]
    for r in out.lines:
        assert r.light in {"green", "yellow", "red"} and abs(r.p_approved + r.p_partial + r.p_reject - 1) < 1e-9
        assert r.explanation and r.explanation.footer


def test_no_clinical_uses_reduced_model(service):
    out = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1)]))
    assert out.lines[0].model_used == "no_clinical" and out.lines[0].clinical_quality == "missing_fields"


def test_clinical_fields_use_full_model(service):
    out = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1, icd_codes=["E11.9"], chief_complaint="thirst")]))
    assert out.lines[0].model_used == "full"


def test_unknown_payer_is_not_assessed(service):
    result = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1, payer="BRAND NEW PAYER")]), lang="en").lines[0]
    assert result.light == "grey" and result.assessment == "not_assessed" and result.error is None
    assert result.p_cut is None and result.p_approved is None and result.reason_family is None
    assert result.explanation.headline.startswith("Not assessed") and result.top_factors == []
    assert any(n.code == "unseen_payer" for n in result.data_notes)


def test_unknown_service_is_not_assessed_in_arabic(service):
    result = service.score_request(
        CanonicalRequest(tenant_id="t", lines=[line(1, service_code="ZZ-9999", service_name="NEVER SEEN TEST")]), lang="ar"
    ).lines[0]
    assert result.assessment == "not_assessed" and result.explanation.headline.startswith("لم يتم التقييم")


def test_known_names_are_assessed(service):
    result = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1)])).lines[0]
    assert result.assessment == "scored" and result.p_cut is not None


def _defect_date(service):
    month = sorted(service.defect_months)[0] if service.defect_months else None
    if month is None:
        pytest.skip("no defect months in synthetic data")
    year, mon = map(int, month.split("-"))
    return datetime(year, mon, 5, 9, 0)


def test_defect_month_does_not_erase_clinical_data_a_user_supplies(service):
    """A defect month describes the training export. Clinical fields typed today are used, whatever the date."""
    when = _defect_date(service)
    out = service.score_request(CanonicalRequest(tenant_id="t", lines=[
        line(1, request_datetime=when, icd_codes=["E11.9"], chief_complaint="thirst")]))
    assert out.lines[0].clinical_quality == "ok" and out.lines[0].model_used == "full"


def test_defect_month_without_clinical_data_uses_reduced_model(service):
    out = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1, request_datetime=_defect_date(service))]))
    assert out.lines[0].clinical_quality == "missing_fields" and out.lines[0].model_used == "no_clinical"


def test_batch_warning(service):
    lines = [line(i, request_id=f"R{i}") for i in range(5)]
    assert service.score_request(CanonicalRequest(tenant_id="t", lines=lines)).batch_warning


def test_parity_with_predictor_on_same_frame(service):
    req = CanonicalRequest(tenant_id="t", lines=[line(i, request_id=f"R{i % 3}", icd_codes=["E11.9"] if i % 2 else [],
                                                        chief_complaint="a" if i % 2 else None) for i in range(12)])
    out = service.score_request(req)
    raw, _ = to_raw_frame(req)
    clean = service.prepare(raw)
    expected = service.score_clean(clean)
    for pos, result in enumerate(out.lines):
        assert abs(result.p_cut - expected["p_cut"].iloc[pos]) < 1e-9
        assert result.light == expected["light"].iloc[pos]
        assert [r.id for r in result.rules_fired] == expected["rules_fired"].iloc[pos]


def test_failed_reload_keeps_old_model(service, registry_with_models):
    version = service.model_info.version
    service.alias = "nonexistent"
    with pytest.raises(Exception):
        service.reload()
    service.alias = "latest"
    assert service.model_info.version == version


def test_score_frame_batch(service, synthetic_csv):
    from rcm.data.claims_parser import read_raw

    raw = read_raw(str(synthetic_csv), nrows=600)
    out = service.score_frame(raw)
    assert len(out) == len(raw) and out["light"].isin(["green", "yellow", "red", "grey"]).all()
    assert out.loc[out["light"].eq("grey"), "assessment"].eq("not_assessed").all()  # grey always means not assessed


def test_unseen_names_are_noted_and_confidence_drops(service):
    out = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1, payer="BRAND NEW PAYER", service_name="ZZ NEW THING", service_code="NEW-1")]))
    r = out.lines[0]
    codes = {n.code for n in r.data_notes}
    assert {"unseen_payer", "unseen_service"} <= codes and r.confidence == "low"


def test_known_names_have_no_notes(service):
    assert service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1)])).lines[0].data_notes == []


def test_implausible_price_is_flagged_and_lowers_approval(service):
    normal = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1)])).lines[0]
    wild = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1, amount=900_000.0)])).lines[0]
    assert {"implausible_unit_price", "implausible_amount"} <= {n.code for n in wild.data_notes}
    assert wild.light in {"yellow", "red"} and wild.p_approved < normal.p_approved


def test_boost_is_configurable(registry_with_models):
    off = ScoringService(registry_with_models, None, alias="latest", outlier_cut_boost=0.0)
    on = ScoringService(registry_with_models, None, alias="latest", outlier_cut_boost=0.5)
    request = CanonicalRequest(tenant_id="t", lines=[line(1, amount=900_000.0)])
    assert on.score_request(request).lines[0].p_cut > off.score_request(request).lines[0].p_cut


def test_novelty_sink_gets_counts_and_cannot_break_scoring(registry_with_models):
    seen = []
    svc = ScoringService(registry_with_models, None, alias="latest", novelty_sink=lambda t, c: seen.append((t, dict(c))))
    request = CanonicalRequest(tenant_id="t1", lines=[line(1, payer="NEW PAYER"), line(2, payer="NEW PAYER", service_code="FMLAB-2040")])
    svc.score_request(request)
    assert seen == [("t1", {("payer", "NEW PAYER"): 2})]

    def broken(*_):
        raise RuntimeError("db down")

    svc.novelty_sink = broken
    assert len(svc.score_request(request).lines) == 2  # scoring survives a failing sink


def test_no_sink_call_without_tenant_or_novelty(registry_with_models):
    seen = []
    svc = ScoringService(registry_with_models, None, alias="latest", novelty_sink=lambda t, c: seen.append(c))
    svc.score_request(CanonicalRequest(tenant_id="t1", lines=[line(1)]))
    assert seen == []


def test_old_model_versions_without_a_profile_still_work(registry_with_models):
    svc = ScoringService(registry_with_models, None, alias="latest")
    svc.reference = None
    out = svc.score_request(CanonicalRequest(tenant_id="t", lines=[line(1, payer="BRAND NEW PAYER")]))
    assert out.lines[0].data_notes == [] and out.lines[0].light != "grey"


def test_arabic_notes(service):
    out = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1, payer="BRAND NEW PAYER")]), lang="ar")
    assert any("لم يظهر" in n.message for n in out.lines[0].data_notes)


def test_rule_flagged_line_with_unknown_service_keeps_its_light_but_shows_no_probability(service):
    wild = line(1, service_code="ZZ-9999", service_name="NEVER SEEN TEST", amount=900_000.0)
    result = service.score_request(CanonicalRequest(tenant_id="t", lines=[wild])).lines[0]
    assert result.light == "yellow" and result.assessment == "not_assessed" and result.p_cut is None
    assert result.explanation.headline == "This line may be questioned by the payer." and result.top_factors == []


def test_reason_family_comes_from_the_rule_that_fired_never_from_the_model(service):
    """Two identical lines in one request fire the duplicate rule (family AD); the model's guess must not replace it."""
    request = CanonicalRequest(tenant_id="t", lines=[line(1), line(2)])
    first = service.score_request(request).lines[0]
    assert first.rules_fired and first.reason_family == first.rules_fired[0].family and first.reason_p is None


def test_borderline_flag_reaches_the_response(service):
    from rcm.decision.composer import BORDERLINE_MARGIN

    results = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(i, request_id=f"R{i}", amount=40.0 + 10 * i) for i in range(8)])).lines
    threshold = service.predictor.p_cut_min["no_clinical"]
    for r in results:
        if r.assessment == "scored" and not r.rules_fired:
            assert r.borderline == (abs(r.p_cut - threshold) <= BORDERLINE_MARGIN)


def test_internal_account_is_green_with_a_note_and_never_scored(service):
    result = service.score_request(
        CanonicalRequest(tenant_id="t", lines=[line(1, payer="DIRECT ACCOUNT")]), lang="en").lines[0]
    assert result.light == "green" and result.assessment == "not_assessed" and result.p_cut is None
    assert result.explanation.headline.startswith("A hospital internal account")
    assert result.reason_family is None and result.top_factors == []


def test_internal_account_explanation_is_arabic_in_arabic(service):
    result = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1, payer="DIRECT ACCOUNT")]), lang="ar").lines[0]
    assert "حساب داخلي" in result.explanation.headline
