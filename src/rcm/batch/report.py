"""What a person needs after an upload: a summary of the file and the lines to look at.

`build_report` is pure (scored frame in, summary dict and lines frame out). `write_report` stores them as
`<id>_summary.json` and `<id>_lines.parquet`. Neither contains patient data: no age, diagnosis, complaint,
patient id or member key. Only what the person already has in the file about the request and the service.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

from rcm.data.claims_parser import LEAKY_RAW_COLUMNS, outcome_from_status
from rcm.data.schema import OUTCOME_APPROVED, OUTCOME_PARTIAL, OUTCOME_REJECTED
from rcm.explain.templates import explain_line
from rcm.jsonutil import json_safe
from rcm.models.reference import NAME_FIELDS, NOVEL_COLUMNS, OUTLIER_COLUMNS
from rcm.rules.engine import Rule

FLAGGED_LIGHTS = ("red", "yellow")
TOP_GROUPS = 10
VIEWS = ("needs_action", "not_assessed", "all")
LINE_COLUMNS = (
    "row", "request_id", "service_date", "payer", "department", "service_category", "service_code", "service_name",
    "quantity", "amount", "light", "assessment", "borderline", "p_cut", "reason_family", "reason_code", "outlier",
    "actual_status",
)
ARABIC_COLUMNS = ("payer_ar", "department_ar", "service_name_ar", "service_category_ar")
LANGS = ("en", "ar")  # every text a person reads is stored in both, so switching the language needs no re-upload
TEXT_COLUMNS = tuple(f"{base}_{lang}" for lang in LANGS for base in ("rules_json", "advice_json", "notes_json", "explanation_json", "factors_json"))


# Names shown to a person that exist in the file in English. Each gets an Arabic twin for the Arabic interface.
LOCALIZED_FIELDS = {"payer": "payer_ar", "department": "department_ar", "service_label": "service_name_ar", "service_category": "service_category_ar"}
FACTOR_NAME_FEATURES = frozenset({"payer", "department", "service_key"})  # factors whose detail is one of those names


def _text(series: pd.Series) -> pd.Series:
    return series.astype("object").where(series.notna(), "").astype(str).str.strip()


def _or_none(series: pd.Series) -> pd.Series:
    text = _text(series)
    return text.where(text.ne(""), None)


def _status_column(original: pd.DataFrame) -> pd.Series:
    """approved / partial / rejected from the file's own status column when it has one, else None."""
    if "LastStatus" not in original.columns:
        return pd.Series([None] * len(original), dtype=object)
    outcome = outcome_from_status(original["LastStatus"].reset_index(drop=True))
    names = {OUTCOME_APPROVED: "approved", OUTCOME_PARTIAL: "partial", OUTCOME_REJECTED: "rejected"}
    return outcome.map(names).astype(object).where(outcome.isin(names), None)


# Columns that exist only after the payer answered. The Auditor never reads them (read_upload blanks them); finding
# them in a file tells the person this is an adjudicated file, which belongs to the Recovery and Intelligence work.
RESPONSE_COLUMNS = LEAKY_RAW_COLUMNS
ADJUDICATED_MIN_SHARE = 0.5  # share of lines with a payer status for the file to count as adjudicated


CLINICAL_COLUMNS = ("ICDCODE", "ChiefComplains", "Age")  # what decides the model: a line needs a diagnosis or a complaint


def clinical_columns(original: pd.DataFrame) -> dict[str, dict]:
    """For each clinical column: is it in the file, and what share of the lines has a value. Tells why lines get the reduced model."""
    out = {}
    for column in CLINICAL_COLUMNS:
        present = column in original.columns
        filled = original[column].astype(str).str.strip().ne("") & original[column].notna() if present else pd.Series(dtype=bool)
        out[column] = {"present": present, "filled_share": float(filled.mean()) if present and len(filled) else 0.0}
    return out


def detect_file_kind(original: pd.DataFrame) -> dict:
    """{"kind": "submission" | "adjudicated", "response_columns": [...], "status_share": float, "clinical_columns": {...}}
    from the file's own columns."""
    present = [c for c in RESPONSE_COLUMNS if c in original.columns and original[c].astype(str).str.strip().ne("").any()]
    status = _status_column(original)
    share = float(status.notna().mean()) if len(status) else 0.0
    return {
        "kind": "adjudicated" if share >= ADJUDICATED_MIN_SHARE else "submission", "response_columns": present,
        "status_share": share, "clinical_columns": clinical_columns(original),
    }


def _texts_for(scored: pd.DataFrame, assessed: pd.Series, rules: Mapping[str, Rule], lang: str) -> dict[str, list]:
    """The per-line texts in one language: fired rules, advice, data notes and the explanation (flagged lines only)."""
    rules_json: list[str] = []
    advice_json: list[str] = []
    notes_json: list[str] = []
    explanation_json: list[str | None] = []
    factors_json: list[str] = []
    notes_column = f"data_notes_{lang}" if f"data_notes_{lang}" in scored else "data_notes"
    for i in range(len(scored)):
        row = scored.iloc[i]
        fired = [{"id": r, "message": rules[r].message_for(lang)} for r in row["rules_fired"] if r in rules]
        rules_json.append(json.dumps(fired, ensure_ascii=False))
        advice_json.append(json.dumps([f["message"] for f in fired], ensure_ascii=False))
        factors_text = str(row.get(f"factors_{lang}") or "[]")
        factors = json.loads(factors_text)
        factors_json.append(factors_text)
        notes = str(row.get(notes_column) or "").strip()
        notes_json.append(json.dumps([notes] if notes else [], ensure_ascii=False))
        internal = bool(row["internal_account"]) if "internal_account" in row else False
        if not (row["light"] in FLAGGED_LIGHTS or bool(row["borderline"]) or internal):
            explanation_json.append(None)
            continue
        family = row["reason_family"] if isinstance(row["reason_family"], str) else None
        code = row["reason_code"] if isinstance(row["reason_code"], str) else None
        explanation = explain_line(
            row["light"], float(row["p_cut"]) if assessed.iloc[i] else None, factors,
            [{"id": f["id"], "action": rules[f["id"]].action, "family": rules[f["id"]].family, "message": f["message"]} for f in fired],
            family, row["confidence"], row["clinical_quality"], row["service_category"], lang, row["assessment"],
            bool(row["borderline"]), code, internal, float(row["internal_approval_rate"]) if internal else None,
        )
        explanation_json.append(json.dumps(explanation.__dict__, ensure_ascii=False))
    return {f"rules_json_{lang}": rules_json, f"advice_json_{lang}": advice_json, f"notes_json_{lang}": notes_json,
            f"explanation_json_{lang}": explanation_json,
            f"factors_json_{lang}": factors_json}


def _factor_names(scored: pd.DataFrame) -> set[str]:
    names: set[str] = set()
    if "factors_ar" in scored:
        for text in scored["factors_ar"].dropna():
            names.update(f["detail"] for f in json.loads(text or "[]") if f.get("feature") in FACTOR_NAME_FEATURES and f.get("detail"))
    return names


def names_to_localize(scored: pd.DataFrame) -> set[str]:
    """Every English name the Arabic interface will show for this file."""
    names: set[str] = set()
    for column in ("payer", "department", "service_name", "service_category"):
        if column in scored:
            names.update(str(v).strip() for v in scored[column].dropna().unique() if str(v).strip())
    return names | _factor_names(scored)


def add_arabic_names(scored: pd.DataFrame, labels: Mapping[str, str]) -> pd.DataFrame:
    """Add the Arabic twin of each name column and put Arabic into the names inside the Arabic factors.

    `labels` maps an English name to its Arabic form; a name without an entry keeps an empty twin and is shown as is.
    """
    out = scored.copy()
    for source, twin in (("payer", "payer_ar"), ("department", "department_ar"), ("service_name", "service_name_ar"),
                         ("service_category", "service_category_ar")):
        out[twin] = _text(out[source]).map(lambda v: labels.get(v, "")) if source in out else ""
    if "factors_ar" in out:
        def translate(text: str) -> str:
            items = json.loads(text or "[]")
            for item in items:
                if item.get("feature") in FACTOR_NAME_FEATURES and item.get("detail") in labels:
                    item["detail"] = labels[item["detail"]]
            return json.dumps(items, ensure_ascii=False)

        out["factors_ar"] = out["factors_ar"].map(translate)
    return out


def build_lines(scored: pd.DataFrame, original: pd.DataFrame, rules: Mapping[str, Rule]) -> pd.DataFrame:
    """One row per uploaded line, with the text a person needs to act on it, in every language of LANGS."""
    scored = scored.reset_index(drop=True)
    assessed = scored["assessment"].eq("scored")
    service_name = _text(scored["service_name"]) if "service_name" in scored else pd.Series("", index=scored.index)
    service_label = service_name.where(service_name.ne(""), _text(scored["service_key"]))
    texts: dict[str, list] = {}
    for lang in LANGS:
        texts.update(_texts_for(scored, assessed, rules, lang))
    request_id = _text(scored["request_group_id"]) if "request_group_id" in scored else pd.Series("", index=scored.index)
    frame = pd.DataFrame({
        "row": (original.index.to_numpy() + 2) if len(original) == len(scored) else range(2, len(scored) + 2),
        "request_id": request_id,
        "service_date": scored["event_dt"].dt.strftime("%Y-%m-%d").astype(object).where(scored["event_dt"].notna(), None),
        "payer": _text(scored["payer"]),
        "department": _or_none(scored["department"]),
        "service_category": _or_none(scored["service_category"]),
        "service_code": _or_none(scored["service_code"]),
        "service_name": service_label,
        "quantity": scored["request_qty"].astype(float),
        "amount": scored["request_amount"].astype(float).fillna(0.0),
        "light": scored["light"].astype(str),
        "assessment": scored["assessment"].astype(str),
        "borderline": scored["borderline"].astype(bool),
        "p_cut": scored["p_cut"].astype(float).where(assessed),
        "reason_family": _or_none(scored["reason_family"]),
        "reason_code": _or_none(scored["reason_code"]),
        "outlier": (scored["outlier_any"].fillna(False).astype(bool) if "outlier_any" in scored
                    else pd.Series(False, index=scored.index)),  # a value far above the usual: the worklist's price issue
        "actual_status": _status_column(original).to_numpy(dtype=object),
        **texts,
    })
    for twin in ARABIC_COLUMNS:
        frame[twin] = _text(scored[twin]) if twin in scored else ""
    return frame[[*LINE_COLUMNS[:-1], *TEXT_COLUMNS, *ARABIC_COLUMNS, "actual_status"]]


def _groups(lines: pd.DataFrame, column: str) -> list[dict]:
    flagged = lines["light"].isin(FLAGGED_LIGHTS)
    frame = pd.DataFrame({
        "name": lines[column], "flagged": flagged, "flagged_amount": lines["amount"].where(flagged, 0.0),
        "expected": (lines["p_cut"].fillna(0.0) * lines["amount"]).where(flagged, 0.0),
    }).dropna(subset=["name"])
    if frame.empty:
        return []
    grouped = frame.groupby("name").agg(
        lines=("flagged", "size"), flagged=("flagged", "sum"), flagged_amount=("flagged_amount", "sum"), expected=("expected", "sum"),
    ).reset_index()
    grouped = grouped.sort_values(["flagged_amount", "lines", "name"], ascending=[False, False, True]).head(TOP_GROUPS)
    return [
        {"name": str(r.name_), "lines": int(r.lines), "flagged": int(r.flagged), "flagged_share": float(r.flagged / r.lines),
         "flagged_amount": float(r.flagged_amount), "expected_cut_amount": float(r.expected)}
        for r in grouped.rename(columns={"name": "name_"}).itertuples(index=False)
    ]


def unmapped_names(scored: pd.DataFrame, suggest) -> list[dict]:
    """Names the model does not know: field, name, lines, suggestions; most frequent first."""
    rows = []
    insured = ~scored["internal_account"].fillna(False).astype(bool) if "internal_account" in scored else pd.Series(True, index=scored.index)
    for field, column in NAME_FIELDS.items():  # an internal payer is never "unmapped": it is not an insurance name to map
        flag = f"novel_{field}"
        if flag not in scored.columns:
            continue
        for name, count in scored.loc[scored[flag].fillna(False).astype(bool) & insured, column].astype(str).value_counts().items():
            rows.append({"field": field, "name": name, "lines": int(count), "suggestions": suggest(field, name)})
    return sorted(rows, key=lambda r: (-r["lines"], r["field"], r["name"]))


SUSPECT_SHARE = 0.5  # a check that fires on more than this share of a file points at the file or the setup, not at the lines
SUSPECT_MIN_LINES = 20


def suspect_checks(scored: pd.DataFrame, rules: Mapping[str, Rule]) -> list[dict]:
    """Rules and reference checks that fire on most lines of the file, most widespread first.

    A real data problem is rarely on 9 lines in 10. When it is, the likely cause is a column the file lacks or writes
    differently (a date format, a code column), and the whole result should be read with that in mind.
    Hospital-internal payers are left out of the unseen-name checks: they are unseen by design.
    """
    n = len(scored)
    if n < SUSPECT_MIN_LINES:
        return []
    found: list[dict] = []
    fired = pd.Series([r for ids in scored["rules_fired"] for r in ids], dtype=object).value_counts()
    for rule_id, count in fired.items():
        if rule_id in rules and count / n > SUSPECT_SHARE:
            found.append({"kind": "rule", "id": str(rule_id), "lines": int(count), "share": float(count / n)})
    insured = ~scored["internal_account"].fillna(False).astype(bool) if "internal_account" in scored else pd.Series(True, index=scored.index)
    for column in (*NOVEL_COLUMNS, *OUTLIER_COLUMNS):
        if column not in scored:
            continue
        count = int((scored[column].fillna(False).astype(bool) & insured).sum())
        if count / n > SUSPECT_SHARE:
            found.append({"kind": "check", "id": column, "lines": count, "share": count / n})
    return sorted(found, key=lambda f: (-f["share"], f["id"]))


def _labels(lines: pd.DataFrame) -> dict[str, str]:
    """English name -> Arabic name for every name of the file that has a translation (language-neutral, sent with the summary)."""
    out: dict[str, str] = {}
    for column, twin in (("payer", "payer_ar"), ("department", "department_ar"), ("service_name", "service_name_ar"),
                         ("service_category", "service_category_ar")):
        if column in lines and twin in lines:
            pairs = lines[[column, twin]].dropna()
            out.update({str(a): str(b) for a, b in zip(pairs[column], pairs[twin], strict=True) if str(b).strip() and str(a) != str(b)})
    return out


def build_summary(
    batch_id: str, filename: str, scored: pd.DataFrame, lines: pd.DataFrame, rules: Mapping[str, Rule], suggest=lambda f, n: [],
    file_kind: Mapping | None = None,
) -> dict:
    """Numbers for the dashboard. Every share is of the lines in the file; empty files give zeros, not errors."""
    scored = scored.reset_index(drop=True)
    flagged = lines["light"].isin(FLAGGED_LIGHTS)
    dates = pd.to_datetime(lines["service_date"], errors="coerce").dropna()
    expected = (lines["p_cut"].fillna(0.0) * lines["amount"]).where(flagged, 0.0)
    reasons = lines[flagged & lines["reason_family"].notna()].assign(code=lambda d: d["reason_code"].fillna(d["reason_family"]))
    reason_rows = (
        reasons.groupby(["code", "reason_family"]).agg(lines=("amount", "size"), amount=("amount", "sum")).reset_index()
        .sort_values(["amount", "lines", "code"], ascending=[False, False, True])
    )
    fired_counts = pd.Series([r for ids in scored["rules_fired"] for r in ids], dtype=object).value_counts()
    unmapped = unmapped_names(scored, suggest)
    known_status = lines["actual_status"].notna()
    actual = None
    if known_status.any():
        status = lines.loc[known_status, "actual_status"]
        rejected = status.eq("rejected")
        caught = int((rejected & flagged[known_status]).sum())
        actual = {
            "rejected": int(rejected.sum()), "partial": int(status.eq("partial").sum()), "approved": int(status.eq("approved").sum()),
            "caught_rejected": caught, "caught_share": caught / int(rejected.sum()) if rejected.any() else 0.0,
        }
    n = max(len(lines), 1)
    labels = _labels(lines)
    return json_safe({
        "batch_id": batch_id, "filename": filename,
        "period": {"from": dates.min().strftime("%Y-%m-%d") if len(dates) else None, "to": dates.max().strftime("%Y-%m-%d") if len(dates) else None},
        "totals": {
            "lines": int(len(lines)), "requests": int(lines.loc[lines["request_id"].ne(""), "request_id"].nunique()),
            "red": int(lines["light"].eq("red").sum()), "yellow": int(lines["light"].eq("yellow").sum()),
            "green": int(lines["light"].eq("green").sum()), "flagged": int(flagged.sum()),
            "not_assessed": int(lines["assessment"].eq("not_assessed").sum()),
            "internal_account": int(scored["internal_account"].fillna(False).astype(bool).sum()) if "internal_account" in scored else 0, "borderline": int(lines["borderline"].sum()),
            "with_actual_status": int(known_status.sum()),
        },
        "amounts": {"requested": float(lines["amount"].sum()), "flagged": float(lines.loc[flagged, "amount"].sum()), "expected_cut": float(expected.sum())},
        "by_payer": _groups(lines, "payer"), "by_service": _groups(lines, "service_name"), "by_department": _groups(lines, "department"),
        "reasons": [{"code": r.code, "family": r.reason_family, "lines": int(r.lines), "amount": float(r.amount)} for r in reason_rows.itertuples(index=False)],
        "rules": [
            {"id": rid, "title": rules[rid].title, "title_ar": rules[rid].title_ar, "family": rules[rid].family, "lines": int(count)}
            for rid, count in fired_counts.items() if rid in rules
        ],
        "quality": {
            "no_clinical_share": float(scored["model_used"].eq("no_clinical").sum() / n),
            "repeat_key_coverage": float(scored["rep_key_known"].mean()) if "rep_key_known" in scored and len(scored) else 0.0,
            "unmapped_lines": int((scored[[c for c in NOVEL_COLUMNS if c in scored]].fillna(False).astype(bool).any(axis=1) & ~scored.get("internal_account", pd.Series(False, index=scored.index)).fillna(False).astype(bool)).sum()),
            "unmapped_names": len(unmapped),
            "suspect_checks": suspect_checks(scored, rules),
        },
        "unmapped": unmapped, "actual": actual, "labels": labels,
        "file": dict(file_kind) if file_kind is not None else {"kind": "submission", "response_columns": [], "status_share": 0.0, "clinical_columns": {}},
    })


def report_paths(work_dir: Path, batch_id: str) -> tuple[Path, Path]:
    return work_dir / f"{batch_id}_summary.json", work_dir / f"{batch_id}_lines.parquet"


def write_report(summary: dict, lines: pd.DataFrame, summary_path: Path, lines_path: Path) -> None:
    summary_path.write_text(json.dumps(summary, ensure_ascii=False), encoding="utf-8")
    lines.to_parquet(lines_path, index=False)
