"""Dental charting on a claim line: the tooth by its FDI number and the surfaces treated.

FDI (ISO 3950) writes a tooth as two digits, the quadrant then the position from the midline. Permanent teeth are in
quadrants 1 to 4 with positions 1 to 8 (11 to 48); primary teeth are in quadrants 5 to 8 with positions 1 to 5 (51 to
85). 19, 29, 50, 66 or 99 name no tooth. Positions 1 to 3 are front teeth (incisors and the canine): they have an
incisal edge and no occlusal surface; the teeth behind them have an occlusal surface and no incisal edge.

Surfaces are written with one letter each, alone or run together ("MOD"): M mesial, O occlusal, D distal, B buccal,
L lingual, I incisal. Charts also write F (facial) or V (vestibular) for the buccal face and P (palatal) for the
lingual one: those are read as that face, so "BF" is one surface, not two.

SBS V3 bills a restoration as one "one surface" code and one "each additional surface" code whose quantity is the
surfaces beyond the first (the catalogue's own descriptions), so the additional quantity can never exceed the
surfaces on record less one.

Pure functions: nothing here knows a payer's policy. Which procedures need an X-ray is the contract's to say
(`required_documents`), not this module's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

FDI = r"(?:[1-4][1-8]|[5-8][1-5])"  # a regex fragment: every FDI tooth number and nothing else
FDI_NUMBER = re.compile(rf"^{FDI}$")
SAME_FACE = {"F": "B", "V": "B", "P": "L"}  # other letters charts use for the buccal and the lingual face
SURFACE_LETTERS = frozenset("MODBLI") | frozenset(SAME_FACE)
# words a sheet may write beside the number ("Tooth 36", "السن 36"): they are not teeth
LABELS = frozenset(("tooth", "teeth", "no", "no.", "number", "السن", "سن", "الضرس", "ضرس", "رقم"))
ANTERIOR_POSITIONS = frozenset("123")
ADDITIONAL_SURFACE = re.compile(r"each additional surface", re.IGNORECASE)
BAD_TOOTH, BAD_SURFACE, FRONT_OCCLUSAL, BACK_INCISAL, EXTRA_SURFACES = (
    "bad_tooth", "bad_surface", "occlusal_on_front_tooth", "incisal_on_back_tooth", "more_surfaces_than_recorded")
_SPLIT = re.compile(r"[,;/&+\s]+")


@dataclass(frozen=True)
class Finding:
    kind: str
    values: dict[str, Any] = field(default_factory=dict)


def _cells(value: Any) -> list[str]:
    """The entries of a sheet cell that may list several teeth ("36, 37") or write a number as 36.0."""
    text = str(value if value is not None else "").strip()
    out = []
    for part in _SPLIT.split(text):
        part = part.strip().lstrip("#:").rstrip(":")
        if part and part.lower() not in LABELS:
            out.append(part[:-2] if re.fullmatch(r"\d+\.0", part) else part)
    return out


def teeth(value: Any) -> tuple[list[str], list[str]]:
    """(the FDI tooth numbers in the cell, the entries that name no tooth)."""
    valid: list[str] = []
    invalid: list[str] = []
    for part in _cells(value):
        (valid if FDI_NUMBER.match(part) else invalid).append(part)
    return valid, invalid


def is_front(tooth: str) -> bool:
    """An incisor or a canine (position 1 to 3 in any quadrant)."""
    return tooth[1] in ANTERIOR_POSITIONS


def surfaces(value: Any) -> tuple[list[str], list[str]]:
    """(the faces in the cell, in order and once each, as M O D B L I; the characters that are no surface)."""
    text = re.sub(r"[\s,;/\-+&.]+", "", str(value if value is not None else "")).upper()
    valid = list(dict.fromkeys(SAME_FACE.get(ch, ch) for ch in text if ch in SURFACE_LETTERS))
    invalid = list(dict.fromkeys(ch for ch in text if ch not in SURFACE_LETTERS))
    return valid, invalid


def check(tooth: Any, surface: Any, description: str | None = None, quantity: float | None = None) -> list[Finding]:
    """What is wrong with a line's tooth and surfaces as charted; nothing when the line gives neither.

    `description` is the SBS code's own description and `quantity` the line's: an "each additional surface" line
    billed for more surfaces than the record leaves after the first is reported."""
    out: list[Finding] = []
    valid_teeth, bad_teeth = teeth(tooth)
    if bad_teeth:
        out.append(Finding(BAD_TOOTH, {"value": ", ".join(bad_teeth)}))
    letters, bad_letters = surfaces(surface)
    if bad_letters:
        out.append(Finding(BAD_SURFACE, {"value": "".join(bad_letters)}))
    if len(valid_teeth) == 1 and not bad_teeth:  # one tooth on the line: its surfaces can be read against it
        tooth_no = valid_teeth[0]
        if "O" in letters and is_front(tooth_no):
            out.append(Finding(FRONT_OCCLUSAL, {"tooth": tooth_no}))
        if "I" in letters and not is_front(tooth_no):
            out.append(Finding(BACK_INCISAL, {"tooth": tooth_no}))
        if (letters and not bad_letters and quantity is not None and ADDITIONAL_SURFACE.search(description or "")
                and quantity > len(letters) - 1):
            out.append(Finding(EXTRA_SURFACES, {"tooth": tooth_no, "billed": quantity, "recorded": len(letters),
                                                "allowed": len(letters) - 1}))
    return out
