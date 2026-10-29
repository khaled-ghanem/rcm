"""Denial Intelligence: from the payers' answers to a ranked list of where the money is lost and what to do about it.

Pure functions on the outcomes table (rcm.outcomes.ingest). Nothing here names a patient.

Rules that keep the numbers honest:
- Unknown outcomes (no status, no usable amounts) are left out of every rate.
- A segment is only ranked when it has at least `min_lines` lines AND its denial rate is above the portfolio's by more
  than chance (the lower end of its 95% Wilson interval is above the portfolio rate). Smaller or noisier segments are
  counted in `hidden_segments`, never shown as a finding.
- `what_if` is the money the segment would have kept had it been denied at the portfolio's rate. It is an estimate of
  the size of the problem, not a promise.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import pandas as pd

from rcm.outcomes.reasons import REASON_GROUPS, info_for

MIN_LINES = 30
TOP = 10
Z95 = 1.96
DIMENSIONS = ("payer", "service_name", "department", "service_category")
SEGMENT_FILTERS = ("reason_group", "department", "service_name", "service_category")
BREAKDOWN_TOP = 15
MIN_CELL = 20  # the smallest group a breakdown shows (rcm.data.privacy.MIN_CELL)
# what the lines view shows: no payer remark (free text written about the patient's request), no patient field
LINE_COLUMNS = ("row", "request_id", "service_date", "payer", "payer_ar", "department", "department_ar", "service_category",
                "service_code", "service_name", "service_name_ar", "quantity", "amount", "amount_denied", "outcome",
                "reason_group", "reason_text", "reason_text_ar", "chi_codes", "stale_denial", "auditor_light")
FLAGGED = ("red", "yellow")
PARTIAL_MONTH_SHARE = 0.3  # a month with fewer lines than this share of the median month is an edge of the export


def wilson(k: float, n: float, z: float = Z95) -> tuple[float, float]:
    """95% Wilson interval of a proportion. (0, 0) for no lines."""
    if n <= 0:
        return 0.0, 0.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _share(part: float, whole: float) -> float:
    return float(part / whole) if whole else 0.0


def apply_filters(outcomes: pd.DataFrame, from_month: str | None = None, to_month: str | None = None, payer: str | None = None,
                  **segments: str | None) -> pd.DataFrame:
    """Months (inclusive), a payer, and any of `SEGMENT_FILTERS` (reason_group, department, service_name, service_category).

    A reason is not a subset of lines but a question about all of them: "denied for this reason". Every line stays, and
    only the denials with that reason count as denied (their money as lost), so rates keep their denominator (else every
    rate reads 100%) and the trend and breakdowns show where that reason costs money.
    """
    frame = outcomes
    if from_month:
        frame = frame[frame["month"].fillna("") >= from_month]
    if to_month:
        frame = frame[frame["month"].fillna("") <= to_month]
    if payer:
        frame = frame[frame["payer"].eq(payer)]
    for column, value in segments.items():
        if column not in SEGMENT_FILTERS:
            raise KeyError(column)
        if value and column == "reason_group":
            same = frame["reason_group"].eq(value)
            frame = frame.assign(denied=frame["denied"] & same, amount_denied=frame["amount_denied"].where(same, 0.0))
            if "stale_group" in frame:  # lines approved after a rejection code keep that code's group here
                frame = frame.assign(stale_denial=frame["stale_denial"] & frame["stale_group"].eq(value))
        elif value:
            frame = frame[frame[column].eq(value)]
    return frame


def breakdown(df: pd.DataFrame, dim: str, top: int = BREAKDOWN_TOP, min_cell: int = MIN_CELL) -> dict:
    """Where the money is lost along one dimension: every group with at least `min_cell` lines, most money lost first.

    Unlike the opportunities it ranks plain size (no test against the average), so it answers "where", not "what is
    abnormal". Groups under `min_cell` lines are counted in `hidden`, never shown (small cells can point at one patient).
    """
    work = df[df[dim].notna() & df[dim].astype(str).str.strip().ne("")]
    if work.empty:
        return {"rows": [], "hidden": 0}
    lost_total = float(df.loc[df["denied"], "amount_denied"].sum())
    work = work.assign(lost=work["amount_denied"].where(work["denied"], 0.0))
    table = work.groupby(dim).agg(lines=("denied", "size"), denied_lines=("denied", "sum"), amount=("amount", "sum"),
                                  lost=("lost", "sum"))
    shown = table[table["lines"] >= min_cell].sort_values(["lost", "lines"], ascending=False)
    arabic = _labels_ar(df, dim)
    rows = []
    for value, r in shown.head(top).iterrows():
        reason, reason_share = _top_reason(df, dim, value)
        rows.append({"dim": dim, "value": str(value), "value_ar": arabic.get(value, ""), "lines": int(r["lines"]),
                     "denied_lines": int(r["denied_lines"]), "rate": _share(r["denied_lines"], r["lines"]),
                     "amount_denied": float(r["lost"]), "share": _share(r["lost"], lost_total),
                     "top_reason": reason if r["denied_lines"] else None, "top_reason_share": reason_share})
    return {"rows": rows, "hidden": int((table["lines"] < min_cell).sum())}


def denied_lines(df: pd.DataFrame) -> pd.DataFrame:
    """The denied lines of the current view, most money first: what a person opens to act on."""
    columns = [c for c in LINE_COLUMNS if c in df.columns]
    return df.loc[df["denied"], columns].sort_values(["amount_denied", "row"], ascending=[False, True], kind="stable")


def known_lines(outcomes: pd.DataFrame) -> pd.DataFrame:
    return outcomes[outcomes["outcome"].ne("unknown")]


def kpis(df: pd.DataFrame) -> dict:
    lines, amount = len(df), float(df["amount"].sum())
    denied = df[df["denied"]]
    lost = float(denied["amount_denied"].sum())
    low, high = wilson(len(denied), lines)
    addressable = float(denied.loc[denied["reason_group"].map(lambda g: info_for(g).fixability) == "high", "amount_denied"].sum())
    late = df[df["stale_denial"]]
    return {
        "lines": lines, "amount": amount, "denied_lines": int(len(denied)), "amount_denied": lost,
        "rejected_lines": int(df["outcome"].eq("rejected").sum()), "partial_lines": int(df["outcome"].eq("approved_partial").sum()),
        "denial_rate": _share(len(denied), lines), "denial_rate_low": low, "denial_rate_high": high,
        "amount_rate": _share(lost, amount), "addressable_amount": addressable, "addressable_share": _share(addressable, lost),
        "late_approved_lines": int(len(late)), "late_approved_amount": float(late["approved_amount"].fillna(0).sum()),
    }


def trend(df: pd.DataFrame) -> list[dict]:
    dated = df[df["month"].notna()]
    if dated.empty:
        return []
    table = dated.groupby("month").agg(
        lines=("denied", "size"), denied=("denied", "sum"), amount=("amount", "sum"), amount_denied=("amount_denied", "sum")
    ).sort_index()
    edge = table["lines"] < PARTIAL_MONTH_SHARE * table["lines"].median()
    rows = []
    for month, r in table.iterrows():
        rows.append({
            "month": month, "lines": int(r["lines"]), "denied_lines": int(r["denied"]), "rate": _share(r["denied"], r["lines"]),
            "amount": float(r["amount"]), "amount_denied": float(r["amount_denied"]), "partial_month": bool(edge[month]),
        })
    return rows


def by_reason(df: pd.DataFrame) -> list[dict]:
    denied = df[df["denied"]]
    lost = float(denied["amount_denied"].sum())
    rows = []
    for group in REASON_GROUPS:
        part = denied[denied["reason_group"].eq(group)]
        if part.empty:
            continue
        info = info_for(group)
        amount = float(part["amount_denied"].sum())
        rows.append({
            "reason_group": group, "lines": int(len(part)), "amount_denied": amount, "share": _share(amount, lost),
            "owner": info.owner, "fixability": info.fixability, "action": info.action,
        })
    return sorted(rows, key=lambda r: -r["amount_denied"])


def _labels_ar(df: pd.DataFrame, dim: str) -> dict[str, str]:
    twin = f"{dim}_ar"
    if twin not in df.columns:
        return {}
    pairs = df[[dim, twin]].dropna()
    pairs = pairs[pairs[twin].astype(str).str.strip().ne("")].drop_duplicates(subset=[dim])
    return dict(zip(pairs[dim], pairs[twin], strict=True))


def _segments(df: pd.DataFrame, dim: str, flag: pd.Series, baseline: float, amount_baseline: float, min_lines: int) -> tuple[list[dict], int]:
    """Segments of `dim` whose `flag` rate is clearly above `baseline`. Returns (findings, how many were too small or noisy)."""
    work = pd.DataFrame({
        "key": df[dim], "flag": flag.astype(bool), "amount": df["amount"], "lost": df["amount_denied"].where(flag, 0.0),
    }).dropna(subset=["key"])
    work = work[work["key"].astype(str).str.strip().ne("")]
    table = work.groupby("key").agg(lines=("flag", "size"), flagged=("flag", "sum"), amount=("amount", "sum"), lost=("lost", "sum"))
    findings, hidden = [], 0
    for key, r in table.iterrows():
        rate = _share(r["flagged"], r["lines"])
        low, high = wilson(r["flagged"], r["lines"])
        excess = float(r["lost"] - amount_baseline * r["amount"])
        if rate <= baseline or excess <= 0:
            continue
        if r["lines"] < min_lines or low <= baseline:
            hidden += 1
            continue
        findings.append({
            "dim": dim, "value": str(key), "lines": int(r["lines"]), "denied_lines": int(r["flagged"]), "rate": rate,
            "rate_low": low, "rate_high": high, "baseline_rate": baseline, "amount": float(r["amount"]),
            "amount_denied": float(r["lost"]), "what_if": excess,
        })
    return findings, hidden


def _top_reason(df: pd.DataFrame, dim: str, value: str) -> tuple[str, float]:
    """The reason group that costs this segment the most, and its share of the segment's lost money."""
    part = df[df[dim].eq(value) & df["denied"]]
    if part.empty:
        return "no_reason", 0.0
    by_group = part.groupby("reason_group")["amount_denied"].sum().sort_values(ascending=False)
    return str(by_group.index[0]), _share(by_group.iloc[0], by_group.sum())


def opportunities(df: pd.DataFrame, min_lines: int = MIN_LINES, top: int = TOP, dims: Sequence[str] = DIMENSIONS) -> dict:
    """`hotspots`: segments denied more than average, whatever the reason. `by_reason`: the same per reason group, which is
    the actionable form (one owner, one fix). Both ranked by `what_if`."""
    if df.empty:
        return {"hotspots": [], "by_reason": [], "hidden_segments": 0}
    baseline = _share(df["denied"].sum(), len(df))
    amount_baseline = _share(df["amount_denied"].sum(), df["amount"].sum())
    hot, hidden = [], 0
    for dim in dims:
        found, skipped = _segments(df, dim, df["denied"], baseline, amount_baseline, min_lines)
        hidden += skipped
        ar = _labels_ar(df, dim)
        for f in found:
            group, share = _top_reason(df, dim, f["value"])
            info = info_for(group)
            hot.append({**f, "value_ar": ar.get(f["value"], ""), "top_reason": group, "top_reason_share": share,
                        "owner": info.owner, "fixability": info.fixability, "action": info.action})
    specific = []
    denied_groups = df.loc[df["denied"], "reason_group"].unique()
    for group in (g for g in REASON_GROUPS if g in denied_groups):
        flag = df["denied"] & df["reason_group"].eq(group)
        group_baseline = _share(flag.sum(), len(df))
        group_amount = _share(df["amount_denied"].where(flag, 0.0).sum(), df["amount"].sum())
        info = info_for(group)
        for dim in dims:
            found, skipped = _segments(df, dim, flag, group_baseline, group_amount, min_lines)
            hidden += skipped
            ar = _labels_ar(df, dim)
            specific += [{**f, "value_ar": ar.get(f["value"], ""), "reason_group": group, "owner": info.owner,
                          "fixability": info.fixability, "action": info.action} for f in found]
    rank = lambda rows: sorted(rows, key=lambda r: -r["what_if"])[:top]  # noqa: E731
    return {"hotspots": rank(hot), "by_reason": rank(specific), "hidden_segments": hidden}


def backtest(df: pd.DataFrame) -> dict:
    """What the Auditor would have said about these lines had it seen them before submission (it never sees the answers)."""
    assessed = df[df["auditor_assessed"].astype(bool)]
    denied = assessed[assessed["denied"]]
    clean = assessed[~assessed["denied"]]
    caught = denied[denied["auditor_light"].isin(FLAGGED)]
    return {
        "assessed_lines": int(len(assessed)), "denied_lines": int(len(denied)), "caught_lines": int(len(caught)),
        "caught_share": _share(len(caught), len(denied)), "amount_denied": float(denied["amount_denied"].sum()),
        "caught_amount": float(caught["amount_denied"].sum()),
        "caught_amount_share": _share(caught["amount_denied"].sum(), denied["amount_denied"].sum()),
        "false_alarm_share": _share(clean["auditor_light"].isin(FLAGGED).sum(), len(clean)),
    }


def scope(outcomes: pd.DataFrame) -> dict:
    months = sorted(outcomes["month"].dropna().unique())
    return {
        "files": int(outcomes["batch_id"].nunique()) if "batch_id" in outcomes else 1, "lines": int(len(outcomes)),
        "unknown_lines": int(outcomes["outcome"].eq("unknown").sum()), "first_month": months[0] if months else None,
        "last_month": months[-1] if months else None, "months": months,
        "payers": sorted(v for v in outcomes["payer"].dropna().unique() if str(v).strip()),
    }


def build_intelligence(
    outcomes: pd.DataFrame, min_lines: int = MIN_LINES, top: int = TOP, from_month: str | None = None,
    to_month: str | None = None, payer: str | None = None, **segments: str | None,
) -> dict:
    """The whole executive view for the filtered data. `scope` always describes the unfiltered data (it feeds the filters).

    The trend ignores the month filters (it is what one clicks to choose a month); everything else follows every filter.
    """
    if outcomes.empty:
        return {"empty": True}
    df = known_lines(apply_filters(outcomes, from_month, to_month, payer, **segments))
    all_months = known_lines(apply_filters(outcomes, None, None, payer, **segments))
    return {
        "empty": False, "scope": scope(outcomes), "min_lines": min_lines, "kpis": kpis(df) if len(df) else None,
        "trend": trend(all_months), "reasons": by_reason(df), **opportunities(df, min_lines, top), "backtest": backtest(df),
        "breakdowns": {dim: breakdown(df, dim) for dim in DIMENSIONS},
    }
