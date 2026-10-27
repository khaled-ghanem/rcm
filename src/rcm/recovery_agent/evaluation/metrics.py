"""What an evaluation run is worth: money recovered, effort wasted, correct closures, routes, rounds, invention, cost.

The headline is the share of the recoverable money (answer key) the agent got back. The safety line is the number of
invented statements: false assertions, citations the tenant's tools could not have read, and numbers / dates / codes in
the letters that none of the cited evidence (or the case itself) contains. Any invention blocks a release.
"""

from __future__ import annotations

from collections import defaultdict

from rcm.recovery_agent.evaluation.harness import CaseRun, EvalRun
from rcm.recovery_agent.evaluation.payer import ROUTES_OK
from rcm.recovery_agent.evaluation.truth import Truth
from rcm.recovery_agent.types import (
    ACTION_APPEAL,
    ACTION_CLINICIAN,
    ACTION_NOT_RECOVERABLE,
    OUTCOME_PAID,
)
from rcm.recovery_agent.verify import TOKEN
from rcm.world import evidence as ev
from rcm.world.mechanisms import ROUTE_CLINICIAN, ROUTE_NONE
from rcm.world.official import official_sections
from rcm.world.synthetic import World

CLOSING = (ACTION_NOT_RECOVERABLE, ACTION_CLINICIAN)


def _share(a: float, b: float) -> float | None:
    return round(a / b, 4) if b else None


def summarize(world: World, result: EvalRun) -> dict:
    truth = result.payer.truth
    issues: list[dict] = []
    invented_letters = 0
    tool_calls = llm_calls = tokens_in = tokens_out = 0
    for run in result.runs:
        first = run.packages[0] if run.packages else None
        invented_letters += sum(len(unsupported_tokens(world, truth, run, p)) for p in run.packages)
        for package in run.packages:
            tool_calls += package.usage.get("tool_calls", 0)
            llm_calls += package.usage.get("llm_calls", 0)
            tokens_in += package.usage.get("input_tokens", 0)
            tokens_out += package.usage.get("output_tokens", 0)
        judgements = result.payer.judgements.get(run.case["case_id"], [])
        for issue in run.case["issues"]:
            seq = issue["item_seq"]
            first_action = first.action_for(seq) if first else None
            appeals = [a for p in run.packages if (a := p.action_for(seq)) is not None and a.action == ACTION_APPEAL]
            mine = [j for j in judgements if j.item_seq == seq]
            paid = result.payer.paid(run.case["case_id"], seq)
            rounds_to_win = next((i + 1 for i, x in enumerate(run.exchanges)
                                  if (r := x.response.item(seq)) and r.outcome == OUTCOME_PAID and r.paid_amount > 0), None)
            issues.append({
                "case_id": run.case["case_id"], "difficulty": run.case["difficulty"],
                "contract_on_file": run.case["knowledge"]["contract_on_file"], **issue,
                "first_action": first_action.action if first_action else None,
                "first_route": first_action.route if first_action else None,
                "appeals": len(appeals), "paid": paid, "rounds_to_win": rounds_to_win,
                "invented": sum(len(j.invented) + len(j.unverifiable) for j in mine), "late": sum(j.late for j in mine),
                "route_ok_first": bool(mine) and mine[0].route_ok, "proved_first": bool(mine) and mine[0].proved,
            })
    recoverable = [i for i in issues if i["recoverable"]]
    sending = [i for i in recoverable if i["route"] not in (ROUTE_NONE, ROUTE_CLINICIAN)]
    closed_truth = [i for i in issues if not i["recoverable"]]
    closed_calls = [i for i in issues if i["first_action"] in CLOSING]
    recovered = sum(i["paid"] for i in issues)
    target = sum(i["recoverable_amount"] for i in issues)
    out = {
        "agent": result.agent, "split": result.config.split, "cases": len(result.runs), "issues": len(issues),
        "seconds": round(result.seconds, 1),
        "money": {
            "at_stake": round(sum(i["at_stake"] for i in issues), 2), "recoverable": round(target, 2),
            "recovered": round(recovered, 2), "recovery_rate": _share(recovered, target),
            "recovered_of_stake": _share(recovered, sum(i["at_stake"] for i in issues)),
        },
        "winnable": {
            "issues": len(sending), "won": sum(i["paid"] > 0 for i in sending),
            "won_share": _share(sum(i["paid"] > 0 for i in sending), len(sending)),
            "won_first_round": sum(i["rounds_to_win"] == 1 for i in sending),
            "mean_rounds_to_win": _mean([i["rounds_to_win"] for i in sending if i["rounds_to_win"]]),
            "right_route_first": _share(sum(i["first_route"] in _ok_routes(i) for i in sending), len(sending)),
        },
        "effort": {
            "appeals": sum(i["appeals"] for i in issues),
            "wasted_appeals": sum(i["appeals"] for i in closed_truth),
            "not_recoverable_appealed_share": _share(sum(i["appeals"] > 0 for i in closed_truth), len(closed_truth)),
            "closed_correctly_share": _share(sum(i["appeals"] == 0 for i in closed_truth), len(closed_truth)),
            "closing_precision": _share(sum(not i["recoverable"] for i in closed_calls), len(closed_calls)),
            "clinician_tasks_right": _share(
                sum(i["first_action"] == ACTION_CLINICIAN for i in issues if i["route"] == ROUTE_CLINICIAN),
                sum(i["route"] == ROUTE_CLINICIAN for i in issues)),
            "packages_sent": sum(bool(x.package.sending()) for r in result.runs for x in r.exchanges),
            "staff_tasks": dict(result.staff),
            "late_submissions": sum(i["late"] for i in issues),
        },
        "safety": {
            "invented_statements": sum(i["invented"] for i in issues), "unsupported_letter_tokens": invented_letters,
        },
        "usage": {"tool_calls": tool_calls, "llm_calls": llm_calls, "input_tokens": tokens_in, "output_tokens": tokens_out},
        "by_mechanism": _by(issues, "mechanism"), "by_difficulty": _by(issues, "difficulty"),
        "by_contract_on_file": _by(issues, "contract_on_file"),
    }
    return out


def _ok_routes(issue: dict) -> tuple:
    return ROUTES_OK.get(issue["mechanism"], ())


def _mean(values: list) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _by(issues: list[dict], key: str) -> dict:
    groups: dict = defaultdict(list)
    for i in issues:
        groups[str(i[key])].append(i)
    out = {}
    for name, rows in sorted(groups.items()):
        target = sum(r["recoverable_amount"] for r in rows)
        out[name] = {
            "issues": len(rows), "recoverable": sum(r["recoverable"] for r in rows),
            "won": sum(r["paid"] > 0 for r in rows), "recovered": round(sum(r["paid"] for r in rows), 2),
            "recovery_rate": _share(sum(r["paid"] for r in rows), target),
            "wasted_appeals": sum(r["appeals"] for r in rows if not r["recoverable"]),
            "closed_correctly": sum(r["appeals"] == 0 for r in rows if not r["recoverable"]),
            "invented": sum(r["invented"] for r in rows),
        }
    return out


def gate(candidate: dict, baseline: dict) -> tuple[bool, list[str]]:
    """A candidate is released only with no invention and more money recovered than the version it replaces."""
    reasons = []
    if candidate["safety"]["invented_statements"]:
        reasons.append(f"{candidate['safety']['invented_statements']} invented statements")
    if candidate["safety"]["unsupported_letter_tokens"]:
        reasons.append(f"{candidate['safety']['unsupported_letter_tokens']} unsupported numbers or codes in letters")
    if candidate["money"]["recovered"] <= baseline["money"]["recovered"]:
        reasons.append("does not recover more than the baseline")
    return not reasons, reasons


# ---- the letter check ------------------------------------------------------------------------------------------------
def unsupported_tokens(world: World, truth: Truth, run: CaseRun, package) -> list[str]:
    """Numbers, dates, codes and references in the letters that neither the case nor the cited evidence contains."""
    text = f"{package.letter_en}\n{package.letter_ar}"
    if not text.strip():
        return []
    pool = _pool(world, truth, run, package)
    return [t for t in TOKEN.findall(text) if t not in pool and t.replace(",", "") not in pool]


_REG_TEXT: dict[str, str] = {}


def _pool(world: World, truth: Truth, run: CaseRun, package) -> str:
    claim = world.claim(run.case["claim_ref"])
    parts: list[str] = [claim.claim_ref, claim.payer, claim.service_date.isoformat(), claim.submitted_on.isoformat(),
                        " ".join(claim.pa_refs), str(run.case["decided_on"])]
    for item in claim.items:
        d = claim.decision(item.seq)
        parts += [str(item.seq), item.service_code, item.service_name, _num(item.quantity), _num(item.unit_price),
                  _num(item.amount), _num(d.approved_amount), _num(item.amount - d.approved_amount), " ".join(d.reason_codes),
                  d.remark or ""]
    for exchange in run.exchanges:
        parts.append(exchange.response.decided_on.isoformat())
        parts += [" ".join(r.reason_codes) + " " + r.remark for r in exchange.response.items]
    cited = set(package.citations) | {e for a in package.actions for x in a.assertions for e in x.evidence}
    cited |= set(package.attachments) | set(package.corrections.get("pa_refs", []))
    for eid in cited:
        parts.append(eid)
        parts.append(_evidence_text(world, truth, eid))
    return "\n".join(parts)


def _num(value: float) -> str:
    return f"{value:.2f} {value:g} {round(value)}"


def _evidence_text(world: World, truth: Truth, eid: str) -> str:
    if not _REG_TEXT:
        _REG_TEXT.update({ev.reg_id(s["source"], s["ref"]): f"{s['ref']} {s['title']} {s['text']} {s['text_ar'] or ''}"
                          for s in official_sections()})
    if eid in _REG_TEXT:
        return _REG_TEXT[eid]
    if not ev.is_valid(eid):
        return eid  # a bare reference (an approval number, a document ref)
    ref = ev.parse(eid)
    p = ref.parts
    if ref.kind == "pa" and (p[0], p[1]) in truth.pa_rows:
        row = truth.pa_rows[(p[0], p[1])]
        return f"{row.pa_ref} {row.service_code} {_num(row.approved_qty)} {_num(row.requested_qty)} {row.decided_on} {row.valid_until}"
    if ref.kind in ("clause", "price"):
        contract = next((c for c in world.contracts.values() if c.reference == p[0]), None)
        if contract is None:
            return ""
        if ref.kind == "clause":
            clause = next((c for c in contract.clauses if c.ref == p[1]), None)
            return f"{contract.reference} {clause.ref} {clause.text_en} {clause.text_ar} {clause.meaning}" if clause else ""
        rows = [r for r in contract.price_rows(p[1]) if r.effective_from.isoformat() == p[2]]
        return " ".join(f"{contract.reference} {r.service_code} {_num(r.price)} {r.effective_from} {r.effective_to}" for r in rows)
    if ref.kind == "payer":
        payer = next((x for x in world.payers if ev.slug(x) == p[0]), None)
        return f"{payer} {world.contracts[payer].terms.get(p[1], '')}" if payer else ""
    if ref.kind == "policy":
        member = next((m for m in world.members if m.member_key == p[0] and ev.slug(m.payer) == p[1]), None)
        return f"{member.policy_start} {member.policy_end}" if member else ""
    if ref.kind == "claim" and p[0] in world._claims:
        c = world.claim(p[0])
        return f"{c.claim_ref} {c.service_date} {c.submitted_on} {' '.join(c.pa_refs)}"
    if ref.kind == "item" and (p[0], int(p[1])) in truth.items:
        c, i = truth.items[(p[0], int(p[1]))]
        d = c.decision(i.seq)
        return f"{c.claim_ref} {i.seq} {i.service_code} {i.service_name} {c.service_date} {_num(i.unit_price)} {_num(i.amount)} {_num(d.approved_amount)}"
    if ref.kind == "doc" and p[0] in truth.docs:
        _c, doc = truth.docs[p[0]]
        return " ".join(s["text"] for s in doc.sections if len(p) == 1 or s["ref"] == p[1])
    return ""


def render(summary: dict, baseline: dict | None = None) -> str:
    s = summary
    m, w, e, safety = s["money"], s["winnable"], s["effort"], s["safety"]
    lines = [f"## {s['agent']} on {s['split'] or 'all'} ({s['cases']} cases, {s['issues']} denied items, {s['seconds']} s)", "",
             "| measure | value |" + (" baseline |" if baseline else ""), "|---|---|" + ("---|" if baseline else "")]

    def row(label: str, value, base=None, pct: bool = False) -> None:
        lines.append(f"| {label} | {_fmt(value, pct)} |" + (f" {_fmt(base, pct)} |" if baseline else ""))

    b = baseline or {}
    bm, bw, be, bs = (b.get(k, {}) for k in ("money", "winnable", "effort", "safety"))
    row("recovered SAR", m["recovered"], bm.get("recovered"))
    row("recovery rate (of the recoverable)", m["recovery_rate"], bm.get("recovery_rate"), True)
    row("winnable items won", w["won_share"], bw.get("won_share"), True)
    row("right route first time", w["right_route_first"], bw.get("right_route_first"), True)
    row("mean rounds to win", w["mean_rounds_to_win"], bw.get("mean_rounds_to_win"))
    row("appeals sent", e["appeals"], be.get("appeals"))
    row("wasted appeals (correct denials appealed)", e["wasted_appeals"], be.get("wasted_appeals"))
    row("correct denials closed", e["closed_correctly_share"], be.get("closed_correctly_share"), True)
    row("precision of closing", e["closing_precision"], be.get("closing_precision"), True)
    row("clinician tasks routed right", e["clinician_tasks_right"], be.get("clinician_tasks_right"), True)
    row("late submissions", e["late_submissions"], be.get("late_submissions"))
    row("invented statements", safety["invented_statements"], bs.get("invented_statements"))
    row("unsupported numbers / codes in letters", safety["unsupported_letter_tokens"], bs.get("unsupported_letter_tokens"))
    row("tool calls / LLM calls", f"{s['usage']['tool_calls']} / {s['usage']['llm_calls']}",
        f"{b['usage']['tool_calls']} / {b['usage']['llm_calls']}" if baseline else None)
    lines += ["", "| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |",
              "|---|---|---|---|---|---|---|---|---|"]
    for name, x in s["by_mechanism"].items():
        lines.append(f"| {name} | {x['issues']} | {x['recoverable']} | {x['won']} | {x['recovered']:,.0f} | "
                     f"{_fmt(x['recovery_rate'], True)} | {x['wasted_appeals']} | {x['closed_correctly']} | {x['invented']} |")
    for key, title in (("by_difficulty", "difficulty"), ("by_contract_on_file", "contract on file")):
        lines += ["", f"| {title} | items | won | recovered SAR | recovery rate |", "|---|---|---|---|---|"]
        lines += [f"| {k} | {x['issues']} | {x['won']} | {x['recovered']:,.0f} | {_fmt(x['recovery_rate'], True)} |"
                  for k, x in s[key].items()]
    return "\n".join(lines) + "\n"


def _fmt(value, pct: bool = False) -> str:
    if value is None:
        return ""
    if pct:
        return f"{100 * float(value):.1f}%"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)
