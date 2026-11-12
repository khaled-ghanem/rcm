"""A hospital's own sheet rewritten in the export layout for Insights and the Auditor: sure matches only."""

import io

import pandas as pd
import pytest

from rcm.adapters import sheet
from rcm.batch.excel import REQUIRED_COLUMNS
from rcm.claims import mapping
from rcm.data.claims_parser import RAW_COLUMNS, clean_claims

OUTSIDE = (
    "Claim No,Patient Name,Insurance Company,Visit Date,Department,ICD10,Service Code,Service Description,Qty,"
    "Gross Amount,Discount,Patient Share,Net Amount,Approved Amount,Status,Rejection Code,Rejection Reason\n"
    "CLM-1,Patient A,Bupa Arabia,14/03/2025,Radiology,M54.5,RAD1,MRI LUMBAR SPINE,1,1000,100,180,900,0,Rejected,"
    "MN-1-1,Service is not clinically justified\n"
    "CLM-1,Patient A,Bupa Arabia,14/03/2025,Radiology,M54.5,CONS,CONSULTATION,1,300,30,54,270,216,Approved,,\n"
    "CLM-2,Patient B,Tawuniya,15/03/2025,Laboratory,E11.9,LAB1,HBA1C,2,500,0,0,500,300,Partially Approved,SE-1-6,"
    "Investigation result missing\n"
    "Total,,,,,,,,,1800,130,234,1670,516,,,\n")


def export_of(content: bytes, name: str = "sheet.csv", saved=None) -> pd.DataFrame:
    out = sheet.to_export(content, name, saved)
    assert out is not None
    return pd.read_excel(io.BytesIO(out[0]), dtype=str, keep_default_na=False)


def test_an_outside_sheet_becomes_export_lines_with_the_claimed_amount_and_no_patient():
    raw = export_of(OUTSIDE.encode())
    assert list(raw.columns) == list(RAW_COLUMNS) and set(REQUIRED_COLUMNS) <= set(raw.columns)
    assert len(raw) == 3 and "Patient A" not in raw.to_string()  # the total row and the name are left out
    first, paid, partial = raw.to_dict("records")
    # the request amount is what was claimed from the payer (net less the patient's share), never the list price
    assert (first["RequestAmount"], first["ApprovedAmount"], first["LastStatus"]) == ("720.00", "0.00", "Rejected")
    assert (paid["RequestAmount"], paid["ApprovedAmount"], paid["LastStatus"]) == ("216.00", "216.00", "Approved")
    assert (partial["RequestAmount"], partial["ApprovedAmount"], partial["LastStatus"]) == ("500.00", "300.00", "Partially Approved")
    assert first["SubRequest"] == paid["SubRequest"] == "1-OTH" and partial["SubRequest"] == "2-OTH"  # one request per claim
    assert first["VisitDateTime"] == "3/14/2025 12:00:00 AM" and first["CategoryName"] == "Bupa Arabia"
    assert first["rejection_reason"].startswith("MN-1-1 - Service is not") and paid["rejection_reason"] == ""
    assert first["ICDCODE"] == "M54.5" and first["DoctorDepartmentName"] == "Radiology"


def test_the_one_normalizer_reads_the_rewritten_lines_and_counts_only_what_the_payer_cut():
    from rcm.outcomes.ingest import build_outcomes

    raw = export_of(OUTSIDE.encode())
    clean, _ = clean_claims(raw, date_order="MDY", trust_clinical=True)
    outcomes = build_outcomes(clean)
    assert list(outcomes["outcome"]) == ["rejected", "approved_full", "approved_partial"]
    assert list(outcomes["amount_denied"]) == [720.0, 0.0, 200.0]  # 500 claimed, 300 approved: 200 denied
    assert list(outcomes["chi_codes"])[0] == "MN-1-1" and list(outcomes["service_date"])[0] == "2025-03-14"


def test_the_export_itself_is_left_alone_and_a_numeric_claim_number_is_kept():
    export = pd.DataFrame([{c: "" for c in RAW_COLUMNS}])
    buffer = io.BytesIO()
    export.to_excel(buffer, index=False)
    assert sheet.to_export(buffer.getvalue(), "export.xlsx") is None
    numeric = OUTSIDE.replace("CLM-1", "700123").replace("CLM-2", "700124")
    assert list(export_of(numeric.encode())["SubRequest"]) == ["700123-OTH", "700123-OTH", "700124-OTH"]


def test_a_sheet_the_mapper_is_not_sure_of_is_refused_with_what_is_missing_until_its_layout_is_confirmed():
    no_code = OUTSIDE.replace("Service Code", "Our Code")
    with pytest.raises(sheet.LayoutError, match="these fields were not found in it: service_code") as caught:
        sheet.to_export(no_code.encode(), "sheet.csv")
    assert caught.value.proposal["missing"] == ["service_code"]
    ambiguous = OUTSIDE.replace("14/03/2025", "04/03/2025").replace("15/03/2025", "05/03/2025")
    with pytest.raises(sheet.LayoutError, match="day first or month first"):
        sheet.to_export(ambiguous.encode(), "sheet.csv")
    with pytest.raises(sheet.LayoutError, match="could not be opened"):
        sheet.to_export(b"\x00\x01", "sheet.xlsx")

    # the layout the organization confirmed for these headers (in Recovery) settles both
    def saved(signature: str):
        frame_columns = no_code.split("\n")[0].split(",")
        assert signature == mapping.signature(frame_columns)
        fields = {"claim_ref": "Claim No", "payer": "Insurance Company", "service_date": "Visit Date",
                  "service_code": "Our Code", "net_amount": "Net Amount", "approved_amount": "Approved Amount",
                  "outcome": "Status", "reason_codes": "Rejection Code"}
        return {"mapping": fields, "date_order": "DMY", "name": "HIS"}

    ambiguous_no_code = no_code.replace("14/03/2025", "04/03/2025").replace("15/03/2025", "05/03/2025")
    assert list(export_of(ambiguous_no_code.encode(), saved=saved)["ServiceDate"])[0] == "3/4/2025 12:00:00 AM"
