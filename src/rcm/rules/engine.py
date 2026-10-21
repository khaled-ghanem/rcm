"""YAML rule engine. Rules read only pre-submission columns; hard stops need measured precision."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from rcm.data.schema import SchemaError, assert_no_leakage
from rcm.rules.operators import get_operator

ACTION_HARD = "hard"
ACTION_SOFT = "soft"
FAMILIES = ("MN", "SE", "CV", "BE", "AD")
HARD_MIN_PRECISION = 0.98
HARD_MIN_SUPPORT = 200


class RuleError(ValueError):
    pass


@dataclass(frozen=True)
class Condition:
    field: str
    op: str
    value: Any = None


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    family: str
    action: str
    message: str
    all_of: tuple[Condition, ...]
    stats: dict[str, float] = field(default_factory=dict)
    enabled: bool = True
    message_ar: str | None = None
    chi_code: str | None = None  # the NPHIES/CHI code this rule anticipates, shown as the reason sub-code

    def message_for(self, lang: str) -> str:
        return self.message_ar if lang == "ar" and self.message_ar else self.message


def _parse_rule(raw: dict[str, Any]) -> Rule:
    try:
        conditions = tuple(Condition(c["field"], c["op"], c.get("value")) for c in raw["when"]["all"])
        rule = Rule(
            id=raw["id"], title=raw["title"], family=raw["family"], action=raw["action"], message=raw["message"],
            all_of=conditions, stats=dict(raw.get("stats", {})), enabled=bool(raw.get("enabled", True)), message_ar=raw.get("message_ar"),
            chi_code=raw.get("chi_code"),
        )
    except (KeyError, TypeError) as exc:
        raise RuleError(f"Malformed rule {raw.get('id', '?')}: missing {exc}") from exc
    validate_rule(rule)
    return rule


def validate_rule(rule: Rule) -> None:
    if rule.family not in FAMILIES:
        raise RuleError(f"{rule.id}: unknown family {rule.family!r}")
    if rule.action not in (ACTION_HARD, ACTION_SOFT):
        raise RuleError(f"{rule.id}: unknown action {rule.action!r}")
    if not rule.all_of:
        raise RuleError(f"{rule.id}: a rule needs at least one condition")
    for cond in rule.all_of:
        get_operator(cond.op)
    try:
        assert_no_leakage([c.field for c in rule.all_of])
    except SchemaError as exc:
        raise RuleError(f"{rule.id}: {exc}") from exc
    if rule.action == ACTION_HARD:
        precision, support = rule.stats.get("precision", 0.0), rule.stats.get("support", 0)
        if precision < HARD_MIN_PRECISION or support < HARD_MIN_SUPPORT:
            raise RuleError(
                f"{rule.id}: hard rules need precision >= {HARD_MIN_PRECISION} and support >= {HARD_MIN_SUPPORT} "
                f"(got {precision}, {support})"
            )


class RuleSet:
    def __init__(self, rules: list[Rule], version: str = "empty") -> None:
        ids = [r.id for r in rules]
        if len(ids) != len(set(ids)):
            raise RuleError("Duplicate rule ids")
        self.rules = [r for r in rules if r.enabled]
        self.all_rules = rules
        self.version = version

    @classmethod
    def from_yaml(cls, path: str | Path) -> RuleSet:
        text = Path(path).read_text(encoding="utf-8")
        parsed = yaml.safe_load(text) or {}
        rules = [_parse_rule(r) for r in parsed.get("rules", [])]
        return cls(rules, version=hashlib.sha256(text.encode()).hexdigest()[:12])

    @classmethod
    def empty(cls) -> RuleSet:
        return cls([])

    def evaluate(self, df: pd.DataFrame) -> pd.DataFrame:
        """Boolean frame, one column per enabled rule id, aligned with `df`."""
        fired = {}
        for rule in self.rules:
            mask = pd.Series(True, index=df.index)
            for cond in rule.all_of:
                if cond.field not in df.columns:
                    raise RuleError(f"{rule.id}: column {cond.field!r} is not in the frame")
                mask &= get_operator(cond.op)(df[cond.field], cond.value).fillna(False).astype(bool)
            fired[rule.id] = mask
        return pd.DataFrame(fired, index=df.index, dtype=bool)

    def by_id(self) -> dict[str, Rule]:
        return {r.id: r for r in self.rules}
