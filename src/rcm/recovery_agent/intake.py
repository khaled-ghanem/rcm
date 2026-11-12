"""Intake: which items of a claim are denied, for what reason, and how much is at stake.

The reason is the payer's code when it gave one. When it gave free text only ("nc", "not justified", "الخدمة غير مغطاة",
"... (COMM REQ)"), the code is read from the wording with ordered rules (the first match wins: specific phrases before
general ones, so "attach investigations justifying ..." is a documentation request, not a medical-necessity one). Text
the rules cannot place stays without a code; the agent then asks the payer for the reason (CHI Executive Regulation
article 98 obliges the payer to state it).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from rcm.recovery_agent.tools import CaseView, ItemView
from rcm.world.kb import plain_arabic

CODE = re.compile(r"\b(AD|BE|CV|MN|SE)-\d-\d{1,2}\b")
REMARK_RULES: tuple[tuple[str, str], ...] = (  # (pattern on the remark, code); Arabic is matched after plain_arabic
    # the most specific phrases first (measured on real payer remarks, 2026-11-03: these were left unread before)
    (r"annual limit|sub-?limit|limit (amount )?exceeded|الحد السنوي|استنفاد الحد", "CV-1-8"),
    (r"approval already exist", "AD-2-4"),
    (r"invalid auth\s*ref|auth\s*ref (number )?not related|no request exists for reference", "BE-1-4"),
    (r"too frequent|frequency (limit|exceeded)|تكرار الخدمه", "CV-3-2"),
    (r"refill too soon|early refill|صرف مبكر", "CV-4-8"),
    (r"\bnot sfda\b|not approved by (the )?(saudi )?(fda|sfda)|غير مسجل في هيئه الغذاء", "CV-4-10"),
    (r"out of (the )?network|outside (the )?network|خارج الشبكه", "CV-1-1"),
    (r"urgency criteria|not an emergency|not (an )?urgent|غير طارئ", "CV-1-5"),
    (r"pre-?existing", "CV-1-6"),
    (r"(service )?not performed|لم تقدم الخدمه", "BE-1-2"),
    (r"approval (has )?expired|after (the )?approval validity|outside (the )?authori[sz]ation validity|انتهاء صلاحيه الموافقه",
     "AD-2-6"),
    (r"quantity exceeds|claimed quantity|mismatch\w* between claim and approval|الكميه المطالب", "BE-1-5"),
    (r"approval required|new approval|pre-?authori[sz]ation|already approved services|تتطلب موافقه مسبقه", "BE-1-4"),
    (r"agreed price|contractual agreement|price list|السعر المتفق", "BE-1-3"),
    (r"duplicat|already been approved|مكرر", "AD-2-4"),
    (r"follow[- ]?up period|follow[- ]?up|فتره المتابعه", "CV-1-9"),
    (r"submission period|late submission|time limit|بعد انتهاء المده", "AD-2-5"),
    (r"not a covered member|policy is (cancelled|expired)|غير مشمول بالتغطيه", "CV-2-1"),
    (r"attach\w* (recent )?(investigation|lab|radiolog)|نتائج الفحوصات", "SE-1-6"),
    (r"treatment plan|الخطه العلاجيه", "SE-1-8"),
    (r"full medical data|clinical presentation|history of present|التاريخ المرضي|المستندات الداعمه", "SE-1-2"),
    (r"\bnc\b|not cover|not entitled|غير مغطاه|غير مستحق", "CV-1-4"),
    (r"not (clinically )?justif|not clinically indicated|\bnot indicated\b|not justifying|\bunjustified\b|^\s*nj\s*$|"
     r"مبرر طبي|لا تبرر|غير مبرر", "MN-1-1"),
)
_RULES = tuple((re.compile(p, re.I), code) for p, code in REMARK_RULES)
INFO_REQUEST = re.compile(r"\(COMM REQ\)|please (attach|provide|update)|يرجي ارفاق", re.I)


@dataclass
class DeniedItem:
    item: ItemView
    code: str | None
    code_source: str  # payer | remark | none
    at_stake: float
    remark: str
    info_request: str | None

    @property
    def family(self) -> str | None:
        return self.code[:2] if self.code else None


def _official() -> list[tuple[str, str]]:
    """The official reason wordings (lower case, first 30 characters), longest first: a payer that writes the wording
    without the code still names the code."""
    from rcm.explain.nphies import _names

    out = [(re.sub(r"\s+", " ", (entry.get("en") or "").lower())[:30].strip(), code) for code, entry in _names().items()]
    return sorted((x for x in out if len(x[0]) >= 18), key=lambda x: -len(x[0]))


def read_code(remark: str | None) -> str | None:
    """The NPHIES reason a free-text remark stands for, or None: its code, else the official wording, else the rules."""
    text = plain_arabic(remark or "")
    found = CODE.search(text)
    if found:
        return found.group(0)
    lowered = re.sub(r"\s+", " ", text.lower())
    official = next((code for wording, code in _official() if wording in lowered), None)
    if official:
        return official
    return next((code for pattern, code in _RULES if pattern.search(text)), None)


def denied_items(case: CaseView, decisions: dict[int, dict] | None = None) -> list[DeniedItem]:
    """The items whose latest decision cut them. `decisions` overrides an item's latest decision (later rounds)."""
    out = []
    for item in case.items:
        decision = (decisions or {}).get(item.seq) or (item.last if item.decisions else None)
        if decision is None or decision["outcome"] == "approved":
            continue
        codes = [c for c in decision.get("reason_codes") or [] if CODE.fullmatch(c)]
        remark = decision.get("remark") or ""
        code, source = (codes[0], "payer") if codes else (read_code(remark), "remark")
        info = decision.get("info_request") or (remark if INFO_REQUEST.search(plain_arabic(remark)) else None)
        # never negative: an approved amount on another basis than the claimed one (it may carry the patient's
        # share or tax) is not money the payer owes back
        at_stake = round(max(0.0, item.amount - float(decision.get("approved_amount") or 0.0)), 2)
        out.append(DeniedItem(item, code, source if code else "none", at_stake, remark, info))
    return out
