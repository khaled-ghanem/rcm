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


SPLIT = (
    "Claim No,Payer,Service Date,Service Code,Qty,Gross Amount,Discount,Patient Share,Net Amount,Approved Amount,"
    "Status,Rejection Reason\n"
    "S-1,BUPA,2025-03-04,LAB1,2,1000,100,180,900,0,Rejected,MN-1-1 not justified\n"
    "S-2,BUPA,2025-03-04,LAB2,1,500,50,90,450,360,Approved,\n")


def test_a_sheet_that_splits_its_money_claims_what_the_payer_owes_never_the_list_price():
    raw = frame(SPLIT)
    p = mapping.propose(raw, "claims")
    assert p.ready and "amount" not in p.mapping
    assert [p.mapping[f] for f in ("gross_amount", "discount", "patient_share", "net_amount")] == [
        "Gross Amount", "Discount", "Patient Share", "Net Amount"]
    denied, paid = mapping.apply(raw, "claims", p.mapping, p.date_order).to_dict("records")
    # the net here still holds the patient's share (net = gross - discount): it comes off
    assert (denied["amount"], denied["amount_basis"], denied["outcome"]) == (720.0, "net_less_patient_share", "denied")
    assert denied["unit_price"] == 450.0  # per unit, after the discount and before the patient's share
    assert (denied["gross_amount"], denied["discount"], denied["patient_share"]) == (1000.0, 100.0, 180.0)
    # paid in full: measured against the list price this line read as a partial approval that lost 140
    assert (paid["amount"], paid["approved_amount"], paid["outcome"]) == (360.0, 360.0, "approved")
    assert "net_amount" not in denied  # reduced to `amount`; the parts that are kept are named above


def test_the_payers_rejected_amount_is_the_denied_money_and_a_sheet_of_one_amount_loads_as_before():
    raw = frame("claim no,payer,service date,service code,gross amount,approved amount,rejected amount,status\n"
                "R-1,BUPA,2025-03-04,X,1000,400,320,Approved\nR-2,BUPA,2025-03-04,Y,500,410,0,Approved\n")
    p = mapping.propose(raw, "claims")
    part, full = mapping.apply(raw, "claims", p.mapping, p.date_order).to_dict("records")
    assert (part["amount"], part["amount_basis"], part["outcome"]) == (720.0, "payer_figures", "partial")
    assert (full["amount"], full["approved_amount"], full["outcome"]) == (410.0, 410.0, "approved")  # nothing rejected
    with pytest.raises(mapping.MappingError, match="row 2: the approved and rejected amounts add up to more"):
        mapping.apply(frame("claim no,payer,service date,service code,gross amount,approved amount,rejected amount,"
                            "status\nR-3,BUPA,2025-03-04,X,100,80,300,Approved\n"), "claims", p.mapping, p.date_order)
    plain = frame("claim no,payer,service date,service code,amount\nC-1,BUPA,2025-03-04,X,10\n")
    one = mapping.apply(plain, "claims", mapping.propose(plain, "claims").mapping, "ISO")
    assert "amount_basis" not in one.columns and one.iloc[0]["amount"] == 10


def test_a_sheet_with_only_a_gross_amount_or_only_a_rejected_amount_still_loads():
    gross = mapping.propose(frame("claim no,payer,service date,service code,gross amount\nC-1,BUPA,2025-03-04,X,10\n"), "claims")
    assert gross.ready and gross.mapping["gross_amount"] == "gross amount"
    raw = frame("claim no,payer,service date,service code,rejected amount\nC-1,BUPA,2025-03-04,X,75\n")
    p = mapping.propose(raw, "claims")
    row = mapping.apply(raw, "claims", p.mapping, p.date_order).iloc[0]
    assert p.ready and (row["amount"], row["approved_amount"], row["outcome"]) == (75.0, 0.0, "denied")


def test_an_empty_amount_cell_stays_empty_and_never_becomes_a_number():
    raw = frame("claim no,payer,service date,service code,amount,status\nC-1,BUPA,2025-03-04,X,100,Rejected\n"
                "C-2,BUPA,2025-03-04,Y,,Rejected\n")
    p = mapping.propose(raw, "claims")
    out = mapping.apply(raw, "claims", p.mapping, p.date_order)
    assert out.iloc[1]["amount"] is None and out.iloc[0]["amount"] == 100


# ---- sheets as hospitals really export them --------------------------------------------------------------------------
def workbook(build) -> bytes:
    import io

    from openpyxl import Workbook

    book = Workbook()
    build(book)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


HEAD = ["Claim No", "Patient Name", "Insurance Company", "Visit Date", "ICD10", "Service Code", "Service Description",
        "Qty", "Net Amount", "Approved Amount", "Status", "Rejection Reason"]


def merged_book(book) -> None:
    """A title above the header, each claim's number, patient, payer, date and diagnosis written once in merged cells
    over its lines, a blank row between claims and a total at the end."""
    cover = book.active
    cover.title = "Cover"
    cover.append(["Rejections report"])
    cover.append(["Month", "March 2025"])
    sheet = book.create_sheet("Lines")
    sheet.append(["Rejections report, March 2025"])
    sheet.append([])
    sheet.append(HEAD)
    sheet.append(["M-1", "Patient A", "Bupa Arabia", "14/03/2025", "M54.5", "CONS", "CONSULTATION", 1, 300, 300, "Approved", None])
    sheet.append([None, None, None, None, None, "LAB1", "CBC", 1, 80, 0, "Rejected", "MN-1-1 not justified"])
    sheet.append([None, None, None, None, None, "RAD1", "MRI LUMBAR SPINE", 1, 500, 300, "Partially Approved", "MN-1-1"])
    sheet.merge_cells("A4:A6")
    sheet.merge_cells("C4:C6")
    sheet.append([])
    sheet.append(["M-2", "Patient B", "Tawuniya", "15/03/2025", "E11.9", "LAB2", "HBA1C", 1, 120, 0, "Rejected", "SE-1-6"])
    sheet.append(["Total", None, None, None, None, None, None, 4, 1000, 600, None, None])


def test_a_title_a_cover_sheet_merged_cells_and_a_total_row_are_read_as_a_person_reads_them():
    raw = read_table(workbook(merged_book), "report.xlsx", keep_headers=True, kind="claims")
    assert list(raw.columns) == HEAD and list(raw.index)[:2] == [4, 5]  # the data sheet, its header under the title
    p = mapping.propose(raw, "claims")
    assert p.ready and p.dropped == ["Patient Name"] and p.date_order == "DMY"
    out = mapping.apply(raw, "claims", p.mapping, p.date_order)
    assert out.attrs["left_out"] == {"blank": 1, "totals": 1, "inherited": 2}
    rows = out.to_dict("records")
    # the two lines under the merged cells belong to claim M-1, with its payer, date and diagnosis
    assert [(r["claim_ref"], r["service_code"], r["payer"], r["service_date"], r["diagnoses"]) for r in rows] == [
        ("M-1", "CONS", "Bupa Arabia", "2025-03-14", "M54.5"), ("M-1", "LAB1", "Bupa Arabia", "2025-03-14", "M54.5"),
        ("M-1", "RAD1", "Bupa Arabia", "2025-03-14", "M54.5"), ("M-2", "LAB2", "Tawuniya", "2025-03-15", "E11.9")]
    assert list(out.index) == [4, 5, 6, 8]  # the rows as the person's sheet numbers them
    # the short-paid line: 500 claimed, 300 approved, 200 at stake; the paid line is not a denial
    assert [(r["outcome"], r["amount"], r["approved_amount"]) for r in rows[:3]] == [
        ("approved", 300.0, 300.0), ("denied", 80.0, 0.0), ("partial", 500.0, 300.0)]


def test_nothing_is_carried_across_a_blank_row_and_an_error_names_the_sheets_own_row():
    def book(b) -> None:
        sheet = b.active
        sheet.append(["Report"])
        sheet.append(HEAD)
        sheet.append(["M-1", "A", "Bupa Arabia", "14/03/2025", "M54.5", "CONS", "CONSULTATION", 1, 300, 0, "Rejected", "MN-1-1"])
        sheet.append([])
        sheet.append([None, None, None, None, None, "LAB1", "CBC", 1, 80, 0, "Rejected", "MN-1-1"])  # whose line is it?

    raw = read_table(workbook(book), "report.xlsx", keep_headers=True, kind="claims")
    p = mapping.propose(raw, "claims")
    with pytest.raises(mapping.MappingError, match="row 5: "):
        mapping.apply(raw, "claims", p.mapping, "DMY")


def test_a_claims_own_row_above_its_lines_gives_them_their_header():
    raw = frame("claim no,payer,service date,service code,service name,amount,status\n"
                "G-1,BUPA,2025-03-04,,,380,\n,,,CONS,CONSULTATION,300,Rejected\n,,,LAB1,CBC,80,Rejected\n"
                "Grand Total,,,,,380,\n")
    p = mapping.propose(raw, "claims")
    out = mapping.apply(raw, "claims", p.mapping, p.date_order)
    assert out.attrs["left_out"] == {"totals": 1, "claim_headers": 1, "inherited": 2}
    assert [(r["claim_ref"], r["payer"], r["service_code"]) for r in out.to_dict("records")] == [
        ("G-1", "BUPA", "CONS"), ("G-1", "BUPA", "LAB1")]


@pytest.mark.parametrize(("text", "value"), [
    ("1,250.50 ر.س", 1250.5), ("SAR 1,250.50", 1250.5), ("١٬٢٥٠٫٥٠", 1250.5), ("١٢٣٤", 1234.0), ("۱۲۳٫۵", 123.5),
    ("(500)", -500.0), ("500-", -500.0), ("-75.25", -75.25), ("1 250.5", 1250.5), ("ريال 300", 300.0), ("12.5 S.R", 12.5),
    ("﷼ 99", 99.0), ("-", None), ("", None), (None, None), (12, 12.0)])
def test_amounts_as_people_write_them(text, value):
    assert mapping.number(text) == value


def test_a_cell_that_is_not_a_number_is_refused_and_credit_lines_are_left_out():
    for bad in ("abc", "12..5", "nan", "inf"):
        with pytest.raises(mapping.MappingError, match="is not a number"):
            mapping.number(bad)
    raw = frame("claim no,payer,service date,service code,amount,status\nC-1,BUPA,2025-03-04,X,100,Rejected\n"
                "C-1,BUPA,2025-03-04,X,(100),Reversed\nC-2,BUPA,2025-03-04,Y,-50,Rejected\n")
    out = mapping.apply(raw, "claims", mapping.propose(raw, "claims").mapping, "ISO")
    assert out.attrs["left_out"] == {"credits": 2} and len(out) == 1


def test_a_line_the_payer_has_not_answered_is_a_draft_whatever_the_amounts_say():
    for status in ("Pending", "Under Process", "In progress", "Submitted", "Pending approval", "قيد المراجعة"):
        assert mapping.outcome(status, 100, 0) is None, status
    assert mapping.outcome("Rejected, pending appeal", 100, 0) == "denied"  # a rejection said in words stands
    raw = frame("claim no,payer,service date,service code,amount,approved amount,status\n"
                "C-1,BUPA,2025-03-04,X,100,0,Pending\nC-2,BUPA,2025-03-04,Y,100,0,Rejected\n")
    out = mapping.apply(raw, "claims", mapping.propose(raw, "claims").mapping, "ISO")
    assert [r["outcome"] for r in out.to_dict("records")] == [None, "denied"]


def test_an_arabic_csv_from_excel_on_windows_and_utf16_are_read():
    for encoding in ("cp1256", "utf-16", "utf-8-sig"):
        raw = read_table(ARABIC.encode(encoding), "sheet.csv", keep_headers=True, kind="claims")
        assert mapping.propose(raw, "claims").mapping["claim_ref"] == "رقم المطالبة", encoding
    from rcm.world.kb import KbError

    with pytest.raises(KbError, match=r"\.xls\) are not read"):
        read_table(b"\xd0\xcf\x11\xe0", "old.xls")


def test_a_csv_with_semicolons_and_a_title_line_is_read():
    text = "Rejections of March\nclaim no;payer;service date;service code;amount;status\nC-1;BUPA;2025-03-04;X;1.250,5;Rejected\n"
    raw = read_table(text.replace("1.250,5", "1250.5").encode(), "sheet.csv", keep_headers=True, kind="claims")
    assert list(raw.columns) == ["claim no", "payer", "service date", "service code", "amount", "status"]
    row = mapping.apply(raw, "claims", mapping.propose(raw, "claims").mapping, "ISO").iloc[0]
    assert (row["claim_ref"], row["amount"], row["outcome"]) == ("C-1", 1250.5, "denied")
