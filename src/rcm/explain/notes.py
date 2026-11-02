"""Data notes: turn the reference-profile flags of one line into localized, user-facing notes."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

import pandas as pd

from rcm.explain.lang import DEFAULT_LANGUAGE, strings
from rcm.models.reference import NAME_FIELDS, OUTLIER_COLUMNS, ReferenceProfile


@dataclass(frozen=True)
class DataNote:
    code: str
    field: str
    message: str
    value: str | None = None
    suggestions: list[str] = dataclasses.field(default_factory=list)  # `field` is a column here


def build_notes(
    line: pd.Series, checks: pd.Series, reference: ReferenceProfile, lang: str = DEFAULT_LANGUAGE
) -> list[DataNote]:
    """Notes for one cleaned line, in a fixed order: unseen names first, then implausible values."""
    S = strings(lang)
    notes: list[DataNote] = []
    for name, column in NAME_FIELDS.items():
        original = str(line.get(f"mapped_from_{name}", "") or "")
        if original:
            notes.append(DataNote(f"mapped_{name}", name, S.DATA_NOTE_TEXT[f"mapped_{name}"].format(value=original, target=line[column]), original))
    for name, column in NAME_FIELDS.items():
        if checks.get(f"novel_{name}", False):
            value = str(line[column])
            suggestions = reference.suggest(name, value)
            message = S.DATA_NOTE_TEXT[f"unseen_{name}"].format(value=value)
            if suggestions:
                message += " " + S.DID_YOU_MEAN.format(options=S.OPTION_SEPARATOR.join(suggestions))
            notes.append(DataNote(f"unseen_{name}", name, message, value, suggestions))
    for code in OUTLIER_COLUMNS:
        if checks.get(code, False):
            notes.append(DataNote(code, code.removeprefix("implausible_"), S.DATA_NOTE_TEXT[code]))
    return notes
