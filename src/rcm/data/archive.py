"""Guarding the readers of zipped uploads (.xlsx, .docx) against a file that unpacks to far more than it weighs.

An .xlsx or .docx is a zip of XML. Spreadsheet and document XML packs about ten to twenty times; a "zip bomb" packs a
thousand times or more and would fill the server's memory while pandas or the Word reader unpacks it. The check reads
only the zip's directory (the sizes each member declares), never the members themselves.
"""

from __future__ import annotations

import io
import zipfile

MIN_ALLOWED = 200 * 1024 * 1024  # any upload may unpack to this much
RATIO = 40  # beyond MIN_ALLOWED, at most this many times its own size
MAX_MEMBERS = 10_000


class ArchiveError(ValueError):
    """The zip is not one a reader should open (the message says why, in plain words)."""


def check_zip(content: bytes, min_allowed: int = MIN_ALLOWED, ratio: int = RATIO) -> None:
    """Raise ArchiveError when the zip in `content` is not a zip, has too many members, or unpacks to too much."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            members = z.infolist()
    except zipfile.BadZipFile as exc:
        raise ArchiveError("the file is damaged or is not the type its name says") from exc
    if len(members) > MAX_MEMBERS:
        raise ArchiveError("the file holds too many parts")
    unpacked = sum(max(0, m.file_size) for m in members)
    if unpacked > max(min_allowed, ratio * len(content)):
        raise ArchiveError("the file unpacks to far more than its size (it may be damaged or unsafe)")
