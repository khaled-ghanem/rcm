"""The claim context: for every item of a claim, the facts that decide whether a payer pays it, read before submission.

These are "mechanism" columns: they describe why a claim is denied (an approval that exists but is not referenced, a
price above the contract, a required document not attached, a filing window running out, a duplicate), not who the
payer or the service is. A model trained on them on the synthetic world learns mechanisms that carry over to a real
hospital's contracts; payer and service identity enter only through the tenant's own history (MN rate, exclusion
rate), which a client's data replaces.

Everything is read with the recovery agent's tools, so the same tenant scoping and evidence ids apply. Unknown facts
stay None (no contract on file means "price unknown", never "price fine").
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date

from sqlalchemy import select

from rcm.codes import dental
from rcm.codes.matcher import SbsMatcher
from rcm.codes.sbs import ACTIVE, looks_like_sbs
from rcm.codes.sbs import catalog as sbs_catalog
from rcm.db.world_models import Claim, ClaimDecision, ClaimItem
from rcm.recovery_agent import reader
from rcm.recovery_agent.tools import CaseView, ItemView, Toolbox
from rcm.world.contracts import FOLLOWUP_DAYS
from rcm.world.official import FILING_DAYS, pa_category

MN_SMOOTHING = 20.0
MISMATCH_COVERAGE_GAP = 0.2
REPEAT_DAYS = 7


@dataclass
class ItemContext:
    claim_ref: str
    seq: int
    service_code: str
    amount: float
    emergency: bool
    pa_category: str | None
    pa_needed: bool | None  # None: the payer's threshold is unknown and no national category applies
    pa_linked: bool  # the claim references an approval that covers this service on the date
    pa_unlinked: bool  # an approval covers it but the claim does not reference it
    pa_expired: bool  # an approval exists for the service but not on this date
    pa_qty_short: bool  # the covering approval allows less than is billed
    price_known: bool
    price_ratio: float | None  # billed unit / contract price on the date
    price_changed: bool | None  # the price in force started after the contract did (an amendment payers may miss)
    days_since_service: int
    filing_window: int
    filing_window_known: bool
    days_left_to_file: int
    member_covered: bool | None
    excluded: bool | None
    not_covered_rate: float | None  # this payer's share of "not covered" refusals of this service (history)
    duplicate_same_day: bool
    repeat_within_days: bool
    followup_within_window: bool
    required_docs: list[str] = field(default_factory=list)
    required_docs_missing: int = 0
    missing_docs: list[str] = field(default_factory=list)  # the required document types not attached, named in the fix
    mn_rate: float | None = None  # this payer's medical-necessity cut rate of this service (history, smoothed)
    justified_in_attachments: bool = False
    justified_in_record: bool = False
    pa_available: list[str] = field(default_factory=list)  # approvals that cover the item but are not referenced
    sbs_code: str | None = None  # the standard code the item goes with (its own, a confirmed mapping, or SBS-shaped code)
    sbs_status: str | None = None  # active | not_active | bad_format | not_checked; None when no SBS code is known
    sbs_suggestions: list[str] = field(default_factory=list)  # active codes of the same stem, for a retired code
    sbs_best: str | None = None  # the code the matcher is sure the service name means, when it is not sbs_code
    # what is wrong with the line's tooth and surfaces as charted (rcm.codes.dental): [{"kind", ...values}]
    dental: list[dict] = field(default_factory=list)

    def as_row(self) -> dict:
        row = asdict(self)
        for name in ("required_docs", "missing_docs", "pa_available", "sbs_suggestions"):
            row[name] = "|".join(getattr(self, name))
        row["dental"] = "|".join(d["kind"] for d in self.dental)
        return row


def _threshold(tools: Toolbox, case: CaseView) -> float | None:
    setting = tools.payer_setting(case.payer, "pa_threshold_sar")
    if setting is not None:
        return float(setting.data["value"])
    clause = next((c for c in tools.clauses(case.payer, case.service_date, ("authorization",))
                   if c.data["meaning"].get("pa_threshold_sar")), None)
    return float(clause.data["meaning"]["pa_threshold_sar"]) if clause else None


def _filing_window(tools: Toolbox, case: CaseView) -> tuple[int, bool]:
    setting = tools.payer_setting(case.payer, "filing_window_days")
    if setting is not None:
        return int(setting.data["value"]), True
    clause = next((c for c in tools.clauses(case.payer, case.service_date, ("submission",))
                   if c.data["meaning"].get("filing_window_days")), None)
    if clause is not None:
        return int(clause.data["meaning"]["filing_window_days"]), True
    return FILING_DAYS, False  # the national limit (CHI Executive Regulation art. 90-7)


def _contract_meaning(tools: Toolbox, case: CaseView, key: str):
    for clause in tools.clauses(case.payer, case.service_date):
        if key in clause.data["meaning"]:
            return clause.data["meaning"][key]
    return None


class HistoryStats:
    """Per (payer, service) counts of first decisions in the tenant's history: decided, MN cuts, not-covered refusals."""

    def __init__(self, tools: Toolbox) -> None:
        self.counts: dict[tuple[str, str], list[int]] = {}
        self.payer_mn: dict[str, list[int]] = {}
        with tools.sessions() as db:
            rows = db.execute(select(Claim.payer, Claim.claim_ref, ClaimItem.service_code, ClaimDecision.outcome,
                                     ClaimDecision.reason_codes)
                              .join(ClaimItem, ClaimItem.claim_id == Claim.id)
                              .join(ClaimDecision, (ClaimDecision.claim_id == Claim.id) & (ClaimDecision.item_seq == ClaimItem.seq))
                              .where(Claim.tenant_id == tools.tenant, ClaimDecision.round == 1)).all()
        self._own: dict[str, list[tuple[str, str, int, int]]] = {}
        for payer, ref, code, outcome, codes in rows:
            mn = int(outcome != "approved" and any(c.startswith("MN") for c in codes or []))
            nc = int(outcome != "approved" and "CV-1-4" in (codes or []))
            c = self.counts.setdefault((payer, code), [0, 0, 0])
            c[0], c[1], c[2] = c[0] + 1, c[1] + mn, c[2] + nc
            p = self.payer_mn.setdefault(payer, [0, 0])
            p[0], p[1] = p[0] + 1, p[1] + mn
            self._own.setdefault(ref, []).append((payer, code, mn, nc))

    def rates(self, payer: str, code: str, exclude: str) -> tuple[float | None, float | None]:
        """(MN cut rate smoothed toward the payer's rate, not-covered rate), leaving out the claim itself."""
        n, mn, nc = self.counts.get((payer, code), [0, 0, 0])
        for p, c, own_mn, own_nc in self._own.get(exclude, []):
            if p == payer and c == code:
                n, mn, nc = n - 1, mn - own_mn, nc - own_nc
        total, total_mn = self.payer_mn.get(payer, [0, 0])
        for p, _c, own_mn, _ in self._own.get(exclude, []):
            if p == payer:
                total, total_mn = total - 1, total_mn - own_mn
        if total <= 0:
            return None, None
        prior = total_mn / total
        mn_rate = (mn + MN_SMOOTHING * prior) / (n + MN_SMOOTHING)
        return round(mn_rate, 4), (round(nc / n, 4) if n > 0 else None)


def build_context(tools: Toolbox, case: CaseView, as_of: date | None = None, history: HistoryStats | None = None,
                  codes: dict[str, list[str]] | None = None, matcher: SbsMatcher | None = None) -> list[ItemContext]:
    """The context of every item of `case`, as known on `as_of` (default: the claim's submission date). `codes` are
    the tenant's confirmed internal -> SBS mappings; with a `matcher`, a code the service name clearly contradicts is
    reported."""
    as_of = as_of or case.submitted_on
    history = history or HistoryStats(tools)
    threshold = _threshold(tools, case)
    window, window_known = _filing_window(tools, case)
    exclusions = _contract_meaning(tools, case, "exclusions")
    required = _contract_meaning(tools, case, "required_documents") or {}
    followup_days = _contract_meaning(tools, case, "followup_days") or FOLLOWUP_DAYS
    policy = tools.policy(case.member_key, case.payer)
    emergency = case.encounter_type == "emergency" or bool(reader.emergencies(case.documents))
    total = sum(i.amount for i in case.items)
    services = {i.seq: i.service_name for i in case.items}
    attached = [d for d in case.documents if d.attached]
    out = []
    for item in case.items:
        ctx = _item_context(tools, case, item, as_of, history, threshold, window, window_known, exclusions,
                            required, followup_days, policy, emergency, total, services, attached)
        _standard_code(ctx, item, case.service_date, codes or {}, matcher)
        _dental(ctx, item)
        out.append(ctx)
    return out


def _dental(ctx: ItemContext, item: ItemView) -> None:
    """The line's tooth and surfaces, when the sheet or the hospital's system gave them, read against the FDI numbers
    and, for an "each additional surface" code, against the quantity billed."""
    tooth, surface = (item.details or {}).get("tooth"), (item.details or {}).get("surface")
    if tooth in (None, "") and surface in (None, ""):
        return
    entry = sbs_catalog().get(ctx.sbs_code) if ctx.sbs_code else None
    found = dental.check(tooth, surface, entry.get("description") if entry else None, item.quantity)
    ctx.dental = [{"kind": f.kind, **f.values} for f in found]


def _standard_code(ctx: ItemContext, item: ItemView, on: date, codes: dict[str, list[str]],
                   matcher: SbsMatcher | None) -> None:
    mapped = codes.get(item.service_code) or []
    code = item.sbs_code or (mapped[0] if mapped else None) or (item.service_code if looks_like_sbs(item.service_code) else None)
    if not code:
        return
    found = sbs_catalog().validate(code, on)
    ctx.sbs_code, ctx.sbs_status = found["code"], found["status"]
    ctx.sbs_suggestions = [s["code"] for s in found["suggestions"]]
    if found["status"] == ACTIVE and matcher is not None and item.service_name:
        cands = matcher.search(item.service_name, item.service_category, k=25)
        if cands and matcher.confidence(cands) == "high" and cands[0].code != found["code"]:
            given = next((c for c in cands if c.code == found["code"]), None)
            # the given code explains clearly less of the name than the code the matcher is sure of
            if given is None or given.coverage <= cands[0].coverage - MISMATCH_COVERAGE_GAP:
                ctx.sbs_best = cands[0].code


def _item_context(tools, case: CaseView, item: ItemView, as_of, history, threshold, window, window_known, exclusions,
                  required, followup_days, policy, emergency, total, services, attached) -> ItemContext:
    category = pa_category(item.service_name, item.service_category, case.department, item.quantity)
    if emergency:
        pa_needed: bool | None = False  # emergencies need no approval (CHI Executive Regulation art. 103)
    elif category is not None:
        pa_needed = True
    elif threshold is not None:
        pa_needed = total > threshold
    else:
        pa_needed = None  # neither a national category nor a known payer threshold
    approvals = tools.find_approvals(case.member_key, case.payer, item.service_code, case.service_date)
    valid = [a for a in approvals if a.data["valid_on_date"]]
    linked = [a for a in valid if a.data["pa_ref"] in case.pa_refs]
    unlinked = [a for a in valid if a.data["pa_ref"] not in case.pa_refs and tools.approval_used(
        case.member_key, case.payer, a.data["pa_ref"], item.service_code, case.claim_ref) == 0]
    covering = (linked or unlinked)[:1]
    price = tools.contract_price(case.payer, item.service_code, case.service_date)
    history_items = tools.claim_history(case.member_key, case.payer, item.service_code, exclude=case.claim_ref)
    same_day = any(h.data["service_date"] == case.service_date and h.data["outcome"] == "approved" for h in history_items)
    repeat = any(0 < abs((h.data["service_date"] - case.service_date).days) <= REPEAT_DAYS for h in history_items)
    followup = "CONSULTATION" in item.service_name.upper() and any(
        0 < (case.service_date - h.data["service_date"]).days < followup_days and h.data["outcome"] == "approved"
        for h in history_items)
    docs_needed = [] if emergency else list(required.get(category or "", []))
    present = {d.doc_type for d in attached}
    mn_rate, nc_rate = history.rates(case.payer, item.service_code, case.claim_ref)
    days_since = (as_of - case.service_date).days
    return ItemContext(
        claim_ref=case.claim_ref, seq=item.seq, service_code=item.service_code, amount=item.amount, emergency=emergency,
        pa_category=category, pa_needed=pa_needed, pa_linked=bool(linked), pa_unlinked=bool(unlinked) and not linked,
        pa_expired=bool(approvals) and not valid,
        pa_qty_short=bool(covering) and covering[0].data["approved_qty"] < item.quantity,
        price_known=price is not None, price_ratio=round(item.unit_price / price.data["price"], 4) if price else None,
        price_changed=None if price is None else price.data["effective_from"] > price.data["contract_start"],
        days_since_service=days_since, filing_window=window, filing_window_known=window_known,
        days_left_to_file=window - days_since,
        member_covered=None if policy is None else policy.data["start"] <= case.service_date <= policy.data["end"],
        excluded=None if exclusions is None else item.service_code in exclusions, not_covered_rate=nc_rate,
        duplicate_same_day=same_day, repeat_within_days=repeat, followup_within_window=followup,
        required_docs=docs_needed, required_docs_missing=sum(d not in present for d in docs_needed),
        missing_docs=[d for d in docs_needed if d not in present], mn_rate=mn_rate,
        justified_in_attachments=bool(reader.justifications(attached, services, item.seq)),
        justified_in_record=bool(reader.justifications(case.documents, services, item.seq)),
        pa_available=[] if linked else [a.data["pa_ref"] for a in unlinked],
    )
