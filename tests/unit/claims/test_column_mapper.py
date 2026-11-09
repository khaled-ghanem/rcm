"""The column mapper: any rejection sheet in, our layout out; names never read, day/month never guessed."""

import pandas as pd
import pytest

from rcm.claims import mapping
from rcm.claims.ingest import read_table

ARABIC = (
    "رقم المطالبة,شركة التأمين,اسم المريض,رقم الملف,تاريخ الخدمة,رمز الخدمة,اسم الخدمة,الكمية,المبلغ,المبلغ المعتمد,الحالة,سبب الرفض\n"
    "C-1,بوبا,محمد علي,40912,14/10/2025,RAD1,MRI KNEE,1,1800,0,مرفوض,MN-1-1 الخدمة غير مبررة طبياً\n"
    "C-2,بوبا,سارة أحمد,51204,15/10/2025,PT1,PHYSIOTHERAPY,3,750,250,مقبول,\n")
SGH = (
    "VisitDateTime,CategoryName,CompanyName,SubRequest,ServiceCode,ServiceName,RequestQuantity,RequestAmount,"
    "ApprovedAmount,LastStatus,rejection_reason,LastApprovalDateTime,PatientName\n"
    "10/14/2025 09:10,BUPA,ACME LTD,31518-OTH,RAD1,MRI KNEE,1,1800,0,Rejected,MN-1-1 - not justified,10/20/2025,X\n")


def frame(text):
    return read_table(text.encode(), "sheet.csv", keep_headers=True)


def test_an_arabic_sheet_with_day_first_dates_maps_by_itself_and_never_reads_the_name():
    raw = frame(ARABIC)
    p = mapping.propose(raw, "claims")
    assert p.ready and p.date_order == "DMY" and p.dropped == ["اسم المريض"]
    assert p.mapping["claim_ref"] == "رقم المطالبة" and p.mapping["mrn"] == "رقم الملف" and p.mapping["remark"] == "سبب الرفض"
    out = mapping.apply(raw, "claims", p.mapping, p.date_order)
    first, second = out.to_dict("records")
    assert first["service_date"] == "2025-10-14" and first["outcome"] == "denied" and first["reason_codes"] == "MN-1-1"
    assert first["approved_amount"] == 0 and first["decided_on"] == "2025-10-14" and first["mrn"] == "40912"
    assert second["outcome"] == "partial"  # "approved" for less than billed is a partial approval
    assert not any("محمد" in str(v) for v in out.to_numpy().ravel())
    masked = mapping.sample(raw, p)[0]
    assert masked["mrn"] == "40•••" and "اسم المريض" not in masked


def test_a_his_export_in_camel_case_maps_and_month_first_dates_are_read_from_the_values():
    raw = frame(SGH)
    p = mapping.propose(raw, "claims")
    assert p.mapping["payer"] == "CategoryName" and p.mapping["claim_ref"] == "SubRequest"
    assert p.mapping["amount"] == "RequestAmount" and p.mapping["decided_on"] == "LastApprovalDateTime"
    assert "CompanyName" in p.unmapped and p.dropped == ["PatientName"] and p.date_order == "MDY"
    row = mapping.apply(raw, "claims", p.mapping, p.date_order).to_dict("records")[0]
    assert row["service_date"] == "2025-10-14" and row["decided_on"] == "2025-10-20" and row["reason_codes"] == "MN-1-1"


def test_the_day_month_order_is_asked_never_guessed_and_a_mix_is_refused():
    raw = frame("claim no,payer,service date,service code,amount\nC-1,BUPA,03/04/2025,X,10\n")
    p = mapping.propose(raw, "claims")
    assert p.date_order == "ambiguous" and not p.ready
    with pytest.raises(mapping.MappingError, match="date order"):
        mapping.apply(raw, "claims", p.mapping, "ambiguous")
    assert mapping.apply(raw, "claims", p.mapping, "MDY").iloc[0]["service_date"] == "2025-03-04"
    with pytest.raises(mapping.MappingError, match="mix"):
        mapping.detect_dates(pd.DataFrame({"d": ["13/01/2025", "01/13/2025"]}), ["d"])


def test_outcomes_from_words_or_amounts_and_what_cannot_load():
    assert mapping.outcome("Partially Approved", 100, 40) == "partial"
    assert mapping.outcome("DENIED", 100, None) == "denied"
    assert mapping.outcome(None, 100, 0) == "denied" and mapping.outcome(None, 100, 100) == "approved"
    assert mapping.outcome(None, 100, None) is None
    assert mapping.encounter("ER") == "emergency" and mapping.encounter("تنويم") == "inpatient"
    assert mapping.number("1,250.50 SAR") == 1250.5 and mapping.number("١٢٠") == 120
    raw = frame("claim no,payer,service date,service code,amount,status\nC-1,BUPA,2025-03-04,X,10,partial\n")
    p = mapping.propose(raw, "claims")
    with pytest.raises(mapping.MappingError, match="row 2: a partial approval needs the approved amount"):
        mapping.apply(raw, "claims", p.mapping, p.date_order)
    missing = mapping.propose(frame("claim no,payer,service date,service code\nC-1,BUPA,2025-03-04,X\n"), "claims")
    assert missing.missing == ["amount"] and not missing.ready


def test_a_close_spelling_is_proposed_as_a_guess_to_confirm_and_the_layout_has_a_stable_signature():
    raw = frame("claim numbr,payer,service date,service code,amount\nC-1,BUPA,2025-03-04,X,10\n")
    p = mapping.propose(raw, "claims")
    assert p.mapping["claim_ref"] == "claim numbr" and p.guessed == ["claim_ref"] and not p.ready
    assert mapping.signature(["Claim No", "Payer"]) == mapping.signature(["claim no", "PAYER"])
    saved = mapping.propose(raw, "claims", {"mapping": {"claim_ref": "claim numbr", "payer": "payer",
                                                         "service_date": "service date", "service_code": "service code",
                                                         "amount": "amount"}, "name": "Waseel sheet"})
    assert saved.ready and saved.profile == "Waseel sheet"


def test_approvals_and_coverage_map_too():
    raw = frame("approval no,member id,insurer,service code,approved qty,approval date,expiry date\nPA-1,M1,BUPA,X,1,01/10/2025,31/10/2025\n")
    p = mapping.propose(raw, "approvals")
    assert p.ready and p.date_order == "DMY"
    assert mapping.apply(raw, "approvals", p.mapping, p.date_order).iloc[0]["valid_until"] == "2025-10-31"
