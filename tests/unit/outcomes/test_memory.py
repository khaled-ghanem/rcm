"""Payer memory: what each payer did with each service at this organization, from its own answers."""

import pandas as pd

from rcm.outcomes.intelligence import MIN_CELL
from rcm.outcomes.memory import build_memory
from unit.outcomes.test_outcome_sections import lines


def history():
    mixed = lines(100, payer="BUPA", denied=30, chi_codes="MN-1-1", payer_remark="THE PAYER'S OWN WORDS")
    mixed.loc[:9, "chi_codes"] = "SE-1-6|MN-1-1"  # ten of the thirty denials name SE-1-6 first
    return pd.concat([
        mixed,
        lines(MIN_CELL - 1, payer="TAWUNIYA", denied=10, start=1000),
        lines(40, payer="AL RAJHI", denied=4, start=2000, service_code=None, service_name="Lipid profile", month="2026-03"),
    ], ignore_index=True)


def test_the_memory_says_how_often_and_why_this_payer_denied_this_service():
    m = build_memory(history())
    bupa = m.recall("Bupa Arabia for Cooperative Insurance", "s1")  # names and codes as any export spells them
    assert (bupa["lines"], bupa["denied_lines"], bupa["rate"]) == (100, 30, 0.3)
    assert bupa["rate_low"] < 0.3 < bupa["rate_high"]
    assert bupa["codes"] == [{"code": "MN-1-1", "share": 20 / 30}, {"code": "SE-1-6", "share": 10 / 30}]
    assert (bupa["from_month"], bupa["to_month"]) == ("2026-01", "2026-01")
    assert "THE PAYER'S OWN WORDS" not in str(bupa)  # codes and counts only


def test_small_groups_unknown_pairs_and_the_name_when_there_is_no_code():
    m = build_memory(history())
    assert m.recall("TAWUNIYA", "S1") is None  # 19 lines: too few to say anything
    assert m.recall("BUPA", "S9") is None and m.recall("MEDGULF", "S1") is None
    rajhi = m.recall("AL RAJHI", None, "LIPID  PROFILE")
    assert rajhi["lines"] == 40 and rajhi["rate"] == 0.1 and rajhi["from_month"] == "2026-03"
    assert build_memory(pd.DataFrame()).recall("BUPA", "S1") is None
