"""The Denial X-ray: Denial Insights' numbers on one printable page, aggregates only."""

import importlib.util
from pathlib import Path

import pandas as pd

from rcm.outcomes.intelligence import MIN_CELL, kpis
from rcm.outcomes.xray import build_xray, reason_codes, render_html, route_hint
from synth import write_synthetic_csv
from unit.outcomes.test_outcome_sections import lines


def frame():
    return pd.concat([
        lines(200, payer="BUPA", denied=60, group="documentation", amount=100.0, payer_ar="بوبا العربية"),
        lines(150, payer="TAWUNIYA", denied=20, group="medical_necessity", amount=300.0, start=1000, month="2026-02",
              chi_codes="MN-1-1"),
        lines(MIN_CELL - 1, payer="SMALL PAYER", denied=5, start=5000, payer_remark="PATIENT JOHN DOE SAID"),
    ], ignore_index=True)


def test_the_report_carries_insights_numbers_and_says_when_data_are_made_up():
    df = frame()
    x = build_xray(df, "answers.csv", "Demo Hospital", synthetic=True)
    assert x["kpis"] == kpis(df)
    page = render_html(x, "en")
    assert "Synthetic data" in page and "Demo Hospital" in page and "answers.csv" in page
    assert f"{x['kpis']['amount_denied']:,.0f}" in page
    arabic = render_html(x, "ar")
    assert 'dir="rtl"' in arabic and "بيانات اصطناعية" in arabic and "بوبا العربية" in arabic
    assert "Synthetic data" not in render_html(build_xray(df, "answers.csv"), "en")


def test_small_groups_and_line_level_text_never_reach_the_page():
    x = build_xray(frame(), "answers.csv")
    payers = [r["value"] for r in x["breakdowns"]["payer"]["rows"]]
    assert "SMALL PAYER" not in payers and x["breakdowns"]["payer"]["hidden"] == 1
    page = render_html(x, "en")
    assert "SMALL PAYER" not in page and "JOHN DOE" not in page and "SE-1-2 missing" not in page
    assert "1 groups under 20 lines are not shown" in page


def test_reason_codes_rank_money_and_name_the_usual_way_back():
    codes = reason_codes(frame())
    assert [c["code"] for c in codes] == ["SE-1-2", "MN-1-1"]  # 65 lines x 100 before 20 x 300: by money
    assert codes[0]["amount_denied"] == 6500.0 and codes[1]["amount_denied"] == 6000.0
    assert route_hint("BE-1-4", "en").startswith("Corrected resubmission")
    assert route_hint("MN-9-9", "ar") == "إعادة تقديم مع المبرر الطبي من الملف"  # by family when the code has none
    page = render_html(build_xray(frame(), "answers.csv"), "ar")
    assert "MN-1-1" in page and "إعادة تقديم مع المبرر الطبي من الملف" in page


def test_names_are_escaped():
    page = render_html(build_xray(lines(30, payer="<script>x</script>", denied=10), "a.csv"), "en")
    assert "<script>x" not in page and "&lt;script&gt;" in page


def test_the_command_reads_an_answers_file_end_to_end(tmp_path):
    raw = tmp_path / "answers.csv"
    write_synthetic_csv(str(raw), n_requests=400, seed=3)
    spec = importlib.util.spec_from_file_location("denial_xray", Path(__file__).parents[3] / "ml" / "denial_xray.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    out = tmp_path / "xray.html"
    assert cli.main(["--raw", str(raw), "--out", str(out), "--lang", "ar", "--synthetic"]) == 0
    page = out.read_text("utf-8")
    assert page.startswith("<!doctype html>") and "أشعة الرفض" in page and "<script" not in page
