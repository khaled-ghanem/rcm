from datetime import datetime

import pytest
from pydantic import ValidationError

from rcm.adapters.canonical import CanonicalLine, CanonicalRequest, to_raw_frame
from rcm.data.claims_parser import RAW_COLUMNS, clean_claims


def line(**kw):
    base = dict(line_id="a", request_id="R", request_datetime=datetime(2026, 3, 1, 10, 5), payer="BUPA ARABIA - NCCI",
                service_category="Investigations", service_code="FMLAB-2023", quantity=1, amount=67.25)
    base.update(kw)
    return CanonicalLine(**base)


def req(*lines):
    return CanonicalRequest(tenant_id="t", lines=list(lines))


@pytest.mark.parametrize("kw", [
    {"amount": -1}, {"quantity": 0}, {"age_years": 200}, {"icd_codes": ["E11"] * 21}, {"icd_codes": ["X" * 13]},
    {"chief_complaint": "x" * 5001}, {"line_id": ""}, {"unknown_field": 1},
])
def test_invalid_lines(kw):
    with pytest.raises(ValidationError):
        line(**kw)


def test_invalid_requests():
    with pytest.raises(ValidationError):
        CanonicalRequest(tenant_id="t", lines=[])
    with pytest.raises(ValidationError):
        req(*[line(line_id=str(i)) for i in range(501)])
    with pytest.raises(ValidationError, match="unique"):
        req(line(), line())


def test_control_characters_stripped():
    assert line(chief_complaint="a\x00b\x07c").chief_complaint == "abc"


def test_raw_frame_layout_and_request_numbers():
    r = req(line(line_id="1", request_id="X"), line(line_id="2", request_id="Y"), line(line_id="3", request_id="X"))
    raw, numbers = to_raw_frame(r)
    # the export layout, then the patient id (for the member history) and the caller's request id (its identity there)
    assert list(raw.columns) == [*RAW_COLUMNS, "PatientID", "RequestRef"] and numbers == {"X": 1, "Y": 2}
    assert raw["RequestRef"].tolist() == ["X", "Y", "X"] and (raw["PatientID"] == "").all()
    assert raw["SubRequest"].tolist() == ["1-INV", "2-INV", "1-INV"]
    assert (raw["LastStatus"] == "").all()


def test_clean_parity_with_historical_formats():
    r = req(line(icd_codes=["E11.9", "I10"], age_years=31, grade="20% UP TO 100", chief_complaint="pain"))
    raw, _ = to_raw_frame(r)
    clean, _ = clean_claims(raw, date_order="MDY", service_map={})
    row = clean.iloc[0]
    assert row["payer"] == "BUPA" and row["icd_category"] == "E11" and row["n_icd"] == 2
    assert row["age"] == 31 and row["event_month"] == "2026-03" and row["request_key"].startswith("1|")
