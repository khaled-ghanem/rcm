from pathlib import Path

import pandas as pd
import pytest

import rcm.data.claims_parser as cp
import rcm.data.eda_claims as eda
from synth import SECRET_TEXT, write_synthetic_csv

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sample_claims.csv"


@pytest.fixture(scope="module")
def synth_csv(tmp_path_factory):
    path = tmp_path_factory.mktemp("synth") / "synth.csv"
    write_synthetic_csv(str(path), n_requests=1500, seed=1)
    return str(path)


@pytest.fixture(scope="module")
def synth(synth_csv):
    return cp.load_claims(synth_csv)


@pytest.fixture(scope="module")
def synth_report(synth):
    df, issues = synth
    return eda.build_report(df, issues, eda.Options())


def summary_value(report: str, label: str) -> str:
    for line in report.splitlines():
        if line.startswith(f"- **{label}"):
            return line.split(":**", 1)[1].strip()
    raise AssertionError(f"summary line not found: {label}")


# --------------------------------------------------------------------------------------
# privacy
# --------------------------------------------------------------------------------------
class TestPrivacy:
    def test_no_identifiers_or_clinical_text_in_report(self, synth, synth_report):
        df, _ = synth
        assert SECRET_TEXT not in synth_report
        company_name = df["company_name"].iloc[0]
        policy_id = df["company_policy_id"].iloc[0]
        assert company_name not in synth_report
        assert str(policy_id) not in synth_report
        assert "COMPANY 1 " not in synth_report

    def test_rare_remark_strings_are_not_printed(self, synth_report):
        # SECRETREMARK <request>-<line> strings are unique per line, so each appears once
        assert "SECRETREMARK" not in synth_report

    def test_frequent_generic_remark_is_printed(self, synth_report):
        assert "not justified" in synth_report

    def test_remark_printing_can_be_switched_off(self, synth):
        df, issues = synth
        report = eda.build_report(df, issues, eda.Options(top_remarks=0, remark_min_count=1))
        assert "Most frequent reason strings" not in report
        assert "not justified" not in report.split("## 4.")[0].split("Where the reason")[1]

    def test_small_groups_are_merged_not_listed(self):
        rows = [{"CategoryName": "BIGPAYER - X", "ServiceName": f"S{i}"} for i in range(30)]
        rows += [{"CategoryName": "RAREPAYER - X", "ServiceName": "R"} for _ in range(3)]
        raw = _raw(rows)
        df, issues = cp.clean_claims(raw)
        report = eda.build_report(df, issues, eda.Options(min_cell=10))
        assert "RAREPAYER" not in report
        assert "(other: groups under 10 rows)" in report
        assert "BIGPAYER" in report

    def test_hidden_cells_use_marker(self):
        assert eda._count_cell(3, 10) == "<10"
        assert eda._count_cell(10, 10) == "10"
        assert eda._count_cell(0, 10) == "0"
        assert eda._rate_cell(1, 5, 10) == "-"

    def test_leakage_warning_is_present(self, synth_report):
        assert "never use as features" in synth_report


def _raw(rows):
    base = {c: "" for c in cp.RAW_COLUMNS}
    base.update({
        "VisitDateTime": "4/14/2025 10:34:16 AM", "ServiceDate": "4/14/2025 10:36:01 AM",
        "LastApprovalDateTime": "4/14/2025 10:46:01 AM", "CategoryName": "PAYER - X",
        "Grade": "20% UP TO 100", "ServiceCategory": "Investigations", "SubRequest": "1-INV",
        "ServiceCode": "S1", "ServiceName": "S", "RequestQuantity": "1", "RequestAmount": "100",
        "ApprovedQuantity": "1", "ApprovedAmount": "100", "LastStatus": "APPROVED",
    })
    return pd.DataFrame([{**base, **r} for r in rows])


# --------------------------------------------------------------------------------------
# correctness of the numbers (computed independently from the generated data)
# --------------------------------------------------------------------------------------
class TestNumbers:
    def test_line_and_group_counts(self, synth, synth_report):
        df, _ = synth
        assert summary_value(synth_report, "Service lines") == f"{len(df):,}"
        assert summary_value(synth_report, "Request groups") == f"{df['request_group_id'].nunique():,}"

    def test_outcome_mix_matches_direct_counts(self, synth, synth_report):
        df, _ = synth
        mix = summary_value(synth_report, "Outcome mix")
        for outcome in ("approved_full", "approved_partial", "rejected"):
            share = (df["outcome"] == outcome).mean()
            assert f"{outcome} {100 * share:.1f}%" in mix

    def test_clinical_fill_rates(self, synth, synth_report):
        df, _ = synth
        got = summary_value(synth_report, "Has ICD / chief complaint text / age")
        expected = " / ".join(f"{100 * df[c].mean():.1f}%" for c in ("has_icd", "has_text", "has_age"))
        assert got == expected

    def test_clinical_rows_are_rejected_less_often_in_synthetic_data(self, synth):
        df, _ = synth
        valid = df[df["outcome"] != "unknown"]
        assert valid.loc[valid["has_icd"], "target_reject"].mean() < valid.loc[~valid["has_icd"], "target_reject"].mean()

    def test_cut_lines_all_have_a_reason_in_synthetic_data(self, synth, synth_report):
        df, _ = synth
        cut = df[df["outcome"].isin(["rejected", "approved_partial"])]
        assert summary_value(synth_report, "Cut lines with a usable reason text") == f"{100 * (cut['reason_source'] != 'none').mean():.1f}%"

    def test_chi_code_share_matches_partial_share(self, synth):
        df, _ = synth
        cut = df[df["outcome"].isin(["rejected", "approved_partial"])]
        assert set(cut.loc[cut["chi_code"].notna(), "outcome"]) == {"approved_partial"}

    def test_fast_path_share(self, synth, synth_report):
        df, _ = synth
        t = df["post_decision_minutes"].dropna()
        expected = (t.between(0, 15)).sum() / len(t)
        assert summary_value(synth_report, "Decided within 15 min") == f"{100 * expected:.1f}%"

    def test_rejection_rate_table_matches_pandas(self, synth):
        df, _ = synth
        opts = eda.Options(min_cell=1)
        table, _ = eda.rate_table(df, "payer_head", opts, "payer")
        valid = df[df["outcome"] != "unknown"]
        expected = valid.groupby("payer_head")["target_reject"].mean()
        for _, row in table.iterrows():
            assert row["reject"] == f"{100 * expected[row['payer']]:.1f}%"

    def test_cut_amount_is_amount_weighted(self):
        rows = [{"ServiceName": "A", "RequestAmount": "900", "ApprovedAmount": "900"},
                {"ServiceName": "B", "RequestAmount": "100", "ApprovedAmount": "0", "ApprovedQuantity": "0", "LastStatus": "REJECTED"}]
        df, _ = cp.clean_claims(_raw(rows))
        table, _ = eda.rate_table(df, "payer_head", eda.Options(min_cell=1), "payer")
        assert table["reject"].iloc[0] == "50.0%" and table["cut amount"].iloc[0] == "10.0%"

    def test_duplicate_summary_counts_name_only_duplicates(self):
        rows = [{"SubRequest": "1-OTH", "ServiceCode": "A", "ServiceName": "RBS"},
                {"SubRequest": "1-INV", "ServiceCode": "B", "ServiceName": "RANDOM BLOOD SUGAR(RBS)"},
                {"SubRequest": "2-INV", "ServiceCode": "C", "ServiceName": "OTHER"},
                {"SubRequest": "2-INV", "ServiceCode": "D", "ServiceName": "ANOTHER"}]
        df, issues = cp.clean_claims(_raw(rows))
        report = eda.build_report(df, issues, eda.Options(min_cell=1))
        assert "50.0% (50.0% would be missed by a ServiceCode-only rule)" in summary_value(
            report, "Lines in duplicate-service sets")

    def test_mixed_outcome_group_share(self):
        rows = [{"SubRequest": "1-INV"}, {"SubRequest": "1-INV", "LastStatus": "REJECTED", "ApprovedAmount": "0", "ApprovedQuantity": "0"},
                {"SubRequest": "2-INV"}, {"SubRequest": "2-INV"}]
        df, issues = cp.clean_claims(_raw(rows))
        report = eda.build_report(df, issues, eda.Options(min_cell=1))
        assert summary_value(report, "Request groups with mixed outcomes") == "50.0%"

    def test_request_group_with_two_visit_times_is_detected(self):
        rows = [{"SubRequest": "1-INV"}, {"SubRequest": "1-INV", "VisitDateTime": "4/10/2025 10:34:16 AM"}]
        df, issues = cp.clean_claims(_raw(rows))
        report = eda.build_report(df, issues, eda.Options(min_cell=1))
        assert summary_value(report, "Request groups with more than one VisitDateTime") == "100.0%"

    def test_month_table_is_chronological(self, synth_report):
        after_title = synth_report.split("**By month of request")[1].split("**", 1)[1]
        block = after_title.split("**", 1)[0]
        months = [line.split("|")[1].strip() for line in block.splitlines() if line.startswith("| 2025")]
        assert months == sorted(months) and len(months) >= 3

    def test_pharmacy_quantity_buckets_present(self, synth_report):
        assert "Pharmacy requested quantity vs missing clinical fields" in synth_report
        assert "12+" in synth_report


# --------------------------------------------------------------------------------------
# edge cases: the report must not crash on odd inputs
# --------------------------------------------------------------------------------------
class TestEdgeCases:
    def run(self, rows, **opts):
        df, issues = cp.clean_claims(_raw(rows))
        return eda.build_report(df, issues, eda.Options(**{"min_cell": 1, **opts}))

    def test_single_row(self):
        report = self.run([{}])
        assert "# Claims EDA report" in report and summary_value(report, "Service lines") == "1"

    def test_all_outcomes_unknown(self):
        report = self.run([{"LastStatus": "", "ApprovedAmount": "", "RequestAmount": ""} for _ in range(3)])
        assert "unknown 100.0%" in summary_value(report, "Outcome mix")

    def test_no_subrequest_parses(self):
        report = self.run([{"SubRequest": "garbage"}, {"SubRequest": ""}])
        assert "Request groups (SubRequest prefix):** 0" in report

    def test_no_dates_at_all(self):
        report = self.run([{"VisitDateTime": "", "ServiceDate": "", "LastApprovalDateTime": ""}])
        assert "## 4. Decision timing" in report

    def test_all_rows_rejected(self):
        report = self.run([{"LastStatus": "REJECTED", "ApprovedAmount": "0", "ApprovedQuantity": "0"} for _ in range(4)])
        assert "rejected 100.0%" in summary_value(report, "Outcome mix")

    def test_all_rows_in_one_group_size(self):
        report = self.run([{"SubRequest": "1-INV"}] * 5)
        assert "Groups: 1" in report

    def test_unicode_in_text_columns(self):
        report = self.run([{"ChiefComplains": "ألم في الصدر", "ServiceName": "فحص دم", "DoctorDepartmentName": "باطنة"}])
        assert "ألم في الصدر" not in report

    def test_markdown_pipe_in_value_is_escaped(self):
        assert eda.md_table(pd.DataFrame({"a": ["x|y"]})).splitlines()[2] == "| x\\|y |"

    def test_empty_table_renders_placeholder(self):
        t, _ = eda.rate_table(cp.clean_claims(_raw([{"LastStatus": "", "ApprovedAmount": ""}]))[0],
                              "payer_head", eda.Options(), "payer")
        assert len(t) == 0

    def test_report_is_deterministic(self, synth):
        df, issues = synth
        assert eda.build_report(df, issues, eda.Options()) == eda.build_report(df, issues, eda.Options())

    def test_top_n_truncation_note(self):
        rows = [{"ServiceName": f"S{i}"} for i in range(30)]
        df, _ = cp.clean_claims(_raw(rows))
        t, note = eda.rate_table(df, "service_name_canonical", eda.Options(min_cell=1), "s", top_n=5)
        assert len(t) == 5 and "top 5 of 30" in note


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------
class TestCli:
    def test_main_writes_report_file(self, tmp_path, capsys):
        out = tmp_path / "r.md"
        code = eda.main(["--input", str(FIXTURE), "--output", str(out), "--min-cell", "1"])
        assert code == 0
        text = out.read_text(encoding="utf-8")
        assert text.startswith("# Claims EDA report") and "## Summary" in text
        assert "# Claims EDA report" in capsys.readouterr().out

    def test_main_with_nrows_and_date_order(self, tmp_path):
        out = tmp_path / "r.md"
        assert eda.main(["--input", str(FIXTURE), "--output", str(out), "--nrows", "5", "--date-order", "MDY"]) == 0
        assert summary_value(out.read_text(encoding="utf-8"), "Service lines") == "5"

    def test_main_save_clean_csv(self, tmp_path):
        clean_path = tmp_path / "clean.csv"
        eda.main(["--input", str(FIXTURE), "--save-clean", str(clean_path), "--output", str(tmp_path / "r.md")])
        saved = pd.read_csv(clean_path)
        assert len(saved) == 18 and "outcome" in saved.columns

    def test_main_missing_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            eda.main(["--input", str(tmp_path / "nope.csv")])

    def test_main_bad_schema_raises_parse_error(self, tmp_path):
        p = tmp_path / "bad.csv"
        p.write_text("a,b\n1,2\n")
        with pytest.raises(cp.ClaimsParseError):
            eda.main(["--input", str(p)])

    def test_encoding_option_reads_cp1256(self, tmp_path):
        row = ["" for _ in cp.RAW_COLUMNS]
        row[cp.RAW_COLUMNS.index("ChiefComplains")] = "ألم"
        p = tmp_path / "ar.csv"
        p.write_bytes((",".join(cp.RAW_COLUMNS) + "\n" + ",".join(row) + "\n").encode("cp1256"))
        df, _ = cp.load_claims(str(p), encoding="cp1256")
        assert df["chief_complains"].iloc[0] == "ألم"


# --------------------------------------------------------------------------------------
# sections added after the first real report
# --------------------------------------------------------------------------------------
class TestNewSections:
    def test_all_sections_present(self, synth_report):
        for title in ("## 8. Duplicate", "## 9. Data quality", "## 10. Monthly", "## 11. Normalization"):
            assert title in synth_report

    def test_rajhi_variants_unified_in_one_payer(self, synth):
        df, _ = synth
        rajhi = df[df["payer_head"].str.contains("RAJHI")]
        assert rajhi["payer_head"].nunique() == 2          # old and renamed spelling both in the synthetic data
        assert rajhi["payer"].nunique() == 1
        assert rajhi["payer"].iloc[0] == "AL RAJHI"

    def test_normalization_table_reports_two_variants(self, synth_report):
        section = synth_report.split("## 11.")[1]
        row = next(line for line in section.splitlines() if line.startswith("| AL RAJHI |"))
        assert row.split("|")[3].strip() == "2"

    def test_monthly_table_shows_icd_drop_for_renamed_payer(self, synth):
        df, _ = synth
        late = df[(df["payer"] == "AL RAJHI") & (df["event_month"] >= "2025-09")]
        early = df[(df["payer"] == "AL RAJHI") & (df["event_month"] < "2025-09")]
        assert late["has_icd"].sum() == 0 and early["has_icd"].sum() > 0

    def test_monthly_rows_are_sorted_and_counts_add_up(self, synth, synth_report):
        df, _ = synth
        section = synth_report.split("## 10.")[1].split("## 11.")[0]
        rows = [line.split("|") for line in section.splitlines() if line.startswith("| 20")]
        months = [r[1].strip() for r in rows]
        assert months == sorted(months)
        assert sum(int(r[2].replace(",", "")) for r in rows) == df["event_month"].notna().sum()

    def test_age_shapes_listed_without_values(self, synth_report):
        section = synth_report.split("Age value shapes")[1].split("**Grade value shapes")[0]
        assert "9 YEARS" in section and "9 MONTHS" in section

    def test_duplicates_use_request_key(self):
        rows = [{"SubRequest": "1-INV", "ServiceCode": "A", "ServiceName": "RBS"},
                {"SubRequest": "1-INV", "ServiceCode": "B", "ServiceName": "RANDOM BLOOD SUGAR(RBS)"},
                {"SubRequest": "1-INV", "ServiceCode": "A", "ServiceName": "RBS", "VisitDateTime": "5/1/2025 9:00:00 AM"}]
        df, issues = cp.clean_claims(_raw(rows))
        # the third line is another visit that reuses the prefix, so it is not a duplicate of the first two
        assert df["dup_service_in_request"].tolist() == [True, True, False]
        assert "## 8. Duplicate" in eda.build_report(df, issues, eda.Options(min_cell=1))

    def test_stale_denials_are_flagged_and_excluded(self, synth):
        df, _ = synth
        stale = df[df["stale_denial"]]
        assert len(stale) > 0
        assert (stale["outcome"] == "approved_full").all()
        assert not stale["train_eligible"].any()
        assert stale["exclude_reason"].isin(["stale_denial", "internal_payer", "non_insurance"]).all()
        assert (stale.loc[stale["payer_type"] != "internal", "exclude_reason"] == "stale_denial").all()

    def test_report_runs_on_tiny_and_unknown_only_data(self):
        df, issues = cp.clean_claims(_raw([{"LastStatus": "", "ApprovedAmount": "", "ApprovedQuantity": ""}]))
        report = eda.build_report(df, issues, eda.Options())
        assert "## 11. Normalization" in report


class TestRoundTwoSections:
    def test_stale_denial_codes_are_listed(self, synth_report):
        block = synth_report.split("Codes found on stale denials (top 10)**")[1].split("**")[0]
        assert "MN-1-1" in block

    def test_stale_text_block_and_counts(self, synth, synth_report):
        df, _ = synth
        assert df["stale_text"].sum() > 0
        assert not df.loc[df["stale_text"], "train_eligible"].any()
        assert "**Stale text**" in synth_report and "stale text (no code)" in synth_report
        assert "Approved lines whose rejection_reason reads like a rejection" in synth_report

    def test_split_months_and_summary(self, synth, synth_report):
        df, issues = synth
        assert issues["split_months"]["test_no_clinical"] == ["2025-11"]
        assert set(df.loc[df["split"] == "test_no_clinical", "event_month"]) == {"2025-11"}
        value = summary_value(synth_report, "Time split (lines)")
        assert f"test_no_clinical {len(df[df['split'] == 'test_no_clinical']):,}" in value
        assert "Outcome by time split" in synth_report

    def test_defect_month_clinical_columns_masked(self, synth):
        df, _ = synth
        defect = df[df["clinical_defect"]]
        assert len(defect) > 0
        assert defect[["icd_primary", "age", "chief_complains"]].isna().all().all()

    def test_internal_payers_and_types(self, synth, synth_report):
        df, _ = synth
        assert set(df["payer_type"]) == {"commercial", "government", "internal"}
        assert (df.loc[df["payer_type"] == "internal", "exclude_reason"] != "").all()
        assert "Payer type (internal accounts are excluded from training)" in synth_report

    def test_nil_grade_becomes_zero_copay(self, synth):
        df, _ = synth
        nil = df[df["grade_text"] == "NIL"]
        assert len(nil) > 0 and (nil["copay_pct"] == 0).all() and nil["grade_parsed"].all()

    def test_duplicate_position_table_and_service_lift(self, synth_report):
        assert "Outcome by position inside a duplicate set" in synth_report
        assert "Reject rate with and without an ICD" in synth_report
        assert "ICD fill by payer, healthy months only" in synth_report

    def test_no_internal_payer_name_leaks_below_min_cell(self):
        rows = [{"CategoryName": "BIG - X", "ServiceName": f"S{i}"} for i in range(30)]
        rows += [{"CategoryName": "CHARITY", "ServiceName": "R"} for _ in range(3)]
        df, issues = cp.clean_claims(_raw(rows))
        report = eda.build_report(df, issues, eda.Options(min_cell=10))
        assert "CHARITY" not in report
