"""The order of the work: how much of a denied line is likely to come back, and how soon it must be answered.

`expected` = the money denied x the chance the answer is accepted; `score` = expected x urgency (the 15 days of CHI
Executive Regulation art. 90-13 running out), so the default order is "the most money likely recovered today"
(docs/recovery_change_plan.md, C14). The chance has a stated basis, never a bare number:

* **agent**: the line's own finding (an appeal or a correction the agent can make) carries the playbook's confidence;
* **prior**: otherwise a starting estimate by reason code, from an experienced rejections manager's tiers (round 2 of
  the change plan): approval links, contract prices and coding fixes are usually paid; medical necessity often; frequency,
  refills and proof of service only when a condition holds; limits, networks, late filing and true duplicates almost
  never. These are expert estimates, not measurements: each organization's own answered appeals replace them per payer
  and code once there are enough (`learned`, from the payers' answers, change plan C48).

A closed line (the denial is right) has no chance; a line waiting for the payer's answer has nothing to do today.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from rcm.world.official import RESPONSE_DAYS

PRIOR_TIERS: tuple[tuple[float, tuple[str, ...]], ...] = (  # (chance, codes); a code's family stands for its codes
    (0.85, ("BE-1-4", "BE-1-5", "BE-1-3", "BE-1-6", "AD-2-6", "AD-1-1", "AD-1-2", "AD-1-3", "AD-1-4", "SE-1-7", "CV-1-3",
            "SE")),
    (0.65, ("MN", "CV-2-1", "CV-1-4", "CV-1-9", "AD-2-3", "CV-1-5")),
    (0.35, ("CV-3-2", "CV-4-8", "BE-1-2", "CV-3-1", "CV-3-4")),
    (0.03, ("CV-1-8", "CV-1-1", "AD-2-5", "AD-2-4", "BE-1-8")),
)
NO_CODE = 0.5  # a denial in words only: as likely as not until its reason is read
OTHER = 0.5
LAPSED = 0.1  # a deadline gone: a dispute or the settlement center may still hear it, but rarely
SORTS = ("priority", "expected", "amount", "deadline", "payer", "code", "claim")


def prior(code: str | None) -> float:
    if not code:
        return NO_CODE
    for chance, codes in PRIOR_TIERS:
        if code in codes:
            return chance
    for chance, codes in PRIOR_TIERS:
        if code[:2] in codes:
            return chance
    return OTHER


def chance(row: dict[str, Any], learned: Callable[[str, str | None], float | None] | None = None) -> tuple[float, str]:
    """(chance the answer is accepted, basis): measured | agent | prior | closed."""
    if row["bucket"] == "close":
        return 0.0, "closed"
    measured = learned(row["payer"], row["code"]) if learned is not None else None
    if measured is not None:
        return measured, "measured"
    if row["action"] in ("appeal", "correct") and row.get("confidence"):
        return float(row["confidence"]), "agent"
    return prior(row["code"]), "prior"


def urgency(row: dict[str, Any], today: date) -> float:
    """1 with the full 15 days left, up to 2 on the last day; a line waiting for the payer 0; a lapsed one LAPSED."""
    if row.get("waiting"):
        return 0.0
    deadline = row.get("deadline")
    if deadline is None:
        return 1.0
    left = (deadline - today).days
    if left < 0:
        return LAPSED
    return 1.0 + (RESPONSE_DAYS - min(left, RESPONSE_DAYS)) / RESPONSE_DAYS


def annotate(rows: list[dict[str, Any]], today: date | None = None,
             learned: Callable[[str, str | None], float | None] | None = None) -> None:
    """Add `chance`, `basis`, `expected` and `score` to each row, in place."""
    today = today or date.today()
    for row in rows:
        p, basis = chance(row, learned)
        row["chance"], row["basis"] = round(p, 2), basis
        row["expected"] = round(row["at_stake"] * p, 2)
        row["score"] = round(row["expected"] * urgency(row, today), 2)
        # a line whose answer window has gone is worked after every line still in time, whatever its amount
        row["lapsed"] = not row.get("waiting") and row.get("deadline") is not None and row["deadline"] < today


def order(rows: list[dict[str, Any]], sort: str = "priority", descending: bool | None = None) -> list[dict[str, Any]]:
    """A sorted copy. Money sorts are largest first and the others A to Z unless `descending` says otherwise; a line
    with no deadline goes last in the deadline sort."""
    if sort not in SORTS:
        raise ValueError(sort)
    keys: dict[str, Callable[[dict], Any]] = {
        "priority": lambda r: (not r.get("lapsed"), r["score"], r["expected"], r["at_stake"]),
        "expected": lambda r: (r["expected"], r["at_stake"]),
        "amount": lambda r: r["at_stake"],
        "deadline": lambda r: (r["deadline"] is None, r["deadline"] or date.max),
        "payer": lambda r: (r["payer"], -r["at_stake"]),
        "code": lambda r: (r["code"] or "~", -r["at_stake"]),
        "claim": lambda r: (r["claim_ref"], r["item_seq"]),
    }
    money = sort in ("priority", "expected", "amount")
    desc = money if descending is None else descending
    tie = sorted(rows, key=lambda r: (r["claim_ref"], r["item_seq"]))  # stable and predictable among equals
    return sorted(tie, key=keys[sort], reverse=desc)
