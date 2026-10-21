

def test_read_clean_can_skip_columns(tmp_path):
    import pandas as pd

    from rcm.data.dataset import read_clean

    frame = pd.DataFrame({"a": [1], "chief_complains": ["x"]})
    for name, write in (("c.parquet", frame.to_parquet), ("c.csv", lambda p: frame.to_csv(p, index=False))):
        write(tmp_path / name)
        assert list(read_clean(str(tmp_path / name), drop=("chief_complains",)).columns) == ["a"]
        assert list(read_clean(str(tmp_path / name)).columns) == ["a", "chief_complains"]
