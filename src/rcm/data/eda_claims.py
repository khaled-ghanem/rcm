"""eda_claims.py - aggregated-only EDA report for the Saudi RCM claims dataset.

Usage (terminal or Colab):
    python eda_claims.py --input /content/drive/MyDrive/claims.csv --output eda_report.md

From a notebook:
    from claims_parser import load_claims
    from eda_claims import Options, build_report
    df, issues = load_claims("/content/drive/MyDrive/claims.csv")
    print(build_report(df, issues, Options()))

Privacy: the report contains counts and rates only. Groups smaller than --min-cell rows are merged
into "(other)" and cells under the threshold are hidden. It never prints member identifiers, policy
ids, company names or raw clinical text. Reason/remark strings are printed only if they repeat at
least --remark-min-count times (use --top-remarks 0 to switch that off).
"""
from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass

import numpy as np
import pandas as pd

from rcm.data.claims_parser import (
    LEAKY_COLUMNS,
    extract_chi_codes,
    find_acronym_alias_candidates,
    load_claims,
    map_unique,
    payer_is_mapped,
    save_clean,
    value_shape,
)

OUTCOME_ORDER = ["approved_full", "approved_partial", "rejected", "unknown"]
MEANINGFUL_KINDS_EXCLUDED = ("empty", "placeholder")


@dataclass(frozen=True)
class Options:
    min_cell: int = 10          # groups smaller than this are merged / hidden
    fast_minutes: float = 15.0  # decisions within this many minutes count as "fast path"
    top_n: int = 15             # rows shown in ranked tables
    top_remarks: int = 20       # how many frequent reason strings to print (0 = none)
    remark_min_count: int = 50  # a reason string must repeat this often to be printed
    min_service_volume: int = 200  # minimum lines for the "highest rejection rate" service table


# --------------------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------------------
def fmt_int(n: float) -> str:
    return "-" if pd.isna(n) else f"{int(n):,}"


def fmt_pct(x: float, digits: int = 1) -> str:
    return "-" if pd.isna(x) else f"{100 * x:.{digits}f}%"


def safe_div(a: float, b: float) -> float:
    return float(a) / float(b) if b else float("nan")


def _cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def md_table(df: pd.DataFrame) -> str:
    """Render a DataFrame as a markdown table (no external dependency)."""
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join(_cell(v) for v in row) + " |")
    return "\n".join(lines)


def quantile_cells(series: pd.Series, qs=(0.1, 0.25, 0.5, 0.75, 0.9), fmt: str = "{:,.1f}") -> list[str]:
    s = series.dropna()
    if s.empty:
        return ["-"] * len(qs)
    return [fmt.format(v) for v in s.quantile(list(qs))]


def _hidden(n: float, k: int) -> bool:
    return n < k


def _count_cell(n: float, k: int) -> str:
    """Counts below k are hidden as '<k'; an exact zero is not disclosive and is shown."""
    if n == 0:
        return "0"
    return f"<{k}" if _hidden(n, k) else fmt_int(n)


def _rate_cell(num: float, den: float, k: int) -> str:
    return "-" if _hidden(den, k) else fmt_pct(safe_div(num, den))


def _valid(df: pd.DataFrame) -> pd.DataFrame:
    """Rows whose outcome is known."""
    return df[df["outcome"] != "unknown"]


# --------------------------------------------------------------------------------------
# Generic aggregated rate table
# --------------------------------------------------------------------------------------
_RATE_SUMS = ["_n", "_rej", "_cut", "_req", "_req_cut", "_icd"]


def _label_index(index: pd.Index) -> list[str]:
    return [" / ".join(map(str, i)) if isinstance(i, tuple) else str(i) for i in index]


def rate_table(
    df: pd.DataFrame, by, opts: Options, label: str, top_n: int | None = None, sort_by: str = "_n",
    min_n: int | None = None, ascending: bool = False,
) -> tuple[pd.DataFrame, str]:
    """Counts and rates per group of `by` (known outcomes only), with small groups merged.

    Returns (table, footnote).
    """
    valid = _valid(df)
    if valid.empty:
        return pd.DataFrame(columns=[label]), ""
    work = pd.DataFrame(index=valid.index)
    work["_n"] = 1
    work["_rej"] = valid["target_reject"].astype(int)
    work["_cut"] = valid["target_any_cut"].astype(int)
    work["_req"] = valid["request_amount"].fillna(0.0)
    work["_req_cut"] = work["_req"].where(valid["target_any_cut"], 0.0)
    work["_icd"] = valid["has_icd"].astype(int)
    keys = [by] if isinstance(by, str) else list(by)
    for key in keys:
        work[key] = valid[key]
    agg = work.groupby(keys, observed=True, dropna=False)[_RATE_SUMS].sum()
    agg.index = _label_index(agg.index)

    k = opts.min_cell
    small = agg["_n"] < k
    other = agg[small].sum()
    agg = agg[~small]
    if min_n is not None:
        agg = agg[agg["_n"] >= min_n]
    total_groups = len(agg)
    agg = agg.sort_values(sort_by, ascending=ascending, kind="mergesort")
    if top_n is not None:
        agg = agg.head(top_n)
    if small.any():
        agg.loc["(other: groups under %d rows)" % k] = other

    table = pd.DataFrame(
        {
            label: agg.index,
            "n": [_count_cell(n, k) for n in agg["_n"]],
            "reject": [_rate_cell(a, n, k) for a, n in zip(agg["_rej"], agg["_n"])],
            "any cut": [_rate_cell(a, n, k) for a, n in zip(agg["_cut"], agg["_n"])],
            "cut amount": [_rate_cell(a, n, k) if n else "-" for a, n in zip(agg["_req_cut"], agg["_req"])],
            "has ICD": [_rate_cell(a, n, k) for a, n in zip(agg["_icd"], agg["_n"])],
        }
    )
    note = ""
    if top_n is not None and total_groups > top_n:
        note = f"_Showing top {top_n} of {total_groups} groups._"
    return table, note


def _table_block(title: str, table: pd.DataFrame, note: str = "") -> list[str]:
    lines = [f"**{title}**", ""]
    lines.append(md_table(table) if len(table) else "_no rows_")
    if note:
        lines += ["", note]
    return lines + [""]


# --------------------------------------------------------------------------------------
# Summary block (the numbers to paste back)
# --------------------------------------------------------------------------------------
def _group_stats(df: pd.DataFrame) -> dict:
    has_group = df[df["request_group_id"].notna()]
    grp = has_group.groupby("request_group_id")
    n_groups = int(grp.ngroups)
    multi_visit = int((grp["visit_dt"].nunique(dropna=False) > 1).sum())
    valid = _valid(has_group)
    outcome_n = valid.groupby("request_group_id")["outcome"].nunique()
    mixed = int((outcome_n > 1).sum())
    return {
        "n_groups": n_groups,
        "multi_visit": multi_visit,
        "mixed_outcome": mixed,
        "groups_with_outcome": int(len(outcome_n)),
    }


def compute_summary(df: pd.DataFrame, issues: dict, opts: Options) -> list[tuple[str, str]]:
    n = len(df)
    valid = _valid(df)
    nv = len(valid)
    cut = valid[valid["target_any_cut"]]
    rejected = df[df["outcome"] == "rejected"]
    full = df[df["outcome"] == "approved_full"]
    stats = _group_stats(df)
    out: list[tuple[str, str]] = []

    out.append(("Service lines", fmt_int(n)))
    out.append(("Request groups (SubRequest prefix)", fmt_int(stats["n_groups"])))
    info = issues["date_order"]
    out.append(("Date order used", f"{info['used']}" + (" (assumed: all dates ambiguous)" if info.get("assumed") else "")))
    mix = ", ".join(f"{o} {fmt_pct(safe_div((df['outcome'] == o).sum(), n))}" for o in OUTCOME_ORDER)
    out.append(("Outcome mix", mix))
    out.append((
        "Share of requested amount in cut lines (rejected or partial)",
        fmt_pct(safe_div(valid.loc[valid["target_any_cut"], "request_amount"].sum(), valid["request_amount"].sum())),
    ))
    out.append((
        "Status vs amounts contradictions (strict: approved with 0 money, partial that is not partial, rejected with money)",
        f"{fmt_int(df['status_amount_conflict'].sum())} ({fmt_pct(df['status_amount_conflict'].mean())} of lines)",
    ))
    out.append((
        "Approved lines paid less than requested (co-pay / price adjustment?)",
        f"{fmt_int(df['approved_reduced'].sum())} ({fmt_pct(safe_div(df['approved_reduced'].sum(), len(full)))} of approved_full lines)",
    ))
    out.append((
        "Approved lines carrying a CHI rejection code (stale denial, probably appealed)",
        f"{fmt_int(df['stale_denial'].sum())} ({fmt_pct(safe_div(df['stale_denial'].sum(), len(full)))} of approved_full lines)",
    ))
    out.append((
        "Approved lines whose rejection_reason reads like a rejection but has no code (stale text, a separate doubtful class)",
        f"{fmt_int(df['stale_text'].sum())} ({fmt_pct(safe_div(df['stale_text'].sum(), len(full)))} of approved_full lines)",
    ))
    excl = df.loc[df["exclude_reason"] != "", "exclude_reason"].value_counts()
    out.append((
        "Training-eligible lines (label quality)",
        f"{fmt_pct(df['train_eligible'].mean())}; excluded: "
        + (", ".join(f"{k} {fmt_int(v)}" for k, v in excl.items()) or "none"),
    ))
    split = df["split"].value_counts()
    out.append(("Time split (lines)",
                ", ".join(f"{name} {fmt_int(split.get(name, 0))}" for name in ("train", "valid", "test_no_clinical", "dropped"))))
    out.append(("Months per split", "; ".join(f"{k}: {', '.join(v) or '-'}" for k, v in issues.get("split_months", {}).items())))
    ptype = df["payer_type"].value_counts()
    out.append(("Payer type (lines)", ", ".join(f"{k} {fmt_int(v)}" for k, v in ptype.items())))
    out.append(("Months flagged as ICD capture defects (icd_reliable False)",
                f"{', '.join(issues.get('icd_defect_months', [])) or 'none'} "
                f"({fmt_pct(1 - df['icd_reliable'].mean())} of lines)"))
    non_empty_age = df["age_text"].ne("")
    out.append(("Age: non-empty / parsed (of non-empty)",
                f"{fmt_pct(non_empty_age.mean())} / {fmt_pct(safe_div(df['has_age'].sum(), non_empty_age.sum()))}"))
    non_empty_grade = df["grade_text"].ne("")
    out.append(("Grade: co-pay % parsed (of non-empty)",
                fmt_pct(safe_div(df['copay_pct'].notna().sum(), non_empty_grade.sum()))))
    out.append(("Distinct payers: raw first segment -> unified", f"{df['payer_head'].nunique()} -> {df['payer'].nunique()}"))
    out.append(("Distinct services: raw name -> canonical -> unified by code",
                f"{df['service_name'].nunique():,} -> {df['service_name_canonical'].nunique():,} -> {df['service_key'].nunique():,}"))
    groups = df.loc[df["outcome"].isin(["rejected", "approved_partial"]), "reason_group"].value_counts(normalize=True)
    out.append(("Cut lines by reason group",
                ", ".join(f"{g} {fmt_pct(v)}" for g, v in groups.items()) or "-"))
    out.append(("Has ICD / chief complaint text / age (all lines)",
                f"{fmt_pct(df['has_icd'].mean())} / {fmt_pct(df['has_text'].mean())} / {fmt_pct(df['has_age'].mean())}"))
    out.append(("Has ICD: approved_full vs rejected",
                f"{fmt_pct(full['has_icd'].mean())} vs {fmt_pct(rejected['has_icd'].mean())}"))
    none_clin = ~(df["has_icd"] | df["has_text"] | df["has_age"])
    out.append(("Lines with no ICD, no text and no age", fmt_pct(none_clin.mean())))
    cut_all = df[df["outcome"].isin(["rejected", "approved_partial"])]
    out.append(("Cut lines with a usable reason text", fmt_pct(safe_div((cut_all["reason_source"] != "none").sum(), len(cut_all)))))
    out.append(("Cut lines with a CHI-style code", fmt_pct(safe_div(cut_all["chi_code"].notna().sum(), len(cut_all)))))
    out.append(("Cut lines with non-empty rejection_reason column",
                fmt_pct(safe_div((~cut_all["rejection_reason_kind"].isin(MEANINGFUL_KINDS_EXCLUDED)).sum(), len(cut_all)))))
    out.append(("Approved_full lines carrying a meaningful remark",
                fmt_pct(safe_div((~full["remarks_kind"].isin(MEANINGFUL_KINDS_EXCLUDED)).sum(), len(full)))))
    fast = df["post_decision_minutes"].between(0, opts.fast_minutes)
    out.append((f"Decided within {opts.fast_minutes:g} min (fast path)", fmt_pct(safe_div(fast.sum(), df["post_decision_minutes"].notna().sum()))))
    out.append(("Request groups with mixed outcomes", fmt_pct(safe_div(stats["mixed_outcome"], stats["groups_with_outcome"]))))
    out.append(("Request groups with more than one VisitDateTime", fmt_pct(safe_div(stats["multi_visit"], stats["n_groups"]))))
    dup = df["dup_service_in_request"]
    dup_only = dup & ~df["dup_code_in_request"]
    out.append(("Lines in duplicate-service sets (same request, same canonical name)",
                f"{fmt_pct(dup.mean())} ({fmt_pct(dup_only.mean())} would be missed by a ServiceCode-only rule)"))
    out.append(("Non-insurance lines (pattern match)", fmt_int(df["is_non_insurance"].sum())))
    lag = df["visit_to_request_hours"]
    out.append(("Visit-to-request lag (median hours), negative lags",
                f"{lag.median():.2f} h, {fmt_int((lag < 0).sum())}" if lag.notna().any() else "-"))
    bad = {k: v for k, v in issues["unparseable"].items() if v}
    out.append(("Unparseable values (column: count)", ", ".join(f"{k}: {v}" for k, v in bad.items()) or "none"))
    return out


# --------------------------------------------------------------------------------------
# Sections
# --------------------------------------------------------------------------------------
def section_labels(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = ["## 1. Labels and outcome", ""]
    k = opts.min_cell
    status = df["status"].replace("", "(empty)").value_counts()
    t = pd.DataFrame({"LastStatus": status.index, "n": [_count_cell(v, k) for v in status.values],
                      "share": [fmt_pct(v / len(df)) for v in status.values]}).head(10)
    lines += _table_block("LastStatus values (top 10)", t)

    counts = df["outcome"].value_counts().reindex(OUTCOME_ORDER, fill_value=0)
    amount = df.groupby("outcome")["request_amount"].sum().reindex(OUTCOME_ORDER, fill_value=0.0)
    t = pd.DataFrame({"outcome": OUTCOME_ORDER, "n": [_count_cell(v, k) for v in counts.values],
                      "share of lines": [fmt_pct(v / len(df)) for v in counts.values],
                      "share of requested amount": [fmt_pct(safe_div(a, amount.sum())) for a in amount.values]})
    lines += _table_block("Final outcome (status first, amounts as fallback)", t)

    cross = pd.crosstab(df["outcome_from_status"], df["outcome_from_amounts"])
    cross = cross.reindex(index=[o for o in OUTCOME_ORDER if o in cross.index],
                          columns=[o for o in OUTCOME_ORDER if o in cross.columns])
    t = cross.reset_index().rename(columns={"outcome_from_status": "status says \\ amounts say"})
    for col in t.columns[1:]:
        t[col] = [_count_cell(v, k) for v in t[col]]
    lines += _table_block("Status vs a naive amounts rule (off-diagonal cells are NOT label errors: co-pay and "
                          "contracted prices lower the approved amount of fully approved lines)", t)

    conflicts = df.loc[df["conflict_type"].ne(""), "conflict_type"].value_counts()
    t = pd.DataFrame({"strict contradiction": conflicts.index, "lines": [_count_cell(v, k) for v in conflicts.values],
                      "share of lines": [fmt_pct(v / len(df)) for v in conflicts.values]})
    lines += _table_block("Strict contradictions (these lines are excluded from training)", t)

    full_lines = df[df["outcome"] == "approved_full"]
    reduced = full_lines[full_lines["approved_reduced"]]
    lines += [f"Fully approved lines paid less than requested: {_count_cell(len(reduced), k)} "
              f"({_rate_cell(len(reduced), len(full_lines), k)} of fully approved lines); approved/requested ratio "
              "(p10, p25, p50, p75, p90): " + ", ".join(quantile_cells(reduced["approved_ratio"], fmt="{:.2f}")), ""]
    work = full_lines.assign(copay=full_lines["copay_pct"].map(lambda v: "unknown" if pd.isna(v) else f"{v:g}%"))
    agg = work.groupby("copay").agg(lines=("approved_reduced", "size"), reduced=("approved_reduced", "sum"))
    agg["median_ratio"] = reduced.groupby(reduced["copay_pct"].map(lambda v: "unknown" if pd.isna(v) else f"{v:g}%"))["approved_ratio"].median()
    agg = agg[agg["lines"] >= k].sort_values("lines", ascending=False).head(opts.top_n)
    t = pd.DataFrame({
        "co-pay": agg.index, "approved_full lines": [fmt_int(v) for v in agg["lines"]],
        "paid less than requested": [_rate_cell(r, n, k) for r, n in zip(agg["reduced"], agg["lines"])],
        "median ratio of those": [("-" if pd.isna(v) else f"{v:.2f}") for v in agg["median_ratio"]],
    })
    lines += _table_block("Paid-less-than-requested by co-pay (a median ratio near 1 - co-pay confirms the co-pay explanation)", t)

    partial = df[df["outcome"] == "approved_partial"]
    ratio = (partial["approved_amount"] / partial["request_amount"]).replace([np.inf, -np.inf], np.nan)
    if len(partial) >= k:
        lines += ["**Approved/requested amount ratio on partial lines** (p10, p25, p50, p75, p90): "
                  + ", ".join(quantile_cells(ratio, fmt="{:.2f}")), ""]
    full = df[df["outcome"] == "approved_full"]
    lines += [f"Approved lines where approved quantity is below requested quantity: {_count_cell(full['qty_cut'].sum(), k)}", ""]
    return lines


def section_clinical(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = ["## 2. Clinical fields and fill rates", ""]
    k = opts.min_cell
    rows = []
    for outcome in OUTCOME_ORDER:
        sub = df[df["outcome"] == outcome]
        if sub.empty:
            continue
        n = len(sub)
        meaningful_rr = ~sub["rejection_reason_kind"].isin(MEANINGFUL_KINDS_EXCLUDED)
        meaningful_rm = ~sub["remarks_kind"].isin(MEANINGFUL_KINDS_EXCLUDED)
        rows.append({
            "outcome": outcome, "n": _count_cell(n, k),
            "ICD": _rate_cell(sub["has_icd"].sum(), n, k), "text": _rate_cell(sub["has_text"].sum(), n, k),
            "age": _rate_cell(sub["has_age"].sum(), n, k),
            "rejection_reason non-empty": _rate_cell(meaningful_rr.sum(), n, k),
            "remarks non-empty": _rate_cell(meaningful_rm.sum(), n, k),
        })
    lines += _table_block("Fill rate by outcome", pd.DataFrame(rows))

    pattern = (
        np.where(df["has_icd"], "ICD", "-") + "+" + np.where(df["has_text"], "text", "-")
        + "+" + np.where(df["has_age"], "age", "-")
    )
    work = df.assign(clinical_pattern=pattern)
    t, note = rate_table(work, "clinical_pattern", opts, "ICD+text+age")
    lines += _table_block("Outcome by which clinical fields are present", t, note)

    with_icd = df[df["has_icd"] & df["icd_category"].notna()]
    if len(with_icd) >= k:
        t, note = rate_table(with_icd, "icd_category", opts, "ICD category (3 chars)", top_n=opts.top_n)
        lines += _table_block("Most frequent ICD categories", t, note)
        lines += [f"ICD format valid among lines with an ICD: {fmt_pct(with_icd['icd_format_ok'].mean())}", ""]
    with_text = df[df["has_text"]]
    if len(with_text) >= k:
        lines += ["**Chief complaint length in characters** (p10, p25, p50, p75, p90): "
                  + ", ".join(quantile_cells(with_text["chief_len"], fmt="{:,.0f}")), ""]
    return lines


def _stale_text_block(df: pd.DataFrame, full: pd.DataFrame, cut: pd.DataFrame, opts: Options) -> list[str]:
    """Approved lines whose rejection_reason reads like a rejection (no code): a second doubtful class."""
    k = opts.min_cell
    text = full[full["stale_text"]]
    lines = [f"**Stale text** (fully approved lines with rejection-like wording and no code): {_count_cell(len(text), k)} "
             f"({_rate_cell(len(text), len(full), k)} of approved_full). Excluded from training, separately from stale denials."]
    if len(text) >= k:
        cut_groups = set(cut["request_key"].dropna())
        rows = []
        for name, frame in (("stale denial (code)", full[full["stale_denial"]]),
                            ("stale text (no code)", text),
                            ("other approved_full", full[~full["stale_denial"] & ~full["stale_text"]])):
            if len(frame) < k:
                continue
            mins = frame["post_decision_minutes"].where(frame["post_decision_minutes"] >= 0)
            rows.append([name, fmt_int(len(frame)),
                         _rate_cell(frame["request_key"].isin(cut_groups).sum(), len(frame), k)]
                        + quantile_cells(mins, qs=(0.5, 0.9)))
        lines += ["", *_table_block(
            "Do the two stale classes differ from normal approvals? (a high share in a request that also has a cut line "
            "means the text may be copied at request level; slow decisions mean re-evaluation or appeal)",
            pd.DataFrame(rows, columns=["class", "lines", "request also has a cut line", "p50 minutes", "p90 minutes"]))]
    else:
        lines.append("")
    return lines


def section_reasons(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = ["## 3. Rejection reasons and remarks", ""]
    k = opts.min_cell
    cut = df[df["outcome"].isin(["rejected", "approved_partial"])]
    full = df[df["outcome"] == "approved_full"]

    def kinds(frame: pd.DataFrame, col: str) -> pd.Series:
        return frame[col].value_counts()

    kind_names = sorted(set(df["rejection_reason_kind"]) | set(df["remarks_kind"]))
    rows = []
    for name in kind_names:
        rows.append({
            "text kind": name,
            "rejection_reason (cut)": _count_cell(kinds(cut, "rejection_reason_kind").get(name, 0), k),
            "rejection_reason (approved_full)": _count_cell(kinds(full, "rejection_reason_kind").get(name, 0), k),
            "remarks (cut)": _count_cell(kinds(cut, "remarks_kind").get(name, 0), k),
            "remarks (approved_full)": _count_cell(kinds(full, "remarks_kind").get(name, 0), k),
        })
    lines += _table_block("What the two text columns contain, by outcome", pd.DataFrame(rows))

    n_cut = len(cut)
    src = cut["reason_source"].value_counts()
    t = pd.DataFrame({
        "usable reason comes from": ["rejection_reason", "remarks", "none"],
        "cut lines": [_count_cell(src.get(s, 0), k) for s in ("rejection_reason", "remarks", "none")],
        "share": [_rate_cell(src.get(s, 0), n_cut, k) for s in ("rejection_reason", "remarks", "none")],
    })
    lines += _table_block("Where the reason of a cut line can be found", t)

    all_codes = cut.loc[cut["n_chi_codes"] > 0, "chi_codes"].str.split("|").explode()
    codes = all_codes.value_counts()
    codes = codes[codes >= k].head(25)
    t = pd.DataFrame({"CHI-style code": codes.index, "cut lines": [fmt_int(v) for v in codes.values],
                      "share of cut lines": [fmt_pct(safe_div(v, n_cut)) for v in codes.values]})
    lines += _table_block("Most frequent CHI-style codes, counted in every position (top 25)", t)

    n_codes = cut["n_chi_codes"].clip(upper=3).value_counts().sort_index()
    t = pd.DataFrame({"codes on the line": ["none" if i == 0 else ("3 or more" if i == 3 else str(i)) for i in n_codes.index],
                      "cut lines": [_count_cell(v, k) for v in n_codes.values],
                      "share": [_rate_cell(v, n_cut, k) for v in n_codes.values]})
    lines += _table_block("How many distinct CHI codes a cut line carries (several codes = multi-label target)", t)

    family = cut["chi_family"].fillna("(no code)").value_counts()
    t = pd.DataFrame({"first code's family": family.index, "cut lines": [_count_cell(v, k) for v in family.values],
                      "share": [_rate_cell(v, n_cut, k) for v in family.values]})
    lines += _table_block("Family of the first CHI code (MN medical necessity, SE documentation, CV coverage, BE billing, AD admin)", t)

    groups = cut["reason_group"].value_counts()
    t = pd.DataFrame({"reason group": groups.index, "cut lines": [_count_cell(v, k) for v in groups.values],
                      "share of cut lines": [_rate_cell(v, n_cut, k) for v in groups.values]})
    lines += _table_block("Which part of the system can explain a cut: history_dependent needs the member's earlier "
                          "visits, medical_necessity / documentation are the model's job, the rest are payer rules", t)

    stale = full[full["stale_denial"]]
    lines += [f"**Stale denials** (fully approved lines whose rejection_reason holds a CHI code): {_count_cell(len(stale), k)} "
              f"({_rate_cell(len(stale), len(full), k)} of approved_full). They are excluded from training until checked."]
    if len(stale) >= k:
        mins = [full.loc[~full["stale_denial"], "post_decision_minutes"], stale["post_decision_minutes"]]
        t = pd.DataFrame([[name] + quantile_cells(m.where(m >= 0), qs=(0.1, 0.5, 0.9)) for name, m in
                          zip(["other approved_full lines", "stale denials"], mins)],
                         columns=["decision time (minutes)", "p10", "p50", "p90"])
        lines += ["", *_table_block("Are stale denials slower? (much slower = re-evaluated or appealed)", t)]
        stale_codes = map_unique(stale["rejection_reason_norm"], extract_chi_codes).explode().dropna()
        top = stale_codes.value_counts()
        top = top[top >= k].head(10)
        lines += _table_block("Codes found on stale denials (top 10)", pd.DataFrame(
            {"code": top.index, "lines": [fmt_int(v) for v in top.values]}))
    else:
        lines.append("")

    lines += _stale_text_block(df, full, cut, opts)

    f_meaning = full[~full["remarks_kind"].isin(MEANINGFUL_KINDS_EXCLUDED)]
    groups_with_cut = set(cut["request_group_id"].dropna())
    in_cut_groups = f_meaning["request_group_id"].isin(groups_with_cut).sum()
    lines += [
        f"Approved_full lines with a meaningful remark: {_count_cell(len(f_meaning), k)}; "
        f"of those, in a request that also contains a cut line: {_count_cell(in_cut_groups, k)}. "
        "A large share means remarks are request-level and must not be used as line labels.", "",
    ]

    if opts.top_remarks > 0:
        threshold = max(k, opts.remark_min_count)
        texts = cut.loc[cut["reason_source"] != "none", "reason_text"].value_counts()
        texts = texts[texts >= threshold].head(opts.top_remarks)
        t = pd.DataFrame({
            "reason text (truncated to 100 chars)": [t_[:100] for t_ in texts.index],
            "cut lines": [fmt_int(v) for v in texts.values],
        })
        lines += _table_block(f"Most frequent reason strings (only strings repeated at least {threshold} times)", t)

        nocode = cut[cut["reason_source"].ne("none") & cut["chi_code"].isna()]
        texts = nocode["reason_text"].value_counts()
        texts = texts[texts >= threshold].head(opts.top_remarks)
        t = pd.DataFrame({"reason text without a CHI code (truncated to 100 chars)": [t_[:100] for t_ in texts.index],
                          "cut lines": [fmt_int(v) for v in texts.values]})
        lines += _table_block(f"Most frequent cut-line reasons that have NO code ({_count_cell(len(nocode), k)} lines; "
                              "map the frequent ones to a reason group)", t)

        approved_text = full.loc[full["rejection_reason_kind"].isin(["free_text", "chi_code"]), "rejection_reason_norm"]
        texts = approved_text.value_counts()
        texts = texts[texts >= threshold].head(opts.top_remarks)
        t = pd.DataFrame({
            "rejection_reason text on approved lines (truncated to 100 chars)": [t_[:100] for t_ in texts.index],
            "approved lines": [fmt_int(v) for v in texts.values],
        })
        lines += _table_block(
            f"What the rejection_reason column says on fully approved lines (strings repeated at least {threshold} times); "
            "approval boilerplate variants show up here and can be added to the classifier", t)
    return lines


def section_timing(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = ["## 4. Decision timing (diagnostic only - post-decision, never a feature)", ""]
    k = opts.min_cell
    minutes = df["post_decision_minutes"]
    lines += [
        f"Decision time available for {fmt_int(minutes.notna().sum())} lines; negative values: {fmt_int((minutes < 0).sum())}; "
        f"fast-path threshold: {opts.fast_minutes:g} minutes.", "",
    ]
    rows = []
    for outcome in OUTCOME_ORDER[:3]:
        sub = df.loc[df["outcome"] == outcome, "post_decision_minutes"]
        if len(sub.dropna()) < k:
            continue
        rows.append([outcome, fmt_int(sub.notna().sum())] + quantile_cells(sub.where(sub >= 0), qs=(0.1, 0.5, 0.9)))
    lines += _table_block("Minutes from request to decision (p10, p50, p90)",
                          pd.DataFrame(rows, columns=["outcome", "n", "p10", "p50", "p90"]))

    timed = df[df["post_decision_minutes"].between(0, np.inf)]
    work = timed.assign(path=np.where(timed["post_decision_minutes"] <= opts.fast_minutes, "fast", "slow"))
    t, note = rate_table(work, "path", opts, "decision path")
    lines += _table_block("Outcome by decision path", t, note)
    t, note = rate_table(work, ["payer", "path"], opts, "payer / path", top_n=opts.top_n * 2)
    lines += _table_block("Decision path by payer", t, note)

    lag = df["visit_to_request_hours"]
    if lag.notna().any():
        lines += ["**Hours from visit to request** (p10, p25, p50, p75, p90): " + ", ".join(quantile_cells(lag, fmt="{:,.2f}")),
                  f"Requests made more than 24 hours after the visit: {_count_cell((lag > 24).sum(), k)}; "
                  f"requests before the visit: {_count_cell((lag < 0).sum(), k)}", ""]
    return lines


def section_groups(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = ["## 5. Request groups (SubRequest prefix)", ""]
    k = opts.min_cell
    has_group = df[df["request_group_id"].notna()]
    grp = has_group.groupby("request_group_id")
    sizes = grp.size()
    lines += [f"Groups: {fmt_int(len(sizes))}; lines per group (p10, p25, p50, p75, p90): "
              + ", ".join(quantile_cells(sizes, fmt="{:,.0f}")), ""]
    checks = {"VisitDateTime": "visit_dt", "payer": "payer_text", "company": "company_name",
              "department": "department", "grade": "grade_text", "service suffixes": "request_suffix"}
    by_prefix = grp[list(checks.values())].nunique(dropna=False)
    keyed = df[df["request_key"].notna()].groupby("request_key")
    by_key = keyed[list(checks.values())].nunique(dropna=False)
    rows = [{"inside one group": label,
             "prefix: groups with more than one value": _count_cell((by_prefix[col] > 1).sum(), k),
             "prefix: share": _rate_cell((by_prefix[col] > 1).sum(), len(by_prefix), k),
             "prefix + visit time: share": _rate_cell((by_key[col] > 1).sum(), len(by_key), k)}
            for label, col in checks.items()]
    lines += _table_block("Does the prefix really identify one visit? (request_key = prefix + visit time is used "
                          "for duplicate detection)", pd.DataFrame(rows))
    lines += [f"Request keys (prefix + visit time): {fmt_int(len(by_key))} vs {fmt_int(len(by_prefix))} prefixes", ""]

    valid = _valid(has_group)
    per_group = valid.groupby("request_group_id").agg(n=("outcome", "size"), kinds=("outcome", "nunique"),
                                                      cut=("target_any_cut", "sum"))
    multi = per_group[per_group["n"] > 1]
    rows = [
        {"groups with several known lines": _count_cell(len(multi), k),
         "all lines same outcome": _rate_cell((multi["kinds"] == 1).sum(), len(multi), k),
         "mixed outcomes": _rate_cell((multi["kinds"] > 1).sum(), len(multi), k),
         "every line cut": _rate_cell((multi["cut"] == multi["n"]).sum(), len(multi), k)}
    ]
    lines += _table_block("Outcome heterogeneity inside a request (decides line-level vs request-level labels)", pd.DataFrame(rows))
    return lines


def section_segments(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = ["## 6. Segments", ""]
    work = df.assign(
        grade_bucket=df["copay_pct"].map(lambda v: "-" if pd.isna(v) else f"{v:g}%").str.cat(
            df["cap_sar"].map(lambda v: "-" if pd.isna(v) else f"{v:g}"), sep=" cap "),
        month=df["event_month"].fillna("(no date)"),
        line_kind=np.where(df["is_pharmacy"], "pharmacy", "other"),
    )
    for title, col, label in (
        ("By payer (unified name, see the normalization review)", "payer", "payer"),
        ("By service category", "service_category", "service category"),
        ("By department", "department", "department"),
        ("By grade (co-pay and cap)", "grade_bucket", "co-pay / cap"),
        ("Pharmacy vs other", "line_kind", "kind"),
    ):
        t, note = rate_table(work, col, opts, label, top_n=opts.top_n)
        lines += _table_block(title, t, note)
    t, note = rate_table(work, "month", opts, "month", top_n=36, sort_by="_n")
    t = t.sort_values("month", kind="mergesort")
    lines += _table_block("By month of request (use this to choose the temporal split)", t, note)

    pharm = df[df["is_pharmacy"] & df["request_qty"].notna()]
    if len(pharm) >= opts.min_cell:
        bucket = pd.cut(pharm["request_qty"], [0, 1, 2, 3, 5, 11, np.inf],
                        labels=["1", "2", "3", "4-5", "6-11", "12+"], include_lowest=False).astype(str)
        sub = pharm.assign(qty_bucket=bucket, no_clinical=np.where(~(pharm["has_icd"] | pharm["has_text"]), "no ICD/text", "has ICD or text"))
        t, note = rate_table(sub, ["no_clinical", "qty_bucket"], opts, "clinical / quantity", top_n=40, sort_by="_n")
        lines += _table_block("Pharmacy requested quantity vs missing clinical fields (chronic-refill pattern)", t, note)
    return lines


def section_services(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = ["## 7. Services", ""]
    t, note = rate_table(df, "service_key", opts, "service (unified name)", top_n=25)
    lines += _table_block("Highest volume services", t, note)
    floor = max(opts.min_cell, opts.min_service_volume)
    t, note = rate_table(df, "service_key", opts, "service (unified name)", top_n=25,
                         sort_by="_rej", min_n=floor)
    lines += _table_block(f"Services with the most rejected lines (services with at least {floor} lines)", t, note)

    k = opts.min_cell
    healthy = _valid(df[~df["clinical_defect"]])
    top_services = healthy["service_key"].value_counts().head(opts.top_n).index
    sub = healthy[healthy["service_key"].isin(top_services)]
    counts = sub.groupby(["service_key", "has_icd"])["target_reject"].agg(n="size", rej="sum")
    rows = []
    for name in top_services:
        cells = []
        for flag in (True, False):
            n, rej = (counts.loc[(name, flag)] if (name, flag) in counts.index else (0, 0))
            cells.append(_rate_cell(rej, n, k))
        rows.append([name[:50]] + cells)
    lines += _table_block("Reject rate with and without an ICD for the highest volume services, healthy months only "
                          "(a big gap means the diagnosis is what justifies the service)",
                          pd.DataFrame(rows, columns=["service", "reject (has ICD)", "reject (no ICD)"]))

    by_code = df[df["service_code"].ne("")].groupby(["service_code", "service_name_canonical"]).agg(
        lines=("service_code", "size"), first=("event_month", "min"), last=("event_month", "max")).reset_index()
    multi = by_code.groupby("service_code").filter(lambda g: len(g) > 1)
    if len(multi):
        totals = multi.groupby("service_code")["lines"].sum().sort_values(ascending=False)
        rows = []
        for code in totals.index[: opts.top_n]:
            g = multi[multi["service_code"] == code].sort_values("first")
            rows.append([code, fmt_int(totals[code]), "; ".join(
                f"{r.service_name_canonical[:45]} ({r.first}..{r.last}, {fmt_int(r.lines)})" for r in g.head(3).itertuples())])
        lines += _table_block(
            f"Renamed services: ServiceCodes that appear under more than one name ({len(totals):,} codes). "
            "The unified name uses the most frequent one",
            pd.DataFrame(rows, columns=["ServiceCode", "lines", "names (first..last month, lines)"]))
    else:
        lines += ["No ServiceCode appears under more than one name.", ""]

    names = by_code.groupby("service_name_canonical").agg(codes=("service_code", "nunique"), lines=("lines", "sum"))
    names = names[names["codes"] > 1].sort_values("lines", ascending=False).head(opts.top_n)
    if len(names):
        lines += _table_block("Names used by more than one ServiceCode (same service coded twice?)", pd.DataFrame(
            {"service": [n[:60] for n in names.index], "codes": names["codes"].tolist(),
             "lines": [fmt_int(v) for v in names["lines"]]}))
    return lines


def section_duplicates(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = ["## 8. Duplicate services inside a request", ""]
    k = opts.min_cell
    dup = df[df["dup_service_in_request"]]
    sets = dup.groupby(["request_key", "service_key"]).agg(
        lines=("service_code", "size"), categories=("service_category", "nunique"),
        codes=("service_code", "nunique"))
    rows = [{
        "duplicate sets": _count_cell(len(sets), k),
        "lines in them": _count_cell(len(dup), k),
        "sets with different ServiceCodes": _count_cell((sets["codes"] > 1).sum(), k),
        "sets across service categories": _count_cell((sets["categories"] > 1).sum(), k),
        "lines also caught by exact ServiceCode rule": _count_cell(df["dup_code_in_request"].sum(), k),
    }]
    lines += _table_block("Duplicate sets (same request key = prefix + visit time, same unified service)", pd.DataFrame(rows))

    work = df.assign(dup=np.where(df["dup_service_in_request"], "in duplicate set", "not duplicated"))
    t, note = rate_table(work, "dup", opts, "line")
    lines += _table_block("Outcome for duplicated vs other lines", t, note)

    ordered = dup.sort_values(["request_key", "service_key", "service_dt"], kind="mergesort")
    position = ordered.groupby(["request_key", "service_key"]).cumcount() + 1
    pos_label = position.clip(upper=3).map({1: "1st in the set", 2: "2nd in the set", 3: "3rd or later"})
    t, note = rate_table(ordered.assign(position=pos_label), "position", opts, "position")
    lines += _table_block("Outcome by position inside a duplicate set (ordered by request time; if only the later copies "
                          "are cut, the first one is the original)", t.sort_values("position") if len(t) else t, note)

    top = sets.reset_index().groupby("service_key").size().sort_values(ascending=False)
    top = top[top >= k].head(15)
    lines += _table_block("Most frequently duplicated services (number of sets)",
                          pd.DataFrame({"service": top.index, "sets": [fmt_int(v) for v in top.values]}))

    pairs = find_acronym_alias_candidates(df["service_name"].unique())
    if pairs:
        lines += _table_block("Alias candidates to review by hand and add to SERVICE_ALIASES",
                              pd.DataFrame(pairs[:20], columns=["acronym", "possible full name"]))
    return lines


def _shape_table(texts: pd.Series, parsed: pd.Series, opts: Options, title: str, col: str) -> list[str]:
    """Most frequent value outlines ('9 YEARS'), split by whether the parser understood them."""
    k = opts.min_cell
    nonempty = texts.ne("")
    if not nonempty.any():
        return _table_block(title, pd.DataFrame(columns=[col]))
    shapes = map_unique(texts[nonempty], value_shape)
    work = pd.DataFrame({"shape": shapes, "parsed": parsed[nonempty].astype(bool)})
    agg = work.groupby("shape")["parsed"].agg(n="size", ok="sum")
    agg = agg[agg["n"] >= k].sort_values("n", ascending=False).head(opts.top_n)
    t = pd.DataFrame({col: [s[:60] for s in agg.index], "n": [fmt_int(v) for v in agg["n"]],
                      "parsed": [_rate_cell(a, n, k) for a, n in zip(agg["ok"], agg["n"])]})
    return _table_block(title, t, f"_Shapes covering {fmt_pct(safe_div(agg['n'].sum(), nonempty.sum()))} of non-empty values._")


def _shape_tables(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = _shape_table(df["age_text"], df["has_age"], opts,
                         "Age value shapes (digits shown as 9; 'parsed' = the parser produced a number of years)", "Age shape")
    lines += _shape_table(df["grade_text"], df["grade_parsed"], opts,
                          "Grade value shapes (digits shown as 9; 'parsed' = a co-pay % was found)", "Grade shape")
    return lines


def section_monthly(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = ["## 10. Monthly fill rates and label quality", ""]
    k = opts.min_cell
    g = df.assign(month=df["event_month"].fillna("(no date)")).groupby("month")
    agg = g.agg(n=("outcome", "size"), icd=("has_icd", "sum"), text=("has_text", "sum"), age=("has_age", "sum"),
                grade=("copay_pct", "count"), split=("split", "first"),
                reliable=("icd_reliable", "sum"), stale=("stale_denial", "sum"), eligible=("train_eligible", "sum"),
                cut=("target_any_cut", "sum"))
    agg = agg.sort_index().tail(48)
    t = pd.DataFrame({
        "month": agg.index, "n": [_count_cell(v, k) for v in agg["n"]],
        "ICD": [_rate_cell(a, n, k) for a, n in zip(agg["icd"], agg["n"])],
        "text": [_rate_cell(a, n, k) for a, n in zip(agg["text"], agg["n"])],
        "age": [_rate_cell(a, n, k) for a, n in zip(agg["age"], agg["n"])],
        "co-pay known": [_rate_cell(a, n, k) for a, n in zip(agg["grade"], agg["n"])],
        "split": agg["split"].tolist(),
        "ICD month reliable": [_rate_cell(a, n, k) for a, n in zip(agg["reliable"], agg["n"])],
        "stale denial": [_rate_cell(a, n, k) for a, n in zip(agg["stale"], agg["n"])],
        "train eligible": [_rate_cell(a, n, k) for a, n in zip(agg["eligible"], agg["n"])],
        "cut": [_rate_cell(a, n, k) for a, n in zip(agg["cut"], agg["n"])],
    })
    lines += _table_block("Fill rates and eligibility by month (an ICD drop that starts in one month is a capture/export defect)", t)

    t, note = rate_table(df, "split", opts, "split")
    t = t.set_index("split").reindex(["train", "valid", "test_no_clinical", "dropped"]).dropna(how="all").reset_index()
    lines += _table_block("Outcome by time split (train / valid = healthy months, test_no_clinical = defect months, "
                          "dropped = partial or undated months). Similar reject rates across splits mean no drift", t, note)
    t, note = rate_table(df[df["train_eligible"]], "split", opts, "split (train-eligible lines only)")
    lines += _table_block("Same, after removing lines excluded from training", t, note)
    return lines


def section_normalization(df: pd.DataFrame, opts: Options) -> list[str]:
    lines = ["## 11. Normalization review (payers and services)", ""]
    k = opts.min_cell
    raw_per = df.groupby("payer").agg(lines=("payer_head", "size"), raw_names=("payer_head", "nunique"),
                                      icd=("has_icd", "sum"))
    raw_per = raw_per[raw_per["lines"] >= k].sort_values("lines", ascending=False).head(opts.top_n)
    t = pd.DataFrame({"unified payer": raw_per.index, "lines": [fmt_int(v) for v in raw_per["lines"]],
                      "raw name variants": raw_per["raw_names"].tolist(),
                      "has ICD": [_rate_cell(a, n, k) for a, n in zip(raw_per["icd"], raw_per["lines"])]})
    lines += _table_block("Unified payers (variants merged into one name)", t)

    t, note = rate_table(df, "payer_type", opts, "payer type")
    lines += _table_block("Payer type (internal accounts are excluded from training)", t, note)

    healthy = df[~df["clinical_defect"]]
    stats = healthy.groupby("payer")["has_icd"].agg(n="size", icd="sum")
    stats = stats[stats["n"] >= k].sort_values("n", ascending=False).head(opts.top_n)
    lines += _table_block("ICD fill by payer, healthy months only (a payer far below the others has its own capture problem)",
                          pd.DataFrame({"payer": stats.index, "lines": [fmt_int(v) for v in stats["n"]],
                                        "has ICD": [_rate_cell(a, n, k) for a, n in zip(stats["icd"], stats["n"])]}))

    mapped = map_unique(df["payer_head"], payer_is_mapped).astype(bool)
    unmapped = df[~mapped].groupby("payer").size().sort_values(ascending=False)
    unmapped = unmapped[unmapped >= k].head(opts.top_n)
    lines += _table_block("Payers NOT covered by a PAYER_RULES entry (add a rule if two of these are the same insurer)",
                          pd.DataFrame({"payer": unmapped.index, "lines": [fmt_int(v) for v in unmapped.values]}))

    floor = max(k, opts.min_service_volume)
    stats = df.groupby("payer")["has_icd"].agg(["size", "mean"])
    low = stats[(stats["size"] >= floor) & (stats["mean"] < 0.05)]
    lines += [f"Unified payers with at least {floor} lines and under 5% ICD: {_count_cell(len(low), k)}. "
              "If a split name is still hiding behind one of them, add a PAYER_RULES entry.", ""]

    lines += [f"Service names: {df['service_name'].nunique():,} raw, {df['service_name_canonical'].nunique():,} "
              f"after canonical cleaning, {df['service_key'].nunique():,} after the ServiceCode map.", ""]
    return lines


def section_quality(df: pd.DataFrame, issues: dict, opts: Options) -> list[str]:
    lines = ["## 9. Data quality and special populations", ""]
    k = opts.min_cell
    bad = {c: v for c, v in issues["unparseable"].items() if v}
    lines += ["Unparseable (present but not parseable) values: " + (", ".join(f"{c}: {fmt_int(v)}" for c, v in bad.items()) or "none"),
              f"Ages outside 0-120: {fmt_int(issues['age_out_of_range'])}; empty LastStatus: {fmt_int(issues['empty_status_rows'])}", ""]
    lines += _shape_tables(df, opts)
    bad_icd = df[df["has_icd"] & ~df["icd_format_ok"]]
    if len(bad_icd) >= k:
        shapes = map_unique(bad_icd["icd_text"], lambda v: value_shape(v, mask_letters=True)).value_counts()
        shapes = shapes[shapes >= k].head(opts.top_n)
        lines += _table_block(f"Shapes of ICD values that fail the format check ({_count_cell(len(bad_icd), k)} lines; letters shown as A, digits as 9)",
                              pd.DataFrame({"ICD shape": [x[:40] for x in shapes.index], "lines": [fmt_int(v) for v in shapes.values]}))
    ni = df[df["is_non_insurance"]]
    work = df.assign(population=np.where(df["is_non_insurance"], "non-insurance pattern", "insurance"))
    t, note = rate_table(work, "population", opts, "population")
    lines += _table_block(f"Non-insurance lines ({_count_cell(len(ni), k)} matched the patterns)", t, note)
    return lines


# --------------------------------------------------------------------------------------
# Report assembly
# --------------------------------------------------------------------------------------
def build_report(df: pd.DataFrame, issues: dict, opts: Options | None = None) -> str:
    """Build the whole markdown report."""
    opts = opts or Options()
    lines = [
        "# Claims EDA report", "",
        f"_Aggregated output only. Groups under {opts.min_cell} rows are merged or hidden. "
        "No member ids, policy ids, company names or raw clinical text are printed._", "",
        "Columns that exist only after the payer decided (never use as features): "
        + ", ".join(f"`{c}`" for c in LEAKY_COLUMNS[:6]) + " and everything derived from them.", "",
        "## Summary - paste this block back", "",
    ]
    lines += [f"- **{label}:** {value}" for label, value in compute_summary(df, issues, opts)]
    lines.append("")
    for section in (section_labels, section_clinical, section_reasons, section_timing, section_groups,
                    section_segments, section_services, section_duplicates):
        lines += section(df, opts)
    lines += section_quality(df, issues, opts)
    lines += section_monthly(df, opts)
    lines += section_normalization(df, opts)
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", required=True, help="path to the claims CSV")
    p.add_argument("--output", help="write the markdown report here (also printed)")
    p.add_argument("--nrows", type=int, help="read only the first N rows (for a quick test)")
    p.add_argument("--min-cell", type=int, default=Options.min_cell)
    p.add_argument("--fast-minutes", type=float, default=Options.fast_minutes)
    p.add_argument("--top-n", type=int, default=Options.top_n)
    p.add_argument("--top-remarks", type=int, default=Options.top_remarks, help="0 disables reason strings")
    p.add_argument("--remark-min-count", type=int, default=Options.remark_min_count)
    p.add_argument("--min-service-volume", type=int, default=Options.min_service_volume)
    p.add_argument("--date-order", choices=["MDY", "DMY"], help="force the date order instead of detecting it")
    p.add_argument("--outcome-priority", choices=["status", "amounts"], default="status",
                   help="which source wins when LastStatus and the amounts disagree")
    p.add_argument("--allow-missing-columns", action="store_true")
    p.add_argument("--encoding", default="utf-8-sig",
                   help="file encoding; try cp1256 if Arabic text looks garbled or reading fails")
    p.add_argument("--save-clean", help="also save the cleaned frame (.parquet or .csv); stays on your disk")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    t0 = time.time()
    df, issues = load_claims(
        args.input, nrows=args.nrows, date_order=args.date_order,
        outcome_priority=args.outcome_priority, allow_missing=args.allow_missing_columns,
        encoding=args.encoding,
    )
    print(f"[eda] loaded and cleaned {len(df):,} rows in {time.time() - t0:.1f}s", file=sys.stderr)
    opts = Options(
        min_cell=args.min_cell, fast_minutes=args.fast_minutes, top_n=args.top_n,
        top_remarks=args.top_remarks, remark_min_count=args.remark_min_count,
        min_service_volume=args.min_service_volume,
    )
    report = build_report(df, issues, opts)
    print(f"[eda] report built in {time.time() - t0:.1f}s", file=sys.stderr)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(report)
        print(f"[eda] wrote {args.output}", file=sys.stderr)
    print(report)
    if args.save_clean:
        written = save_clean(df, args.save_clean)
        print(f"[eda] saved cleaned data to {written}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
