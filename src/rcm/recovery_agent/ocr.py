"""Reading a scanned paper (backlog #8): an image, or a PDF page without a text layer, read with Tesseract (Arabic and
English together) so a scan can be read like the PDF a system prints.

A scan read by a machine can be wrong, and a wrong word in a quote would put words in a doctor's mouth. So:
- the text kept is exactly what the engine read, line by line, and every quote is a piece of it (the gate quotes
  verbatim, as for any paper); the reading says it came from a scan, with the engine's confidence, so the person who
  approves compares the quotes with the original;
- a scan the engine reads poorly (mean word confidence below `MIN_CONFIDENCE`, or too little text) is refused with a
  request for a clearer copy, never read with guesses;
- a server without the engine says so plainly (the page asks for the printed PDF or the pasted text instead); it never
  answers as if the scan were blank.

The engine needs the `ocr` extra (pytesseract, pypdfium2, Pillow) and the system's `tesseract` with the `ara` and `eng`
languages (Debian: tesseract-ocr tesseract-ocr-ara tesseract-ocr-eng). `RCM_OCR=off` switches it off.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

LANGS = "ara+eng"
NEEDED = ("ara", "eng")
MIN_CONFIDENCE = 75.0  # mean word confidence (0-100, weighted by word length) under which a scan is refused;
# a blurred phone photo of a printed note reads at 40-60, a fair scan at 85-95 (measured on synthetic pages)
MIN_CHARS = 20
MAX_PAGES = 10  # a scan is read in the request: about two to four seconds a page
DPI = 300
ENGINE = "tesseract"

_enabled = True


class NoEngine(RuntimeError):
    """This server cannot read scans (the engine or its languages are not installed, or OCR is off)."""


@dataclass(frozen=True)
class Page:
    text: str  # what the engine read, line by line
    confidence: float  # mean word confidence, 0-100
    chars: int


@dataclass(frozen=True)
class Scan:
    pages: list[Page]
    confidence: float
    pages_read: int
    pages_total: int

    @property
    def clear(self) -> bool:
        return sum(p.chars for p in self.pages) >= MIN_CHARS and self.confidence >= MIN_CONFIDENCE

    def info(self) -> dict[str, Any]:
        """What the reading keeps about how the paper was read (no text)."""
        return {"engine": ENGINE, "languages": LANGS, "confidence": round(self.confidence, 1),
                "pages_read": self.pages_read, "pages_total": self.pages_total}


def configure(mode: str) -> None:
    """`auto` (read scans when the engine is installed) or `off`; set at API and worker start."""
    global _enabled
    _enabled = (mode or "auto").strip().lower() != "off"
    available.cache_clear()


@lru_cache(maxsize=1)
def available() -> str | None:
    """None when scans can be read here, else why not (for the logs and the tests; the page says it plainly)."""
    if not _enabled:
        return "off"
    try:
        import PIL  # noqa: F401
        import pypdfium2  # noqa: F401
        import pytesseract
    except ImportError:
        return "packages"
    try:
        langs = set(pytesseract.get_languages(config=""))
    except Exception:  # the binary is missing or broken: pytesseract raises its own types
        return "binary"
    missing = [lang for lang in NEEDED if lang not in langs]
    return f"languages:{','.join(missing)}" if missing else None


def _require() -> None:
    why = available()
    if why is not None:
        raise NoEngine(why)


def _read(image: Any) -> Page:
    """One image: the words grouped back into the engine's lines, and their mean confidence by length."""
    import pytesseract

    data = pytesseract.image_to_data(image, lang=LANGS, output_type=pytesseract.Output.DICT)
    lines: dict[tuple[int, int, int], list[str]] = {}
    weight = total = 0.0
    for i, word in enumerate(data.get("text") or []):
        word = (word or "").strip()
        try:
            conf = float(data["conf"][i])
        except (KeyError, IndexError, TypeError, ValueError):
            conf = -1.0
        if not word or conf < 0:
            continue
        key = (int(data["block_num"][i]), int(data["par_num"][i]), int(data["line_num"][i]))
        lines.setdefault(key, []).append(word)
        total += conf * len(word)
        weight += len(word)
    text = "\n".join(" ".join(words) for _key, words in sorted(lines.items()))
    return Page(text, total / weight if weight else 0.0, int(weight))


def _summary(pages: list[Page], total: int) -> Scan:
    weight = sum(p.chars for p in pages)
    confidence = sum(p.confidence * p.chars for p in pages) / weight if weight else 0.0
    return Scan(pages, confidence, len(pages), total)


def read_image(content: bytes) -> Scan:
    """A photo or a scanned image file; raises NoEngine, or ValueError when the bytes are not an image."""
    _require()
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(content)) as img:
            frames = getattr(img, "n_frames", 1)
            pages: list[Page] = []
            for n in range(min(frames, MAX_PAGES)):  # a multi-page TIFF is a scanned document
                img.seek(n)
                pages.append(_read(ImageOps.exif_transpose(img.convert("RGB"))))
    except (UnidentifiedImageError, OSError, EOFError) as exc:
        raise ValueError("not an image") from exc
    return _summary(pages, frames)


def read_pdf(content: bytes) -> Scan:
    """A PDF without a text layer: each page drawn at 300 dpi and read; raises NoEngine, or ValueError."""
    _require()
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(content)
    except pdfium.PdfiumError as exc:
        raise ValueError("not a PDF") from exc
    try:
        total = len(pdf)
        pages = []
        for n in range(min(total, MAX_PAGES)):
            page = pdf[n]
            image = page.render(scale=DPI / 72).to_pil()
            pages.append(_read(image))
            page.close()
    finally:
        pdf.close()
    return _summary(pages, total)
