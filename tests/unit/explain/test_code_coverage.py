from rcm.explain.code_coverage import COVERAGE, KINDS, uncovered_codes
from rcm.explain.nphies import known_codes


def test_every_official_code_is_classified():
    assert uncovered_codes() == frozenset()


def test_no_classification_for_a_code_that_does_not_exist():
    assert set(COVERAGE) <= known_codes()


def test_kinds_are_known_and_every_entry_says_what_is_needed():
    for code, (kind, note) in COVERAGE.items():
        assert kind in KINDS, code
        assert note.strip(), code


def test_covered_codes_name_a_rule_that_exists():
    from pathlib import Path

    from rcm.rules.engine import RuleSet

    root = Path(__file__).resolve().parents[3]
    ids = {r.id for r in RuleSet.from_yaml(root / "rules" / "rules.yaml").all_rules}
    for code, (kind, note) in COVERAGE.items():
        if kind == "covered":
            assert any(rule_id in note for rule_id in ids), code
