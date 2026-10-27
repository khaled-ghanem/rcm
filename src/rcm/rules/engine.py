"""Rule engine. Rules read only pre-submission columns; hard stops need measured precision.

A rule is defined by a plain dict (the same shape in rules/rules.yaml and in the database, see rcm.rules.store):
id, title(_ar), family, action, message(_ar), chi_code, when.all [conditions], and an optional scope (payers and
effective dates). `pack` and `source` say where a rule comes from; `validation: true` marks a deterministic check from
an official source (such a rule may be approved without a measurement on history).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from rcm.data.schema import SchemaError, assert_no_leakage
from rcm.rules.operators import get_operator

ACTION_HARD = "hard"
ACTION_SOFT = "soft"
ACTION_INFO = "info"  # shown with the line but never changes its light (for checks that measured no lift)
ACTIONS = (ACTION_HARD, ACTION_SOFT, ACTION_INFO)
LIGHT_ACTIONS = (ACTION_HARD, ACTION_SOFT)  # the actions that may turn a line yellow or red
FAMILIES = ("MN", "SE", "CV", "BE", "AD")
PACK_NATIONAL, PACK_PAYER, PACK_LEARNED, PACK_CUSTOM = "national", "payer", "learned", "custom"
PACKS = (PACK_NATIONAL, PACK_PAYER, PACK_LEARNED, PACK_CUSTOM)
HARD_MIN_PRECISION = 0.98
HARD_MIN_SUPPORT = 200
DATE_COLUMNS = ("event_dt", "service_dt")  # the first one the frame has decides a rule's effective dates


class RuleError(ValueError):
    pass


@dataclass(frozen=True)
class Condition:
    field: str
    op: str
    value: Any = None


@dataclass(frozen=True)
class Scope:
    """Where a rule applies. Empty payers means every payer; missing dates mean no limit on that side."""

    payers: tuple[str, ...] = ()
    effective_from: date | None = None
    effective_to: date | None = None

    @property
    def is_everywhere(self) -> bool:
        return not self.payers and self.effective_from is None and self.effective_to is None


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
    title_ar: str | None = None
    chi_code: str | None = None  # the NPHIES/CHI code this rule anticipates, shown as the reason sub-code
    scope: Scope = field(default_factory=Scope)
    pack: str = PACK_CUSTOM
    source: str | None = None
    validation: bool = False

    @property
    def affects_light(self) -> bool:
        return self.action in LIGHT_ACTIONS

    def title_for(self, lang: str) -> str:
        return self.title_ar if lang == "ar" and self.title_ar else self.title

    def message_for(self, lang: str) -> str:
        return self.message_ar if lang == "ar" and self.message_ar else self.message


def _date(value: Any, what: str, rule_id: str) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise RuleError(f"{rule_id}: {what} must be a date (YYYY-MM-DD), got {value!r}") from exc


def _parse_scope(raw: Any, rule_id: str) -> Scope:
    if not raw:
        return Scope()
    if not isinstance(raw, dict):
        raise RuleError(f"{rule_id}: scope must be a mapping")
    payers = raw.get("payers") or []
    if not isinstance(payers, (list, tuple)) or not all(isinstance(p, str) and p.strip() for p in payers):
        raise RuleError(f"{rule_id}: scope.payers must be a list of payer names")
    scope = Scope(
        payers=tuple(dict.fromkeys(p.strip() for p in payers)),
        effective_from=_date(raw.get("effective_from"), "scope.effective_from", rule_id),
        effective_to=_date(raw.get("effective_to"), "scope.effective_to", rule_id),
    )
    if scope.effective_from and scope.effective_to and scope.effective_to < scope.effective_from:
        raise RuleError(f"{rule_id}: scope.effective_to is before scope.effective_from")
    return scope


def rule_from_definition(
    raw: dict[str, Any], stats: dict[str, float] | None = None, enabled: bool | None = None, require_hard_stats: bool = True,
) -> Rule:
    """Rule from its definition dict. `stats` (a measurement) replaces any stats in the definition.

    `require_hard_stats=False` checks only the shape: a draft hard rule has no measurement yet.
    """
    if not isinstance(raw, dict):
        raise RuleError("A rule definition must be a mapping")
    rule_id = str(raw.get("id", "?"))
    try:
        conditions = tuple(Condition(c["field"], c["op"], c.get("value")) for c in raw["when"]["all"])
        rule = Rule(
            id=raw["id"], title=raw["title"], family=raw["family"], action=raw["action"], message=raw["message"],
            all_of=conditions, stats=dict(stats if stats is not None else raw.get("stats", {}) or {}),
            enabled=bool(raw.get("enabled", True)) if enabled is None else enabled,
            message_ar=raw.get("message_ar"), title_ar=raw.get("title_ar"), chi_code=raw.get("chi_code"),
            scope=_parse_scope(raw.get("scope"), rule_id), pack=raw.get("pack", PACK_CUSTOM), source=raw.get("source"),
            validation=bool(raw.get("validation", False)),
        )
    except (KeyError, TypeError) as exc:
        raise RuleError(f"Malformed rule {rule_id}: missing {exc}") from exc
    validate_rule(rule, require_hard_stats=require_hard_stats)
    return rule


def rule_to_definition(rule: Rule) -> dict[str, Any]:
    """The definition dict of a rule (the inverse of rule_from_definition, without stats and enabled)."""
    out: dict[str, Any] = {
        "id": rule.id, "title": rule.title, "title_ar": rule.title_ar, "family": rule.family, "action": rule.action,
        "message": rule.message, "message_ar": rule.message_ar, "chi_code": rule.chi_code, "pack": rule.pack,
        "source": rule.source, "validation": rule.validation,
        "when": {"all": [{"field": c.field, "op": c.op, "value": c.value} for c in rule.all_of]},
    }
    if not rule.scope.is_everywhere:
        out["scope"] = {
            "payers": list(rule.scope.payers),
            "effective_from": rule.scope.effective_from.isoformat() if rule.scope.effective_from else None,
            "effective_to": rule.scope.effective_to.isoformat() if rule.scope.effective_to else None,
        }
    return out


def meets_hard_bar(stats: dict[str, float]) -> bool:
    return float(stats.get("precision", 0.0)) >= HARD_MIN_PRECISION and float(stats.get("support", 0)) >= HARD_MIN_SUPPORT


def validate_rule(rule: Rule, require_hard_stats: bool = True) -> None:
    if not str(rule.id).strip():
        raise RuleError("A rule needs an id")
    if rule.family not in FAMILIES:
        raise RuleError(f"{rule.id}: unknown family {rule.family!r}")
    if rule.action not in ACTIONS:
        raise RuleError(f"{rule.id}: unknown action {rule.action!r}")
    if rule.pack not in PACKS:
        raise RuleError(f"{rule.id}: unknown pack {rule.pack!r}")
    if not rule.all_of:
        raise RuleError(f"{rule.id}: a rule needs at least one condition")
    for cond in rule.all_of:
        try:
            get_operator(cond.op)
        except KeyError as exc:
            raise RuleError(f"{rule.id}: {exc.args[0]}") from exc
    try:
        assert_no_leakage([c.field for c in rule.all_of])
    except SchemaError as exc:
        raise RuleError(f"{rule.id}: {exc}") from exc
    if rule.action == ACTION_HARD and require_hard_stats and not meets_hard_bar(rule.stats):
        raise RuleError(
            f"{rule.id}: hard rules need precision >= {HARD_MIN_PRECISION} and support >= {HARD_MIN_SUPPORT} "
            f"(got {rule.stats.get('precision', 0.0)}, {rule.stats.get('support', 0)})"
        )


def _parse_rule(raw: dict[str, Any]) -> Rule:
    return rule_from_definition(raw)


def scope_mask(rule: Rule, df: pd.DataFrame) -> pd.Series:
    """Lines inside the rule's scope (payers and effective dates)."""
    mask = pd.Series(True, index=df.index)
    if rule.scope.payers:
        if "payer" not in df.columns:
            raise RuleError(f"{rule.id}: the frame has no payer column for the rule's payer scope")
        mask &= df["payer"].astype(str).isin(rule.scope.payers).to_numpy()
    if rule.scope.effective_from or rule.scope.effective_to:
        column = next((c for c in DATE_COLUMNS if c in df.columns), None)
        if column is None:
            raise RuleError(f"{rule.id}: the frame has no date column for the rule's effective dates")
        when = pd.to_datetime(df[column], errors="coerce").dt.normalize()
        if rule.scope.effective_from:
            mask &= (when >= pd.Timestamp(rule.scope.effective_from)).fillna(False).to_numpy()
        if rule.scope.effective_to:
            mask &= (when <= pd.Timestamp(rule.scope.effective_to)).fillna(False).to_numpy()
    return mask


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
        return cls([_parse_rule(r) for r in load_definitions(text)], version=hashlib.sha256(text.encode()).hexdigest()[:12])

    @classmethod
    def empty(cls) -> RuleSet:
        return cls([])

    def evaluate(self, df: pd.DataFrame) -> pd.DataFrame:
        """Boolean frame, one column per enabled rule id, aligned with `df`. A line outside a rule's scope never fires it."""
        fired = {}
        for rule in self.rules:
            mask = pd.Series(True, index=df.index)
            for cond in rule.all_of:
                if cond.field not in df.columns:
                    raise RuleError(f"{rule.id}: column {cond.field!r} is not in the frame")
                mask &= get_operator(cond.op)(df[cond.field], cond.value).fillna(False).astype(bool)
            if not rule.scope.is_everywhere:
                mask &= scope_mask(rule, df)
            fired[rule.id] = mask
        return pd.DataFrame(fired, index=df.index, dtype=bool)

    def by_id(self) -> dict[str, Rule]:
        return {r.id: r for r in self.rules}

    @property
    def light_ids(self) -> list[str]:
        """Ids of the enabled rules that may change a line's light (soft and hard; never info)."""
        return [r.id for r in self.rules if r.affects_light]


def load_definitions(text: str) -> list[dict[str, Any]]:
    """The rule definitions of a rules YAML document."""
    parsed = yaml.safe_load(text) or {}
    rules = parsed.get("rules", []) if isinstance(parsed, dict) else []
    if not isinstance(rules, list):
        raise RuleError("`rules` must be a list")
    return rules
