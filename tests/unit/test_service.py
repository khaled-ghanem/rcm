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


def test_unknown_payer_still_scores(service):
    out = service.score_request(CanonicalRequest(tenant_id="t", lines=[line(1, payer="BRAND NEW PAYER")]))
    assert out.lines[0].light != "grey"


def test_defect_month_forces_reduced_model(service):
    month = sorted(service.defect_months)[0] if service.defect_months else None
    if month is None:
        pytest.skip("no defect months in synthetic data")
    year, mon = map(int, month.split("-"))
    out = service.score_request(CanonicalRequest(tenant_id="t", lines=[
        line(1, request_datetime=datetime(year, mon, 5, 9, 0), icd_codes=["E11.9"], chief_complaint="x")]))
    assert out.lines[0].clinical_quality == "defect_month" and out.lines[0].model_used == "no_clinical"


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
    assert len(out) == len(raw) and out["light"].isin(["green", "yellow", "red"]).all()
