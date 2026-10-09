"""Excel/CSV batch: read an upload into the raw layout, score it, write a separate result workbook."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd

from rcm.adapters.canonical import RAW_DATE_FORMAT
from rcm.data.claims_parser import LEAKY_RAW_COLUMNS, RAW_COLUMNS
from rcm.models.service import ScoringService

MAX_ROWS = 500_000
REQUIRED_COLUMNS = (
    "VisitDateTime", "CategoryName", "ServiceCategory", "SubRequest", "ServiceCode", "ServiceDate",
    "RequestQuantity", "RequestAmount",
)
RESULT_COLUMNS = ["RCM_Light", "RCM_P_Cut", "RCM_P_Reject", "RCM_Model", "RCM_Confidence", "RCM_Rules", "RCM_Advice"]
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
    return raw


def sanitize_cell(value: object) -> object:
    if isinstance(value, str) and value.startswith(FORMULA_PREFIXES):
        return "'" + value
    return value


def build_result_frame(original: pd.DataFrame, scored: pd.DataFrame, rules_text: dict[str, str]) -> pd.DataFrame:
    result = original.reset_index(drop=True).copy()
    scored = scored.reset_index(drop=True)
    result["RCM_Light"] = scored["light"].str.upper()
    result["RCM_P_Cut"] = scored["p_cut"].round(3)
    result["RCM_P_Reject"] = scored["p_reject"].round(3)
    result["RCM_Model"] = scored["model_used"]
    result["RCM_Confidence"] = scored["confidence"]
    result["RCM_Rules"] = scored["rules_fired"].map(lambda ids: "; ".join(ids))
    result["RCM_Advice"] = scored["rules_fired"].map(lambda ids: " ".join(rules_text.get(i, "") for i in ids))
    return result


def process_file(service: ScoringService, input_path: str | Path, output_path: str | Path) -> dict[str, int]:
    """Score an upload and write `output_path`. The input file is never modified."""
    raw = read_upload(input_path)
    original = _read_original(input_path)
    scored = service.score_frame(raw)
    rules_text = {r.id: r.message for r in service.rules.rules}
    result = build_result_frame(original, scored, rules_text)
    result = result.apply(lambda col: col.map(sanitize_cell) if col.dtype == object else col)
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        result.to_excel(writer, index=False, sheet_name="RCM results")
        summary = scored["light"].value_counts().rename_axis("light").reset_index(name="lines")
        summary.to_excel(writer, index=False, sheet_name="Summary")
    counts = scored["light"].value_counts().to_dict()
    return {"rows": len(scored), **{k: int(v) for k, v in counts.items()}}


def _read_original(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if path.suffix.lower() == ".csv":
        return pd.read_csv(path, dtype=object, keep_default_na=False, encoding="utf-8-sig")
    return pd.read_excel(path, dtype=object, engine="openpyxl")
