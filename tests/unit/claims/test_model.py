import math

import numpy as np
import pandas as pd
import pytest

from rcm.claims.context import HistoryStats, build_context
from rcm.claims.model import HEADS, ClaimsModel, frame, head_of, labels, train


@pytest.mark.parametrize(("code", "head"), [
    ("BE-1-4", "authorization"), ("BE-1-5", "authorization"), ("AD-2-6", "authorization"), ("BE-1-3", "billing"),
    ("CV-1-4", "coverage"), ("CV-2-1", "coverage"), ("AD-2-4", "administrative"), ("AD-2-5", "administrative"),
    ("CV-1-9", "administrative"), ("SE-1-6", "documentation"), ("MN-1-1", "necessity"), ("BE-1-40", None), ("XX-1", None),
    (None, None),
])
def test_head_of(code, head):
    assert head_of(code) == head


def test_labels_read_codes_then_remarks():
    assert labels([{"outcome": "approved"}]) == (0, None)
    assert labels([{"outcome": "denied", "reason_codes": ["MN-1-1"]}]) == (1, "necessity")
    assert labels([{"outcome": "partial", "reason_codes": [], "remark": "BE-1-3 price above the agreed tariff"}]) == (1, "billing")
    assert labels([{"outcome": "denied", "reason_codes": [], "remark": "see attached"}]) == (1, None)


@pytest.fixture(scope="module")
def world_frame(claims_world, claims_sessions):
    from rcm.recovery_agent.evaluation.harness import EVAL_TENANT
    from rcm.recovery_agent.tools import Toolbox

    tools = Toolbox(claims_sessions, EVAL_TENANT)
    history = HistoryStats(tools)
    parts, contexts = [], []
    for claim in claims_world.claims:
        case = tools.get_case(claim.claim_ref)
        ctx = build_context(tools, case, history=history)
        df = frame(ctx)
        cut_head = [labels(i.decisions) for i in case.items]
        df["cut"], df["head"] = [c for c, _ in cut_head], [h for _, h in cut_head]
        parts.append(df)
        contexts += ctx
    return pd.concat(parts, ignore_index=True), contexts


@pytest.mark.slow
def test_train_predict_save_load(world_frame, tmp_path):
    df, contexts = world_frame
    test = (np.arange(len(df)) % 4 == 0)
    model = train(df, ~test, test, {"world": "test"})
    assert set(model.heads) == set(HEADS)
    learned = [h for h, m in model.heads.items() if not isinstance(m, float)]
    assert learned, model.metrics  # the boosted world has enough denials for at least one head
    assert model.metrics["combined"]["test_auc"] > 0.6
    out = model.predict(contexts[:50])
    for row in out:
        assert row["p_cut"] == pytest.approx(1 - math.prod(1 - r for r in row["heads"].values()), abs=1e-3)
        top = max(row["heads"], key=row["heads"].get)
        assert row["reason"] == (top if row["heads"][top] >= 0.05 else None)
    model.save(tmp_path)
    again = ClaimsModel.load(tmp_path)
    assert again.version == model.version
    assert [r["p_cut"] for r in again.predict(contexts[:50])] == [r["p_cut"] for r in out]


def test_head_with_too_few_denials_is_a_base_rate():
    rng = np.random.default_rng(0)
    n = 400
    df = pd.DataFrame({c: rng.random(n) for spec in HEADS.values() for c in spec["columns"]})
    df["cut"] = (rng.random(n) < 0.3).astype(int)
    df["head"] = np.where(df["cut"] == 1, "authorization", None)
    df.loc[df.index[:5], ["cut", "head"]] = [1, "billing"]  # five billing denials: too few to learn
    mask = np.ones(n, dtype=bool)
    model = train(df, mask, mask, {})
    assert isinstance(model.heads["billing"], float) and 0 < model.heads["billing"] < 0.05
    assert not isinstance(model.heads["authorization"], float)
    assert model.heads["coverage"] == 0.0
