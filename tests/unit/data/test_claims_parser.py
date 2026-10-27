from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import rcm.data.claims_parser as cp

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sample_claims.csv"


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
def make_raw(rows: list[dict]) -> pd.DataFrame:
    """Raw frame with every column present and empty by default; `rows` override fields."""
    base = {c: "" for c in cp.RAW_COLUMNS}
    base.update({
        "VisitDateTime": "4/14/2025 10:34:16 AM", "ServiceDate": "4/14/2025 10:36:01 AM",
        "LastApprovalDateTime": "4/14/2025 10:46:01 AM", "CategoryName": "TAWUNIYA - X - NCCI",
        "CompanyName": "NCCI - ACME - 1234", "Grade": "20% UP TO 100", "ServiceCategory": "Investigations   ",
        "SubRequest": "1-INV", "ServiceCode": "S1", "ServiceName": "SERVICE ONE",
        "RequestQuantity": "1", "RequestAmount": "100.00", "ApprovedQuantity": "1.0", "ApprovedAmount": "100.0",
        "LastStatus": "APPROVED",
    })
    return pd.DataFrame([{**base, **r} for r in rows])


def clean(rows: list[dict], **kw):
    return cp.clean_claims(make_raw(rows), **kw)


@pytest.fixture(scope="module")
def sample():
    raw = cp.read_raw(str(FIXTURE))
    return raw, *cp.clean_claims(raw)


def s(*values) -> pd.Series:
    return pd.Series(list(values), dtype=object)


# --------------------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------------------
class TestReadRaw:
    def test_row_and_column_counts(self, sample):
        raw = sample[0]
        assert raw.shape == (18, 22)

    def test_embedded_newline_stays_in_one_row(self, sample):
        raw = sample[0]
        row = raw[raw["ServiceCode"] == "P09NOVAL7WC"]
        assert len(row) == 1
        remark = row["LastApprovalStaffRemarks"].iloc[0]
        assert "No indication for requested services" in remark
        assert remark.endswith("\n")  # the newline inside the quotes was kept by the CSV reader

    def test_comma_inside_quoted_service_name(self, sample):
        raw = sample[0]
        name = raw.loc[raw["ServiceCode"] == "P09NOVAL7WC", "ServiceName"].iloc[0]
        assert name.startswith("NOVALAC-NOVABEAN, ANTI CONST.")

    def test_truncated_row_is_padded_with_empty_strings(self, sample):
        raw = sample[0]
        row = raw[raw["ServiceCode"] == "FMLAB-6024"].iloc[0]
        assert row["RequestAmount"] == "" and row["LastStatus"] == ""
        assert not raw.isna().any().any()

    def test_missing_column_raises_with_names(self, tmp_path):
        p = tmp_path / "bad.csv"
        p.write_text("VisitDateTime,Age\n4/1/2025 1:00:00 AM,5\n")
        with pytest.raises(cp.ClaimsParseError, match="Missing columns"):
            cp.read_raw(str(p))

    def test_allow_missing_fills_empty(self, tmp_path):
        p = tmp_path / "bad.csv"
        p.write_text("VisitDateTime,Age\n4/1/2025 1:00:00 AM,5\n")
        raw = cp.read_raw(str(p), allow_missing=True)
        assert list(raw.columns[:2]) == ["VisitDateTime", "Age"]
        assert (raw["ICDCODE"] == "").all()

    def test_utf8_bom_header_is_handled(self, tmp_path):
        p = tmp_path / "bom.csv"
        p.write_bytes(b"\xef\xbb\xbf" + FIXTURE.read_bytes())
        assert "VisitDateTime" in cp.read_raw(str(p)).columns

    def test_arabic_text_roundtrip(self, tmp_path):
        header = ",".join(cp.RAW_COLUMNS)
        row = [""] * len(cp.RAW_COLUMNS)
        row[cp.RAW_COLUMNS.index("ChiefComplains")] = "ألم في الصدر"
        p = tmp_path / "ar.csv"
        p.write_text(header + "\n" + ",".join(row) + "\n", encoding="utf-8")
        assert cp.read_raw(str(p))["ChiefComplains"].iloc[0] == "ألم في الصدر"

    def test_header_only_file_raises_on_clean(self, tmp_path):
        p = tmp_path / "empty.csv"
        p.write_text(",".join(cp.RAW_COLUMNS) + "\n")
        with pytest.raises(cp.ClaimsParseError, match="no data rows"):
            cp.load_claims(str(p))


# --------------------------------------------------------------------------------------
# generic helpers
# --------------------------------------------------------------------------------------
class TestHelpers:
    @pytest.mark.parametrize("value,expected", [
        (None, ""), (np.nan, ""), ("  a \n  b\t c ", "a b c"), ("", ""), (5, "5"),
    ])
    def test_normalize_text(self, value, expected):
        assert cp.normalize_text(value) == expected

    def test_parse_number_series(self):
        out = cp.parse_number_series(s("1,354.97", " 51.82 ", "", "abc", "0.0", "1,000"))
        assert out.iloc[0] == pytest.approx(1354.97)
        assert out.iloc[1] == pytest.approx(51.82)
        assert np.isnan(out.iloc[2]) and np.isnan(out.iloc[3])
        assert out.iloc[4] == 0.0
        assert out.iloc[5] == 1000.0

    def test_map_unique_calls_function_once_per_value(self):
        calls = []
        series = s("a", "b", "a", "a", "b")
        out = cp.map_unique(series, lambda v: calls.append(v) or v.upper())
        assert list(out) == ["A", "B", "A", "A", "B"]
        assert sorted(calls) == ["a", "b"]


# --------------------------------------------------------------------------------------
# dates
# --------------------------------------------------------------------------------------
class TestDates:
    def test_detects_mdy_when_second_part_exceeds_12(self):
        info = cp.detect_date_order(s("4/14/2025 1:00:00 PM"))
        assert info["order"] == "MDY" and info["second_gt12"] == 1

    def test_detects_dmy_when_first_part_exceeds_12(self):
        assert cp.detect_date_order(s("14/4/2025 1:00:00 PM"))["order"] == "DMY"

    def test_ambiguous_when_no_part_exceeds_12(self):
        assert cp.detect_date_order(s("4/1/2025 12:26:07 AM", "5/6/2025 1:00:00 AM"))["order"] == "AMBIGUOUS"

    def test_mixed_when_both_positions_exceed_12(self):
        assert cp.detect_date_order(s("14/4/2025 1:00:00 PM", "4/14/2025 1:00:00 PM"))["order"] == "MIXED"

    def test_pools_several_columns(self):
        info = cp.detect_date_order(s("4/1/2025 1:00:00 AM"), s("4/14/2025 1:00:00 AM"))
        assert info["order"] == "MDY"

    def test_parse_mdy_and_dmy_differ_for_ambiguous_dates(self):
        v = s("4/1/2025 12:26:07 AM")
        assert cp.parse_datetime_series(v, "MDY").iloc[0] == pd.Timestamp("2025-04-01 00:26:07")
        assert cp.parse_datetime_series(v, "DMY").iloc[0] == pd.Timestamp("2025-01-04 00:26:07")

    def test_12_hour_clock_edges(self):
        out = cp.parse_datetime_series(s("4/14/2025 12:00:00 AM", "4/14/2025 12:30:00 PM", "4/14/2025 1:13:35 PM"))
        assert [t.hour for t in out] == [0, 12, 13]

    def test_24_hour_and_missing_seconds_formats(self):
        out = cp.parse_datetime_series(s("4/14/2025 13:13:35", "4/14/2025 1:13 PM", "4/14/2025"))
        assert out.notna().all()
        assert out.iloc[1] == pd.Timestamp("2025-04-14 13:13:00")

    def test_empty_and_garbage_become_nat(self):
        out = cp.parse_datetime_series(s("", "not a date", None))
        assert out.isna().all()

    def test_invalid_order_argument(self):
        with pytest.raises(ValueError):
            cp.parse_datetime_series(s("4/1/2025"), "YMD")

    def test_clean_raises_on_mixed_orders(self):
        rows = [{"VisitDateTime": "14/4/2025 1:00:00 PM"}, {"VisitDateTime": "4/14/2025 1:00:00 PM"}]
        with pytest.raises(cp.DateOrderError):
            clean(rows)

    def test_clean_override_resolves_mixed_dates(self):
        rows = [{"VisitDateTime": "14/4/2025 1:00:00 PM"}, {"VisitDateTime": "4/14/2025 1:00:00 PM"}]
        out, issues = clean(rows, date_order="DMY")
        assert issues["date_order"]["used"] == "DMY"
        assert out["visit_dt"].notna().sum() == 1  # the month-first value cannot be a day-first date
        assert issues["unparseable"]["VisitDateTime"] == 1

    def test_clean_records_assumed_order_for_ambiguous_dates(self):
        rows = [{"VisitDateTime": "4/1/2025 1:00:00 AM", "ServiceDate": "4/1/2025 1:00:30 AM",
                 "LastApprovalDateTime": "4/1/2025 1:10:00 AM"}]
        _, issues = clean(rows)
        assert issues["date_order"]["assumed"] is True and issues["date_order"]["used"] == "MDY"


# --------------------------------------------------------------------------------------
# grade, subrequest, company, payer, icd
# --------------------------------------------------------------------------------------
class TestGrade:
    @pytest.mark.parametrize("text,cls,copay,cap", [
        ("CLASS B   - 10%  - 100", "B", 10.0, 100.0),
        ("20% UP TO 100", None, 20.0, 100.0),
        ("20% UP TO 100 SAR", None, 20.0, 100.0),
        ("CLASS A (20% - 100)", "A", 20.0, 100.0),
        ("VIP", "VIP", np.nan, np.nan),
        ("class b - 10% - 1,000", "B", 10.0, 1000.0),
    ])
    def test_formats(self, text, cls, copay, cap):
        g = cp.parse_grade(text)
        assert g["grade_class"] == cls
        assert (np.isnan(g["copay_pct"]) and np.isnan(copay)) or g["copay_pct"] == copay
        assert (np.isnan(g["cap_sar"]) and np.isnan(cap)) or g["cap_sar"] == cap
        assert g["grade_parsed"] is True

    @pytest.mark.parametrize("text", ["", None, "???"])
    def test_unparseable(self, text):
        g = cp.parse_grade(text)
        assert g["grade_parsed"] is False and np.isnan(g["copay_pct"])

    def test_clean_counts_unparseable_grades(self):
        out, issues = clean([{"Grade": "???"}, {"Grade": "20% UP TO 100"}])
        assert issues["unparseable"]["Grade"] == 1
        assert list(out["grade_parsed"]) == [False, True]


class TestIdentifiers:
    def test_split_subrequest(self):
        out = cp.split_subrequest(s("31518-OTH", " 32167-inv ", "garbage", ""))
        assert list(out["request_group_id"].iloc[:2]) == ["31518", "32167"]
        assert list(out["request_suffix"].iloc[:2]) == ["OTH", "INV"]
        assert out["request_group_id"].iloc[2:].isna().all()

    def test_split_company(self):
        out = cp.split_company(s("NCCI - STC GROUP PARENTS - STC Main - 2633", "SGH JEDDAH - 40867299", "PLAIN NAME"))
        assert list(out["company_policy_id"]) == ["2633", "40867299", None] or out["company_policy_id"].iloc[2] is None or pd.isna(out["company_policy_id"].iloc[2])
        assert out["company_name"].iloc[0] == "NCCI - STC GROUP PARENTS - STC Main"
        assert out["company_name"].iloc[2] == "PLAIN NAME"

    def test_payer_head(self):
        assert cp.payer_head("TAWUNIYA - THE COOPERATIVE COMPANY - NCCI") == "TAWUNIYA"
        assert cp.payer_head("  bupa  ") == "BUPA"
        assert cp.payer_head(None) == ""

    def test_parse_icd(self):
        assert cp.parse_icd("E11.9")["icd_category"] == "E11"
        multi = cp.parse_icd("E11.9, I10;J18.9")
        assert multi["n_icd"] == 3 and multi["icd_primary"] == "E11.9" and multi["icd_format_ok"]
        assert cp.parse_icd("E119")["icd_category"] == "E11"
        assert cp.parse_icd("")["n_icd"] == 0
        assert cp.parse_icd("  ")["icd_format_ok"] is False
        assert cp.parse_icd("hello")["icd_format_ok"] is False


# --------------------------------------------------------------------------------------
# service names and duplicates
# --------------------------------------------------------------------------------------
class TestServiceNames:
    def test_acronym_in_parentheses_is_dropped_only_when_it_matches(self):
        assert cp.canonical_service_name("RANDOM BLOOD SUGAR(RBS)") == "RANDOM BLOOD SUGAR"
        assert cp.canonical_service_name("UREA NITROGEN (BUN)") == "UREA NITROGEN BUN"
        assert cp.canonical_service_name("SGOT (AST)") == "SGOT AST"

    def test_alias_map_joins_acronym_with_full_name(self):
        assert cp.canonical_service_name("RBS") == cp.canonical_service_name("RANDOM BLOOD SUGAR(RBS)")

    def test_custom_alias_map_and_empty_map(self):
        assert cp.canonical_service_name("RBS", aliases={}) == "RBS"
        assert cp.canonical_service_name("X-RAY", aliases={"X RAY": "XRAY"}) == "XRAY"

    def test_punctuation_and_case(self):
        assert cp.canonical_service_name("  Creatinine ( serum ) ") == "CREATININE SERUM"
        assert cp.canonical_service_name("US. ABDOMEN AND PELVIS (VISCERA)") == "US ABDOMEN AND PELVIS VISCERA"
        assert cp.canonical_service_name(None) == ""

    def test_alias_candidates_found_and_suppressed_when_already_aliased(self):
        names = ["RBS", "RANDOM BLOOD SUGAR(RBS)", "OTHER"]
        assert cp.find_acronym_alias_candidates(names, aliases={}) == [("RBS", "RANDOM BLOOD SUGAR")]
        assert cp.find_acronym_alias_candidates(names) == []  # default map already has RBS


class TestDuplicates:
    def rows(self, specs):
        return [{"SubRequest": g, "ServiceCode": c, "ServiceName": n} for g, c, n in specs]

    def test_same_service_different_code_is_caught_by_name_rule_only(self):
        out, _ = clean(self.rows([("1-OTH", "A1", "RBS"), ("1-INV", "A2", "RANDOM BLOOD SUGAR(RBS)"), ("1-INV", "A3", "OTHER")]))
        assert list(out["dup_service_in_request"]) == [True, True, False]
        assert not out["dup_code_in_request"].any()

    def test_same_code_twice_triggers_both_rules(self):
        out, _ = clean(self.rows([("1-INV", "A1", "X"), ("1-INV", "A1", "X")]))
        assert out["dup_code_in_request"].all() and out["dup_service_in_request"].all()

    def test_same_service_in_two_requests_is_not_a_duplicate(self):
        out, _ = clean(self.rows([("1-INV", "A1", "X"), ("2-INV", "A1", "X")]))
        assert not out["dup_service_in_request"].any()

    def test_unparseable_subrequest_is_never_grouped(self):
        out, issues = clean(self.rows([("garbage", "A1", "X"), ("garbage", "A1", "X")]))
        assert not out["dup_service_in_request"].any()
        assert issues["unparseable"]["SubRequest"] == 2


# --------------------------------------------------------------------------------------
# reason text classification
# --------------------------------------------------------------------------------------
class TestReasonText:
    @pytest.mark.parametrize("text,kind", [
        ("", "empty"), (None, "empty"), ("   ", "empty"),
        (".", "placeholder"), ("-", "placeholder"), ("N/A", "placeholder"), ("nil", "placeholder"),
        ("APPROVED SUBJECT TO POLICY, CONTRACTS, CONDITIONS.", "approval_boilerplate"),
        ("MN-1-1: No indication", "chi_code"), ("rejected cv-1-4 not covered", "chi_code"),
        ("not justified", "generic_not_justified"), ("not justuified", "generic_not_justified"),
        ("Not medically justified.", "generic_not_justified"),
        ('": "No indication for requested services. Please update diagnosis."\n', "free_text"),
        ("approved with condition: attach X-ray", "free_text"),
    ])
    def test_classification(self, text, kind):
        assert cp.classify_text(text) == kind

    def test_normalize_remark_strips_leading_colon_quotes_and_newlines(self):
        raw = ': "No indication for requested services.\nFor re-evaluation."\n'
        assert cp.normalize_remark(raw) == "No indication for requested services. For re-evaluation."


# --------------------------------------------------------------------------------------
# outcome derivation
# --------------------------------------------------------------------------------------
class TestOutcome:
    @pytest.mark.parametrize("status,expected", [
        ("APPROVED", "approved_full"), ("Approved", "approved_full"),
        ("PARTIALLY APPROVED", "approved_partial"), ("Partially Approved", "approved_partial"),
        ("PARTIAL_APPROVED", "approved_partial"), ("REJECTED", "rejected"), ("Rejected ", "rejected"),
        ("DENIED", "rejected"), ("", "unknown"), ("PENDING", "unknown"), (None, "unknown"),
    ])
    def test_from_status(self, status, expected):
        assert cp.outcome_from_status(pd.Series([status], dtype=object)).iloc[0] == expected

    def test_from_amounts_without_quantities_a_shortfall_is_not_a_partial(self):
        req = pd.Series([100.0, 100.0, 100.0, 100.0, 0.0, np.nan, 100.0])
        app = pd.Series([100.0, 50.0, 0.0, 99.995, 0.0, 10.0, np.nan])
        assert list(cp.outcome_from_amounts(req, app)) == [
            "approved_full", "approved_full", "rejected", "approved_full", "unknown", "unknown", "unknown"]

    def test_from_amounts_partial_only_when_the_quantity_was_cut(self):
        req = pd.Series([100.0, 100.0, 100.0, 100.0])
        app = pd.Series([50.0, 50.0, 0.0, 80.0])
        req_qty = pd.Series([2.0, 2.0, 2.0, 2.0])
        app_qty = pd.Series([1.0, 2.0, 0.0, np.nan])
        assert list(cp.outcome_from_amounts(req, app, req_qty, app_qty)) == [
            "approved_partial", "approved_full", "rejected", "approved_full"]

    def test_copay_reduction_without_status_is_not_a_cut(self):
        out, _ = clean([{"LastStatus": "", "RequestQuantity": "1", "ApprovedQuantity": "1.0",
                         "RequestAmount": "125", "ApprovedAmount": "100"}])
        assert out["outcome"].iloc[0] == "approved_full"
        assert bool(out["approved_reduced"].iloc[0]) and not bool(out["target_any_cut"].iloc[0])

    def test_combine_priority(self):
        by_status = s("approved_full", "unknown", "rejected")
        by_amounts = s("rejected", "approved_partial", "unknown")
        assert list(cp.combine_outcomes(by_status, by_amounts, "status")) == ["approved_full", "approved_partial", "rejected"]
        assert list(cp.combine_outcomes(by_status, by_amounts, "amounts")) == ["rejected", "approved_partial", "rejected"]
        with pytest.raises(ValueError):
            cp.combine_outcomes(by_status, by_amounts, "nope")

    def test_conflict_is_flagged_and_status_wins_by_default(self):
        row = {"LastStatus": "APPROVED", "ApprovedAmount": "0.0", "ApprovedQuantity": "0.0"}
        out, _ = clean([row])
        assert bool(out["status_amount_conflict"].iloc[0]) and out["outcome"].iloc[0] == "approved_full"
        out2, _ = clean([row], outcome_priority="amounts")
        assert out2["outcome"].iloc[0] == "rejected"

    def test_partial_line_and_quantity_cut(self):
        out, _ = clean([{"LastStatus": "PARTIALLY APPROVED", "RequestQuantity": "12", "ApprovedQuantity": "6.0",
                         "RequestAmount": "600", "ApprovedAmount": "300"}])
        assert out["outcome"].iloc[0] == "approved_partial"
        assert bool(out["qty_cut"].iloc[0]) and bool(out["target_any_cut"].iloc[0]) and not bool(out["target_reject"].iloc[0])

    def test_status_missing_falls_back_to_amounts(self):
        out, _ = clean([{"LastStatus": "", "ApprovedAmount": "0.0"}])
        assert out["outcome"].iloc[0] == "rejected"

    def test_everything_missing_is_unknown_and_not_a_target(self):
        out, _ = clean([{"LastStatus": "", "ApprovedAmount": "", "RequestAmount": ""}])
        assert out["outcome"].iloc[0] == "unknown"
        assert not bool(out["target_reject"].iloc[0]) and not bool(out["target_any_cut"].iloc[0])


class TestApprovalParadox:
    def test_approved_line_with_stale_rejection_text_gets_no_reason(self):
        out, _ = clean([{"LastStatus": "APPROVED", "rejection_reason": "No indication for requested services"}])
        assert out["outcome"].iloc[0] == "approved_full"
        assert out["reason_source"].iloc[0] == "none" and pd.isna(out["reason_text"].iloc[0])

    def test_approved_line_with_not_justified_remark_gets_no_reason(self):
        out, _ = clean([{"LastApprovalStaffRemarks": "not justified"}])
        assert out["reason_source"].iloc[0] == "none"

    def test_rejected_line_uses_rejection_reason_first(self):
        out, _ = clean([{"LastStatus": "REJECTED", "ApprovedAmount": "0", "ApprovedQuantity": "0",
                         "rejection_reason": "MN-1-1: No indication", "LastApprovalStaffRemarks": "other text"}])
        assert out["reason_source"].iloc[0] == "rejection_reason"
        assert out["chi_code"].iloc[0] == "MN-1-1"

    def test_rejected_line_falls_back_to_remarks_when_reason_is_boilerplate(self):
        out, _ = clean([{"LastStatus": "REJECTED", "ApprovedAmount": "0", "ApprovedQuantity": "0",
                         "rejection_reason": "APPROVED SUBJECT TO POLICY.", "LastApprovalStaffRemarks": "Please attach report"}])
        assert out["reason_source"].iloc[0] == "remarks" and out["reason_text"].iloc[0] == "Please attach report"

    def test_rejected_line_without_any_text_has_no_reason(self):
        out, _ = clean([{"LastStatus": "REJECTED", "ApprovedAmount": "0", "ApprovedQuantity": "0"}])
        assert out["reason_source"].iloc[0] == "none"

    def test_chi_code_in_remarks_is_extracted(self):
        out, _ = clean([{"LastStatus": "REJECTED", "ApprovedAmount": "0", "ApprovedQuantity": "0",
                         "LastApprovalStaffRemarks": "CV-1-4 not covered under policy"}])
        assert out["chi_code"].iloc[0] == "CV-1-4"


# --------------------------------------------------------------------------------------
# the real sample rows end to end
# --------------------------------------------------------------------------------------
class TestSampleRows:
    def test_outcome_counts(self, sample):
        out = sample[1]
        counts = out["outcome"].value_counts().to_dict()
        assert counts == {"approved_full": 14, "rejected": 3, "unknown": 1}

    def test_rejected_lines_are_the_three_expected(self, sample):
        out = sample[1]
        rejected = set(out.loc[out["target_reject"], "service_name_canonical"])
        assert rejected == {"SGPT ALTI", "TSH THYROID STIMULATING HORMONE", "NOVALAC NOVABEAN ANTI CONST POWDER 0 IY 400G X 1"}

    def test_request_groups(self, sample):
        out = sample[1]
        assert out["request_group_id"].nunique() == 4
        assert set(out["request_group_id"]) == {"31518", "32167", "32169", "32172"}

    def test_remarks_on_approved_lines_do_not_leak_into_reasons(self, sample):
        out = sample[1]
        approved_with_remark = out[(out["outcome"] == "approved_full") & out["remarks_kind"].eq("generic_not_justified")]
        assert len(approved_with_remark) == 4
        assert (approved_with_remark["reason_source"] == "none").all()

    def test_reason_text_for_rejected_lines(self, sample):
        out = sample[1]
        r = out[out["target_reject"]].set_index("service_name_canonical")
        assert r.loc["SGPT ALTI", "reason_text"] == "not justified"
        assert r.loc["NOVALAC NOVABEAN ANTI CONST POWDER 0 IY 400G X 1", "reason_text"].startswith("No indication for requested services.")
        assert (r["reason_source"] == "remarks").all()

    def test_thousands_separator_amount(self, sample):
        out = sample[1]
        assert out.loc[out["service_code"] == "FMENDE0004", "request_amount"].iloc[0] == pytest.approx(1354.97)

    def test_whitespace_normalization(self, sample):
        out = sample[1]
        assert set(out["service_category"]) == {"OTHER PROCEDURES", "INVESTIGATIONS", "PHARMACY"}

    def test_grades_parse_to_expected_values(self, sample):
        out = sample[1]
        got = out.groupby("grade_text")[["grade_class", "copay_pct", "cap_sar"]].first()
        assert got.loc["CLASS B - 10% - 100", "copay_pct"] == 10 and got.loc["CLASS B - 10% - 100", "grade_class"] == "B"
        assert got.loc["CLASS A (20% - 100)", "grade_class"] == "A"
        assert got.loc["20% UP TO 100 SAR", "cap_sar"] == 100

    def test_rbs_is_a_duplicate_by_name_but_not_by_code(self, sample):
        out = sample[1]
        assert out.loc[out["dup_service_in_request"], "service_code"].tolist() == ["FMPDT00001", "FMLAB-2040"]
        assert not out["dup_code_in_request"].any()

    def test_clinical_fields_are_empty_in_the_sample(self, sample):
        out = sample[1]
        assert not out[["has_icd", "has_text", "has_age"]].any().any()

    def test_timing_features(self, sample):
        out = sample[1]
        nov = out[out["service_code"] == "P09NOVAL7WC"].iloc[0]
        assert nov["visit_to_request_hours"] == pytest.approx(90.17, abs=0.01)  # visit 4/10, request 4/14
        first = out[out["service_code"] == "FMPDT00001"].iloc[0]
        assert first["post_decision_minutes"] == pytest.approx(9.8, abs=0.05)

    def test_truncated_row_is_unknown_with_no_target(self, sample):
        out = sample[1]
        row = out[out["service_code"] == "FMLAB-6024"].iloc[0]
        assert row["outcome"] == "unknown" and not row["target_reject"]
        assert np.isnan(row["request_amount"])

    def test_no_conflicts_in_sample(self, sample):
        assert not sample[1]["status_amount_conflict"].any()

    def test_date_order_is_detected_not_assumed(self, sample):
        info = sample[2]["date_order"]
        assert info["used"] == "MDY" and info["assumed"] is False

    def test_leaky_columns_all_exist_or_are_known_raw(self, sample):
        out = sample[1]
        derived_present = [c for c in cp.LEAKY_DERIVED_COLUMNS if c in out.columns]
        assert "status" in derived_present and "target_reject" in derived_present
        assert set(cp.LEAKY_DERIVED_COLUMNS) <= set(out.columns), set(cp.LEAKY_DERIVED_COLUMNS) - set(out.columns)


# --------------------------------------------------------------------------------------
# saving the cleaned frame
# --------------------------------------------------------------------------------------
class TestSaveClean:
    def test_csv_roundtrip(self, sample, tmp_path):
        out_path = cp.save_clean(sample[1], str(tmp_path / "c.csv"))
        assert out_path.endswith("c.csv") and len(pd.read_csv(out_path)) == 18

    def test_parquet_roundtrip_when_engine_available(self, sample, tmp_path):
        pytest.importorskip("pyarrow")
        out_path = cp.save_clean(sample[1], str(tmp_path / "c.parquet"))
        assert out_path.endswith(".parquet")
        back = pd.read_parquet(out_path)
        assert len(back) == 18 and back["outcome"].value_counts()["rejected"] == 3

    def test_parquet_falls_back_to_csv_without_engine(self, sample, tmp_path, monkeypatch):
        def no_engine(self, *a, **k):
            raise ImportError("no parquet engine")
        monkeypatch.setattr(pd.DataFrame, "to_parquet", no_engine)
        out_path = cp.save_clean(sample[1], str(tmp_path / "c.parquet"))
        assert out_path.endswith("c.csv") and Path(out_path).exists()
        assert not (tmp_path / "c.parquet").exists()


# --------------------------------------------------------------------------------------
# other cleaning rules
# --------------------------------------------------------------------------------------
class TestOtherRules:
    def test_non_insurance_flag(self):
        out, _ = clean([{"ServiceName": "GENERAL EXPENSE"}, {"CategoryName": "General Expense - internal"}, {}])
        assert list(out["is_non_insurance"]) == [True, True, False]

    def test_age_out_of_range_is_nulled_and_counted(self):
        out, issues = clean([{"Age": "34"}, {"Age": "250"}, {"Age": "-3"}, {"Age": "abc"}, {"Age": ""}])
        assert list(out["has_age"]) == [True, False, False, False, False]
        # '250' parses but is out of range; '-3' (minus sign) and 'abc' are never guessed
        assert issues["age_out_of_range"] == 1 and issues["unparseable"]["Age"] == 2

    def test_clinical_flags(self):
        out, _ = clean([{"ICDCODE": "E11.9", "ChiefComplains": "  fever  ", "Age": "5"}, {}])
        assert list(out["has_icd"]) == [True, False] and list(out["has_text"]) == [True, False]
        assert out["chief_complains"].iloc[0] == "fever" and out["chief_len"].iloc[0] == 5

    def test_unparseable_numbers_are_counted(self):
        _, issues = clean([{"RequestAmount": "abc"}, {"ApprovedAmount": "x,y"}])
        assert issues["unparseable"]["RequestAmount"] == 1 and issues["unparseable"]["ApprovedAmount"] == 1

    def test_negative_visit_to_request_lag(self):
        out, _ = clean([{"VisitDateTime": "4/14/2025 11:00:00 AM", "ServiceDate": "4/14/2025 10:00:00 AM"}])
        assert out["visit_to_request_hours"].iloc[0] == pytest.approx(-1.0)

    def test_index_alignment_with_non_default_index(self):
        raw = make_raw([{"ServiceName": "A"}, {"ServiceName": "B"}])
        raw.index = [10, 20]
        out, _ = cp.clean_claims(raw)
        assert list(out.index) == [10, 20] and list(out["service_name"]) == ["A", "B"]


# --------------------------------------------------------------------------------------
# round 2: grade shapes, payer types, stale text, defect months and the time split
# --------------------------------------------------------------------------------------
class TestGradeShapes:
    @pytest.mark.parametrize("text,cls,copay", [
        ("NIL", None, 0.0), ("NILL", None, 0.0), ("S.A MED.PLAN- NIL", None, 0.0),
        ("A", "A", np.nan), ("SECOND CLASS", "SECOND", np.nan), ("CLASS A", "A", np.nan),
        ("CLASS VIP", "VIP", np.nan), ("20 % UP TO 100 SAR", None, 20.0),
        ("NIL 20% UP TO 100", None, 20.0),          # an explicit percent wins over NIL
    ])
    def test_new_shapes(self, text, cls, copay):
        g = cp.parse_grade(text)
        assert g["grade_class"] == cls and g["grade_parsed"] is True
        assert (np.isnan(g["copay_pct"]) and np.isnan(copay)) or g["copay_pct"] == copay

    def test_words_that_only_contain_nil_are_not_nil(self):
        assert cp.parse_grade("NILE PLAN")["grade_parsed"] is False

    def test_grade_key_is_canonical_across_spellings(self):
        keys = {cp.grade_key(cp.parse_grade(t)) for t in ("CLASS A (20% - 100)", "CLASS A - 20% - 100", "class a 20% up to 100 sar")}
        assert keys == {"A|20|100"}
        assert cp.grade_key(cp.parse_grade("NIL")) == "-|0|-"
        assert cp.grade_key(cp.parse_grade("")) == "-|-|-"

    def test_clean_adds_grade_key_and_nil_copay(self):
        out, issues = clean([{"Grade": "NILL"}, {"Grade": "???"}])
        assert list(out["copay_pct"].fillna(-1)) == [0.0, -1.0]
        assert out["grade_key"].tolist() == ["-|0|-", "-|-|-"]
        assert issues["unparseable"]["Grade"] == 1


class TestPayerTypes:
    @pytest.mark.parametrize("category,canonical,kind", [
        ("AXA COOPERATIVE INSURANCE COMPANY", "AXA", "commercial"),
        ("GULF INSURANCE GROUP - NCCI", "GULF INSURANCE GROUP", "commercial"),
        ("SAUDI NEXTCARE", "SAUDI NEXTCARE", "commercial"),
        ("MOH", "MOH", "government"),
        ("GENERAL ORGANIZATION FOR SOCIAL INSURANCE", "GOSI", "government"),
        ("DIRECT ACCOUNTS CATEGORY", "DIRECT ACCOUNT", "internal"),
        ("DIRECT", "DIRECT ACCOUNT", "internal"),
        ("GENERAL EXPENSE ACCOUNT", "EXPENSE ACCOUNT", "internal"),
        ("EXPENSES CATEGORY", "EXPENSE ACCOUNT", "internal"),
        ("CHARITY", "CHARITY", "internal"),
        ("RED CRESENT", "RED CRESCENT / EMERGENCY", "internal"),
        ("EMERGENCY AND RED CRESCENT FOR UNKNOWN AND INELIGIBLE PATIENTS", "RED CRESCENT / EMERGENCY", "internal"),
        ("PRINCE CATEGORY-2", "PRINCE CATEGORY", "internal"),
        ("SOME NEW INSURER - NCCI", "SOME NEW INSURER", "commercial"),
        ("NCCI - SGH STAFF POLICY", "TAWUNIYA", "commercial"),  # Tawuniya's former name: one payer
        ("NCCI", "TAWUNIYA", "commercial"),
    ])
    def test_rules(self, category, canonical, kind):
        assert cp.normalize_payer(category) == canonical
        assert cp.payer_type(canonical) == kind

    def test_direct_rule_does_not_swallow_other_names(self):
        assert cp.normalize_payer("DIRECTORS CLUB INSURANCE") != "DIRECT ACCOUNT"

    def test_internal_payers_are_excluded_from_training(self):
        out, _ = clean([{"CategoryName": "CHARITY"}, {"CategoryName": "TAWUNIYA - X"}])
        assert out["exclude_reason"].tolist() == ["internal_payer", ""]
        assert out["payer_type"].tolist() == ["internal", "commercial"]

    def test_non_insurance_wins_over_internal_in_the_reason(self):
        out, _ = clean([{"CategoryName": "GENERAL EXPENSE ACCOUNT"}])
        assert out["exclude_reason"].iloc[0] == "non_insurance"


class TestStaleText:
    @pytest.mark.parametrize("text,expected", [
        ("Service is not clinically indicated based on good clinical practice, without additional supporting data", True),
        ("Submitted Clinical signs/symptom does not support the requested service at this stage of illness.", True),
        ("Service/supply may be appropriate, but too frequent", True),
        ("This is a Conditional Approval, Kindly ensure that the services provided are within scope", False),
        ("All listed services are approved.", False),
        ("", False),
    ])
    def test_wording_detector(self, text, expected):
        assert cp.has_rejection_wording(text) is expected

    def test_classes_are_separate_and_both_excluded(self):
        out, _ = clean([
            {"rejection_reason": "MN-1-1; MN-1-1 - Service is not clinically justified"},   # code on an approved line
            {"rejection_reason": "Service is not clinically indicated based on good clinical practice"},
            {"rejection_reason": "APPROVED SUBJECT TO POLICY, CONTRACTS, CONDITIONS, LIMITS."},
            {"rejection_reason": "Service is not clinically indicated", "LastStatus": "REJECTED",
             "ApprovedAmount": "0", "ApprovedQuantity": "0"},
        ])
        assert out["stale_denial"].tolist() == [True, False, False, False]
        assert out["stale_text"].tolist() == [False, True, False, False]
        assert out["exclude_reason"].tolist() == ["stale_denial", "stale_text", "", ""]

    def test_stale_text_is_listed_as_leaky(self):
        assert "stale_text" in cp.LEAKY_COLUMNS


def _month_rows(month: int, n: int, with_icd: bool, year: int = 2025) -> list[dict]:
    stamp = f"{month}/10/{year} 10:00:00 AM"
    return [{"VisitDateTime": stamp, "ServiceDate": stamp, "LastApprovalDateTime": stamp,
             "ICDCODE": "E11.9" if with_icd else "", "ChiefComplains": "PAIN" if with_icd else "",
             "Age": "40 Years" if with_icd else "", "SubRequest": f"{month}{i}-INV"} for i in range(n)]


class TestTimeSplit:
    @pytest.fixture()
    def framed(self):
        rows = []
        for m in range(1, 7):                       # six healthy months
            rows += _month_rows(m, 400, True)
        rows += _month_rows(7, 400, False)          # defect month with enough lines
        rows += _month_rows(8, 20, False)           # tiny partial month at the edge
        out, issues = clean(rows)
        out["m"] = out["event_month"]
        return out, issues

    def test_split_assignment(self, framed):
        out, issues = framed
        by_month = out.groupby("m")["split"].first().to_dict()
        assert [by_month[f"2025-0{m}"] for m in range(1, 7)] == ["train"] * 3 + ["valid"] * 3
        assert by_month["2025-07"] == "test_no_clinical"
        assert by_month["2025-08"] == "dropped"
        assert issues["split_months"]["valid"] == ["2025-04", "2025-05", "2025-06"]

    def test_defect_month_is_flagged_and_clinical_columns_masked(self, framed):
        out, issues = framed
        assert issues["icd_defect_months"] == ["2025-07", "2025-08"] or "2025-07" in issues["icd_defect_months"]
        july = out[out["m"] == "2025-07"]
        assert july["clinical_defect"].all()
        assert july[["icd_primary", "icd_category", "age", "chief_complains", "chief_len"]].isna().all().all()
        healthy = out[out["m"] == "2025-01"]
        assert not healthy["clinical_defect"].any() and healthy["icd_primary"].notna().all()

    def test_has_flags_keep_what_was_observed(self):
        rows = [r for m in range(1, 7) for r in _month_rows(m, 400, True)] + _month_rows(7, 400, False)
        rows[-1].update({"ICDCODE": "E11.9"})       # one stray ICD in the defect month
        out, _ = clean(rows)
        last = out.iloc[-1]
        assert bool(last["has_icd"]) and bool(last["clinical_defect"]) and pd.isna(last["icd_primary"])

    def test_assign_time_split_edge_cases(self):
        empty = cp.assign_time_split(pd.Series([], dtype=object), pd.Series([], dtype=bool))
        assert empty[1] == {}
        month = pd.Series(["2025-01"] * 50 + [None] * 5, dtype=object)
        split, names = cp.assign_time_split(month, pd.Series(False, index=month.index), valid_months=3)
        assert split.iloc[0] == "valid" and split.iloc[-1] == "dropped"     # undated rows are dropped
        assert names["train"] == []
        split, _ = cp.assign_time_split(month, pd.Series(False, index=month.index), valid_months=0)
        assert split.iloc[0] == "train"


class TestIcdCategoriesAndHistoryCodes:
    def test_every_code_contributes_a_distinct_category(self):
        assert cp.parse_icd("E11.9, I10;E11.2 J18.9")["icd_categories"] == "E11|I10|J18"
        assert cp.parse_icd("")["icd_categories"] is None
        assert cp.parse_icd("garbage!")["icd_categories"] is None  # not a category-shaped token

    def test_primary_category_is_unchanged(self):
        assert cp.parse_icd("E11.9, I10")["icd_category"] == "E11"

    def test_history_codes_checked_against_nphies(self):
        for code in ("AD-2-4", "CV-3-2", "CV-1-8", "CV-4-8", "CV-1-9", "CV-3-1", "CV-3-3", "CV-3-4", "CV-1-6", "CV-1-7"):
            assert code in cp.HISTORY_DEPENDENT_CODES
            assert cp.reason_group([code, "MN-1-1"]) == "history_dependent"
        assert cp.reason_group(["MN-1-1"]) == "medical_necessity"
        assert cp.reason_group(["CV-2-1"]) == "coverage_billing_admin"

    def test_clinical_columns_are_nan_in_defect_months(self, clean_synth):
        defect = clean_synth["clinical_defect"]
        assert defect.any()
        for col in cp.CLINICAL_MODEL_COLUMNS:
            assert clean_synth.loc[defect, col].isna().all()
        assert clean_synth.loc[~defect & clean_synth["has_icd"], "icd_categories"].notna().all()


def test_two_digit_year_dates_are_parsed():
    from rcm.data.claims_parser import parse_datetime_series

    out = parse_datetime_series(pd.Series(["04/13/25 02:10 PM", "4/1/2025 12:27:04 AM", "04/09/25", "13/13/25 1:00 PM", ""]))
    assert out.iloc[0] == pd.Timestamp("2025-04-13 14:10") and out.iloc[1] == pd.Timestamp("2025-04-01 00:27:04")
    assert out.iloc[2] == pd.Timestamp("2025-04-09") and out.iloc[3:].isna().all()
