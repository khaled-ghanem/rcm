"""Coverage denials (docs/recovery_change_plan.md C20, C6): the payer's table of benefits read for a limit, and the
registration card that keeps eligibility denials from coming back.

**Tables of benefits.** A coverage denial ("annual limit exceeded" CV-1-8, "benefit maximum reached" CV-3-x) is answered
from the member's table of benefits: the limit for that service in that policy class. The organization uploads a
payer's table per class (Excel or CSV: benefit, limit, unit, period, note); a coverage line then shows the rows of the
table that name its service. Asked only where it pays: payers whose coverage denials reach `ASK_SAR` and have no table
on file.

**The registration card.** Eligibility denials (out of network, service or condition not covered, a pre-existing
condition not disclosed, a work injury) are not won back by appeals but prevented at the front desk. The card is a
printable page per payer: how many lines and how much each such reason cost, and what registration checks for it.
Aggregates only: no patient, no claim number.
"""

from __future__ import annotations

import re
from collections import defaultdict
from html import escape
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from rcm.db.models import AuditLog
from rcm.db.world_models import BenefitTable

LIMIT_CODES = ("CV-1-8", "CV-3-1", "CV-3-3", "CV-3-4", "CV-3-5")
ASK_SAR = 5000.0  # a payer's coverage denials worth asking for its table of benefits
HEADERS = {
    "benefit": ("benefit", "service", "coverage", "المنفعة", "الخدمة", "التغطية"),
    "limit": ("limit", "maximum", "max", "amount", "الحد", "الحد الأقصى", "المبلغ"),
    "unit": ("unit", "per", "الوحدة"),
    "period": ("period", "frequency", "المدة", "الفترة"),
    "note": ("note", "notes", "remarks", "ملاحظة", "ملاحظات"),
}
CHECKS = {  # what the front desk checks, per eligibility denial
    "CV-1-1": ("Check that this branch is in the member's network for this payer and class before the visit.",
               "تحقق قبل الزيارة من أن هذا الفرع ضمن شبكة العضو لهذه الشركة وهذه الفئة."),
    "CV-1-2": ("Check that the treating provider and specialty are eligible under the member's policy.",
               "تحقق من أن مقدم الخدمة والتخصص مؤهلان ضمن وثيقة العضو."),
    "CV-1-4": ("Check the table of benefits for the service; when it is not covered, tell the patient before the "
               "service (the patient's share).", "راجع جدول المنافع للخدمة؛ وإن لم تكن مغطاة فأبلغ المريض قبل تقديمها (حصة "
               "المريض)."),
    "CV-1-6": ("Ask about known conditions and check the policy's pre-existing-condition clause at registration.",
               "اسأل عن الأمراض المعروفة وراجع بند الأمراض السابقة في الوثيقة عند التسجيل."),
    "CV-1-7": ("Record the conditions the patient declares at registration, so a later denial can be answered.",
               "سجّل الأمراض التي يصرّح بها المريض عند التسجيل، ليُرد على أي رفض لاحق."),
    "CV-1-10": ("Ask whether the injury happened at work: work injuries go to the employer's or GOSI's cover.",
                "اسأل إن كانت الإصابة أثناء العمل: إصابات العمل على تغطية صاحب العمل أو التأمينات."),
}


class BenefitError(ValueError):
    def __init__(self, en: str, ar: str) -> None:
        super().__init__(en)
        self.ar = ar


def _column(frame: pd.DataFrame, names: tuple[str, ...]) -> str | None:
    lowered = {str(c).strip().lower().replace("_", " "): c for c in frame.columns}
    return next((lowered[n] for n in names if n in lowered), None)


def parse(frame: pd.DataFrame) -> list[dict[str, str]]:
    """The table's rows (benefit, limit, unit, period, note); raises BenefitError without a benefit and a limit."""
    cols = {key: _column(frame, names) for key, names in HEADERS.items()}
    if cols["benefit"] is None or cols["limit"] is None:
        raise BenefitError("The table needs a benefit (or service) column and a limit column.",
                           "يحتاج الجدول إلى عمود المنفعة (أو الخدمة) وعمود الحد.")
    rows = []
    for _, r in frame.iterrows():
        benefit = " ".join(str(r[cols["benefit"]] or "").split())
        if not benefit or benefit.lower() == "nan":
            continue
        rows.append({k: " ".join(str(r[c]).split())[:200] if c is not None and str(r[c]) != "nan" else ""
                     for k, c in cols.items()})
    if not rows:
        raise BenefitError("The table has no rows.", "الجدول بلا صفوف.")
    return rows[:2000]


def save(db: Session, tenant: str, payer: str, policy_class: str, rows: list[dict[str, str]], source: str,
         user: str) -> dict[str, Any]:
    """A payer's table for one class (an earlier one of the same payer and class is replaced)."""
    payer, policy_class = payer.strip().upper()[:100], policy_class.strip()[:64] or "all"
    for old in db.scalars(select(BenefitTable).where(BenefitTable.tenant_id == tenant, BenefitTable.payer == payer,
                                                     BenefitTable.policy_class == policy_class)):
        db.delete(old)
    db.add(BenefitTable(tenant_id=tenant, payer=payer, policy_class=policy_class, rows=rows, source=source[:300],
                        created_by=user))
    db.add(AuditLog(tenant_id=tenant, user_id=user, action="benefit_table_uploaded", object_type="payer",
                    object_id=payer, detail={"class": policy_class, "rows": len(rows)}))
    db.commit()
    return {"payer": payer, "policy_class": policy_class, "rows": len(rows)}


def tables(db: Session, tenant: str) -> list[dict[str, Any]]:
    return [{"id": t.id, "payer": t.payer, "policy_class": t.policy_class, "rows": t.rows, "source": t.source,
             "created_by": t.created_by, "created_at": t.created_at}
            for t in db.scalars(select(BenefitTable).where(BenefitTable.tenant_id == tenant)
                                .order_by(BenefitTable.payer, BenefitTable.policy_class))]


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z؀-ۿ]{4,}", text.lower())}


def for_line(on_file: list[dict[str, Any]], payer: str, service_name: str) -> list[dict[str, str]]:
    """The rows of the payer's tables that name the line's service (by the words they share), with their class."""
    want = _words(service_name)
    out = []
    for table in on_file:
        if table["payer"] != (payer or "").upper():
            continue
        for row in table["rows"]:
            if want & _words(row.get("benefit", "")):
                out.append({**row, "policy_class": table["policy_class"]})
    return out[:6]


def needed(lines: list[dict[str, Any]], on_file: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Payers whose limit denials are worth asking for their table of benefits, and have none on file."""
    have = {t["payer"] for t in on_file}
    money: dict[str, float] = defaultdict(float)
    count: dict[str, int] = defaultdict(int)
    for r in lines:
        if r.get("code") in LIMIT_CODES and not r.get("state"):
            money[r["payer"]] += float(r["at_stake"])
            count[r["payer"]] += 1
    return sorted(({"payer": p, "lines": count[p], "at_stake": round(m, 2)} for p, m in money.items()
                   if m >= ASK_SAR and p.upper() not in have), key=lambda x: -x["at_stake"])


def eligibility(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per payer and eligibility reason: lines and money (aggregates only)."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for r in lines:
        code = r.get("code")
        if code not in CHECKS:
            continue
        cell = out.setdefault((r["payer"], code), {"payer": r["payer"], "code": code, "lines": 0, "at_stake": 0.0,
                                                   "meaning_en": r.get("meaning_en"), "meaning_ar": r.get("meaning_ar")})
        cell["lines"] += 1
        cell["at_stake"] = round(cell["at_stake"] + float(r["at_stake"]), 2)
    return sorted(out.values(), key=lambda c: (-c["at_stake"], c["payer"]))


def card(cells: list[dict[str, Any]], lang: str = "ar") -> str:
    """The front desk's card: per payer the eligibility reasons that cost money, and what to check for each."""
    ar = lang == "ar"
    title = "بطاقة التسجيل: ما يمنع رفض الأهلية" if ar else "Registration card: preventing eligibility denials"
    lede = ("كل سبب أدناه رفض قبل أن يُقدَّم العلاج؛ يُمنع عند التسجيل لا بالاعتراض." if ar else
            "Each reason below is decided before the care is given: it is prevented at registration, not by an appeal.")
    rows = []
    for payer in dict.fromkeys(c["payer"] for c in cells):
        items = "".join(
            f'<li><b>{escape(c["code"])}</b> · {escape(str((c["meaning_ar"] if ar else c["meaning_en"]) or ""))} · '
            f'{c["lines"]} {"بند" if ar else "lines"}, {c["at_stake"]:.2f} {"ريال" if ar else "SAR"}<br>'
            f'{escape(CHECKS[c["code"]][1] if ar else CHECKS[c["code"]][0])}</li>' for c in cells if c["payer"] == payer)
        rows.append(f"<section><h2><bdi>{escape(payer)}</bdi></h2><ul>{items}</ul></section>")
    empty = "لا توجد حالات رفض أهلية." if ar else "No eligibility denials."
    style = ("@page{size:A4;margin:14mm}body{font-family:'IBM Plex Sans Arabic',Arial,sans-serif;font-size:11pt}"
             "li{margin-block:2mm}section{break-inside:avoid}")
    return (f'<!doctype html><html lang="{"ar" if ar else "en"}" dir="{"rtl" if ar else "ltr"}"><head><meta charset="utf-8">'
            f"<title>{escape(title)}</title><style>{style}</style></head><body><h1>{escape(title)}</h1><p>{escape(lede)}"
            f'</p>{"".join(rows) or "<p>" + empty + "</p>"}</body></html>')
