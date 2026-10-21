"""Rule mining: measure the shipped rules and propose new ones from past claims. Pure functions, no I/O.

Nothing here changes rules.yaml. A candidate is only a suggestion written to a separate file; a person
reads it, decides, and copies a rule across. A candidate is marked `hard_eligible` only when it clears the
same bar the engine enforces (precision >= 0.98 and support >= 200 on the VALIDATION split, which the
candidate was not mined on), and even then it needs a person's approval before it becomes "hard".
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pandas as pd
import yaml

from rcm.rules.engine import HARD_MIN_PRECISION, HARD_MIN_SUPPORT, RuleSet

DEFAULT_DIMENSIONS: tuple[tuple[str, ...], ...] = (
    ("payer", "service_key"),
    ("service_key",),
    ("payer", "department"),
    ("payer", "department", "service_key"),
)
MIN_FIT_SUPPORT = 50
MIN_FIT_PRECISION = 0.6
MIN_LIFT = 1.5
EMPTY_VALUES = frozenset({"", "nan", "none", "unknown"})


def wilson_lower(positives: int, n: int, z: float = 1.96) -> float:
    """Lower bound of the 95% Wilson interval of a rate; 0 when there are no lines."""
    if n <= 0:
        return 0.0
    p = positives / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - margin) / denom)


def rule_stats(mask: pd.Series, y: pd.Series) -> dict[str, float]:
    """support, positives, precision, lift and the Wilson lower bound of precision for the lines in `mask`."""
    mask = mask.reindex(y.index).fillna(False).astype(bool)
    support = int(mask.sum())
    positives = int(y[mask].sum())
    base = float(y.mean()) if len(y) else 0.0
    precision = positives / support if support else 0.0
    return {
        "support": support, "positives": positives, "precision": precision,
        "precision_lower95": wilson_lower(positives, support), "base_rate": base,
        "lift": precision / base if base > 0 and support else 0.0,
    }


def evaluate_rules(ruleset: RuleSet, frame: pd.DataFrame, target: str = "y_cut") -> list[dict]:
    """Measured stats of EVERY rule in the file (disabled ones too), next to what the file claims."""
    out = []
    for rule in ruleset.all_rules:
        fired = RuleSet([replace(rule, enabled=True)]).evaluate(frame)[rule.id]
        out.append({
            "id": rule.id, "family": rule.family, "action": rule.action, "enabled": rule.enabled,
            "claimed": dict(rule.stats), **rule_stats(fired, frame[target]),
        })
    return out


def _group_counts(frame: pd.DataFrame, dims: Sequence[str], target: str) -> pd.DataFrame:
    keyed = frame.dropna(subset=list(dims))
    for dim in dims:
        keyed = keyed[~keyed[dim].astype(str).str.strip().str.lower().isin(EMPTY_VALUES)]
    grouped = keyed.groupby(list(dims), observed=True)[target].agg(["size", "sum"]).reset_index()
    return grouped.rename(columns={"size": "n", "sum": "pos"})


def mine_candidates(
    fit: pd.DataFrame, valid: pd.DataFrame, target: str = "y_cut", dimensions: Sequence[Sequence[str]] = DEFAULT_DIMENSIONS,
    min_fit_support: int = MIN_FIT_SUPPORT, min_fit_precision: float = MIN_FIT_PRECISION, min_lift: float = MIN_LIFT,
) -> list[dict]:
    """Groups that are risky in `fit` (enough lines, high precision, clear lift), re-measured on `valid`.

    Each result has its conditions, fit stats and valid stats, plus `hard_eligible` (valid precision and
    support clear the engine's hard-rule bar). Sorted by valid precision lower bound, then support.
    """
    base = float(fit[target].mean()) if len(fit) else 0.0
    results: list[dict[str, Any]] = []
    for dims in dimensions:
        dims = tuple(dims)
        if not set(dims) <= set(fit.columns):
            continue
        mined = _group_counts(fit, dims, target)
        mined = mined[(mined["n"] >= min_fit_support) & (mined["pos"] / mined["n"] >= min_fit_precision)]
        mined = mined[(mined["pos"] / mined["n"]) >= min_lift * base]
        if mined.empty:
            continue
        held = _group_counts(valid, dims, target).rename(columns={"n": "v_n", "pos": "v_pos"})
        merged = mined.merge(held, on=list(dims), how="left").fillna({"v_n": 0, "v_pos": 0})
        for row in merged.itertuples(index=False):
            record: dict = row._asdict()
            v_n, v_pos = int(record["v_n"]), int(record["v_pos"])
            v_precision = v_pos / v_n if v_n else 0.0
            results.append({
                "conditions": [{"field": d, "op": "eq", "value": str(record[d])} for d in dims],
                "fit": {"support": int(record["n"]), "positives": int(record["pos"]), "precision": int(record["pos"]) / int(record["n"])},
                "valid": {
                    "support": v_n, "positives": v_pos, "precision": v_precision,
                    "precision_lower95": wilson_lower(v_pos, v_n),
                    "lift": v_precision / float(valid[target].mean()) if len(valid) and valid[target].mean() > 0 and v_n else 0.0,
                },
                "hard_eligible": v_precision >= HARD_MIN_PRECISION and v_n >= HARD_MIN_SUPPORT,
            })
    results.sort(key=lambda c: (-c["valid"]["precision_lower95"], -c["valid"]["support"]))
    return results


def candidate_mask(candidate: dict, frame: pd.DataFrame) -> pd.Series:
    """Lines of `frame` that satisfy every condition of a mined candidate (all conditions are `eq` on a column)."""
    mask = pd.Series(True, index=frame.index)
    for cond in candidate["conditions"]:
        mask &= frame[cond["field"]].astype(str).eq(cond["value"])
    return mask


def annotate_overlap(candidates: Sequence[dict], valid: pd.DataFrame, alerted: pd.Series, target: str = "y_cut") -> list[dict]:
    """Add `overlap` to each candidate: how much of it the model already alerts on, and what is left.

    A candidate whose lines are almost all alerted by the model adds nothing; one with many cut lines the model does
    NOT alert on is where a rule is worth writing. `new_*` are the candidate's lines without a model alert.
    """
    alerted = alerted.reindex(valid.index).fillna(False).astype(bool)
    out = []
    for c in candidates:
        mask = candidate_mask(c, valid)
        n = int(mask.sum())
        fresh = mask & ~alerted
        new_n = int(fresh.sum())
        new_pos = int(valid.loc[fresh, target].sum())
        out.append({**c, "overlap": {
            "lines": n, "alerted_share": float((mask & alerted).sum() / n) if n else 0.0,
            "new_lines": new_n, "new_positives": new_pos, "new_precision": new_pos / new_n if new_n else 0.0,
        }})
    return out


def candidate_id(candidate: dict, index: int) -> str:
    return f"CAND-{index:03d}"


def candidates_yaml(candidates: Sequence[dict], target: str = "y_cut") -> str:
    """YAML a person can copy rules from. Not loaded by the engine: `family` is TBD until someone decides it."""
    rules = []
    for i, c in enumerate(candidates, start=1):
        rules.append({
            "id": candidate_id(c, i), "title": "TBD", "family": "TBD", "action": "soft",
            "message": "TBD", "needs_approval_for_hard": bool(c["hard_eligible"]),
            "stats": {"target": target, "support": c["valid"]["support"], "precision": round(c["valid"]["precision"], 4)},
            "when": {"all": c["conditions"]},
        })
    header = ("# Mined candidates. NOT loaded by the engine. Review, set family/title/messages, then copy into rules.yaml.\n"
              "# A rule may be \"hard\" only if a person approves it and its stats clear precision >= 0.98, support >= 200.\n")
    return header + yaml.safe_dump({"candidates": rules}, sort_keys=False, allow_unicode=True)


def render_report(evaluated: Sequence[dict], candidates: Sequence[dict], target: str = "y_cut", top: int = 30) -> str:
    lines = [f"# Rule mining report (target: {target})\n", "## Shipped rules, measured on the validation split\n",
             "| rule | action | on | lines | precision | lift | claimed |", "|---|---|---|---|---|---|---|"]
    for r in evaluated:
        claimed = ", ".join(f"{k}={v}" for k, v in r["claimed"].items()) or "-"
        lines.append(f"| {r['id']} | {r['action']} | {'yes' if r['enabled'] else 'no'} | {r['support']:,} | "
                     f"{r['precision']:.3f} | {r['lift']:.2f} | {claimed} |")
    eligible = sum(c["hard_eligible"] for c in candidates)
    with_overlap = bool(candidates) and all("overlap" in c for c in candidates)
    lines += [f"\n## Candidates ({len(candidates)} found, {eligible} clear the hard bar)\n",
              "Mined on fit+calib, measured on valid. Hard needs valid precision >= 0.98, support >= 200 and your approval.\n",
              "| id | conditions | fit n | fit prec | valid n | valid prec | valid lower95 | hard? |" + (" model alerts it | new lines | new prec |" if with_overlap else ""),
              "|---|---|---|---|---|---|---|---|" + ("---|---|---|" if with_overlap else "")]
    for i, c in enumerate(candidates[:top], start=1):
        cond = " & ".join(f"{x['field']}={x['value']}" for x in c["conditions"])
        lines.append(f"| {candidate_id(c, i)} | {cond} | {c['fit']['support']:,} | {c['fit']['precision']:.3f} | "
                     f"{c['valid']['support']:,} | {c['valid']['precision']:.3f} | {c['valid']['precision_lower95']:.3f} | "
                     f"{'eligible' if c['hard_eligible'] else 'soft'} |"
                     + (f" {c['overlap']['alerted_share']:.0%} | {c['overlap']['new_lines']:,} | {c['overlap']['new_precision']:.3f} |" if with_overlap else ""))
    if with_overlap:
        lines.append("\n`model alerts it`: share of the candidate's valid lines the model already alerts on. `new lines` / `new prec`: "
                     "the lines it does not alert on, and how many of those were cut. A candidate is worth a rule when `new lines` is "
                     "large and `new prec` is high.")
    return "\n".join(lines) + "\n"
