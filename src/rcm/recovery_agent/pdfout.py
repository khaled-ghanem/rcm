"""One PDF to upload in a payer's portal or the HIS screen (docs/recovery_change_plan.md, C11): a cover page with the
justification and the quoted sentences, then the pages of the paper itself.

Most rejections teams answer by pasting the justification into the clearinghouse or HIS screen and attaching one file;
this is that file. The cover is in English (the payers' review language; the Arabic text is the copy button's), set in a
standard PDF font with no font file to embed. The paper's own pages follow as they were uploaded when it was a PDF; a
Word or text paper is set as text pages, except Arabic text, which a standard font cannot draw: its file is attached as
it is. Above the size limit only the pages that hold a quoted sentence are kept, then nothing (the caller says so).
"""

from __future__ import annotations

import io
import textwrap

from pypdf import PdfReader, PdfWriter

WIDTH, LINES_PER_PAGE = 92, 52
DEFAULT_CAP_MB = 5.0  # NPHIES and portal limits vary: an organization setting, until checked against the IG


class TooLarge(ValueError):
    """Even the pages that hold the quotes are above the size limit."""


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _latin(text: str) -> bool:
    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return True


def text_pdf(lines: list[str]) -> bytes:
    """Pages of text in Helvetica 10 pt, wrapped at WIDTH characters; characters outside Latin-1 become '?'."""
    wrapped: list[str] = []
    for line in lines:
        wrapped += textwrap.wrap(line, WIDTH) or [""]
    pages = [wrapped[i:i + LINES_PER_PAGE] for i in range(0, max(len(wrapped), 1), LINES_PER_PAGE)]
    objects: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>", b""]  # the page tree is filled in below
    kids = []
    font_id = 3
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    for page in pages:
        ops = ["BT /F1 10 Tf 13 TL 56 790 Td"] + [f"({_escape(x)}) Tj T*" for x in page] + ["ET"]
        content = "\n".join(ops).encode("latin-1", errors="replace")
        objects.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        content_id = len(objects)
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R "
                       b"/Resources << /Font << /F1 %d 0 R >> >> >>" % (content_id, font_id))
        kids.append(len(objects))
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def cover_lines(claim_ref: str, seq: int, justification_en: str, quotes: list[str], paper_title: str) -> list[str]:
    lines = [f"Claim {claim_ref}, item {seq}: supporting justification", "", *justification_en.splitlines(), ""]
    if quotes:
        lines += ["Quoted from the attached paper:", *[f"- \"{q}\"" for q in quotes], ""]
    lines.append(f"Attached: {paper_title}")
    return lines


def merged(cover: list[str], original: bytes | None, original_name: str, sections: list[str],
           quotes: list[str], cap_mb: float = DEFAULT_CAP_MB) -> tuple[bytes, list[str]]:
    """(the PDF, notes for the person). The cover, then the paper: its own pages for a PDF, text pages for a Latin
    Word or text paper; above `cap_mb` only the pages with a quote; TooLarge when even those do not fit."""
    notes: list[str] = []
    writer = PdfWriter()
    for page in PdfReader(io.BytesIO(text_pdf(cover))).pages:
        writer.add_page(page)
    paper_pages = []
    if original is not None and original_name.lower().endswith(".pdf"):
        paper_pages = list(PdfReader(io.BytesIO(original)).pages)
    elif sections:
        text = "\n\n".join(sections)
        if _latin(text):
            paper_pages = list(PdfReader(io.BytesIO(text_pdf(text.splitlines()))).pages)
        else:
            notes.append("arabic_original")  # attach the file itself: a standard font cannot draw Arabic
    for page in paper_pages:
        writer.add_page(page)
    out = _write(writer)
    if len(out) <= cap_mb * 1_000_000:
        return out, notes
    keep = [p for p in paper_pages if any(q[:40].lower() in (p.extract_text() or "").lower() for q in quotes if q)]
    trimmed = PdfWriter()
    for page in PdfReader(io.BytesIO(text_pdf(cover))).pages:
        trimmed.add_page(page)
    for page in keep:
        trimmed.add_page(page)
    out = _write(trimmed)
    if len(out) > cap_mb * 1_000_000:
        raise TooLarge(f"the paper is larger than {cap_mb:g} MB even with only the quoted pages")
    return out, [*notes, "trimmed"]


def _write(writer: PdfWriter) -> bytes:
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()
