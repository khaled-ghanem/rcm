"""The Denial X-ray: one printable report of where an organization's money is denied and the way back for each kind of
denial, from its payers' answers alone (an adjudicated export), in Arabic or English.

It is what the free diagnosis session promises within 48 hours (the site's "how we start"): the numbers are Denial
Insights' own (rcm.outcomes.intelligence: Wilson intervals, groups of at least MIN_CELL lines, money first), laid out
for a manager who reads it once, plus the payers' reason codes with the usual way back for each (the recovery agent's
playbooks, docs/services/recovery.md). Aggregates only: no line, patient, member, diagnosis or remark is in it, and groups
under MIN_CELL lines are hidden. A synthetic input says so on every page.
"""

from __future__ import annotations

import html
from datetime import date
from typing import Any

import pandas as pd

from rcm.explain.nphies import reason_name
from rcm.outcomes import intelligence as intel
from rcm.outcomes.words import label

TOP_ROWS = 10
TOP_CODES = 10
TOP_OPPORTUNITIES = 5
# the usual way back for a payer's reason code (the agent's playbooks); by code first, then by family
ROUTE_HINTS: dict[str, tuple[str, str]] = {
    "BE-1-4": ("Corrected resubmission with the approval number, when an approval covers the service",
               "إعادة تقديم مصححة برقم الموافقة، إن وُجدت موافقة تغطي الخدمة"),
    "BE-1-5": ("Bill the approved quantity, or extend the approval", "فوترة الكمية الموافق عليها أو تمديد الموافقة"),
    "BE-1-3": ("Dispute when the contract price was billed; otherwise correct the price",
               "اعتراض إذا فوتر بسعر العقد، وإلا تصحيح السعر"),
    "CV-1-4": ("Dispute when the contract does not exclude the service", "اعتراض إذا لم يستثنِ العقد الخدمة"),
    "CV-1-9": ("Resubmission with the record when the visit was for a new condition",
               "إعادة تقديم مع الملف الطبي إذا كانت الزيارة لحالة جديدة"),
    "CV-2-1": ("Rarely recoverable: check eligibility before the service", "نادرًا ما يُسترد: تحقق من الأهلية قبل الخدمة"),
    "AD-2-4": ("Dispute when the services are distinct; a true duplicate is closed",
               "اعتراض إذا كانت الخدمتان مختلفتين؛ ويُغلق التكرار الفعلي"),
    "AD-2-5": ("Rarely recoverable: submit within the filing window", "نادرًا ما يُسترد: الرفع ضمن المدة"),
    "AD-2-6": ("Rarely recoverable: renew approvals before they expire", "نادرًا ما يُسترد: جدّد الموافقات قبل انتهائها"),
}
FAMILY_HINTS: dict[str, tuple[str, str]] = {
    "MN": ("Resubmission with the clinical justification from the record", "إعادة تقديم مع المبرر الطبي من الملف"),
    "SE": ("Information submission or resubmission with the missing document", "تقديم معلومات أو إعادة تقديم مع المستند الناقص"),
    "BE": ("Correct the claim and resubmit it", "تصحيح المطالبة وإعادة تقديمها"),
    "CV": ("Check the policy and the contract; dispute what they cover", "مراجعة الوثيقة والعقد والاعتراض على ما يغطيانه"),
    "AD": ("Check the administrative fact and correct or dispute", "مراجعة المعلومة الإدارية ثم التصحيح أو الاعتراض"),
}
TEXT: dict[str, dict[str, Any]] = {  # str values, and lists of paragraphs for next_h / method
    "en": {
        "title": "Denial X-ray", "subtitle": "Where the money is denied, and the way back",
        "synthetic": "Synthetic data: every number below is made up, to show the report.",
        "for": "For", "period": "Period", "lines": "Service lines", "billed": "Billed", "generated": "Generated",
        "denied": "Denied (SAR)", "of_billed": "of the billed amount", "rate": "Lines denied", "ci": "95% interval {low} to {high}",
        "preventable": "Mostly preventable", "of_denied": "SAR of the denied amount", "late": "Approved late",
        "late_sub": "{n} lines approved after a denial: {amount} SAR came back",
        "reasons_h": "What the money is denied for", "reason": "Reason", "owner": "Who fixes it", "share": "Share",
        "fix": "What to change",
        "payers_h": "By payer", "departments_h": "By department", "services_h": "By service", "name": "Name",
        "rate_col": "Denied lines", "money_col": "Denied (SAR)", "hidden": "{n} groups under {k} lines are not shown.",
        "codes_h": "The payers' reason codes", "code": "Code", "meaning": "Official meaning", "way_back": "Usual way back",
        "trend_h": "Month by month", "month": "Month", "edge": "partial month",
        "opps_h": "Where fixing would pay most",
        "opp": "{segment}: {rate} of lines denied for {reason}, against {base} overall; at the overall rate {what_if} SAR more "
               "would have been paid.",
        "next_h": "What we would do next",
        "next": ["Recover: work the denied claims still inside their resubmission window, money first, with a prepared "
                 "package per claim (corrected claim, information submission or dispute) that a person approves.",
                 "Prevent: put the top reasons above in front of the people who own them, as checks before submission.",
                 "Measure: the same report every month, so the change is counted in riyals."],
        "method_h": "How this was measured",
        "method": ["Source: the payers' answers file ({file}), {lines} lines, {first} to {last}.",
                   "Denied = rejected or partially approved. An approved amount below the billed one that is a co-payment or "
                   "the contract price is not a denial.",
                   "Rates carry a 95% Wilson interval. Groups with fewer than {k} lines are not shown: small groups can "
                   "point at one patient.",
                   "\"Mostly preventable\" = missing documentation and coverage, billing or administrative reasons.",
                   "The way back for a code is the usual one; each claim is checked against its own approvals, contract "
                   "and record before anything is sent."],
        "footer": "Teriaq | ترياق · Denial X-ray · aggregates only, no patient data",
    },
    "ar": {
        "title": "أشعة الرفض", "subtitle": "أين يُرفض المال، وطريق استرداده",
        "synthetic": "بيانات اصطناعية: كل الأرقام أدناه مختلقة لعرض شكل التقرير.",
        "for": "الجهة", "period": "الفترة", "lines": "بنود الخدمات", "billed": "المبلغ المفوتر", "generated": "تاريخ الإعداد",
        "denied": "المرفوض (ريال)", "of_billed": "من المبلغ المفوتر", "rate": "البنود المرفوضة", "ci": "مجال الثقة 95%: من {low} إلى {high}",
        "preventable": "يمكن تفاديه غالبًا", "of_denied": "ريال من المبلغ المرفوض", "late": "موافقات متأخرة",
        "late_sub": "{n} بندًا اعتُمد بعد الرفض: عاد منها {amount} ريال",
        "reasons_h": "لماذا يُرفض المال", "reason": "السبب", "owner": "من يصلحه", "share": "النسبة", "fix": "ما يجب تغييره",
        "payers_h": "حسب شركة التأمين", "departments_h": "حسب القسم", "services_h": "حسب الخدمة", "name": "الاسم",
        "rate_col": "البنود المرفوضة", "money_col": "المرفوض (ريال)", "hidden": "{n} مجموعة أقل من {k} بندًا غير معروضة.",
        "codes_h": "رموز الرفض لدى شركات التأمين", "code": "الرمز", "meaning": "المعنى الرسمي", "way_back": "طريق الاسترداد المعتاد",
        "trend_h": "شهرًا بشهر", "month": "الشهر", "edge": "شهر غير مكتمل",
        "opps_h": "أين يعطي الإصلاح أكبر عائد",
        "opp": "{segment}: رُفض {rate} من البنود بسبب «{reason}» مقابل {base} في المجمل؛ ولو كان بالمعدل العام لصُرف {what_if} ريال إضافية.",
        "next_h": "ما نقترحه بعد ذلك",
        "next": ["الاسترداد: العمل على المطالبات المرفوضة التي ما زالت ضمن مدة إعادة التقديم، الأعلى مبلغًا أولًا، بحزمة "
                 "جاهزة لكل مطالبة (مطالبة مصححة أو تقديم معلومات أو اعتراض) يعتمدها شخص من فريقكم.",
                 "الوقاية: وضع أهم الأسباب أعلاه أمام أصحابها كفحوص قبل الإرسال.",
                 "القياس: التقرير نفسه كل شهر، ليُحسب التغيير بالريال."],
        "method_h": "كيف قيس ذلك",
        "method": ["المصدر: ملف ردود شركات التأمين ({file})، {lines} بندًا، من {first} إلى {last}.",
                   "المرفوض = مرفوض أو موافَق عليه جزئيًا. المبلغ المعتمد الأقل من المفوتر بسبب نسبة التحمل أو سعر العقد ليس رفضًا.",
                   "تُعرض النسب بمجال ثقة ويلسون 95%. لا تُعرض المجموعات الأقل من {k} بندًا لأنها قد تشير إلى مريض بعينه.",
                   "«يمكن تفاديه غالبًا» = نقص التوثيق وأسباب التغطية والفوترة والإدارة.",
                   "طريق الاسترداد لكل رمز هو المعتاد؛ وتُفحص كل مطالبة مقابل موافقاتها وعقدها وملفها قبل إرسال أي شيء."],
        "footer": "ترياق | Teriaq · أشعة الرفض · أرقام مجمعة فقط بلا بيانات مرضى",
    },
}


def _money(v: float) -> str:
    return f"{v:,.0f}"


def _pct(v: float) -> str:
    return f"{100 * v:.0f}%" if v >= 0.01 or v == 0 else f"{100 * v:.1f}%"


def route_hint(code: str, lang: str) -> str:
    en, ar = ROUTE_HINTS.get(code) or FAMILY_HINTS.get(code[:2], ("Read the reason and decide", "قراءة السبب وتحديد الإجراء"))
    return ar if lang == "ar" else en


def reason_codes(df: pd.DataFrame, top: int = TOP_CODES, min_cell: int = intel.MIN_CELL) -> list[dict]:
    """The payers' first reason code on each denied line, most money first; codes on fewer than `min_cell` lines are
    left out."""
    denied = df[df["denied"] & df["chi_codes"].notna()]
    if denied.empty:
        return []
    first = denied["chi_codes"].astype(str).str.split("|").str[0].str.strip()
    table = denied.assign(code=first).groupby("code").agg(lines=("denied", "size"), amount=("amount_denied", "sum"))
    lost = float(df.loc[df["denied"], "amount_denied"].sum())
    table = table[table["lines"] >= min_cell].sort_values(["amount", "lines"], ascending=False).head(top)
    return [{"code": code, "lines": int(r["lines"]), "amount_denied": float(r["amount"]),
             "share": float(r["amount"]) / lost if lost else 0.0} for code, r in table.iterrows() if code]


def build_xray(outcomes: pd.DataFrame, source: str = "", organization: str | None = None, synthetic: bool = False,
               today: date | None = None) -> dict[str, Any]:
    """Every number of the report, from the outcomes frame Denial Insights uses (rcm.outcomes.ingest.build_outcomes)."""
    df = intel.known_lines(outcomes)
    if df.empty:
        return {"empty": True}
    return {
        "empty": False, "organization": organization, "synthetic": synthetic, "source": source,
        "generated": (today or date.today()).isoformat(), "scope": intel.scope(outcomes), "kpis": intel.kpis(df),
        "reasons": intel.by_reason(df),
        "breakdowns": {dim: intel.breakdown(df, dim, TOP_ROWS) for dim in ("payer", "department", "service_name")},
        "codes": reason_codes(df), "trend": intel.trend(df),
        "opportunities": intel.opportunities(df, top=TOP_OPPORTUNITIES)["by_reason"],
    }


CSS = """
:root { --ink:#0f2a2e; --muted:#5b6b6e; --line:#d9e2e1; --teal:#0f766e; --gold:#b7791f; --red:#b42318; --paper:#fff; }
* { box-sizing: border-box; }
body { margin: 0; background: #eef3f2; color: var(--ink); font: 14px/1.55 "IBM Plex Sans Arabic", "Segoe UI", Tahoma, sans-serif; }
.page { max-width: 210mm; margin: 0 auto; background: var(--paper); padding: 18mm 16mm; }
h1 { font-size: 30px; margin: 0; color: var(--teal); } h2 { font-size: 18px; margin: 28px 0 10px; border-block-end: 2px solid var(--line); padding-block-end: 6px; }
.sub { color: var(--muted); margin: 2px 0 14px; } .meta { color: var(--muted); font-size: 12.5px; }
.banner { background: #fff6e0; border: 1px solid #f0d58c; color: #6b4a00; padding: 8px 12px; border-radius: 8px; margin: 10px 0; font-weight: 600; }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin: 16px 0; }
.kpi { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; }
.kpi b { display: block; font-size: 22px; } .kpi span { color: var(--muted); font-size: 12px; }
.kpi.money b { color: var(--red); } .kpi.good b { color: var(--teal); }
table { width: 100%; border-collapse: collapse; font-size: 13px; } th, td { padding: 6px 8px; border-block-end: 1px solid var(--line); text-align: start; vertical-align: top; }
th { color: var(--muted); font-weight: 600; font-size: 12px; } td.num, th.num { text-align: end; white-space: nowrap; font-variant-numeric: tabular-nums; }
.bar { height: 8px; background: #e4ecea; border-radius: 4px; min-width: 60px; } .bar i { display: block; height: 100%; background: var(--gold); border-radius: 4px; }
.note { color: var(--muted); font-size: 12px; margin: 6px 0 0; } ul.steps li { margin-block-end: 6px; }
bdi { unicode-bidi: isolate; } .ltr { direction: ltr; unicode-bidi: isolate; } td.code { white-space: nowrap; }
footer { margin-top: 28px; color: var(--muted); font-size: 11.5px; border-block-start: 1px solid var(--line); padding-block-start: 8px; }
@media (max-width: 700px) { .page { padding: 16px; } .kpis { grid-template-columns: repeat(2, 1fr); } }
@media print { body { background: none; } .page { padding: 0; max-width: none; } h2 { break-after: avoid; } tr { break-inside: avoid; } }
"""


def render_html(x: dict[str, Any], lang: str = "ar") -> str:
    """A self-contained page (no script, no outside file) that prints on A4."""
    t = TEXT["ar" if lang == "ar" else "en"]
    e = html.escape
    if x.get("empty"):
        return f"<!doctype html><html lang=\"{lang}\"><meta charset=\"utf-8\"><title>{e(t['title'])}</title><p>-</p></html>"
    k, sc = x["kpis"], x["scope"]
    late = t["late_sub"].format(n=f"{k['late_approved_lines']:,}", amount=_money(k["late_approved_amount"]))
    name = lambda row: row.get("value_ar") if lang == "ar" and row.get("value_ar") else row["value"]  # noqa: E731
    out = [f"<!doctype html><html lang=\"{lang}\" dir=\"{'rtl' if lang == 'ar' else 'ltr'}\"><head><meta charset=\"utf-8\">"
           f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>{e(t['title'])}</title>"
           f"<style>{CSS}</style></head><body><main class=\"page\">",
           f"<h1>{e(t['title'])}</h1><p class=\"sub\">{e(t['subtitle'])}</p>"]
    if x["synthetic"]:
        out.append(f"<p class=\"banner\">{e(t['synthetic'])}</p>")
    period = f"<span class=\"ltr\">{e(str(sc['first_month']))} – {e(str(sc['last_month']))}</span>"
    who = f"{e(t['for'])}: <bdi>{e(x['organization'])}</bdi> · " if x.get("organization") else ""
    out.append(f"<p class=\"meta\">{who}{e(t['period'])}: {period} · {e(t['lines'])}: {k['lines']:,} · {e(t['billed'])}: "
               f"{_money(k['amount'])} · {e(t['generated'])}: <span class=\"ltr\">{e(x['generated'])}</span></p>")
    out.append("<section class=\"kpis\">"
               f"<div class=\"kpi money\"><span>{e(t['denied'])}</span><b>{_money(k['amount_denied'])}</b>"
               f"<span>{_pct(k['amount_rate'])} {e(t['of_billed'])}</span></div>"
               f"<div class=\"kpi\"><span>{e(t['rate'])}</span><b>{_pct(k['denial_rate'])}</b>"
               f"<span>{e(t['ci'].format(low=_pct(k['denial_rate_low']), high=_pct(k['denial_rate_high'])))}</span></div>"
               f"<div class=\"kpi good\"><span>{e(t['preventable'])}</span><b>{_pct(k['addressable_share'])}</b>"
               f"<span>{_money(k['addressable_amount'])} {e(t['of_denied'])}</span></div>"
               f"<div class=\"kpi\"><span>{e(t['late'])}</span><b>{k['late_approved_lines']:,}</b>"
               f"<span>{e(late)}</span>"
               "</div></section>")

    out.append(f"<h2>{e(t['reasons_h'])}</h2><table><thead><tr><th>{e(t['reason'])}</th><th>{e(t['owner'])}</th>"
               f"<th class=\"num\">{e(t['money_col'])}</th><th>{e(t['share'])}</th><th>{e(t['fix'])}</th></tr></thead><tbody>")
    for r in x["reasons"]:
        out.append(f"<tr><td>{e(label(lang, 'reason_group', r['reason_group']))}<div class=\"note\">"
                   f"{e(label(lang, 'fixability', r['fixability']))}</div></td><td>{e(label(lang, 'owner', r['owner']))}</td>"
                   f"<td class=\"num\">{_money(r['amount_denied'])}</td><td><div class=\"bar\"><i style=\"width:"
                   f"{100 * r['share']:.0f}%\"></i></div>{_pct(r['share'])}</td><td>{e(label(lang, 'action', r['action']))}</td></tr>")
    out.append("</tbody></table>")

    for dim, head in (("payer", "payers_h"), ("department", "departments_h"), ("service_name", "services_h")):
        b = x["breakdowns"][dim]
        if not b["rows"]:
            continue
        out.append(f"<h2>{e(t[head])}</h2><table><thead><tr><th>{e(t['name'])}</th><th class=\"num\">{e(t['lines'])}</th>"
                   f"<th class=\"num\">{e(t['rate_col'])}</th><th class=\"num\">{e(t['money_col'])}</th><th>{e(t['share'])}</th>"
                   "</tr></thead><tbody>")
        for r in b["rows"]:
            out.append(f"<tr><td><bdi>{e(name(r))}</bdi></td><td class=\"num\">{r['lines']:,}</td><td class=\"num\">"
                       f"{_pct(r['rate'])}</td><td class=\"num\">{_money(r['amount_denied'])}</td><td><div class=\"bar\">"
                       f"<i style=\"width:{100 * r['share']:.0f}%\"></i></div></td></tr>")
        out.append("</tbody></table>")
        if b["hidden"]:
            out.append(f"<p class=\"note\">{e(t['hidden'].format(n=b['hidden'], k=intel.MIN_CELL))}</p>")

    if x["codes"]:
        out.append(f"<h2>{e(t['codes_h'])}</h2><table><thead><tr><th>{e(t['code'])}</th><th>{e(t['meaning'])}</th>"
                   f"<th class=\"num\">{e(t['money_col'])}</th><th>{e(t['way_back'])}</th></tr></thead><tbody>")
        for c in x["codes"]:
            meaning = reason_name(c["code"], lang) or ""
            out.append(f"<tr><td class=\"ltr code\">{e(c['code'])}</td><td>{e(meaning)}</td><td class=\"num\">"
                       f"{_money(c['amount_denied'])}</td><td>{e(route_hint(c['code'], lang))}</td></tr>")
        out.append("</tbody></table>")

    if x["opportunities"]:
        out.append(f"<h2>{e(t['opps_h'])}</h2><ul class=\"steps\">")
        for o in x["opportunities"]:
            segment = o.get("value_ar") if lang == "ar" and o.get("value_ar") else o["value"]
            out.append("<li>" + e(t["opp"].format(segment=segment, rate=_pct(o["rate"]),
                                                  reason=label(lang, "reason_group", o["reason_group"]),
                                                  base=_pct(o["baseline_rate"]), what_if=_money(o["what_if"]))) + "</li>")
        out.append("</ul>")

    if x["trend"]:
        top = max(r["amount_denied"] for r in x["trend"]) or 1.0
        out.append(f"<h2>{e(t['trend_h'])}</h2><table><thead><tr><th>{e(t['month'])}</th><th class=\"num\">"
                   f"{e(t['rate_col'])}</th><th class=\"num\">{e(t['money_col'])}</th><th></th></tr></thead><tbody>")
        for r in x["trend"]:
            edge = f" <span class=\"note\">({e(t['edge'])})</span>" if r["partial_month"] else ""
            out.append(f"<tr><td class=\"ltr\">{e(r['month'])}{edge}</td><td class=\"num\">{_pct(r['rate'])}</td>"
                       f"<td class=\"num\">{_money(r['amount_denied'])}</td><td><div class=\"bar\"><i style=\"width:"
                       f"{100 * r['amount_denied'] / top:.0f}%\"></i></div></td></tr>")
        out.append("</tbody></table>")

    out.append(f"<h2>{e(t['next_h'])}</h2><ul class=\"steps\">" + "".join(f"<li>{e(s)}</li>" for s in t["next"]) + "</ul>")
    method = [s.format(file=x["source"] or "-", lines=f"{sc['lines']:,}", first=sc["first_month"], last=sc["last_month"],
                       k=intel.MIN_CELL) for s in t["method"]]
    out.append(f"<h2>{e(t['method_h'])}</h2><ul class=\"steps\">" + "".join(f"<li>{e(s)}</li>" for s in method) + "</ul>")
    out.append(f"<footer>{e(t['footer'])}</footer></main></body></html>")
    return "\n".join(out)
