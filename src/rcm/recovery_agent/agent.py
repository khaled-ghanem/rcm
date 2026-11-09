"""The playbook agent: investigate every denied item with the tools, decide, draft, verify, and negotiate over rounds.

Round 1: each denied item goes through its playbook (`playbooks.Investigator`). Later rounds read the payer's answer:

* paid -> done;
* a reason given (after we asked) -> investigate again with that code;
* an information request -> investigate again; send only if there is something new to send, else hand the item to the
  clinician or the admin;
* upheld because the route was wrong -> the same proof on the other route;
* upheld after a complete appeal -> persist when the case is strong and worth it: escalate one step (a resubmission
  becomes a dispute under the agreement; a dispute goes to the CHI Conciliation and Settlement Center, art. 90-15, above
  `min_settlement_sar`), citing the regulation; otherwise accept and close;
* upheld because it was late -> accept (nothing can fix a missed deadline).

The package's deadline is the payer's decision date plus the resubmission window on file (payer settings or contract),
else the national 15 days (CHI Executive Regulation art. 90-13). Every package passes `verify` before it is returned.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, timedelta

from sqlalchemy.orm import Session, sessionmaker

from rcm.recovery_agent.deadlines import for_item
from rcm.recovery_agent.drafting import compose
from rcm.recovery_agent.intake import DeniedItem, denied_items
from rcm.recovery_agent.playbooks import Finding, Investigator
from rcm.recovery_agent.sheet import action_sheet
from rcm.recovery_agent.tools import CaseView, Evidence, Toolbox
from rcm.recovery_agent.types import (
    ACTION_ACCEPT,
    ACTION_APPEAL,
    ACTION_ASK_REASON,
    ACTION_CLINICIAN,
    ACTION_CORRECT,
    ACTION_KNOWLEDGE,
    ACTION_NOT_RECOVERABLE,
    ACTION_REVIEW,
    OUTCOME_INFO,
    OUTCOME_PAID,
    OUTCOME_REASON,
    OUTCOME_UPHELD,
    ROUTE_SETTLEMENT,
    SENDING_ACTIONS,
    Exchange,
    ItemAction,
    Package,
)
from rcm.recovery_agent.verify import verify
from rcm.world.mechanisms import ROUTE_CORRECTED, ROUTE_DISPUTE, ROUTE_INFORMATION, ROUTE_JUSTIFIED
from rcm.world.official import SOURCE_EXEC

ESCALATE = {ROUTE_CORRECTED: ROUTE_DISPUTE, ROUTE_JUSTIFIED: ROUTE_DISPUTE, ROUTE_INFORMATION: ROUTE_DISPUTE,
            ROUTE_DISPUTE: ROUTE_SETTLEMENT}
OTHER_ROUTE = {ROUTE_JUSTIFIED: ROUTE_DISPUTE, ROUTE_DISPUTE: ROUTE_JUSTIFIED, ROUTE_INFORMATION: ROUTE_JUSTIFIED,
               ROUTE_CORRECTED: ROUTE_JUSTIFIED}
LATE_CODE = "BE-1-8"
WRONG_ROUTE = re.compile(r"appropriate route", re.I)
UNSUPPORTED = re.compile(r"do not support|not supported", re.I)


@dataclass(frozen=True)
class AgentConfig:
    min_escalation_sar: float = 20.0  # argue again after a refusal only above this amount (a re-send costs minutes)
    min_settlement_sar: float = 200.0  # go to the CHI settlement center only above this amount
    min_pattern_sar: float = 1000.0  # ... unless the payer's same denial reason adds up to this much (one bulk dispute)
    min_confidence: float = 0.6  # persist after a refusal only when the case was at least this strong
    approval_lookup: bool = True  # no approval on file: ask the authorization team to check the payer portal first


class PlaybookAgent:
    name = "playbook-v1"

    def __init__(self, sessions: sessionmaker[Session], tenant_id: str, config: AgentConfig | None = None) -> None:
        self.sessions, self.tenant = sessions, tenant_id
        self.config = config or AgentConfig()
        self._patterns: dict[tuple[str, str], float] | None = None

    def pattern_total(self, tools: Toolbox, payer: str, code: str | None) -> float:
        """SAR at stake across the tenant for this payer and reason: a systemic denial is negotiated as one dispute."""
        if self._patterns is None:
            self._patterns = tools.denial_patterns()
        return self._patterns.get((payer, code or ""), 0.0)

    def prepare(self, case_id: str, claim_ref: str, round_: int, history: list[Exchange]) -> Package:
        tools = Toolbox(self.sessions, self.tenant)
        case = tools.get_case(claim_ref)
        investigator = self._investigator(tools, case)
        denied = {d.item.seq: d for d in self._denied(case)}
        if not history:
            entries = [(d, investigator.investigate(d)) for d in denied.values()]
            extra = self._rules(tools, entries, ("90-13",))
        else:
            entries, extra = self._next_round(tools, investigator, denied, history)
        package = self._assemble(case_id, case, round_, entries, extra, tools, history)
        return self._finish(verify(package, entries, extra, case))

    # hooks for agents that add a language model (see llm_agent.HybridAgent)
    def _investigator(self, tools: Toolbox, case: CaseView) -> Investigator:
        return Investigator(tools, case, self.config.approval_lookup)

    def _denied(self, case: CaseView) -> list[DeniedItem]:
        return denied_items(case)

    def _finish(self, package: Package) -> Package:
        return package

    # ---- later rounds ------------------------------------------------------------------------------------------
    def _next_round(self, tools: Toolbox, investigator: Investigator, denied: dict[int, DeniedItem],
                    history: list[Exchange]) -> tuple[list[tuple[DeniedItem, Finding]], list[Evidence]]:
        last = history[-1]
        entries: list[tuple[DeniedItem, Finding]] = []
        escalations: set[str] = set()
        for seq, d in denied.items():
            prev = last.package.action_for(seq)
            answer = last.response.item(seq)
            if prev is not None and prev.action in (ACTION_KNOWLEDGE, ACTION_CLINICIAN) and answer is None:
                entries.append(self._after_task(investigator, d, prev))  # the task may have brought what was missing
                continue
            if prev is None or prev.action not in SENDING_ACTIONS or answer is None or answer.outcome == OUTCOME_PAID:
                continue
            if answer.outcome == OUTCOME_REASON:
                given = replace(d, code=answer.reason_codes[0] if answer.reason_codes else None, code_source="payer")
                entries.append((given, investigator.investigate(given)))
                continue
            d = replace(d, code=prev.reason_code or d.code, code_source="confirmed")  # the code this item was argued on
            finding = investigator.investigate(d)
            if answer.outcome == OUTCOME_INFO:
                entries.append((d, finding if self._adds_something(finding, prev, last.package) else
                                self._stop(finding, ("Nothing more to send for the payer's request.",
                                                     "لا يوجد ما يُرسل أكثر لطلب شركة التأمين."))))
                continue
            if answer.outcome != OUTCOME_UPHELD or finding.action != ACTION_APPEAL:
                entries.append((d, self._stop(finding, ("The payer's answer stands.", "قرار شركة التأمين قائم."))))
                continue
            if LATE_CODE in answer.reason_codes:
                entries.append((d, Finding(ACTION_REVIEW, label="timeliness review",
                                           note="The payer alleges a late reply. Review receipt, submission evidence and the applicable policy before closure.",
                                           note_ar="تدعي شركة التأمين تأخر الرد. راجع تاريخ الاستلام وإثبات الإرسال والمهلة المطبقة قبل اتخاذ قرار الإغلاق.")))
            elif UNSUPPORTED.search(answer.remark):
                entries.append((d, Finding(ACTION_REVIEW, label="payer disputes our evidence",
                                           note="The payer says our statements are not supported; a person reviews.",
                                           note_ar="تقول شركة التأمين إن ما ذكرناه غير مدعوم: يراجعه أحد الموظفين.")))
            elif WRONG_ROUTE.search(answer.remark) and prev.route in OTHER_ROUTE:
                entries.append((d, replace(finding, route=OTHER_ROUTE[prev.route], note=finding.note + " Sent on the other route.",
                                           note_ar=finding.note_ar + " أُرسل عبر المسار الآخر.")))
            else:
                next_route = ESCALATE.get(prev.route or "")
                floor = self.config.min_settlement_sar if next_route == ROUTE_SETTLEMENT else self.config.min_escalation_sar
                systemic = self.pattern_total(tools, investigator.case.payer, d.code) >= self.config.min_pattern_sar
                worth = d.at_stake >= floor or systemic
                if next_route and worth and prev.confidence >= self.config.min_confidence:
                    escalations.add(next_route)
                    entries.append((d, replace(finding, route=next_route,
                                               note=f"{finding.note} Escalated after the payer upheld a complete appeal.",
                                               note_ar=f"{finding.note_ar} صُعّد بعد أن تمسكت شركة التأمين بالرفض رغم اكتمال "
                                                       "الاعتراض.")))
                else:
                    entries.append((d, self._stop(finding, ("Upheld; not worth escalating.",
                                                            "تمسكت شركة التأمين بالرفض، والتصعيد لا يستحق."))))
        refs = ("90-13",) + (("90-14",) if escalations else ()) + (("90-15",) if ROUTE_SETTLEMENT in escalations else ())
        return entries, self._rules(tools, entries, refs)

    @staticmethod
    def _after_task(investigator: Investigator, d: DeniedItem, prev: ItemAction) -> tuple[DeniedItem, Finding]:
        d = replace(d, code=prev.reason_code or d.code, code_source="confirmed")
        finding = investigator.investigate(d)
        if finding.action == ACTION_APPEAL:
            return d, replace(finding, note=f"{finding.note} Found once the task was done.",
                              note_ar=f"{finding.note_ar} وُجد بعد إنجاز المهمة.")
        closed = ACTION_NOT_RECOVERABLE if prev.action == ACTION_KNOWLEDGE else ACTION_ACCEPT
        return d, Finding(closed, label="closed after the task", note=f"Still missing after the task. {finding.note}",
                          note_ar=f"ما زال ناقصًا بعد المهمة. {finding.note_ar}")

    @staticmethod
    def _adds_something(finding: Finding, prev: ItemAction, package: Package) -> bool:
        if finding.action != ACTION_APPEAL:
            return False
        before = {e for a in prev.assertions for e in a.evidence} | set(package.attachments)
        now = {e for a in finding.assertions for e in a.evidence} | set(finding.attachments)
        return bool(now - before)

    @staticmethod
    def _stop(finding: Finding, why: tuple[str, str]) -> Finding:
        """Close the item; `why` is (English, Arabic)."""
        return Finding(ACTION_ACCEPT, label="closed", note=f"{why[0]} {finding.note}".strip(),
                       note_ar=f"{why[1]} {finding.note_ar}".strip())

    @staticmethod
    def _rules(tools: Toolbox, entries: list[tuple[DeniedItem, Finding]], refs: tuple[str, ...]) -> list[Evidence]:
        out = []
        if any(f.action == ACTION_APPEAL for _d, f in entries):
            out += [tools.regulation(SOURCE_EXEC, r) for r in refs]
        if any(f.action == ACTION_ASK_REASON for _d, f in entries):
            out.append(tools.regulation(SOURCE_EXEC, "98"))
        return [e for e in out if e is not None]

    # ---- the package -------------------------------------------------------------------------------------------
    def _assemble(self, case_id: str, case: CaseView, round_: int, entries: list[tuple[DeniedItem, Finding]],
                  extra: list[Evidence], tools: Toolbox, history: list[Exchange]) -> Package:
        actions = []
        attachments: list[str] = []
        pa_refs: list[str] = []
        tasks: list[dict] = []
        for d, f in entries:
            sending = f.action == ACTION_APPEAL
            routed = sending or f.action == ACTION_CORRECT  # a correction keeps its way: resend, cancel and new, Communication
            actions.append(ItemAction(d.item.seq, f.action, f.route if routed else None, list(f.assertions) if sending else [],
                                      d.code, f.note, f.confidence if routed else 0.0, d.at_stake,
                                      round(f.confidence * d.at_stake, 2) if routed else 0.0, note_ar=f.note_ar,
                                      correction=f.corrections.get("kind") if f.action == ACTION_CORRECT else None))
            if sending:
                attachments += [a for a in f.attachments if a not in attachments]
                pa_refs += [r for r in f.corrections.get("pa_refs", []) if r not in pa_refs]
            tasks += [{**t, "item_seq": t.get("item_seq", d.item.seq)} for t in f.tasks]
        letter = compose(case, entries, extra)
        decided = history[-1].response.decided_on if history else case.decided_on
        return Package(
            case_id=case_id, claim_ref=case.claim_ref, round=round_, actions=actions, attachments=attachments,
            corrections={"pa_refs": pa_refs} if pa_refs else {}, letter_en=letter.en, letter_ar=letter.ar,
            citations=letter.citations, tasks=tasks, priority=round(sum(a.expected_value for a in actions), 2),
            sheet=action_sheet(case, entries),
            deadline=self._deadline(tools, case, decided), trace=list(tools.trace),
            usage={"tool_calls": sum(tools.calls.values()), "llm_calls": 0, "input_tokens": 0, "output_tokens": 0},
        )

    @staticmethod
    def _deadline(tools: Toolbox, case: CaseView, decided: date) -> date:
        windows = tools.resubmission_windows()
        decisions = [i.last for i in case.items if i.cut]
        return min((for_item(windows, case.payer, case.service_date, d)["date"] for d in decisions),
                   default=decided + timedelta(days=windows(case.payer, case.service_date)))
