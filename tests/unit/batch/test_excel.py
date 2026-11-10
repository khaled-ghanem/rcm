import pandas as pd
import pytest

from rcm.batch.excel import RESULT_COLUMNS, UploadError, process_file, read_upload, sanitize_cell
from rcm.data.claims_parser import read_raw


@pytest.fixture()
def service(registry_with_models):
    from rcm.models.service import ScoringService

    return ScoringService(registry_with_models, "rules/rules.yaml", alias="latest")


@pytest.fixture()
def upload(tmp_path, synthetic_csv):
    raw = read_raw(str(synthetic_csv), nrows=300)
    path = tmp_path / "in.xlsx"
    raw.drop(columns=["LastStatus", "ApprovedAmount"]).to_excel(path, index=False)
    return path


def test_roundtrip_adds_columns_and_keeps_input(service, upload, tmp_path):
    before = upload.read_bytes()
    out = tmp_path / "out.xlsx"
    counts = process_file(service, upload, out)
    result = pd.read_excel(out, sheet_name="RCM results")
    assert counts["rows"] == 300 == len(result) and set(RESULT_COLUMNS) <= set(result.columns)
    assert result["RCM_Light"].isin(["GREEN", "YELLOW", "RED", "NOT ASSESSED"]).all()
    assert upload.read_bytes() == before
    assert "Summary" in pd.ExcelFile(out).sheet_names


@pytest.mark.slow
def test_csv_upload(service, tmp_path, synthetic_csv):
    out = tmp_path / "o.xlsx"
    assert process_file(service, synthetic_csv, out)["rows"] > 1000


@pytest.mark.parametrize("make", ["empty", "header_only", "missing_cols", "bad_ext", "corrupt"])
def test_bad_uploads(tmp_path, make):
    path = tmp_path / "f.xlsx"
    if make == "empty":
        path.write_bytes(b"")
    elif make == "header_only":
        pd.DataFrame(columns=["VisitDateTime", "CategoryName", "ServiceCategory", "SubRequest", "ServiceCode",
                              "ServiceDate", "RequestQuantity", "RequestAmount"]).to_excel(path, index=False)
    elif make == "missing_cols":
        pd.DataFrame({"a": [1]}).to_excel(path, index=False)
    elif make == "bad_ext":
        path = tmp_path / "f.txt"
        path.write_text("x")
    else:
        path.write_bytes(b"not an excel file")
    with pytest.raises(UploadError):
        read_upload(path)


def test_formula_injection_neutralised():
    assert sanitize_cell("=CMD()") == "'=CMD()" and sanitize_cell("+1") == "'+1"
    assert sanitize_cell("safe") == "safe" and sanitize_cell(5) == 5


def test_leaky_columns_in_upload_are_ignored(service, upload):
    raw = read_upload(upload)
    assert (raw["LastStatus"] == "").all()


@pytest.mark.slow
def test_arabic_workbook_has_arabic_sheets_headers_and_words(tmp_path, service, synthetic_csv):
    from rcm.batch.excel import process_file

    out = tmp_path / "ar.xlsx"
    process_file(service, synthetic_csv, out, lang="ar")
    book = pd.ExcelFile(out)
    assert book.sheet_names[:2] == ["نتائج الفحص", "الملخص"]
    result = book.parse("نتائج الفحص")
    assert {"الحالة", "احتمال الخصم", "عائلة السبب", "ملاحظات على البيانات"} <= set(result.columns)
    assert not any(c.startswith("RCM_") for c in result.columns)
    assert result["الحالة"].isin(["اجتازت الفحوصات", "تحتاج إلى مراجعة", "يُرجَّح خصمها", "لم يتم التقييم"]).all()
    assert list(book.parse("الملخص").columns) == ["الحالة", "عدد الأسطر"]


@pytest.mark.slow
def test_english_workbook_is_unchanged(tmp_path, service, synthetic_csv):
    from rcm.batch.excel import process_file

    out = tmp_path / "en.xlsx"
    process_file(service, synthetic_csv, out, lang="en")
    book = pd.ExcelFile(out)
    assert book.sheet_names[:2] == ["RCM results", "Summary"] and "RCM_Light" in book.parse("RCM results").columns
