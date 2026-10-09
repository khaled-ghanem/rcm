from pathlib import Path

from rcm.data.clean_cli import main
from rcm.data.dataset import make_partitions, read_clean

FIXTURE = Path(__file__).parents[2] / "fixtures" / "sample_claims.csv"


def test_clean_cli_and_partitions(tmp_path):
    out = tmp_path / "clean.parquet"
    assert main(["--raw", str(FIXTURE), "--out", str(out)]) == 0
    assert (tmp_path / "service_code_map.json").exists()
    assert (tmp_path / "clean_issues.json").exists()
    clean = read_clean(str(out))
    assert len(clean) > 0


def test_clean_cli_missing_file(tmp_path):
    assert main(["--raw", str(tmp_path / "nope.csv"), "--out", str(tmp_path / "o.parquet")]) == 2


def test_partitions_are_disjoint_and_have_targets(partitions):
    parts = partitions
    indices = [set(p.index) for p in parts.as_dict().values()]
    for i, a in enumerate(indices):
        for b in indices[i + 1:]:
            assert not (a & b)
    assert {"y3", "y_cut", "y_rej"} <= set(parts.fit.columns)
    assert parts.calib["event_month"].min() > parts.fit["event_month"].max()


def test_partitions_need_two_train_months(clean_synth):
    import pytest

    from rcm.data.schema import SchemaError

    one_month = clean_synth.loc[clean_synth["event_month"] == "2025-01"]
    with pytest.raises(SchemaError):
        make_partitions(one_month)


def test_partitions_missing_columns(clean_synth):
    import pytest

    from rcm.data.schema import SchemaError

    with pytest.raises(SchemaError):
        make_partitions(clean_synth.drop(columns=["split"]))
