import numpy as np
import pandas as pd

from rcm.features.blocks.text import MIN_DOCS, TextBlock
from rcm.features.pipeline import FeaturePipeline
from rcm.features.spec import DEFAULT_GROUPS, TEXT_COMPONENTS, names_of_kind


def frame(texts, defect=False):
    return pd.DataFrame({"chief_complains": texts, "clinical_defect": [defect] * len(texts)})


def corpus(n):
    words = ["fever cough", "حمى وسعال", "back pain", "ألم في الظهر", "headache nausea", "صداع", "chest pain", "ضيق تنفس"]
    return [f"{words[i % len(words)]} {i % 13}" for i in range(n)]


def test_text_is_not_in_default_groups():
    assert not any(n.startswith("text_svd") for n in names_of_kind("num", DEFAULT_GROUPS))


def test_too_little_text_gives_all_nan():
    block = TextBlock().fit(frame(corpus(MIN_DOCS - 1)), pd.Series(0))
    out = block.transform(frame(["fever"]))
    assert out.shape == (1, TEXT_COMPONENTS) and out.isna().all().all()


def test_fit_transform_missing_defect_and_state_roundtrip():
    train = frame(corpus(600))
    block = TextBlock().fit(train, pd.Series(0, index=train.index))
    probe = pd.concat([frame(["fever cough 3", "", None]), frame(["fever cough 3"], defect=True)], ignore_index=True)
    out = block.transform(probe)
    assert list(out.columns) == block.names and out.index.equals(probe.index)
    assert out.iloc[0].notna().all() and out.iloc[1:].isna().all().all()  # empty, missing and defect-month text are NaN
    again = TextBlock()
    again.set_state(block.get_state())
    assert np.allclose(again.transform(probe).iloc[0], out.iloc[0])
    assert block.transform(probe.iloc[0:0]).shape == (0, TEXT_COMPONENTS)


def test_block_ignores_defect_month_text_when_fitting():
    train = frame(corpus(600), defect=True)
    assert TextBlock().fit(train, pd.Series(0, index=train.index)).svd is None


def test_pipeline_with_text_group_fits(clean_synth, partitions):
    groups = (*DEFAULT_GROUPS, "text")
    fit = partitions.fit
    pipeline = FeaturePipeline(groups)
    matrix = pipeline.fit_transform(fit, fit["y_cut"])
    assert matrix.shape[1] == len(pipeline.columns) and "text_svd_01" in matrix.columns
