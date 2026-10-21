"""Excel/CSV batch: read an upload into the raw layout, score it, write a separate result workbook."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from rcm.adapters.canonical import RAW_DATE_FORMAT
from rcm.batch.report import LANGS, build_lines, build_summary, unmapped_names, write_report
from rcm.data.claims_parser import LEAKY_RAW_COLUMNS, RAW_COLUMNS
from rcm.data.member_key import PATIENT_ID_COLUMNS
from rcm.models.service import ScoringService

MAX_ROWS = 500_000
REQUIRED_COLUMNS = (
    "VisitDateTime", "CategoryName", "ServiceCategory", "SubRequest", "ServiceCode", "ServiceDate",
    "RequestQuantity", "RequestAmount",
)
RESULT_COLUMNS = [
    "RCM_Light", "RCM_Borderline", "RCM_P_Cut", "RCM_P_Reject", "RCM_Model", "RCM_Confidence", "RCM_Reason_Family", "RCM_Reason_Code", "RCM_Rules", "RCM_Advice",
    "RCM_Data_Notes",
]
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class UploadError(ValueError):
    pass


def _cell_to_text(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    if isinstance(value, (datetime, pd.Timestamp)):
        return value.strftime(RAW_DATE_FORMAT).lstrip("0").replace("/0", "/")
    if isinstance(value, date):
        return value.strftime("%m/%d/%Y 12:00:00 AM").lstrip("0")
    return str(value)


def read_upload(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if path.stat().st_size == 0:
        raise UploadError("The file is empty.")
    try:
        if path.suffix.lower() in (".xlsx", ".xlsm"):
            frame = pd.read_excel(path, dtype=object, engine="openpyxl")
        elif path.suffix.lower() == ".csv":
            frame = pd.read_csv(path, dtype=object, keep_default_na=False, encoding="utf-8-sig")
        else:
            raise UploadError("Only .xlsx and .csv files are supported.")
    except UploadError:
        raise
    except Exception as exc:
        raise UploadError("The file could not be read as a spreadsheet.") from exc
    missing = [c for c in REQUIRED_COLUMNS if c not in frame.columns]
    if missing:
        raise UploadError(f"Missing required columns: {missing}")
    if len(frame) == 0:
        raise UploadError("The file has a header but no data rows.")
    if len(frame) > MAX_ROWS:
        raise UploadError(f"The file has more than {MAX_ROWS} rows.")
    raw = pd.DataFrame(index=frame.index)
    for col in RAW_COLUMNS:
        raw[col] = frame[col].map(_cell_to_text) if col in frame.columns else ""
    for col in LEAKY_RAW_COLUMNS:
        raw[col] = ""
    for col in PATIENT_ID_COLUMNS:  # optional: only used to find repeat visits, hashed in memory, never written out
        if col in frame.columns:
            raw[col] = frame[col].map(_cell_to_text)
    return raw


def sanitize_cell(value: object) -> object:
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def build_result_frame(original: pd.DataFrame, scored: pd.DataFrame, rules_text: dict[str, str]) -> pd.DataFrame:
    result = original.reset_index(drop=True).copy()
    scored = scored.reset_index(drop=True)
    not_assessed = scored["assessment"].eq("not_assessed") if "assessment" in scored else pd.Series(False, index=scored.index)
    # grey = nothing flagged the line and the model never saw its payer or service: no probability is written
    result["RCM_Light"] = scored["light"].str.upper().where(scored["light"].ne("grey"), "NOT ASSESSED")
    result["RCM_Borderline"] = (scored["borderline"].map({True: "yes", False: ""}) if "borderline" in scored else "")
    result["RCM_P_Cut"] = scored["p_cut"].round(3).where(~not_assessed)
    result["RCM_P_Reject"] = scored["p_reject"].round(3).where(~not_assessed)
    result["RCM_Model"] = scored["model_used"]
    result["RCM_Confidence"] = scored["confidence"]
    result["RCM_Reason_Family"] = scored["reason_family"].fillna("") if "reason_family" in scored else ""
    result["RCM_Reason_Code"] = scored["reason_code"].fillna("") if "reason_code" in scored else ""
    result["RCM_Data_Notes"] = scored.get("data_notes", "")
    result["RCM_Rules"] = scored["rules_fired"].map(lambda ids: "; ".join(ids))
    result["RCM_Advice"] = scored["rules_fired"].map(lambda ids: " ".join(rules_text.get(i, "") for i in ids))
    return result


def unmapped_sheet(service: ScoringService, scored: pd.DataFrame) -> pd.DataFrame:
    """One row per name the model does not know: field, name, number of lines, suggestions. Empty when none."""
    suggest = service.reference.suggest if service.reference is not None else (lambda field, name: [])
    rows = [
        {"Field": r["field"], "Name in the file": r["name"], "Lines": r["lines"], "Did you mean": "; ".join(r["suggestions"])}
        for r in unmapped_names(scored, suggest)
    ]
    return pd.DataFrame(rows, columns=["Field", "Name in the file", "Lines", "Did you mean"])


def process_file(
    service: ScoringService, input_path: str | Path, output_path: str | Path, lang: str = "en", tenant_id: str = "",
    aliases: Mapping[str, Mapping[str, str]] | None = None, report: tuple[str, Path, Path] | None = None,
) -> dict[str, int]:
    """Score an upload and write `output_path`. The input file is never modified.

    `report` = (batch_id, summary_path, lines_path) also writes the dashboard summary and the lines file.
    """
    raw = read_upload(input_path)
    original = _read_original(input_path)
    scored = service.score_frame(raw, tenant_id, lang, aliases, extra_langs=LANGS)
    rules_text = {r.id: r.message_for(lang) for r in service.rules.rules}
    result = build_result_frame(original, scored, rules_text)
    result = result.apply(lambda col: col.map(sanitize_cell) if col.dtype == object else col)
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        result.to_excel(writer, index=False, sheet_name="RCM results")
        summary = scored["light"].value_counts().rename_axis("light").reset_index(name="lines")
        summary.to_excel(writer, index=False, sheet_name="Summary")
        unmapped = unmapped_sheet(service, scored)
        if len(unmapped):
            unmapped.map(sanitize_cell).to_excel(writer, index=False, sheet_name="Unmapped names")
    if report is not None:
        batch_id, summary_path, lines_path = report
        by_id = {r.id: r for r in service.rules.all_rules}
        lines = build_lines(scored, original, by_id)
        suggest = service.reference.suggest if service.reference is not None else (lambda field, name: [])
        write_report(build_summary(batch_id, Path(input_path).name, scored, lines, by_id, suggest), lines, summary_path, lines_path)
    counts = scored["light"].value_counts().to_dict()
    return {"rows": len(scored), **{k: int(v) for k, v in counts.items()}}


def _read_original(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype=object, keep_default_na=False, encoding="utf-8-sig")
    return pd.read_excel(path, dtype=object, engine="openpyxl")
