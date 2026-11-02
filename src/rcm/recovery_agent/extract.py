"""The text of the one paper a person uploads for a denied item: PDF with a text layer, Word (.docx) or plain text.

Each page (PDF) or the whole text becomes a section ("p1", "p2" ...), so a quote can say where it came from. A scanned
paper (an image, or a PDF without a text layer) is refused with a plain message: reading images (OCR) is not built, and
guessing at a scan would put words in a doctor's mouth.
"""

from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree

from rcm.data.archive import ArchiveError, check_zip

MAX_BYTES = 15 * 1024 * 1024
MAX_PAGES = 60
MIN_CHARS = 20  # less text than this in the whole paper: a scan or an empty page
WRAP_MIN = 50  # a PDF line at least this long that does not end a sentence was wrapped by the page, not by the writer
SENTENCE_END = re.compile(r"[.!?؟;:]$")
TYPES = {".pdf": "application/pdf", ".txt": "text/plain",
         ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
IMAGES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".heic", ".webp")
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class Unreadable(ValueError):
    """The paper has no text this service can read (the message says why, in English and Arabic)."""

    def __init__(self, en: str, ar: str) -> None:
        super().__init__(en)
        self.ar = ar


def content_type(filename: str) -> str:
    return TYPES.get(_suffix(filename), "application/octet-stream")


def _suffix(filename: str) -> str:
    m = re.search(r"\.[A-Za-z0-9]+$", filename or "")
    return m.group(0).lower() if m else ""


def _clean(text: str) -> str:
    text = text.replace("\x00", " ").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def sections_of(content: bytes, filename: str) -> list[tuple[str, str]]:
    """[(section, text)] of the paper; raises Unreadable when there is nothing to read."""
    if len(content) > MAX_BYTES:
        raise Unreadable("The file is larger than 15 MB.", "حجم الملف أكبر من 15 ميجابايت.")
    suffix = _suffix(filename)
    if suffix in IMAGES:
        raise Unreadable("This is an image (a scan or a photo): reading images is not available yet. Upload the PDF the "
                         "system printed, or paste the paper's text.",
                         "هذا الملف صورة (مسح ضوئي أو تصوير): قراءة الصور غير متاحة بعد. ارفع ملف PDF الذي يطبعه النظام أو "
                         "الصق نص المستند.")
    if suffix == ".pdf":
        sections = _pdf(content)
    elif suffix == ".docx":
        sections = _docx(content)
    elif suffix == ".txt" or suffix == "":
        sections = [("p1", _clean(_decode(content)))]
    else:
        raise Unreadable("Upload a PDF, Word (.docx) or text file.", "ارفع ملف PDF أو Word ‏(docx) أو ملفًا نصيًا.")
    sections = [(ref, text) for ref, text in sections if text]
    if sum(len(t) for _r, t in sections) < MIN_CHARS:
        raise Unreadable("No text could be read from this file: it looks like a scan. Upload the PDF the system printed, "
                         "or paste the paper's text.",
                         "لم يُقرأ أي نص من هذا الملف ويبدو أنه مسح ضوئي: ارفع ملف PDF الذي يطبعه النظام أو الصق نص المستند.")
    return sections


def _reflow(text: str) -> str:
    """A PDF gives its text line by line as printed, so a sentence wraps over several lines: a long line that does not
    end a sentence is joined to the next; short lines (headings, list items) stay on their own."""
    out: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if out and out[-1] and line and len(out[-1]) >= WRAP_MIN and not SENTENCE_END.search(out[-1]):
            out[-1] = f"{out[-1]} {line}"
        else:
            out.append(line)
    return "\n".join(out)


def _decode(content: bytes) -> str:
    """UTF-8 (with or without a byte-order mark), UTF-16 only with its mark (without one any even-length bytes would
    "decode"), else Windows Arabic (cp1256), the usual encoding of Arabic text files saved on Windows."""
    if content[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return content.decode("utf-16", errors="replace")
    for encoding in ("utf-8-sig", "cp1256"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1")


def _pdf(content: bytes) -> list[tuple[str, str]]:
    from pypdf import PdfReader  # imported here: only this path needs it
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise Unreadable("The PDF is password-protected.", "ملف PDF محمي بكلمة سر.")
        return [(f"p{i}", _clean(_reflow(page.extract_text() or "")))
                for i, page in enumerate(reader.pages[:MAX_PAGES], start=1)]
    except (PdfReadError, ValueError, KeyError, OSError) as exc:
        if isinstance(exc, Unreadable):
            raise
        raise Unreadable("The PDF could not be opened.", "تعذّر فتح ملف PDF.") from None


def _docx(content: bytes) -> list[tuple[str, str]]:
    try:
        check_zip(content)
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            root = ElementTree.fromstring(z.read("word/document.xml"))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, ArchiveError):
        raise Unreadable("The Word file could not be opened.", "تعذّر فتح ملف Word.") from None
    paragraphs = ["".join(t.text or "" for t in p.iter(f"{WORD_NS}t")) for p in root.iter(f"{WORD_NS}p")]
    return [("p1", _clean("\n".join(p for p in paragraphs if p.strip())))]
