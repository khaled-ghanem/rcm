"""Payer memory: how this organization's own payers answered each service before, read from its answer files.

The Auditor's model learned from one hospital's history; what a payer does with a service at THIS organization is in
its own answers (the files uploaded to Denial Insights). Beside a line about to be sent, the memory says: of the N lines
of this service this payer answered between two months, D were denied, mostly for code X. Codes only, never the
payer's free text; groups of at least MIN_CELL lines only (rcm.data.privacy); nothing until answers are uploaded. It is
the organization's memory (contracts are made with the organization, not a branch) and it is read when lines are shown,
so a file of answers uploaded today also speaks for the batches checked before it.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock

import pandas as pd
from sqlalchemy.orm import Session

from rcm.data.claims_parser import normalize_payer
from rcm.data.name_mapping import normalize_key
from rcm.outcomes.intelligence import MIN_CELL, known_lines, wilson
from rcm.outcomes.store import batch_files, combine

TOP_CODES = 2
CACHE_TENANTS = 64
_cache: OrderedDict[str, tuple[tuple, Memory]] = OrderedDict()
_lock = Lock()


@dataclass(frozen=True)
class Memory:
    by_code: dict[tuple[str, str], dict] = field(default_factory=dict)  # (payer, service code) -> what it did
    by_name: dict[tuple[str, str], dict] = field(default_factory=dict)  # (payer, service name) when the code is unknown

    def recall(self, payer: object, service_code: object = None, service_name: object = None) -> dict | None:
        """What this payer did with this service here, or None (never answered it, or too few lines to say)."""
        name = normalize_payer(payer)
        code = str(service_code or "").strip().upper()
        if code and (name, code) in self.by_code:
            return self.by_code[(name, code)]
        key = normalize_key(service_name)
        return self.by_name.get((name, key)) if key else None


def _stats(group: pd.DataFrame) -> dict:
    lines, denied = len(group), int(group["denied"].sum())
    low, high = wilson(denied, lines)
    codes = group.loc[group["denied"] & group["chi_codes"].notna(), "chi_codes"].astype(str).str.split("|").str[0].str.strip()
    counts = codes[codes.ne("")].value_counts()
    months = group["month"].dropna()
    return {"lines": lines, "denied_lines": denied, "rate": denied / lines, "rate_low": low, "rate_high": high,
            "codes": [{"code": str(c), "share": float(n) / denied} for c, n in counts.head(TOP_CODES).items()] if denied else [],
            "from_month": str(months.min()) if len(months) else None, "to_month": str(months.max()) if len(months) else None}


def build_memory(outcomes: pd.DataFrame, min_cell: int = MIN_CELL) -> Memory:
    df = known_lines(outcomes) if len(outcomes) else outcomes
    if df.empty:
        return Memory()
    df = df.assign(_payer=df["payer"].map(normalize_payer),
                   _code=df["service_code"].fillna("").astype(str).str.strip().str.upper(),
                   _name=df["service_name"].map(normalize_key))
    by_code = {(p, c): _stats(g) for (p, c), g in df[df["_code"].ne("")].groupby(["_payer", "_code"]) if len(g) >= min_cell}
    by_name = {(p, n): _stats(g) for (p, n), g in df[df["_name"].ne("")].groupby(["_payer", "_name"]) if len(g) >= min_cell}
    return Memory(by_code, by_name)


def tenant_memory(db: Session, tenant_id: str, work_dir: Path) -> Memory | None:
    """The tenant's memory, rebuilt only when its answer files change; None when it has none."""
    files = batch_files(db, tenant_id, work_dir)
    if not files:
        return None
    with _lock:
        cached = _cache.get(tenant_id)
        if cached is not None and cached[0] == files:
            _cache.move_to_end(tenant_id)
            return cached[1]
    memory = build_memory(combine(files))
    with _lock:
        _cache[tenant_id] = (files, memory)
        _cache.move_to_end(tenant_id)
        while len(_cache) > CACHE_TENANTS:
            _cache.popitem(last=False)
    return memory
