"""Evidence ids: the stable names the recovery agent cites, its tools return and the answer key uses.

An id is `<kind>:<body>`. Bodies are built from business keys (never database row ids), so the same fact has the same
id in every run and in the answer key:

    pa:<pa_ref>/<service_code>                    one service of a prior authorization
    clause:<contract_ref>#<clause_ref>            a contract clause
    price:<contract_ref>/<service_code>@<date>    a price-list row, by the date it takes effect
    payer:<payer slug>#<setting>                  a payer setting recorded by the admin (e.g. filing_window_days)
    policy:<member_key>/<payer slug>              a member's coverage with one payer
    claim:<claim_ref>                             a claim header (dates, approval references, attachments)
    item:<claim_ref>/<seq>                        one claim item with its decision
    doc:<doc_ref> or doc:<doc_ref>#<section_ref>  a clinical document, or one section of it
    reg:<source>#<ref>                            a regulation section

Codes and references are percent-encoded where they hold a separator (`/`, `#`, `@`, `:`, space or `+`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote, unquote

KINDS = ("pa", "clause", "price", "payer", "policy", "claim", "item", "doc", "reg")
_SAFE = "-._~"
_ID = re.compile(r"^(?P<kind>[a-z]+):(?P<body>\S+)$")


def _q(value: object) -> str:
    return quote(str(value), safe=_SAFE)


def slug(name: str) -> str:
    """Payer names hold spaces ("AL RAJHI"); ids use "AL-RAJHI"."""
    return re.sub(r"[^A-Z0-9]+", "-", str(name).upper()).strip("-")


def pa_id(pa_ref: str, service_code: str) -> str:
    return f"pa:{_q(pa_ref)}/{_q(service_code)}"


def clause_id(contract_ref: str, clause_ref: str) -> str:
    return f"clause:{_q(contract_ref)}#{_q(clause_ref)}"


def price_id(contract_ref: str, service_code: str, effective_from: date) -> str:
    return f"price:{_q(contract_ref)}/{_q(service_code)}@{effective_from.isoformat()}"


def payer_setting_id(payer: str, setting: str) -> str:
    return f"payer:{slug(payer)}#{_q(setting)}"


def policy_id(member_key: str, payer: str) -> str:
    return f"policy:{_q(member_key)}/{slug(payer)}"


def claim_id(claim_ref: str) -> str:
    return f"claim:{_q(claim_ref)}"


def item_id(claim_ref: str, seq: int) -> str:
    return f"item:{_q(claim_ref)}/{int(seq)}"


def doc_id(doc_ref: str, section_ref: str | None = None) -> str:
    return f"doc:{_q(doc_ref)}" + (f"#{_q(section_ref)}" if section_ref else "")


def reg_id(source: str, ref: str) -> str:
    return f"reg:{_q(source)}#{_q(ref)}"


@dataclass(frozen=True)
class EvidenceRef:
    """A parsed id: its kind and the decoded parts of its body, in the order of the grammar above."""

    kind: str
    parts: tuple[str, ...]

    def __str__(self) -> str:
        return format_ref(self)


def parse(eid: str) -> EvidenceRef:
    """Split an id into its kind and parts. Raises ValueError for anything outside the grammar."""
    match = _ID.match(eid or "")
    if not match or match["kind"] not in KINDS:
        raise ValueError(f"not an evidence id: {eid!r}")
    kind, body = match["kind"], match["body"]
    parts: tuple[str, ...]
    if kind in ("clause", "payer", "reg"):
        head, sep, tail = body.partition("#")
        parts = (head, tail) if sep and head and tail else ()
    elif kind == "doc":
        head, sep, tail = body.partition("#")
        parts = (head, tail) if sep else (head,)
        if not head or (sep and not tail):
            parts = ()
    elif kind == "price":
        head, sep, when = body.rpartition("@")
        ref, slash, code = head.partition("/")
        parts = (ref, code, when) if sep and slash and ref and code and _is_date(when) else ()
    elif kind in ("pa", "policy", "item"):
        head, sep, tail = body.partition("/")
        parts = (head, tail) if sep and head and tail else ()
        if kind == "item" and parts and not tail.isdigit():
            parts = ()
    else:  # claim
        parts = (body,)
    if not parts:
        raise ValueError(f"malformed {kind} id: {eid!r}")
    return EvidenceRef(kind, tuple(unquote(p) for p in parts))


def format_ref(ref: EvidenceRef) -> str:
    builders = {
        "pa": lambda p: pa_id(*p), "clause": lambda p: clause_id(*p), "price": lambda p: price_id(p[0], p[1], date.fromisoformat(p[2])),
        "payer": lambda p: f"payer:{p[0]}#{_q(p[1])}", "policy": lambda p: f"policy:{_q(p[0])}/{p[1]}",
        "claim": lambda p: claim_id(*p), "item": lambda p: item_id(p[0], int(p[1])), "doc": lambda p: doc_id(*p),
        "reg": lambda p: reg_id(*p),
    }
    return builders[ref.kind](ref.parts)


def is_valid(eid: str) -> bool:
    try:
        parse(eid)
    except ValueError:
        return False
    return True


def _is_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True
