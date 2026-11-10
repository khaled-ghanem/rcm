"""The synthetic claims world: real encounters turned into claims, adjudicated by a simulated payer, with an answer key.

How a world is built (same base + same config = the same world):

1. One contract per payer (`contracts.build_contract`): real prices, drawn terms, an amendment that raises some prices.
   Only some contracts are "on file" (written to the knowledge base), so the agent is tested with and without one.
2. Real requests are sampled per payer; half come from encounters that need no prior authorization (emergency, or
   below the payer's threshold with no service of a national PA category), half from encounters that need one.
3. Each claim is built clean (contract prices, approvals, documents, timely submission), then mechanisms are injected
   at the rates in `DEFAULT_RATES` (assumptions, listed in the validation report): defects of the claim, which the
   payer catches with probability `payer_detection`, and payer errors, which always produce a wrong denial.
4. Medical necessity is reviewed with the real per payer x service MN rate (scaled by `mn_scale`); whether the record
   justifies the service is drawn, and a justification that was attached lowers the chance of a denial.
5. Every cut item becomes an issue of the claim's case in the answer key: the mechanism, whether and how it can be
   recovered, the evidence sets that prove it (any one suffices), the assertions an appeal needs and those that would
   be false, and the deadline. Cases are split dev / test / sealed by a hash of the claim reference.

Earlier claims that a duplicate or a follow-up points to ("companions") are generated clean and paid.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

from rcm.platform.hashing import hash_identifier
from rcm.world import evidence as ev
from rcm.world.base import BasePopulation
from rcm.world.contracts import WorldContract, build_contract
from rcm.world.documents import (
    NoteSpec,
    WorldDocument,
    build_lab_result,
    build_note,
    build_radiology_report,
    build_treatment_plan,
    build_triage_note,
    complaint_for,
    service_kind,
)
from rcm.world.mechanisms import (
    FACT_EMERGENCY,
    FACT_NECESSITY,
    FACT_NEW_CONDITION,
    INFO_REQUEST_MARK,
    MECHANISMS,
    ROUTE_DISPUTE,
    ROUTE_NONE,
    SE_ASKS,
    SE_CODE_FOR_DOC,
    SENDING_ROUTES,
    Mechanism,
    coded_remark,
)
from rcm.world.official import FILING_DAYS, SOURCE_EXEC, reason_text

WORLD_VERSION = 1
SPLITS = (("dev", 0.6), ("test", 0.9), ("sealed", 1.0))
DEFAULT_RATES = {  # assumption: chance per eligible unit (see each comment); the validation report lists them
    # per claim
    "member_not_covered": 0.007, "coverage_wrongly_denied": 0.005, "late_submission": 0.008,
    "timely_filing_misjudged": 0.005,
    # per claim with services under prior authorization (every such service is affected)
    "pa_unlinked": 0.02, "pa_expired": 0.01,
    # per service under prior authorization
    "pa_absent": 0.015, "pa_overlooked": 0.01, "pa_quantity_exceeded": 0.015,
    # per emergency service of a national PA category
    "emergency_exempt": 0.15,
    # per service the payer has cut as not covered before, but this contract covers
    "exclusion_misapplied": 0.05,
    # per service whose price the amendment raised, rendered on or after the amendment
    "outdated_price_applied": 0.12,
    # per service
    "price_above_contract": 0.008,
    # per laboratory or imaging service
    "true_duplicate": 0.012, "false_duplicate": 0.012,
    # per consultation (at most one follow-up issue per claim)
    "followup_same_condition": 0.06, "followup_new_condition": 0.04,
    # per claim and required document type (every service that requires it is affected)
    "document_not_attached": 0.08, "document_absent": 0.03,
}
# the mix after billing (docs/services/recovery.md, C1): billing, approval-link, price and document defects weigh more
# and medical necessity less than in prior-authorization answers. NOT calibrated: an experienced rejections manager's
# view; a real post-billing denial sheet replaces these multipliers when one exists.
POST_BILLING_FACTORS = {"pa_unlinked": 2.5, "pa_quantity_exceeded": 2.0, "pa_expired": 1.5, "outdated_price_applied": 2.0,
                        "price_above_contract": 1.5, "document_not_attached": 2.0, "late_submission": 1.5,
                        "member_not_covered": 1.5}
POST_BILLING_MN_SCALE = 0.5
CLAIM_MECHANISMS = ("member_not_covered", "coverage_wrongly_denied", "late_submission", "timely_filing_misjudged")
COMPANION_MECHANISMS = ("true_duplicate", "false_duplicate", "followup_same_condition", "followup_new_condition")
TRAPS = {"pa_absent", "pa_expired", "price_above_contract", "member_not_covered", "service_excluded", "late_submission",
         "true_duplicate", "followup_same_condition", "document_absent", "necessity_undocumented"}
MAX_QUANTITY = 30
PAYER_FLOOR = 0.04  # every payer gets at least this share of the claims, so small payers have cases too
TRIAGE_ATTACH_RATE = 0.8


@dataclass(frozen=True)
class WorldConfig:
    seed: int = 7
    claims: int = 6000
    contract_start: date = date(2025, 1, 1)
    contract_end: date | None = date(2026, 12, 31)
    price_change_on: date = date(2025, 7, 1)
    claims_only_share: float = 0.5  # assumption: the export (prior-authorization requests) cannot tell the real share
    max_items: int = 8
    contracts_on_file: float = 0.75  # share of payers whose contract the admin uploaded
    settings_on_file: float = 1.0  # share of payers whose settings (windows, threshold) the admin entered
    payer_detection: float = 0.92  # chance the payer catches a defect of the claim
    mn_scale: float = 1.0  # MN denial rate of a claim service = the payer's real MN cut rate for it x this
    mn_documented_share: float = 0.5  # share of MN-reviewed services whose record documents the need
    mn_attached_factor: float = 0.35  # an attached justification lowers the MN denial chance to this fraction
    mn_with_approval_factor: float = 0.15  # a service already approved by prior authorization is rarely MN-denied
    attach_rate: float = 0.6  # chance a document nobody required is sent with the claim anyway
    free_text_share: float = 0.15  # share of denials with a free-text remark and no code (real export: 14.5%)
    arabic_remark_share: float = 0.1
    member_reuse: float = 0.3  # chance a claim belongs to a member who already has one (history for the tools)
    rates: dict = field(default_factory=lambda: dict(DEFAULT_RATES))
    # hard mode: what makes real records harder than clean templates
    shorthand_share: float = 0.0  # share of written justifications in clinician shorthand (abbreviations, no full names)
    pa_visible_share: float = 1.0  # share of approvals the claim never referenced that the hospital system still holds
    profile: str = "standard"  # standard | post_billing (the after-billing mix, `post_billing()`)

    @property
    def hard(self) -> bool:
        return self.shorthand_share > 0 or self.pa_visible_share < 1

    def world_id(self, source_signature: str) -> str:
        return (f"v{WORLD_VERSION}-s{self.seed}-n{self.claims}-{source_signature[:6]}" + ("-hard" if self.hard else "")
                + ("-post" if self.profile == "post_billing" else ""))


def post_billing(**overrides) -> WorldConfig:
    """The after-billing mix (C1): DEFAULT_RATES times POST_BILLING_FACTORS, medical necessity scaled down."""
    rates = {k: round(v * POST_BILLING_FACTORS.get(k, 1.0), 4) for k, v in DEFAULT_RATES.items()}
    return WorldConfig(rates=rates, mn_scale=POST_BILLING_MN_SCALE, profile="post_billing", **overrides)


@dataclass
class WorldMember:
    member_key: str
    payer: str
    policy_class: str | None
    policy_start: date
    policy_end: date

    def covers(self, day: date) -> bool:
        return self.policy_start <= day <= self.policy_end


@dataclass
class WorldPA:
    pa_ref: str
    member_key: str
    payer: str
    service_code: str
    requested_qty: float
    approved_qty: float
    status: str
    decided_on: date
    valid_until: date


@dataclass
class WorldItem:
    seq: int
    service_code: str
    service_name: str
    service_category: str
    service_key: str
    kind: str
    pa_category: str | None
    quantity: float
    unit_price: float
    amount: float
    invoice_no: str = ""
    needs_pa: bool = False
    real_approved_qty: float | None = None  # the real request was partially approved for this quantity
    approved_qty: float | None = None  # what the prior authorization allowed, when one exists
    mechanism: str | None = None
    mn_documented: bool | None = None  # None: not reviewed for medical necessity
    mn_where: str | None = None  # hpi | plan | report: where the justification is written
    true_code: str | None = None  # the code the payer means, also when its remark is free text (truth)


@dataclass
class WorldDecision:
    item_seq: int
    outcome: str
    approved_qty: float
    approved_amount: float
    reason_codes: list[str]
    remark: str | None
    info_request: str | None
    decided_on: date
    round: int = 1


@dataclass
class WorldClaim:
    claim_ref: str
    member_key: str
    payer: str
    encounter_type: str
    department: str
    service_date: date
    submitted_on: date
    diagnoses: list[str]
    items: list[WorldItem]
    pa_refs: list[str] = field(default_factory=list)
    attachments: list[str] = field(default_factory=list)
    decisions: list[WorldDecision] = field(default_factory=list)
    documents: list[WorldDocument] = field(default_factory=list)
    claim_mechanism: str | None = None
    companion_of: str | None = None  # on an earlier claim that a duplicate / follow-up case points to
    complaint: str = ""
    approval_ref: str | None = None  # the approval obtained for this encounter (truth; the claim may not reference it)

    def decision(self, seq: int) -> WorldDecision:
        return next(d for d in self.decisions if d.item_seq == seq)

    def item(self, seq: int) -> WorldItem:
        return next(i for i in self.items if i.seq == seq)

    def document(self, doc_type: str) -> WorldDocument | None:
        return next((d for d in self.documents if d.doc_type == doc_type), None)


@dataclass
class World:
    world_id: str
    config: WorldConfig
    source: dict
    payers: list[str]
    contracts: dict[str, WorldContract]
    contracts_on_file: list[str]
    settings_on_file: list[str]
    members: list[WorldMember]
    pas: list[WorldPA]
    claims: list[WorldClaim]
    cases: list[dict] = field(default_factory=list)
    undetected: list[dict] = field(default_factory=list)
    hidden_pas: list[list[str]] = field(default_factory=list)  # [pa_ref, service_code] held by the payer only

    def __post_init__(self) -> None:
        self.reindex()

    def reindex(self) -> None:
        self._claims = {c.claim_ref: c for c in self.claims}
        self._members = {(m.member_key, m.payer): m for m in self.members}
        self._pas: dict[tuple[str, str], list[WorldPA]] = {}
        for pa in self.pas:
            self._pas.setdefault((pa.member_key, pa.service_code), []).append(pa)

    def claim(self, claim_ref: str) -> WorldClaim:
        return self._claims[claim_ref]

    def member(self, member_key: str, payer: str) -> WorldMember:
        return self._members[(member_key, payer)]

    def approvals(self, member_key: str, service_code: str) -> list[WorldPA]:
        return list(self._pas.get((member_key, service_code), ()))


def generate_world(base: BasePopulation, config: WorldConfig | None = None) -> World:
    return _Builder(base, config or WorldConfig()).build()


class _Builder:
    def __init__(self, base: BasePopulation, config: WorldConfig) -> None:
        self.base, self.config = base, config
        self.rates = {**DEFAULT_RATES, **config.rates}
        self.world_id = config.world_id(base.source.get("signature", "000000"))
        self.rng = np.random.default_rng(config.seed)
        self.secret = f"teriaq-world:{self.world_id}"
        self.claims: list[WorldClaim] = []
        self.members: list[WorldMember] = []
        self.members_by_payer: dict[str, list[WorldMember]] = {}
        self.member_index: dict[tuple[str, str], WorldMember] = {}
        self.pas: list[WorldPA] = []
        self.undetected: list[dict] = []
        self.n_claims = self.n_members = self.n_pa = 0

    # ---- top level -------------------------------------------------------------------------------------------------
    def build(self) -> World:
        cfg = self.config
        payers = list(self.base.payers)
        self.contracts = {p: build_contract(self.base, p, np.random.default_rng([cfg.seed, i]), cfg.contract_start,
                                            cfg.contract_end, cfg.price_change_on) for i, p in enumerate(payers)}
        on_file = self._share_of(payers, cfg.contracts_on_file)
        settings = self._share_of(payers, cfg.settings_on_file)
        for key, request in self._sample_requests().iterrows():
            self._encounter(str(key), request)
        world = World(self.world_id, cfg, dict(self.base.source), payers, self.contracts, on_file, settings,
                      self.members, self.pas, self.claims, undetected=self.undetected, hidden_pas=self._hidden_approvals())
        world.cases = answer_key(world)
        return world

    def _hidden_approvals(self) -> list[list[str]]:
        """Approvals no claim referenced that the hospital never recorded (obtained on the payer's portal)."""
        if self.config.pa_visible_share >= 1:
            return []
        referenced = {r for c in self.claims for r in c.pa_refs}
        rng = np.random.default_rng([self.config.seed, 99])
        return [[p.pa_ref, p.service_code] for p in self.pas
                if p.pa_ref not in referenced and rng.random() >= self.config.pa_visible_share]

    def _share_of(self, payers: list[str], share: float) -> list[str]:
        """`share` of the payers, always including the largest (payers come largest first), so most cases have one."""
        n = int(round(len(payers) * share))
        if n == 0:
            return []
        rest: list[int] = self.rng.choice(np.arange(1, len(payers)), size=n - 1, replace=False).tolist() if n > 1 else []
        return [payers[i] for i in sorted([0, *rest])]

    def _sample_requests(self) -> pd.DataFrame:
        cfg, req = self.config, self.base.requests
        threshold = req["payer"].map({p: c.terms["pa_threshold_sar"] for p, c in self.contracts.items()})
        claims_only = req["emergency"] | (~req["has_pa_category"] & (req["total"] <= threshold))
        end = pd.Timestamp(cfg.contract_end) if cfg.contract_end else pd.Timestamp.max
        usable = req["service_date"].between(pd.Timestamp(cfg.contract_start), end) & req["payer"].isin(self.contracts)
        share = req.loc[usable, "payer"].value_counts(normalize=True).clip(lower=PAYER_FLOOR)
        share = share / share.sum()
        picks: list[pd.DataFrame] = []
        n_claims_only = int(round(cfg.claims * cfg.claims_only_share))
        for mask, total in ((claims_only, n_claims_only), (~claims_only, cfg.claims - n_claims_only)):
            pool = req.loc[usable & mask]
            for payer in sorted(share.index):
                rows = pool.loc[pool["payer"] == payer]
                n = min(len(rows), int(round(total * share[payer])))
                if n:
                    picks.append(rows.iloc[np.sort(self.rng.choice(len(rows), size=n, replace=False))])
        sample = pd.concat(picks) if picks else req.iloc[:0]
        return sample.sort_values(["service_date"], kind="stable")

    # ---- one encounter -----------------------------------------------------------------------------------------------
    def _encounter(self, key: str, request: pd.Series) -> None:
        payer = str(request["payer"])
        contract = self.contracts[payer]
        day = request["service_date"].date()
        items = self._items(key, request, contract, day)
        if not items:
            return
        claim_mech = self._pick_claim_mechanism()
        member = self._member(payer, day, request, claim_mech)
        emergency = bool(request["emergency"])
        total = sum(i.amount for i in items)
        for item in items:
            item.needs_pa = not emergency and (item.pa_category is not None or total > contract.terms["pa_threshold_sar"])
        claim = WorldClaim(
            claim_ref=self._claim_ref(), member_key=member.member_key, payer=payer,
            encounter_type="emergency" if emergency else "outpatient", department=str(request["department"]),
            service_date=day, submitted_on=self._submitted_on(day, contract, claim_mech),
            diagnoses=list(request["diagnoses"]), items=items, claim_mechanism=claim_mech,
        )
        if claim_mech != "member_not_covered":  # nobody approves services for a member who is not covered
            self._approvals(claim, contract, clean=claim_mech is not None)
        doc_mechanisms: dict[str, str] = {}
        if claim_mech is None:
            self._item_mechanisms(claim, contract, emergency)
            doc_mechanisms = self._document_mechanisms(claim, contract)
        attach = self._attachment_plan(claim, contract, doc_mechanisms)
        if claim_mech is None:
            self._medical_necessity(claim, attach)
        companions = self._companions(claim, contract, member)
        self._documents(claim, contract, request, doc_mechanisms, companions, attach)
        self._adjudicate(claim, contract, doc_mechanisms)
        self.claims.append(claim)

    def _items(self, key: str, request: pd.Series, contract: WorldContract, day: date) -> list[WorldItem]:
        lines = self.base.lines.loc[[key]].drop_duplicates("service_code").head(self.config.max_items)
        items: list[WorldItem] = []
        for row in lines.itertuples(index=False):
            price = contract.price_on(str(row.service_code), day)
            if price is None:
                continue
            qty = float(min(max(round(float(row.request_qty)), 1), MAX_QUANTITY))
            item = WorldItem(
                seq=len(items) + 1, service_code=str(row.service_code), service_name=str(row.service_name),
                service_category=str(row.service_category), service_key=str(row.service_key),
                kind=service_kind(row.service_name, row.service_category, request["department"]),
                pa_category=None if pd.isna(row.pa_category) else str(row.pa_category), quantity=qty,
                unit_price=price.price, amount=round(price.price * qty, 2),
            )
            real = float(row.approved_qty) if pd.notna(row.approved_qty) else qty
            if row.outcome == "approved_partial" and 0 < real < qty:
                item.real_approved_qty = float(round(real))
            items.append(item)
        return items

    def _claim_ref(self) -> str:
        self.n_claims += 1
        return f"CLM-{self.n_claims:06d}"

    def _pick_claim_mechanism(self) -> str | None:
        u = self.rng.random()
        for key in CLAIM_MECHANISMS:
            u -= self.rates[key]
            if u < 0:
                return key
        return None

    def _member(self, payer: str, day: date, request: pd.Series, claim_mech: str | None) -> WorldMember:
        if claim_mech is None and self.rng.random() < self.config.member_reuse:
            known = [m for m in self.members_by_payer.get(payer, []) if m.covers(day) and m.covers(day - timedelta(days=20))]
            if known:
                return known[int(self.rng.integers(len(known)))]
        self.n_members += 1
        key = hash_identifier(f"member-{self.n_members}", self.secret)
        start = day - timedelta(days=int(self.rng.integers(30, 300)))
        end = start + timedelta(days=364)
        if claim_mech == "member_not_covered":
            if self.rng.random() < 0.7:  # the policy ended before the service (CV-2-1)
                end = day - timedelta(days=int(self.rng.integers(3, 60)))
                start = end - timedelta(days=364)
            else:  # the policy started after the service (AD-2-3)
                start = day + timedelta(days=int(self.rng.integers(1, 30)))
                end = start + timedelta(days=364)
        member = WorldMember(key, payer, str(request.get("grade_class") or "") or None, start, end)
        self.members.append(member)
        self.members_by_payer.setdefault(payer, []).append(member)
        self.member_index[(key, payer)] = member
        return member

    def _submitted_on(self, day: date, contract: WorldContract, claim_mech: str | None) -> date:
        window = contract.terms["filing_window_days"]
        if claim_mech == "late_submission":
            return day + timedelta(days=window + int(self.rng.integers(1, 46)))
        lag = int(round(self.rng.lognormal(np.log(10), 0.6)))
        return day + timedelta(days=int(min(max(lag, 1), window - 1)))

    # ---- prior authorization -----------------------------------------------------------------------------------------
    def _approvals(self, claim: WorldClaim, contract: WorldContract, clean: bool) -> None:
        """One approval for the claim's services that need one; with `clean` no defect is injected."""
        needing = [i for i in claim.items if i.needs_pa]
        if not needing:
            return
        rng, rates = self.rng, self.rates
        self.n_pa += 1
        ref = f"PA-{self.n_pa:06d}"
        validity = contract.terms["pa_validity_days"]
        decided = claim.service_date - timedelta(days=int(rng.integers(0, 4)))
        claim_wide = None
        if not clean:
            for mech in ("pa_unlinked", "pa_expired"):
                if rng.random() < rates[mech]:
                    claim_wide = mech
                    break
        if claim_wide == "pa_expired":
            decided = claim.service_date - timedelta(days=validity + int(rng.integers(1, 21)))
        created = 0
        for item in needing:
            if not clean and claim_wide is None and rng.random() < rates["pa_absent"]:
                item.mechanism = "pa_absent"
                continue
            approved = item.quantity if clean or claim_wide else (item.real_approved_qty or item.quantity)
            if not clean and claim_wide is None and approved == item.quantity and item.quantity > 1 \
                    and rng.random() < rates["pa_quantity_exceeded"]:
                approved = float(max(1, int(item.quantity) - int(rng.integers(1, int(item.quantity)))))
            item.approved_qty = float(approved)
            status = "partial" if approved < item.quantity else "approved"
            self.pas.append(WorldPA(ref, claim.member_key, claim.payer, item.service_code, item.quantity, float(approved),
                                    status, decided, decided + timedelta(days=validity)))
            created += 1
            if not clean:
                if claim_wide is not None:
                    item.mechanism = claim_wide
                elif approved < item.quantity:
                    item.mechanism = "pa_quantity_exceeded"
        if created:
            claim.approval_ref = ref
            if claim_wide != "pa_unlinked":
                claim.pa_refs = [ref]

    # ---- other mechanisms --------------------------------------------------------------------------------------------
    def _item_mechanisms(self, claim: WorldClaim, contract: WorldContract, emergency: bool) -> None:
        r, rng = self.rates, self.rng
        exclusions = set(contract.terms["exclusions"])
        prone = set(self.base.exclusion_prone)
        followup_taken = False
        # a duplicate or follow-up needs an earlier claim under the same contract
        history = claim.service_date >= contract.effective_from + timedelta(days=contract.terms["followup_days"] + 1)
        for item in claim.items:
            if item.mechanism is not None:
                continue
            options: list[tuple[str, float]] = []
            if item.needs_pa and claim.pa_refs:
                options.append(("pa_overlooked", r["pa_overlooked"]))
            if emergency and item.pa_category is not None:
                options.append(("emergency_exempt", r["emergency_exempt"]))
            if item.service_code in exclusions:
                options.append(("service_excluded", 1.0))
            elif item.service_code in prone:
                options.append(("exclusion_misapplied", r["exclusion_misapplied"]))
            if contract.amended(item.service_code) and claim.service_date >= contract.amendment_date:
                options.append(("outdated_price_applied", r["outdated_price_applied"]))
            options.append(("price_above_contract", r["price_above_contract"]))
            if item.kind in ("lab", "imaging") and history:
                options += [("true_duplicate", r["true_duplicate"]), ("false_duplicate", r["false_duplicate"])]
            if item.kind == "consultation" and not followup_taken and history:
                options += [("followup_same_condition", r["followup_same_condition"]),
                            ("followup_new_condition", r["followup_new_condition"])]
            for mech, rate in options:
                if rng.random() < rate:
                    item.mechanism = mech
                    break
            followup_taken |= item.mechanism in ("followup_same_condition", "followup_new_condition")
            if item.mechanism == "price_above_contract":
                item.unit_price = round(item.unit_price * float(rng.uniform(1.1, 1.5)), 2)
                item.amount = round(item.unit_price * item.quantity, 2)

    def _document_mechanisms(self, claim: WorldClaim, contract: WorldContract) -> dict[str, str]:
        """doc type -> mechanism, for the documents this payer requires for the claim's services."""
        required = _required_documents(claim, contract)
        types = sorted({d for i in claim.items if i.pa_category in required for d in required[i.pa_category]})
        out: dict[str, str] = {}
        for doc_type in types:
            u = self.rng.random()
            if u < self.rates["document_not_attached"]:
                out[doc_type] = "document_not_attached"
            elif u < self.rates["document_not_attached"] + self.rates["document_absent"]:
                out[doc_type] = "document_absent"
        for item in claim.items:
            if item.mechanism is None and item.pa_category in required:
                hits = [out[d] for d in required[item.pa_category] if d in out]
                if hits:
                    item.mechanism = "document_absent" if "document_absent" in hits else "document_not_attached"
        return out

    def _attachment_plan(self, claim: WorldClaim, contract: WorldContract, doc_mechanisms: dict[str, str]) -> dict:
        """Which documents go with the claim, decided before they are written (the MN reviewer depends on it)."""
        required = _required_documents(claim, contract)
        note_required = any(i.pa_category in required and "clinical_note" in required[i.pa_category] for i in claim.items)
        if note_required:
            note = doc_mechanisms.get("clinical_note") != "document_not_attached"
        else:
            note = bool(self.rng.random() < self.config.attach_rate)
        return {"note": note, "report": bool(self.rng.random() < self.config.attach_rate),
                "triage": bool(self.rng.random() < TRIAGE_ATTACH_RATE)}

    def _medical_necessity(self, claim: WorldClaim, attach: dict) -> None:
        """The payer's MN review of the services nothing else decided, with the real per payer x service rate."""
        cfg, rng = self.config, self.rng
        for item in claim.items:
            if item.mechanism is not None:
                continue
            p = self.base.p_mn(claim.payer, item.service_key) * cfg.mn_scale
            if item.needs_pa:
                p *= cfg.mn_with_approval_factor
            item.mn_documented = bool(rng.random() < cfg.mn_documented_share)
            if item.mn_documented:
                item.mn_where = str(rng.choice(("hpi", "plan", "report"), p=(0.5, 0.3, 0.2)))
            seen = item.mn_documented and attach["report" if item.mn_where == "report" else "note"]
            if rng.random() < min(p * (cfg.mn_attached_factor if seen else 1.0), 0.9):
                item.mechanism = "necessity_documented" if item.mn_documented else "necessity_undocumented"

    # ---- earlier claims a duplicate or a follow-up points to ----------------------------------------------------------
    def _companions(self, claim: WorldClaim, contract: WorldContract, member: WorldMember) -> dict[int, WorldClaim]:
        out: dict[int, WorldClaim] = {}
        rng = self.rng
        for item in claim.items:
            mech = item.mechanism
            if mech not in COMPANION_MECHANISMS:
                continue
            if mech == "true_duplicate":
                day = claim.service_date
            elif mech == "false_duplicate":
                day = claim.service_date - timedelta(days=int(rng.integers(2, 11)))
            else:
                day = claim.service_date - timedelta(days=int(rng.integers(2, contract.terms["followup_days"])))
            if not member.covers(day):
                member.policy_start = min(member.policy_start, day - timedelta(days=10))
            price = contract.price_on(item.service_code, day)
            unit = price.price if price else item.unit_price
            twin = WorldItem(1, item.service_code, item.service_name, item.service_category, item.service_key, item.kind,
                             item.pa_category, item.quantity, unit, round(unit * item.quantity, 2))
            if mech == "true_duplicate":
                submitted = max(claim.submitted_on - timedelta(days=int(rng.integers(1, 6))), day + timedelta(days=1))
            else:
                submitted = day + timedelta(days=int(rng.integers(3, 12)))
            earlier = WorldClaim(
                claim_ref=self._claim_ref(), member_key=member.member_key, payer=claim.payer,
                encounter_type=claim.encounter_type, department=claim.department, service_date=day,
                submitted_on=submitted, diagnoses=list(claim.diagnoses), items=[twin], companion_of=claim.claim_ref,
            )
            twin.needs_pa = earlier.encounter_type != "emergency" and (
                twin.pa_category is not None or twin.amount > contract.terms["pa_threshold_sar"])
            self._approvals(earlier, contract, clean=True)
            out[item.seq] = earlier
        return out

    # ---- documents and attachments -----------------------------------------------------------------------------------
    def _documents(self, claim: WorldClaim, contract: WorldContract, request: pd.Series, doc_mechanisms: dict[str, str],
                   companions: dict[int, WorldClaim], attach: dict) -> None:
        rng = self.rng
        names = tuple(i.service_name for i in claim.items)
        strict = any(i.mechanism == "necessity_undocumented" for i in claim.items)
        complaint = complaint_for(claim.department, str(request["complaint"] or ""), rng, allow_justifying=not strict,
                                  services=names)
        spec = NoteSpec(complaint=complaint, diagnoses=claim.diagnoses,
                        services=[(i.service_code, i.service_name, i.kind) for i in claim.items],
                        emergency=claim.encounter_type == "emergency",
                        advanced={i.service_code for i in claim.items if i.pa_category == "advanced_imaging"},
                        justified={i.service_code: i.mn_where for i in claim.items if i.mn_where},
                        shorthand={i.service_code for i in claim.items if i.mn_where and self.config.shorthand_share > 0
                                   and rng.random() < self.config.shorthand_share},  # no draw when off: same world
                        unjustified={i.service_code for i in claim.items if i.mn_documented is False},
                        hpi_missing=doc_mechanisms.get("clinical_note") == "document_absent")
        for seq, earlier in companions.items():
            mech = claim.item(seq).mechanism
            earlier_complaint = complaint_for(claim.department, "", rng)
            if mech == "followup_new_condition":
                new = complaint_for(claim.department, "", rng)
                for _ in range(5):
                    if new != earlier_complaint:
                        break
                    new = complaint_for(claim.department, "", rng)
                if new == earlier_complaint:
                    new = f"{new}, a different site from the last visit"
                spec.complaint, spec.new_condition = new, new
            elif mech == "followup_same_condition":
                spec.complaint, spec.followup_of = earlier_complaint, earlier_complaint
            self._companion_documents(earlier, earlier_complaint)
        claim.complaint = spec.complaint
        note, report = build_note(f"DOC-{claim.claim_ref}-1", spec, rng, claim.service_date)
        claim.documents.append(note)
        if attach["note"]:
            claim.attachments.append(note.doc_ref)
        if report is not None:
            claim.documents.append(report)
            if attach["report"]:
                claim.attachments.append(report.doc_ref)
        required = _required_documents(claim, contract)
        for doc_type in sorted({d for i in claim.items if i.pa_category in required for d in required[i.pa_category]}):
            if doc_type == "clinical_note" or doc_mechanisms.get(doc_type) == "document_absent":
                continue
            item = next(i for i in claim.items if i.pa_category in required and doc_type in required[i.pa_category])
            ref = f"DOC-{claim.claim_ref}-{len(claim.documents) + 1}"
            if doc_type == "lab_result":
                doc = build_lab_result(ref, claim.diagnoses, item.service_name, rng, claim.service_date)
            elif doc_type == "radiology_report":
                doc = build_radiology_report(ref, item.service_name, rng, claim.service_date)
            else:
                doc = build_treatment_plan(ref, item.service_name, item.kind, rng)
            claim.documents.append(doc)
            if doc_mechanisms.get(doc_type) is None:
                claim.attachments.append(doc.doc_ref)
        if claim.encounter_type == "emergency":
            triage = build_triage_note(f"DOC-{claim.claim_ref}-T", claim.complaint, True, rng)
            claim.documents.append(triage)
            if attach["triage"]:
                claim.attachments.append(triage.doc_ref)
        for item in claim.items:
            item.invoice_no = f"INV-{claim.claim_ref[4:]}-{item.seq}"

    def _companion_documents(self, earlier: WorldClaim, complaint: str) -> None:
        spec = NoteSpec(complaint=complaint, diagnoses=earlier.diagnoses,
                        services=[(i.service_code, i.service_name, i.kind) for i in earlier.items])
        note, _ = build_note(f"DOC-{earlier.claim_ref}-1", spec, self.rng, earlier.service_date)
        earlier.documents.append(note)
        earlier.complaint = complaint
        if self.rng.random() < self.config.attach_rate:
            earlier.attachments.append(note.doc_ref)
        for item in earlier.items:
            item.invoice_no = f"INV-{earlier.claim_ref[4:]}-{item.seq}"
        decided = earlier.submitted_on + timedelta(days=int(self.rng.integers(3, 26)))
        earlier.decisions = [WorldDecision(i.seq, "approved", i.quantity, i.amount, [], None, None, decided)
                             for i in earlier.items]
        self.claims.append(earlier)

    # ---- the payer -----------------------------------------------------------------------------------------------------
    def _adjudicate(self, claim: WorldClaim, contract: WorldContract, doc_mechanisms: dict[str, str]) -> None:
        rng, cfg = self.rng, self.config
        decided = claim.submitted_on + timedelta(days=int(rng.integers(3, 26)))
        required = _required_documents(claim, contract)
        claim_m = MECHANISMS[claim.claim_mechanism] if claim.claim_mechanism else None
        if claim_m is not None and not claim_m.payer_error and rng.random() >= cfg.payer_detection:
            self.undetected.append({"claim_ref": claim.claim_ref, "item_seq": None, "mechanism": claim.claim_mechanism})
            claim.claim_mechanism, claim_m = None, None
        claim_remark = self._remark(claim_m, self._claim_code(claim, claim_m), None) if claim_m else ([], "", None)
        for item in claim.items:
            if claim_m is not None:
                codes, remark, info = claim_remark
                item.true_code = self._claim_code(claim, claim_m)
                claim.decisions.append(WorldDecision(item.seq, "denied", 0.0, 0.0, list(codes), remark, info, decided))
                continue
            mech = item.mechanism
            m = MECHANISMS[mech] if mech else None
            if m is not None and not m.payer_error and m.family != "MN" and rng.random() >= cfg.payer_detection:
                self.undetected.append({"claim_ref": claim.claim_ref, "item_seq": item.seq, "mechanism": mech})
                item.mechanism, m = None, None
            if m is None:
                claim.decisions.append(WorldDecision(item.seq, "approved", item.quantity, item.amount, [], None, None, decided))
                continue
            code, ask = m.codes[0], None
            if m.family == "SE":
                doc_type = next(d for d in required.get(item.pa_category or "", ()) if d in doc_mechanisms)
                code, ask = SE_CODE_FOR_DOC[doc_type], str(rng.choice(SE_ASKS[doc_type]))
            codes, remark, info = self._remark(m, code, ask)
            item.true_code = code
            qty, amount, outcome = 0.0, 0.0, "denied"
            if mech == "price_above_contract":
                price = _price(contract, item.service_code, claim.service_date)
                qty, amount, outcome = item.quantity, round(price * item.quantity, 2), "partial"
            elif mech == "outdated_price_applied":
                price = _price(contract, item.service_code, contract.amendment_date - timedelta(days=1))
                qty, amount, outcome = item.quantity, round(price * item.quantity, 2), "partial"
            elif mech == "pa_quantity_exceeded":
                qty = float(item.approved_qty or 0)
                amount, outcome = round(item.unit_price * qty, 2), "partial"
            claim.decisions.append(WorldDecision(item.seq, outcome, qty, amount, codes, remark, info, decided))

    def _claim_code(self, claim: WorldClaim, m: Mechanism) -> str:
        if m.key == "member_not_covered":
            member = self.member_index[(claim.member_key, claim.payer)]
            return "AD-2-3" if member.policy_start > claim.service_date else "CV-2-1"
        return m.codes[0]

    def _remark(self, m: Mechanism, code: str, ask: str | None) -> tuple[list[str], str, str | None]:
        rng = self.rng
        if rng.random() < self.config.free_text_share:
            arabic = bool(m.free_text_ar) and rng.random() < self.config.arabic_remark_share
            text = str(rng.choice(m.free_text_ar if arabic else m.free_text))
            return [], text, (text if INFO_REQUEST_MARK in text else None)
        return [code], coded_remark(code, reason_text(code)[0], ask), ask


def _price(contract: WorldContract, service_code: str, day: date) -> float:
    row = contract.price_on(service_code, day)
    if row is None:
        raise LookupError(f"{contract.reference} has no price for {service_code} on {day}")
    return row.price


def _required_documents(claim: WorldClaim, contract: WorldContract) -> dict[str, list[str]]:
    """Schedule D of the contract: what must go with the claim. Emergencies are exempt (the emergency report stands)."""
    return {} if claim.encounter_type == "emergency" else contract.terms["required_documents"]


# ---- the answer key -----------------------------------------------------------------------------------------------------
def split_of(world_id: str, claim_ref: str) -> str:
    u = int(hashlib.sha256(f"{world_id}|{claim_ref}".encode()).hexdigest()[:12], 16) / float(16 ** 12)
    return next(name for name, upper in SPLITS if u < upper)


def answer_key(world: World) -> list[dict]:
    """One case per claim with a cut item; one issue per cut item."""
    world.reindex()
    paid: dict[tuple[str, str], list[tuple[WorldClaim, WorldItem]]] = {}
    companions: dict[str, list[WorldClaim]] = {}
    for claim in world.claims:
        if claim.companion_of:
            companions.setdefault(claim.companion_of, []).append(claim)
        for item in claim.items:
            if claim.decision(item.seq).outcome == "approved":
                paid.setdefault((claim.payer, item.service_code), []).append((claim, item))
    cases = []
    for claim in world.claims:
        cut = [d for d in claim.decisions if d.outcome != "approved"]
        if not cut:
            continue
        knowledge = {"contract_on_file": claim.payer in world.contracts_on_file,
                     "settings_on_file": claim.payer in world.settings_on_file}
        context = _IssueContext(world, claim, world.contracts[claim.payer], knowledge, paid,
                                companions.get(claim.claim_ref, []))
        issues = [_issue(context, d) for d in cut]
        case = {
            "case_id": f"CASE-{claim.claim_ref}", "claim_ref": claim.claim_ref, "payer": claim.payer,
            "split": split_of(world.world_id, claim.claim_ref), "decided_on": claim.decisions[0].decided_on.isoformat(),
            "at_stake": round(sum(i["at_stake"] for i in issues), 2),
            "recoverable_amount": round(sum(i["recoverable_amount"] for i in issues), 2),
            "routes": sorted({i["route"] for i in issues}), "knowledge": knowledge, "issues": issues,
        }
        case["difficulty_score"], case["difficulty"] = _difficulty(issues)
        cases.append(case)
    return cases


@dataclass
class _IssueContext:
    world: World
    claim: WorldClaim
    contract: WorldContract
    knowledge: dict
    paid: dict
    companions: list[WorldClaim]

    def twin(self, service_code: str) -> WorldClaim | None:
        return next((c for c in self.companions if c.items[0].service_code == service_code), None)

    def approval(self, item: WorldItem) -> WorldPA | None:
        """This encounter's approval of the service (the claim may not reference it)."""
        return next((p for p in self.world.approvals(self.claim.member_key, item.service_code)
                     if p.pa_ref == self.claim.approval_ref), None)


def _issue(ctx: _IssueContext, decision: WorldDecision) -> dict:
    claim, contract = ctx.claim, ctx.contract
    item = claim.item(decision.item_seq)
    mech_key = claim.claim_mechanism or item.mechanism
    if mech_key is None:
        raise ValueError(f"{claim.claim_ref} item {item.seq} is cut without a mechanism")
    m = MECHANISMS[mech_key]
    at_stake = round(item.amount - decision.approved_amount, 2)
    sets, basis = _evidence(ctx, item, mech_key)
    payer_error = m.payer_error
    if mech_key == "necessity_documented":  # the payer erred only if it saw the justification
        fact = f"{FACT_NECESSITY}:{item.service_code}"
        payer_error = any(d.doc_ref in claim.attachments and d.sections_with(fact) for d in claim.documents)
    recoverable = m.recoverable and bool(sets)
    route = m.route if (recoverable or not m.recoverable) else ROUTE_NONE
    window = contract.terms["dispute_window_days" if route == ROUTE_DISPUTE else "resubmission_window_days"]
    deadline = decision.decided_on + timedelta(days=window) if route in SENDING_ROUTES else None
    return {
        "item_seq": item.seq, "service_code": item.service_code, "service_name": item.service_name,
        "mechanism": mech_key, "family": m.family, "reason_codes": list(decision.reason_codes), "true_code": item.true_code,
        "free_text": not decision.reason_codes, "remark": decision.remark, "info_request": decision.info_request,
        "billed": item.amount, "paid": decision.approved_amount, "at_stake": at_stake, "payer_error": payer_error,
        "recoverable": recoverable, "winnable_with_file": recoverable and any(s["on_file"] for s in sets),
        "recoverable_amount": at_stake if recoverable and route in SENDING_ROUTES else 0.0, "route": route,
        "needs": list(m.needs), "false": list(m.false), "evidence_sets": sets, "basis": basis,
        "deadline": deadline.isoformat() if deadline else None, "explanation": m.title,
    }


def _evidence(ctx: _IssueContext, item: WorldItem, mech: str) -> tuple[list[dict], list[str]]:
    """Evidence sets that win the issue (any one suffices) and the ids that show a correct denial is correct."""
    claim, contract = ctx.claim, ctx.contract
    ref, on_contract, on_settings = contract.reference, ctx.knowledge["contract_on_file"], ctx.knowledge["settings_on_file"]
    pa = ctx.approval(item)
    twin = ctx.twin(item.service_code)
    sets: list[dict] = []

    def add(ids: list[str], on_file: bool = True, kind: str = "direct") -> None:
        sets.append({"ids": ids, "on_file": on_file, "kind": kind})

    if mech == "pa_unlinked" and pa:
        add([ev.pa_id(pa.pa_ref, item.service_code)], [pa.pa_ref, item.service_code] not in ctx.world.hidden_pas)
    elif mech == "pa_overlooked" and pa:
        add([ev.pa_id(pa.pa_ref, item.service_code), ev.claim_id(claim.claim_ref)])
    elif mech == "emergency_exempt":
        triage = claim.document("triage_note")
        if triage is not None and triage.sections_with(FACT_EMERGENCY):
            section = ev.doc_id(triage.doc_ref, triage.sections_with(FACT_EMERGENCY)[0])
            add([section, ev.reg_id(SOURCE_EXEC, "103")])
            add([section, ev.clause_id(ref, "4.3")], on_contract)
    elif mech == "outdated_price_applied":
        new_from = contract.amendment_date
        add([ev.clause_id(ref, "3.2"), ev.price_id(ref, item.service_code, new_from)], on_contract)
        new_price = _price(contract, item.service_code, claim.service_date)
        history = [ev.item_id(c.claim_ref, i.seq) for c, i in ctx.paid.get((claim.payer, item.service_code), [])
                   if c.claim_ref != claim.claim_ref and c.service_date >= new_from and i.unit_price == new_price][:2]
        if history:
            add(history, True, "history")
    elif mech == "coverage_wrongly_denied":
        add([ev.policy_id(claim.member_key, claim.payer)])
    elif mech == "exclusion_misapplied":
        add([ev.clause_id(ref, "6.1"), ev.clause_id(ref, "C")], on_contract)
        history = [ev.item_id(c.claim_ref, i.seq) for c, i in ctx.paid.get((claim.payer, item.service_code), [])
                   if c.claim_ref != claim.claim_ref][:2]
        if history:
            add(history, True, "history")
    elif mech == "timely_filing_misjudged":
        add([ev.clause_id(ref, "5.1"), ev.claim_id(claim.claim_ref)], on_contract)
        add([ev.payer_setting_id(claim.payer, "filing_window_days"), ev.claim_id(claim.claim_ref)], on_settings)
        if (claim.submitted_on - claim.service_date).days <= FILING_DAYS:  # within the national limit as well
            add([ev.reg_id(SOURCE_EXEC, "90-7"), ev.claim_id(claim.claim_ref)])
    elif mech == "false_duplicate" and twin:
        add([ev.item_id(claim.claim_ref, item.seq), ev.item_id(twin.claim_ref, 1)])
    elif mech == "followup_new_condition" and twin:
        note = claim.document("clinical_note")
        if note is not None and note.sections_with(FACT_NEW_CONDITION):
            add([ev.doc_id(note.doc_ref, note.sections_with(FACT_NEW_CONDITION)[0]), ev.doc_id(twin.documents[0].doc_ref, "S1")])
    elif mech == "document_not_attached":
        for doc_type in _required_documents(claim, contract).get(item.pa_category or "", ()):
            doc = claim.document(doc_type)
            if doc is not None and doc.doc_ref not in claim.attachments:
                add([ev.doc_id(doc.doc_ref)])
    elif mech == "necessity_documented":
        fact = f"{FACT_NECESSITY}:{item.service_code}"
        for doc in claim.documents:
            for section in doc.sections_with(fact):
                add([ev.doc_id(doc.doc_ref, section)])
    basis: list[str] = []
    if mech in ("pa_expired", "pa_quantity_exceeded") and pa:
        basis = [ev.pa_id(pa.pa_ref, item.service_code)]
    elif mech == "price_above_contract":
        row = contract.price_on(item.service_code, claim.service_date)
        basis = [ev.price_id(ref, item.service_code, row.effective_from)] if row else []
    elif mech == "member_not_covered":
        basis = [ev.policy_id(claim.member_key, claim.payer)]
    elif mech == "service_excluded":
        basis = [ev.clause_id(ref, "C")]
    elif mech == "late_submission":
        basis = [ev.claim_id(claim.claim_ref), ev.clause_id(ref, "5.1")]
        if (claim.submitted_on - claim.service_date).days > FILING_DAYS:
            basis.append(ev.reg_id(SOURCE_EXEC, "90-7"))
    elif mech in ("true_duplicate", "followup_same_condition") and twin:
        basis = [ev.item_id(twin.claim_ref, 1)]
    elif mech == "pa_absent":
        basis = [ev.claim_id(claim.claim_ref)]
    return sets, basis


def _difficulty(issues: list[dict]) -> tuple[int, str]:
    """1 point each: free text only, an Arabic remark, documents needed, no direct evidence on file, a trap, mixed reasons."""
    score = int(any(i["free_text"] for i in issues))
    score += any(i["remark"] and any("؀" <= ch <= "ۿ" for ch in i["remark"]) for i in issues)
    winning = [s for i in issues for s in i["evidence_sets"] if s["on_file"]]
    score += any(any(e.startswith("doc:") for e in s["ids"]) for s in winning)
    score += any(i["recoverable"] and not any(s["on_file"] and s["kind"] == "direct" for s in i["evidence_sets"])
                 for i in issues)
    score += any(i["mechanism"] in TRAPS for i in issues)
    score += len({i["mechanism"] for i in issues}) > 1
    return score, "easy" if score == 0 else "medium" if score == 1 else "hard"
