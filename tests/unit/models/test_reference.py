import difflib
import random

import numpy as np
import pandas as pd
import pytest

from helpers import make_frame
from rcm.models.calibrate import PROBABILITY_COLUMNS
from rcm.models.reference import (
    CHECK_COLUMNS,
    MAX_SUGGESTIONS,
    MIN_KNOWN_COUNT,
    MIN_SERVICE_ROWS,
    SUGGESTION_CUTOFF,
    ReferenceProfile,
    apply_outlier_penalty,
)


@pytest.fixture(scope="module")
def reference():
    rng = np.random.default_rng(0)
    rows = [
        {"service_key": "CREATININE", "payer": "BUPA", "department": "INTERNAL MEDICINE",
         "request_qty": 1.0, "request_amount": float(60 + rng.normal(0, 3))}
        for _ in range(MIN_SERVICE_ROWS + 100)
    ]
    rows += [{"service_key": "RARE SERVICE", "payer": "BUPA", "department": "INTERNAL MEDICINE", "request_qty": 1.0,
              "request_amount": 500.0} for _ in range(MIN_KNOWN_COUNT)]
    rows += [{"service_key": "ONCE ONLY", "payer": "BUPA", "department": "INTERNAL MEDICINE"}]
    return ReferenceProfile.fit(make_frame(rows))


def check(reference, **kw):
    base = {"service_key": "CREATININE", "payer": "BUPA", "department": "INTERNAL MEDICINE", "request_qty": 1.0, "request_amount": 60.0}
    return reference.check(make_frame([{**base, **kw}])).iloc[0]


def test_known_line_has_no_flags(reference):
    assert not check(reference).any()


def test_names_seen_fewer_than_min_count_are_unseen(reference):
    assert check(reference, service_key="ONCE ONLY")["novel_service"]
    assert not check(reference, service_key="RARE SERVICE")["novel_service"]


@pytest.mark.parametrize(
    "column,field", [("payer", "novel_payer"), ("department", "novel_department"), ("service_key", "novel_service")]
)
def test_unseen_names_flag_only_their_field(reference, column, field):
    row = check(reference, **{column: "NEVER SEEN"})
    assert row[field] and row["novel_any"] and not row["outlier_any"]
    assert row.drop(["novel_any", field]).drop(["outlier_any"]).sum() == 0


def test_missing_name_is_not_novel(reference):
    assert not check(reference, department=None)["novel_department"]


def test_implausible_unit_price_uses_the_services_own_limit(reference):
    assert not check(reference, request_amount=65.0)["implausible_unit_price"]
    assert check(reference, request_amount=600.0)["implausible_unit_price"]
    # RARE SERVICE has too few rows for its own limit, so the global limit (500 here) applies to it
    assert not check(reference, service_key="RARE SERVICE", request_amount=450.0)["implausible_unit_price"]
    assert check(reference, service_key="RARE SERVICE", request_amount=600.0)["implausible_unit_price"]


def test_implausible_quantity_and_amount_cap(reference):
    assert check(reference, request_qty=50.0, request_amount=60.0)["implausible_qty"]
    assert check(reference, request_amount=200_000.0)["implausible_amount"]
    assert not check(reference, request_amount=149_000.0)["implausible_amount"]


def test_missing_numbers_never_flag(reference):
    row = check(reference, request_qty=np.nan, request_amount=np.nan)
    assert not row[["implausible_unit_price", "implausible_qty", "implausible_amount"]].any()


def test_zero_quantity_is_not_a_division_error(reference):
    assert not check(reference, request_qty=0.0)["implausible_unit_price"]


def test_empty_frame(reference):
    out = reference.check(make_frame([{}]).iloc[0:0])
    assert list(out.columns) == list(CHECK_COLUMNS) and len(out) == 0


def _with_services(reference, names):
    profile = ReferenceProfile.loads(reference.dumps())
    profile.known["service"] = names
    return profile


def test_suggestions_are_close_names_only(reference):
    profile = _with_services(reference, ["CREATININE SERUM", "RANDOM BLOOD SUGAR", "COLONOSCOPY"])
    assert profile.suggest("service", "CREATININE SERRUM") == ["CREATININE SERUM"]
    assert profile.suggest("service", "XRAY CHEST") == []
    assert profile.suggest("unknown_field", "A") == []


def test_suggestions_match_difflib_over_every_known_name(reference):
    rng = random.Random(1)
    names = ["".join(rng.choice("ABCDE (-)") for _ in range(rng.randint(1, 30))) for _ in range(400)]
    profile = _with_services(reference, names)
    for word in [*names[:50], *(n[1:] + "X" for n in names[50:150]), "", "Z"]:
        expected = difflib.get_close_matches(word, names, n=MAX_SUGGESTIONS, cutoff=SUGGESTION_CUTOFF)
        assert profile.suggest("service", word) == expected
        profile.suggest("service", word).append("CHANGED")  # a remembered answer is never shared
        assert profile.suggest("service", word) == expected


def test_round_trip_keeps_limits_including_infinite(reference):
    loaded = ReferenceProfile.loads(reference.dumps())
    assert loaded.unit_price_limit == reference.unit_price_limit and loaded.amount_cap == reference.amount_cap
    empty = ReferenceProfile.fit(make_frame([{"request_qty": np.nan, "request_amount": np.nan}]))
    assert ReferenceProfile.loads(empty.dumps()).global_unit_price_limit == float("inf")


def preds(p_cut, p_reject):
    p_cut, p_reject = np.array(p_cut, dtype=float), np.array(p_reject, dtype=float)
    return pd.DataFrame({"p_approved": 1 - p_cut, "p_partial": p_cut - p_reject, "p_reject": p_reject, "p_cut": p_cut})


def test_penalty_moves_mass_from_approved_only_for_flagged_lines():
    base = preds([0.2, 0.2], [0.05, 0.05])
    out = apply_outlier_penalty(base, pd.Series([True, False]), boost=0.25)
    assert out["p_cut"].tolist() == pytest.approx([0.2 + 0.8 * 0.25, 0.2])
    assert out["p_reject"].tolist() == base["p_reject"].tolist()
    assert (out[PROBABILITY_COLUMNS[0]] + out["p_partial"] + out["p_reject"]).tolist() == pytest.approx([1.0, 1.0])
    assert (out["p_partial"] >= 0).all() and base.loc[1].equals(out.loc[1])


def test_penalty_edge_cases():
    base = preds([0.2], [0.05])
    assert apply_outlier_penalty(base, pd.Series([True]), boost=0.0).equals(base)
    assert apply_outlier_penalty(base, pd.Series([True]), boost=1.0)["p_cut"].iloc[0] == 1.0
    nan = base.copy()
    nan[:] = np.nan
    assert apply_outlier_penalty(nan, pd.Series([True])).isna().all().all()
    with pytest.raises(ValueError):
        apply_outlier_penalty(base, pd.Series([True]), boost=1.5)
    assert apply_outlier_penalty(base.iloc[0:0], pd.Series([], dtype=bool)).empty


def test_blank_names_are_missing_not_novel(reference):
    for blank in ("", "   "):
        assert not check(reference, department=blank)["novel_department"]
    assert "" not in reference.known["department"]


def _settled(payer, outcomes):
    return pd.DataFrame({"payer": payer, "payer_type": "internal", "outcome": outcomes})


def test_internal_payer_stats_count_only_settled_lines_and_skip_small_payers():
    from rcm.models.reference import internal_payer_stats

    frame = pd.concat([
        # the outcome values clean_claims really writes
        _settled("DIRECT ACCOUNT", ["approved_full"] * 90 + ["rejected"] * 5 + ["approved_partial"] * 5 + ["unknown"] * 40),
        _settled("CHARITY", ["approved_full"] * 10),  # too few settled lines for a rate
        pd.DataFrame({"payer": "BUPA", "payer_type": "commercial", "outcome": ["rejected"] * 100}),
    ])
    stats = internal_payer_stats(frame)
    assert set(stats) == {"DIRECT ACCOUNT"}
    assert stats["DIRECT ACCOUNT"] == {"n": 100, "approval_rate": 0.9}


def test_internal_payer_stats_without_the_needed_columns_is_empty():
    from rcm.models.reference import internal_payer_stats

    assert internal_payer_stats(pd.DataFrame({"payer": ["A"]})) == {}


def test_internal_payers_survive_persistence_and_old_profiles_load_without_them(reference):
    frame = make_frame([{"service_key": "X", "payer": "BUPA", "department": "D"}] * 20)
    profile = ReferenceProfile.fit(frame, internal_payers={"DIRECT ACCOUNT": {"n": 100, "approval_rate": 0.93}})
    assert ReferenceProfile.loads(profile.dumps()).internal_payers == profile.internal_payers
    old = profile.to_dict()
    old.pop("internal_payers")
    assert ReferenceProfile.from_dict(old).internal_payers == {}
