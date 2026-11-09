"""A folder of papers dropped at once (docs/recovery_change_plan.md C10): each paper is matched to the denied line that
waits for it, and the sure matches are read through the normal stage 2 (rcm.recovery_agent.triage.evaluate).

A records clerk pulls fifty papers from the hospital system and drops them together, as files or one zip. Each paper is
matched by what a person would look for, in this order:
1. **the claim number** in the file name or the paper's text: that claim's waiting lines; when it has several, the
   paper's type (from its name and its first lines: "operative report", "lab", "dental chart" ...) picks one;
2. else **the patient's file number (MRN) and the visit date** in the text: the waiting lines of that patient's claims
   on that date.

**Nothing is attached by a guess.** One line left -> read; several -> a short list the person picks from (the browser
still holds the file, so it is sent again to that line); none -> unmatched, the person opens the line. A paper that
cannot be read (a scan too unclear, a damaged file) says why. The result holds claim numbers, statuses and counts only:
the patient's file number is used to match and never returned.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from rcm.data.archive import ArchiveError, check_zip
from rcm.recovery_agent import extract

MAX_PAPERS = 200
MAX_TOTAL = 150 * 1024 * 1024
READ, AMBIGUOUS, UNMATCHED, UNREADABLE, NOT_NEEDED = "read", "ambiguous", "unmatched", "unreadable", "not_needed"
SKIP = re.compile(r"(^|/)(__MACOSX|\.)|(^|/)(thumbs\.db|desktop\.ini)$", re.I)
# words that name a paper's type in its file name or its first lines -> the router's document types
TYPE_WORDS: tuple[tuple[re.Pattern, tuple[str, ...]], ...] = (
    (re.compile(r"operat|procedure|surgical|عملية", re.I), ("operative_report",)),
    (re.compile(r"discharge|ملخص الخروج", re.I), ("discharge_summary",)),
    (re.compile(r"\blab|laborator|culture|تحليل|تحاليل|مختبر|مزرعة", re.I), ("lab_result",)),
    (re.compile(r"radiolog|x-?ray|\bmri\b|\bct\b|ultrasound|أشعة|اشعة", re.I), ("radiology_report",)),
    (re.compile(r"dental|tooth|teeth|أسنان|اسنان", re.I), ("dental_chart",)),
    (re.compile(r"prescription|\brx\b|وصفة|روشتة", re.I), ("prescription", "dispensing_record")),
    (re.compile(r"progress note|daily note|icu note|nursing|ملاحظات التقدم", re.I), ("daily_notes",)),
    (re.compile(r"\becg\b|\bekg\b|تخطيط", re.I), ("ecg",)),
    (re.compile(r"approval|pre-?auth|موافقة", re.I), ("prior_auth_response",)),
    (re.compile(r"\ber\b|emergency|triage|طوارئ", re.I), ("er_note", "vital_signs")),
    (re.compile(r"treatment plan|خطة العلاج", re.I), ("treatment_plan",)),
    (re.compile(r"clinic|opd|visit note|consult|عيادة", re.I), ("opd_note",)),
)
DATES = (re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b"), re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d{2})\b"))


class BulkError(ValueError):
    """The drop as a whole cannot be taken (too many papers, too large, a damaged zip); the message says why."""

    def __init__(self, en: str, ar: str) -> None:
        super().__init__(en)
        self.ar = ar


@dataclass(frozen=True)
class Waiting:
    """A denied line that waits for a paper, with what it can be matched by (the MRN stays on the server)."""

    claim_ref: str
    item_seq: int
    doc_type: str
    alternatives: tuple[str, ...]
    service_name: str
    service_date: date
    mrn: str | None = None

    def brief(self) -> dict[str, Any]:
        return {"claim_ref": self.claim_ref, "item_seq": self.item_seq, "doc_type": self.doc_type,
                "service_name": self.service_name, "service_date": self.service_date.isoformat()}


@dataclass
class Match:
    name: str
    status: str  # read | ambiguous | unmatched | unreadable | not_needed
    by: str | None = None  # claim | claim+type | mrn+date
    line: Waiting | None = None
    candidates: list[Waiting] = field(default_factory=list)
    message_en: str = ""
    message_ar: str = ""


def unpack(files: list[tuple[str, bytes]]) -> list[tuple[str, bytes]]:
    """The papers of the drop: each file, and each file inside a zip (folders kept in the name), system files left
    out. Raises BulkError over the limits; one paper over 15 MB is kept and later reported unreadable."""
    papers: list[tuple[str, bytes]] = []
    total = 0
    for name, content in files:
        if name.lower().endswith(".zip"):
            try:
                check_zip(content)
                with zipfile.ZipFile(io.BytesIO(content)) as z:
                    for info in z.infolist():
                        if info.is_dir() or SKIP.search(info.filename):
                            continue
                        if info.file_size > extract.MAX_BYTES:
                            papers.append((info.filename, b""))  # named, refused as too large below
                            continue
                        papers.append((info.filename, z.read(info)))
            except (ArchiveError, zipfile.BadZipFile) as exc:
                raise BulkError(f"The zip {name} could not be opened safely.",
                                f"تعذّر فتح الملف المضغوط {name} بأمان.") from exc
        elif not SKIP.search(name):
            papers.append((name, content))
        total += len(content)
        if len(papers) > MAX_PAPERS or total > MAX_TOTAL:
            raise BulkError(f"Drop at most {MAX_PAPERS} papers and 150 MB at a time.",
                            f"أسقط {MAX_PAPERS} مستندًا و150 ميجابايت على الأكثر في المرة الواحدة.")
    return papers


def _norm(text: str) -> str:
    return re.sub(r"[^0-9a-z]+", " ", text.lower())


def _has(token: str, haystack: str) -> bool:
    t = _norm(token).strip()
    return bool(t) and f" {t} " in f" {haystack} "


def _types(text: str) -> set[str]:
    out: set[str] = set()
    for rx, kinds in TYPE_WORDS:
        if rx.search(text):
            out.update(kinds)
    return out


def _dates(text: str) -> set[date]:
    out: set[date] = set()
    for rx in DATES:
        for m in rx.finditer(text):
            parts = [int(p) for p in m.groups()]
            y, mo, d = parts if parts[0] > 1900 else (parts[2], parts[1], parts[0])
            try:
                out.add(date(y, mo, d))
            except ValueError:
                continue
    return out


def _by_type(lines: list[Waiting], types: set[str]) -> list[Waiting]:
    hit = [w for w in lines if {w.doc_type, *w.alternatives} & types]
    return hit or lines


def match(name: str, text: str, waiting: list[Waiting]) -> Match:
    """Which waiting line a paper answers, from its file name and its text (the first pages are enough)."""
    head = text[:4000]
    haystack = _norm(f"{name} {head}")
    types = _types(f"{name} {head[:600]}")
    in_name = _norm(name)
    # a short claim number ("1234") could be any number in a paper: it counts only in the file name
    by_claim = [w for w in waiting if _has(w.claim_ref, in_name if len(_norm(w.claim_ref).replace(" ", "")) < 5
                                           else haystack)]
    if by_claim:
        refs = {w.claim_ref for w in by_claim}
        if len(refs) > 1:  # the longest number wins over one it contains ("SAMPLE-24" inside "SAMPLE-24B")
            longest = max(refs, key=len)
            if all(longest != r and _norm(r).strip() in _norm(longest) for r in refs - {longest}):
                by_claim = [w for w in by_claim if w.claim_ref == longest]
        lines = _by_type(by_claim, types) if len(by_claim) > 1 else by_claim
        by = "claim+type" if len(lines) < len(by_claim) else "claim"
        return Match(name, READ if len(lines) == 1 else AMBIGUOUS, by, lines[0] if len(lines) == 1 else None,
                     [] if len(lines) == 1 else lines)
    mrn_lines = [w for w in waiting if w.mrn and len(w.mrn) >= 4 and _has(w.mrn, haystack)]
    if mrn_lines:
        on = _dates(head)
        dated = [w for w in mrn_lines if w.service_date in on] or mrn_lines
        lines = _by_type(dated, types) if len(dated) > 1 else dated
        if len(lines) == 1 and on and lines[0].service_date in on:
            return Match(name, READ, "mrn+date", lines[0])
        return Match(name, AMBIGUOUS, "mrn+date", None, lines)  # a patient's file number alone is not sure enough
    return Match(name, UNMATCHED, None, None, [], "No claim number, or file number with the visit date, was found in "
                 "the name or the text: open the line and upload it there.",
                 "لم يُعثر في الاسم أو النص على رقم مطالبة، أو رقم ملف مع تاريخ الزيارة: افتح السطر وارفعه هناك.")


def summary(results: list[dict[str, Any]]) -> dict[str, int]:
    out = {READ: 0, AMBIGUOUS: 0, UNMATCHED: 0, UNREADABLE: 0, NOT_NEEDED: 0, "enough": 0}
    for r in results:
        out[r["status"]] = out.get(r["status"], 0) + 1
        out["enough"] += int(bool(r.get("sufficient")))
    out["papers"] = len(results)
    return out
