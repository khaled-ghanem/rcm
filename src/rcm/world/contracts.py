"""Synthetic provider-payer contracts: terms as data, the same terms as citable clauses (English and Arabic), and price
lists built from the real prices of the export.

Every contract is generated: its reference starts with SYN-, its first clause says it is not the payer's real contract,
and it is written only to a sandbox tenant. Values the export cannot tell us (submission windows, approval validity)
are drawn from the ranges in `TERM_CHOICES`, which are assumptions listed in the world validation report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import numpy as np

from rcm.world.base import BasePopulation
from rcm.world.evidence import slug
from rcm.world.official import PA_CATEGORIES, PA_CATEGORY_BY_KEY

CONTRACT_PREFIX = "SYN-"
TERM_CHOICES = {  # drawn per payer; replaced by the real values once a client uploads its contracts
    "pa_threshold_sar": (300, 400, 500),  # the client's summary of the CHI framework: SAR 300-500
    "filing_window_days": (30, 30, 30, 45, 60),  # CHI-EXEC 90-7: 30 days unless the insurer accepted longer (assumed)
    "resubmission_window_days": (15, 15, 15, 30),  # CHI-EXEC 90-13: 15 days from the rejection (some contracts longer)
    "dispute_window_days": (30, 60, 90),  # assumption; CHI-EXEC 124 caps a complaint to CHI at 90 days
    "pa_validity_days": (14, 30),  # assumption
}
FOLLOWUP_DAYS = 14  # NPHIES CV-1-9: "Consultation is within 14-day follow up period"
EMERGENCY_NOTICE_HOURS = 24  # CHI framework (client summary): notify the payer within 24 hours
DOCUMENT_RULES = {  # service kind -> documents a payer may require with the claim (each payer keeps a subset)
    "advanced_imaging": ("radiology_report",), "physiotherapy": ("treatment_plan",), "dental_major": ("treatment_plan",),
    "chronic_medication": ("lab_result",), "biologics_oncology": ("lab_result",), "endoscopy_biopsy": ("clinical_note",),
    "genetic_sendout": ("clinical_note",),
}
DOCUMENT_TITLES = {
    "clinical_note": ("clinical note with the history of present illness", "التقرير الطبي متضمناً تاريخ المرض الحالي"),
    "lab_result": ("recent laboratory results", "نتائج المختبر الحديثة"),
    "radiology_report": ("report of the prior imaging", "تقرير الأشعة السابقة"),
    "treatment_plan": ("treatment plan", "الخطة العلاجية"),
}
AMENDED_SHARE = 0.15
AMENDMENT_RAISE = (1.05, 1.20)
MIN_AMENDED_LINES = 20


@dataclass
class Clause:
    ref: str
    topic: str
    title: str
    text_en: str
    text_ar: str
    meaning: dict = field(default_factory=dict)


@dataclass
class PriceRow:
    service_code: str
    service_name: str
    price: float
    effective_from: date
    effective_to: date | None = None


@dataclass
class WorldContract:
    reference: str
    payer: str
    title: str
    effective_from: date
    effective_to: date | None
    terms: dict
    clauses: list[Clause]
    prices: list[PriceRow]

    def __post_init__(self) -> None:
        self._by_code: dict[str, list[PriceRow]] = {}
        for row in self.prices:
            self._by_code.setdefault(row.service_code, []).append(row)

    def price_on(self, service_code: str, day: date) -> PriceRow | None:
        for row in self._by_code.get(service_code, ()):
            if row.effective_from <= day and (row.effective_to is None or day <= row.effective_to):
                return row
        return None

    def price_rows(self, service_code: str) -> list[PriceRow]:
        return list(self._by_code.get(service_code, ()))

    def clause(self, ref: str) -> Clause:
        return next(c for c in self.clauses if c.ref == ref)

    @property
    def amendment_date(self) -> date:
        return date.fromisoformat(self.terms["amendment"]["effective_from"])

    def amended(self, service_code: str) -> bool:
        return service_code in self.terms["amendment"]["services"]


def build_contract(base: BasePopulation, payer: str, rng: np.random.Generator, start: date, end: date | None,
                   price_change_on: date) -> WorldContract:
    terms: dict[str, Any] = {key: int(rng.choice(values)) for key, values in TERM_CHOICES.items()}
    terms.update(followup_days=FOLLOWUP_DAYS, emergency_notice_hours=EMERGENCY_NOTICE_HOURS,
                 pa_categories=[c.key for c in PA_CATEGORIES])
    kinds = sorted(DOCUMENT_RULES)
    keep = rng.choice(len(kinds), size=int(rng.integers(3, len(kinds) + 1)), replace=False)
    terms["required_documents"] = {kinds[i]: list(DOCUMENT_RULES[kinds[i]]) for i in sorted(keep)}
    table = base.prices.loc[payer]
    exclusions = [c for c in base.exclusions.get(payer, []) if c in table.index]
    terms["exclusions"] = exclusions
    common = table.index[(table["lines"] >= MIN_AMENDED_LINES) & ~table.index.isin(exclusions)]
    amended = sorted(rng.choice(np.asarray(common), size=int(len(common) * AMENDED_SHARE), replace=False).tolist()) if len(common) else []
    terms["amendment"] = {"effective_from": price_change_on.isoformat(), "services": amended}
    raise_by = {code: float(rng.uniform(*AMENDMENT_RAISE)) for code in amended}
    prices: list[PriceRow] = []
    for code, row in table.iterrows():
        name, price = str(row["service_name"]), float(row["price"])
        if code in raise_by:
            prices.append(PriceRow(code, name, price, start, price_change_on - timedelta(days=1)))
            prices.append(PriceRow(code, name, round(price * raise_by[code], 2), price_change_on, end))
        else:
            prices.append(PriceRow(code, name, price, start, end))
    reference = f"{CONTRACT_PREFIX}{slug(payer)}-{start.year}"
    names = {code: str(table.at[code, "service_name"]) for code in exclusions}
    contract = WorldContract(
        reference=reference, payer=payer, title=f"Provider services agreement with {payer} (synthetic)",
        effective_from=start, effective_to=end, terms=terms, clauses=_clauses(payer, terms, names, len(amended)),
        prices=prices,
    )
    return contract


def _d(day: str) -> str:
    return date.fromisoformat(day).strftime("%d %B %Y").lstrip("0")


def _clauses(payer: str, t: dict, excluded_names: dict[str, str], n_amended: int) -> list[Clause]:
    amend = t["amendment"]["effective_from"]
    pa_list_en = "; ".join(PA_CATEGORY_BY_KEY[k].title for k in t["pa_categories"])
    pa_list_ar = "؛ ".join(PA_CATEGORY_BY_KEY[k].title_ar for k in t["pa_categories"])
    excl_en = "; ".join(f"{code} {name}" for code, name in excluded_names.items()) or "none"
    excl_ar = "؛ ".join(f"{code} {name}" for code, name in excluded_names.items()) or "لا يوجد"
    docs = t["required_documents"]
    docs_en = "; ".join(f"{PA_CATEGORY_BY_KEY[k].title}: {', '.join(DOCUMENT_TITLES[d][0] for d in v)}" for k, v in docs.items())
    docs_ar = "؛ ".join(f"{PA_CATEGORY_BY_KEY[k].title_ar}: {'، '.join(DOCUMENT_TITLES[d][1] for d in v)}" for k, v in docs.items())
    return [
        Clause("1.1", "general", "Scope",
               f"This agreement governs the services the Provider renders to members insured by {payer} and the claims it "
               f"submits through NPHIES. It is a synthetic contract generated for testing and is not {payer}'s real contract.",
               f"تنظم هذه الاتفاقية الخدمات التي يقدمها مقدم الخدمة للمؤمَّن عليهم لدى {payer} والمطالبات التي يرفعها عبر منصة "
               f"نفيس. وهي عقد اصطناعي أُنشئ للاختبار وليست العقد الحقيقي لشركة {payer}."),
        Clause("3.1", "pricing", "Prices",
               "The Payer reimburses each service at the price in Schedule A (the price list) in force on the date of service.",
               "يدفع الدافع قيمة كل خدمة بالسعر الوارد في الملحق (أ) (قائمة الأسعار) والساري في تاريخ تقديم الخدمة.",
               {"price_list": "schedule_a"}),
        Clause("3.2", "pricing", "Price amendment",
               f"With effect from {_d(amend)}, the prices in Schedule A-2 replace the Schedule A prices of the {n_amended} "
               "services it lists. Claims for services rendered on or after that date are paid at the Schedule A-2 prices.",
               f"اعتباراً من {amend} تحل أسعار الملحق (أ-2) محل أسعار الملحق (أ) للخدمات المدرجة فيه وعددها {n_amended} خدمة، "
               "وتُدفع مطالبات الخدمات المقدمة في ذلك التاريخ أو بعده بأسعار الملحق (أ-2).",
               {"amendment_effective_from": amend, "amended_services": n_amended}),
        Clause("3.3", "pricing", "No balance billing",
               "The Provider shall not bill the member for any difference between its charges and the agreed price, other "
               "than the co-payment stated in the member's policy.",
               "لا يحق لمقدم الخدمة مطالبة المؤمَّن عليه بأي فرق بين أسعاره والسعر المتفق عليه، باستثناء نسبة التحمل المحددة في "
               "وثيقة التأمين."),
        Clause("4.1", "authorization", "Prior authorization",
               "Prior authorization through NPHIES is required for the services in Schedule B and for any outpatient "
               f"encounter whose total charges exceed SAR {t['pa_threshold_sar']}.",
               "تلزم الموافقة المسبقة عبر منصة نفيس للخدمات الواردة في الملحق (ب) ولأي زيارة خارجية يتجاوز إجمالي تكلفتها "
               f"{t['pa_threshold_sar']} ريال.",
               {"pa_threshold_sar": t["pa_threshold_sar"]}),
        Clause("4.2", "authorization", "Validity of an approval",
               f"An approval is valid for {t['pa_validity_days']} days from the date it is issued. A service performed after "
               "that date needs a new approval.",
               f"تسري الموافقة لمدة {t['pa_validity_days']} يوماً من تاريخ إصدارها، وتحتاج الخدمة المقدمة بعد ذلك إلى موافقة جديدة.",
               {"pa_validity_days": t["pa_validity_days"]}),
        Clause("4.3", "emergency", "Emergency cases",
               "Emergency cases do not require prior authorization. The Provider notifies the Payer within "
               f"{t['emergency_notice_hours']} hours of the emergency.",
               f"لا تتطلب الحالات الطارئة موافقة مسبقة، ويُبلغ مقدم الخدمة الدافع خلال {t['emergency_notice_hours']} ساعة من الحالة.",
               {"emergency_notice_hours": t["emergency_notice_hours"], "emergency_pa_required": False}),
        Clause("5.1", "submission", "Submission of claims",
               f"Claims are submitted electronically through NPHIES within {t['filing_window_days']} days of the date of service.",
               f"تُرفع المطالبات إلكترونياً عبر منصة نفيس خلال {t['filing_window_days']} يوماً من تاريخ تقديم الخدمة.",
               {"filing_window_days": t["filing_window_days"]}),
        Clause("5.2", "resubmission", "Resubmission",
               "A claim that was rejected or partially paid may be resubmitted with supporting information within "
               f"{t['resubmission_window_days']} days of the Payer's decision.",
               "يجوز إعادة تقديم المطالبة المرفوضة أو المدفوعة جزئياً مع المعلومات الداعمة خلال "
               f"{t['resubmission_window_days']} يوماً من تاريخ قرار الدافع.",
               {"resubmission_window_days": t["resubmission_window_days"]}),
        Clause("5.3", "disputes", "Disputes",
               "A dispute about the application of this agreement (prices, coverage or time limits) is raised in writing "
               f"with the Payer's provider-relations department within {t['dispute_window_days']} days of the decision. "
               "The Payer answers within 30 days.",
               "يُرفع الخلاف حول تطبيق هذه الاتفاقية (الأسعار أو التغطية أو المدد) كتابةً إلى إدارة علاقات مقدمي الخدمة لدى "
               f"الدافع خلال {t['dispute_window_days']} يوماً من تاريخ القرار، ويرد الدافع خلال 30 يوماً.",
               {"dispute_window_days": t["dispute_window_days"], "payer_answer_days": 30}),
        Clause("6.1", "coverage", "Covered services and exclusions",
               "Services are covered according to the member's policy. The services in Schedule C are excluded under this "
               "agreement; every other service in Schedule A is a covered benefit.",
               "تُغطى الخدمات وفق وثيقة تأمين المؤمَّن عليه، وتُستثنى الخدمات الواردة في الملحق (ج)، وتُعد أي خدمة أخرى في "
               "الملحق (أ) منفعة مغطاة.",
               {"exclusions_schedule": "C"}),
        Clause("6.2", "followup", "Free follow-up",
               f"A consultation in the same specialty for the same condition within {t['followup_days']} days of a paid "
               "consultation is a free follow-up and is not billed. A consultation for a different condition is billed.",
               f"الاستشارة في التخصص نفسه وللحالة نفسها خلال {t['followup_days']} يوماً من استشارة مدفوعة متابعة مجانية لا "
               "تُفوتر، أما الاستشارة لحالة مختلفة فتُفوتر.",
               {"followup_days": t["followup_days"]}),
        Clause("7.1", "documents", "Documents with the claim",
               "For the services listed in Schedule D the Provider attaches the documents stated there to the claim. The "
               "Payer may request them through NPHIES.",
               "يرفق مقدم الخدمة بالمطالبة المستندات المحددة في الملحق (د) للخدمات المدرجة فيه، ويجوز للدافع طلبها عبر منصة نفيس.",
               {"documents_schedule": "D"}),
        Clause("B", "authorization", "Schedule B: services that need prior authorization", pa_list_en, pa_list_ar,
               {"pa_categories": list(t["pa_categories"])}),
        Clause("C", "coverage", "Schedule C: excluded services", excl_en, excl_ar, {"exclusions": list(t["exclusions"])}),
        Clause("D", "documents", "Schedule D: documents required with the claim", docs_en, docs_ar,
               {"required_documents": dict(docs)}),
    ]
