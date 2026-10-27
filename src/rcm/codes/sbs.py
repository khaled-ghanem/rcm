"""The SBS V3 code catalogue (Saudi Billing System, CHI): is a code valid for a service date, and what does it mean.

V3 is mandatory for services from 1 January 2026; a code missing from its 9,937 active codes is retired (one of the 412
V3 inactivated) or never existed, and NPHIES rejects the claim before any payer reads it. For earlier services V2
applied, whose list CHI does not publish openly, so those dates are "not checked" rather than guessed. A retired code
gets suggestions from the same 5-digit stem (V3 replaced many unilateral/bilateral pairs by one "-00" code); they are
suggestions for a person, never automatic replacements, because the official map lives in CHI's technical list.
"""

from __future__ import annotations

import gzip
import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

CATALOG_PATH = Path(__file__).parent / "data" / "sbs_v3.json.gz"
SOURCE_URL = "https://www.chi.gov.sa/Rules/DocLib2/SBS_V3_Tabular%20List.pdf"
EFFECTIVE = date(2026, 1, 1)
FORMAT = re.compile(r"^(\d{5})-?(\d{2})-?(\d{2})$")
ACTIVE, NOT_ACTIVE, BAD_FORMAT, NOT_CHECKED = "active", "not_active", "bad_format", "not_checked"


def hyphenate(code: str) -> str | None:
    """'418410000' or '41841-00-00' -> '41841-00-00'; None when it is not an SBS-shaped code."""
    m = FORMAT.match(str(code or "").strip())
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def looks_like_sbs(code: str | None) -> bool:
    return hyphenate(code or "") is not None


class SbsCatalog:
    def __init__(self, codes: list[dict], meta: dict) -> None:
        self.meta = meta
        self.codes = {c["code"]: c for c in codes}
        self.by_stem: dict[str, list[str]] = {}
        for code in self.codes:
            self.by_stem.setdefault(code[:5], []).append(code)

    @classmethod
    def load(cls, path: Path = CATALOG_PATH) -> SbsCatalog:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
        return cls(data["codes"], data["meta"])

    @property
    def active(self) -> frozenset[str]:
        """Every active code (hyphenated), as a set built once."""
        if "_active" not in self.__dict__:
            self.__dict__["_active"] = frozenset(self.codes)
        return self.__dict__["_active"]

    def __len__(self) -> int:
        return len(self.codes)

    def get(self, code: str) -> dict | None:
        key = hyphenate(code)
        return self.codes.get(key) if key else None

    def validate(self, code: str, on: date | None = None) -> dict:
        """{code, status, description?, chapter?, block?, suggestions} for a code used on a service date."""
        key = hyphenate(code)
        if key is None:
            return {"code": str(code), "status": BAD_FORMAT, "suggestions": []}
        if on is not None and on < EFFECTIVE:
            return {"code": key, "status": NOT_CHECKED, "suggestions": []}  # V2 era
        found = self.codes.get(key)
        if found is not None:
            return {"code": key, "status": ACTIVE, "description": found["description"], "chapter": found["chapter"],
                    "block": found["block"], "block_title": found["block_title"], "suggestions": []}
        # siblings first: the same middle pair, the "-00" code V3 made of retired unilateral/bilateral pairs, the nearest
        stem = sorted(self.by_stem.get(key[:5], []),
                      key=lambda c: (c[6:8] != key[6:8], c[-2:] != "00", abs(int(c[-2:]) - int(key[-2:])), c))
        return {"code": key, "status": NOT_ACTIVE,
                "suggestions": [{"code": c, "description": self.codes[c]["description"]} for c in stem[:5]]}


@lru_cache(maxsize=1)
def catalog() -> SbsCatalog:
    return SbsCatalog.load()
