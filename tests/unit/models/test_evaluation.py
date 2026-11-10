import numpy as np
import pandas as pd
import pytest

from rcm.models.evaluation import _slice_table, evaluate_partition, render_markdown, service_rate_baseline


def test_baseline_uses_prior_for_unseen_and_is_smoothed():
    fit = pd.DataFrame({"service_key": ["A"] * 100 + ["B"] * 100, "y_cut": [1] * 50 + [0] * 50 + [0] * 100})
    target = pd.DataFrame({"service_key": ["A", "B", "NEW"]})
    rate = service_rate_baseline(fit, target)
    assert rate.iloc[2] == 0.25 and rate.iloc[0] > 0.25 > rate.iloc[1]


def test_evaluate_partition_structure(predictor, partitions):
    res = evaluate_partition(predictor, partitions.valid, fit=partitions.fit, n_boot=20)
    assert res["n"] == len(partitions.valid)
    for key in ("metrics", "pr_auc_ci", "calibration", "policy", "slices", "baseline_service_rate", "monthly_pr_auc"):
        assert key in res
    lo, hi = res["pr_auc_ci"]
    assert lo <= hi
    assert all(row["n"] >= 20 for row in res["slices"]["payer"])
    assert 0 <= res["alerted_share"] <= 1


def test_empty_partition():
    assert evaluate_partition(None, pd.DataFrame()) == {"n": 0}


def test_render_markdown(predictor, partitions):
    res = {"valid": evaluate_partition(predictor, partitions.valid, fit=partitions.fit, n_boot=10), "empty": {"n": 0}}
    text = render_markdown(res, "v1")
    assert "## valid" in text and "pr_auc" in text and "_empty partition_" in text


@pytest.mark.slow
def test_script_runs(synthetic_csv, tmp_path, monkeypatch):
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    monkeypatch.syspath_prepend(str(root))
    from ml.evaluate_holdout import main as evaluate_main
    from ml.train_final import main as train_main

    from rcm.data.clean_cli import main as clean_main

    clean = tmp_path / "c.parquet"
    clean_main(["--raw", str(synthetic_csv), "--out", str(clean)])
    params = tmp_path / "p.json"
    params.write_text('{"max_rounds": 30, "min_data_in_leaf": 30}')
    train_main(["--clean", str(clean), "--registry", str(tmp_path / "reg"), "--seeds", "1", "--params", str(params)])
    out = tmp_path / "report.md"
    assert evaluate_main(["--clean", str(clean), "--registry", str(tmp_path / "reg"), "--out", str(out), "--boot", "10"]) == 0
    assert out.exists() and out.with_suffix(".json").exists()
    assert np.isfinite(__import__("json").loads(out.with_suffix(".json").read_text())["valid"]["cut_rate"])


def test_partial_breakdown_separates_quantity_from_amount_cuts():
    import pandas as pd

    from rcm.models.evaluation import partial_cut_breakdown

    frame = pd.DataFrame({
        "y3": [1, 1, 1, 1, 0, 2],
        "qty_cut": [True, False, False, False, False, False],
        "approved_qty": [1.0, 2.0, 2.0, None, 2.0, 0.0],
        "request_qty": [2.0, 2.0, 2.0, 2.0, 2.0, 2.0],
        "service_category": ["PHARMACY", "PHARMACY", "PHARMACY", "PHARMACY", "PHARMACY", "PHARMACY"],
    })
    out = partial_cut_breakdown(frame)
    assert out["n_partial"] == 4
    assert out["share"] == {"amount_only": 0.5, "quantity_cut": 0.25, "unknown": 0.25}
    assert partial_cut_breakdown(frame.assign(y3=0)) == {"n_partial": 0}


def test_flag_diagnostics_compare_cut_rates(partitions):
    import numpy as np

    from rcm.models.evaluation import flag_diagnostics
    from rcm.models.reference import ReferenceProfile

    reference = ReferenceProfile.fit(partitions.fit)
    valid = partitions.valid.copy()
    assert flag_diagnostics(valid, reference, min_cell=10**9) == []
    valid.loc[valid.index[:60], "payer"] = "NEVER SEEN PAYER"
    rows = {r["check"]: r for r in flag_diagnostics(valid, reference, min_cell=20)}
    assert rows["novel_payer"]["n"] == 60 and rows["novel_any"]["n"] >= 60
    assert 0 <= rows["novel_payer"]["cut_rate_flagged"] <= 1 and not np.isnan(rows["novel_payer"]["cut_rate_unflagged"])


def test_report_includes_new_sections(predictor, partitions):
    from rcm.models.evaluation import evaluate_partition, render_markdown

    res = evaluate_partition(predictor, partitions.valid, fit=partitions.fit, n_boot=10)
    assert "flags" in res and "partial_breakdown" in res
    text = render_markdown({"valid": res}, "v")
    assert "Reference checks" in text


def _payer_frame():
    rng = np.random.default_rng(0)
    rows = []
    for payer, rate in (("HIGH", 0.30), ("LOW", 0.03)):
        y = (rng.uniform(size=2000) < rate).astype(int)
        p = np.clip(0.6 * y + rng.uniform(0, 0.4, 2000), 0, 1)  # same ranking quality for both payers
        rows.append(pd.DataFrame({"payer": payer, "y_cut": y, "p_cut": p, "alerted": p > 0.6}))
    return pd.concat(rows, ignore_index=True)


def test_slice_table_reports_base_rate_lift_and_alert_precision():
    table = _slice_table(_payer_frame(), "payer", 20).set_index("payer")
    assert table.loc["HIGH", "cut_rate"] > 5 * table.loc["LOW", "cut_rate"]
    assert table.loc["LOW", "lift"] > 1  # the rarer payer is not judged against the common one
    assert table.loc["HIGH", "lift"] == table.loc["HIGH", "pr_auc"] / table.loc["HIGH", "cut_rate"]
    assert table.loc["HIGH", "alerts"] == int((_payer_frame().query("payer == 'HIGH'")["p_cut"] > 0.6).sum())
    assert 0 <= table.loc["HIGH", "alert_precision"] <= 1


def test_slice_table_handles_no_alerts_and_zero_base_rate():
    frame = pd.DataFrame({"payer": ["A"] * 30, "y_cut": [0] * 30, "p_cut": np.linspace(0, 1, 30), "alerted": [False] * 30})
    row = _slice_table(frame, "payer", 20).iloc[0]
    assert np.isnan(row["lift"]) and row["alerts"] == 0 and np.isnan(row["alert_precision"])


def test_slice_table_without_alert_column_keeps_old_columns_plus_lift():
    frame = _payer_frame().drop(columns="alerted")
    assert list(_slice_table(frame, "payer", 20).columns) == ["payer", "n", "cut_rate", "mean_pred", "pr_auc", "lift"]


def test_slice_table_skips_small_slices():
    frame = _payer_frame().groupby("payer").head(10)
    assert _slice_table(frame, "payer", 20).empty
