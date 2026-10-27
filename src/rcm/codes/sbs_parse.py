"""Reading the official SBS V3 Tabular List (CHI, PDF) into a code catalogue.

CHI publishes the Saudi Billing System V3 (effective 1 January 2026) as a PDF book; the Excel and CSV release files its
implementation guide names are not publicly posted. The book's Appendix "SBS Code List" lists every active code with its
block (9,937 codes, the official count), so it is the authoritative active set. The body gives each code its long
description, the lines under it (synonyms and inclusion terms) and the block and chapter it sits in.

Input is the text of `pdftotext -layout` (one string); the parser is pure, so it is tested on a small excerpt and the
build script (`ml/build_sbs.py`) runs it on the real book. Exclusion notes are kept out of a code's terms on purpose:
they name services coded elsewhere, and matching on them would point to the wrong code.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

CODE = re.compile(r"^\s*(\d{5}-\d{2}-\d{2})\s+(\S.*)$")
LIST_PAIR = re.compile(r"(\d{5}-\d{2}-\d{2})\s+(\d{1,4})\b")
BLOCK = re.compile(r"^\s*(\d{1,4})\s{2,}([A-Za-z(].*)$")
CHAPTER = re.compile(r"SBS TABULAR LIST - CHAPTER (\d+)\s*\(?\s*(\d+)\s*(?:[-–]\s*(\d+))?\s*\)?")
TOC_CHAPTER = re.compile(r"^\s*(\d{1,2})\s{2,}([A-Z][A-Za-z ,()-]+?)\s*$")
SYMBOLS = re.compile(r"\s*(?:[¢ß]+|■[\s\d,]*)\s*")  # explanation / billing marks, and "■ 6001" cross references
NOTE = re.compile(r"^(includes|excludes|code also|note|use additional|code first|omit code|see )", re.I)
BULLET = re.compile(r"^[-•]\s*")
CONNECTOR = re.compile(r"(\b(and|or|of|with|for|the|by|to|in|on|via|from|at|including|without)|[,(/:-])$", re.I)
WRAP_WIDTH = 88  # a description line at least this wide (with its indent) was wrapped by the PDF layout


@dataclass
class SbsCode:
    code: str  # hyphenated, as displayed: 41581-00-00
    block: int
    chapter: int | None = None
    description: str = ""
    terms: list[str] = field(default_factory=list)  # synonyms and inclusion terms under the code
    block_title: str = ""
    explanation: bool = False  # the book has a clinical explanation for it (¢)
    billing_note: bool = False  # the book has a billing instruction for it (ß)
    partial: bool = False  # the PDF layout scrambled the description (it starts mid-sentence or is missing)

    @property
    def plain(self) -> str:
        return self.code.replace("-", "")

    def as_dict(self) -> dict:
        return asdict(self)


def _code_list(lines: list[str]) -> tuple[dict[str, int], int]:
    """(code -> block) from the appendix code list, and the line where that appendix starts (the body ends there)."""
    starts = [i for i, line in enumerate(lines) if "Appendix" in line and "SBS Code List" in line]
    body_end = next((i for i in starts if i > len(lines) // 3), None)  # the table of contents mentions it too
    if body_end is None:
        raise ValueError("the SBS Code List appendix was not found")
    stop = next((i for i in range(body_end + 1, len(lines)) if re.search(r"\bAppendix [BC]\b", lines[i])), len(lines))
    pairs: dict[str, int] = {}
    for line in lines[body_end:stop]:
        for code, block in LIST_PAIR.findall(line):
            pairs[code] = int(block)
    return pairs, body_end


def _chapters(lines: list[str]) -> tuple[list[tuple[int, int, int]], dict[int, str]]:
    ranges: set[tuple[int, int, int]] = set()
    titles: dict[int, str] = {}
    for line in lines:
        m = CHAPTER.search(line)
        if m:  # "(1 - 86)", or a single block: "(8013)"
            ranges.add((int(m.group(1)), int(m.group(2)), int(m.group(3) or m.group(2))))
    for line in lines[:400]:  # the table of contents
        m = TOC_CHAPTER.match(line)
        if m and 1 <= int(m.group(1)) <= 40 and int(m.group(1)) not in titles:
            titles[int(m.group(1))] = m.group(2).strip()
    return sorted(ranges), titles


def _chapter_of(block: int, ranges: list[tuple[int, int, int]]) -> int | None:
    hits = [c for c, lo, hi in ranges if lo <= block <= hi]
    return min(hits, key=lambda c: next(hi - lo for cc, lo, hi in ranges if cc == c)) if hits else None


def parse_tabular(text: str) -> tuple[list[SbsCode], dict]:
    """Every active code of the book with what the body says about it, plus the chapter titles and counts."""
    lines = text.splitlines()
    active, body_end = _code_list(lines)
    ranges, titles = _chapters(lines)
    blocks = set(active.values())
    found: dict[str, SbsCode] = {}
    block_titles: dict[int, str] = {}
    current: SbsCode | None = None
    chapter_now: int | None = None  # from the running page header: block numbers do not always follow the ranges
    mode = "terms"  # terms | excludes
    wrapped = False
    gap = 0
    first = next(i for i, line in enumerate(lines) if CHAPTER.search(line))  # after the front matter and contents
    for raw in lines[first:body_end]:
        line = raw.rstrip()
        header = CHAPTER.search(line)
        if header:
            chapter_now = int(header.group(1))
            continue
        if not line.strip():
            gap += 1
            if gap >= 2 and current is not None and mode == "excludes":
                mode = "terms"
            wrapped = False
            continue
        m = CODE.match(line)
        if m and m.group(1) in active:
            code = m.group(1)
            text_part = m.group(2)
            current = found.get(code)
            if current is None:
                current = found[code] = SbsCode(code, active[code], chapter_now)
                current.description = SYMBOLS.sub(" ", text_part).strip()
                current.explanation, current.billing_note = "¢" in text_part, "ß" in text_part
            else:
                current = None  # a second mention (a cross reference laid out like a code line): keep the first
            mode, gap = "terms", 0
            wrapped = len(line) >= WRAP_WIDTH or bool(CONNECTOR.search(text_part.strip()))
            continue
        b = BLOCK.match(line)
        if b and int(b.group(1)) in blocks and not CODE.match(line):
            block_titles.setdefault(int(b.group(1)), SYMBOLS.sub(" ", b.group(2)).strip())
            current, mode, wrapped, gap = None, "terms", False, 0
            continue
        if current is None:
            continue
        stripped = SYMBOLS.sub(" ", line.strip()).strip()
        # a wrapped description goes on in lower case or after a connector; a capitalised line is a synonym
        goes_on = stripped[:1].islower() or stripped[:1].isdigit() or stripped[:1] in "(["
        if wrapped and gap == 0 and not NOTE.match(stripped) and not BULLET.match(stripped) and (
                goes_on or CONNECTOR.search(current.description)):
            current.description = f"{current.description} {stripped}".strip()
            wrapped = len(line) >= WRAP_WIDTH or bool(CONNECTOR.search(stripped))
            continue
        wrapped = False
        gap = 0
        lowered = stripped.lower()
        if lowered.startswith("excludes"):
            mode = "excludes"
            continue
        if lowered.startswith("includes"):
            mode = "terms"
            rest = stripped.split(":", 1)[1].strip() if ":" in stripped else ""
            if rest and rest.lower() not in ("via:", "that with:", "that for:"):
                current.terms.append(rest.rstrip(":"))
            continue
        if NOTE.match(stripped):
            mode = "excludes" if lowered.startswith(("code also", "code first", "use additional", "see ")) else mode
            continue
        if mode == "terms" and len(current.terms) < 12:
            term = BULLET.sub("", stripped).strip()
            # cross references ("[849]", "55... (")) and "that with ..." notes belong to exclusions, not to the code
            if (term and not re.search(r"\d{5}-\d{2}|\[\d+\]|^\d+\]?\)?$", term)
                    and not term.lower().startswith(("that ", "with ")) and len(term) > 2):
                current.terms.append(term)
    out = []
    for code, block in active.items():
        item = found.get(code) or SbsCode(code, block)
        item.chapter = item.chapter or _chapter_of(block, ranges)
        item.block_title = block_titles.get(block, "")
        item.partial = not item.description or item.description[:1].islower()
        out.append(item)
    out.sort(key=lambda c: c.code)
    meta = {"codes": len(out), "with_description": sum(bool(c.description) for c in out),
            "partial_descriptions": sum(c.partial for c in out),
            "chapters": {str(k): v for k, v in sorted(titles.items())}, "blocks": len(blocks)}
    return out, meta
