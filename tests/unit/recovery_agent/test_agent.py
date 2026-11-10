import re
from dataclasses import replace

import pytest

from rcm.recovery_agent import reader
from rcm.recovery_agent.agent import AgentConfig, PlaybookAgent
from rcm.recovery_agent.evaluation.baselines import AppealAllAgent, NoActionAgent
from rcm.recovery_agent.evaluation.harness import EvalConfig, run_evaluation
from rcm.recovery_agent.evaluation.metrics import gate, render, summarize
from rcm.recovery_agent.evaluation.payer import PayerConfig
from rcm.recovery_agent.intake import read_code
from rcm.recovery_agent.tools import DocView, Toolbox
from rcm.recovery_agent.types import ACTION_APPEAL, ACTION_ASK_REASON, ACTION_NOT_RECOVERABLE
from rcm.world import evidence as ev

pytestmark = pytest.mark.slow  # the module fixture runs the whole agent evaluation three times


@pytest.fixture(scope="module")
def results(agent_world, agent_sessions):
    config = EvalConfig(split=None)
    return {name: summarize(agent_world, run_evaluation(agent_world, cls, config, sessions=agent_sessions))
            for name, cls in (("playbook", PlaybookAgent), ("appeal", AppealAllAgent), ("none", NoActionAgent))}


def test_the_agent_invents_nothing_and_beats_the_baselines(results):
    agent, appeal, none = results["playbook"], results["appeal"], results["none"]
    assert agent["safety"] == {"invented_statements": 0, "unsupported_letter_tokens": 0}
    assert none["money"]["recovered"] == 0
    assert agent["money"]["recovered"] > 5 * max(appeal["money"]["recovered"], 1)
    assert agent["money"]["recovery_rate"] > 0.8
    assert agent["effort"]["wasted_appeals"] == 0 < appeal["effort"]["wasted_appeals"]
    ok, reasons = gate(agent, appeal)
    assert ok, reasons
    assert "Release" not in render(agent, appeal) and "recovered SAR" in render(agent, appeal)


def test_correct_denials_are_closed_not_appealed(results):
    by = results["playbook"]["by_mechanism"]
    for mechanism in ("pa_absent", "late_submission", "member_not_covered", "necessity_undocumented"):
        assert by[mechanism]["wasted_appeals"] == 0
        assert by[mechanism]["closed_correctly"] == by[mechanism]["issues"]
    assert by["true_duplicate"]["wasted_appeals"] == 0  # source review must precede a duplicate closure


def test_the_gate_blocks_invention(results):
    agent = results["playbook"]
    bad = {**agent, "safety": {**agent["safety"], "invented_statements": 1}}
    ok, reasons = gate(bad, results["appeal"])
    assert not ok and "invented" in reasons[0]


def test_every_package_cites_only_what_its_tools_read(agent_world, agent_sessions, tenant):
    agent = PlaybookAgent(agent_sessions, tenant)
    for case in agent_world.cases[:60]:
        package = agent.prepare(case["case_id"], case["claim_ref"], 1, [])
        assert package.usage["verified"]
        read = {e for step in package.trace for e in step["evidence"]}
        for action in package.actions:
            for assertion in action.assertions:
                assert assertion.evidence and all(ev.is_valid(e) for e in assertion.evidence)
                assert set(assertion.evidence) <= read | {ev.claim_id(case["claim_ref"])}
        if package.sending():
            assert package.letter_en and package.letter_ar and package.citations
            assert "[1]" in package.letter_en and "الأدلة" in package.letter_ar


def test_a_stubborn_payer_is_met_with_escalation(agent_world, agent_sessions):
    always = PayerConfig(stubbornness={f: 1.0 for f in ("MN", "BE", "CV", "AD", "SE")})
    result = run_evaluation(agent_world, PlaybookAgent, EvalConfig(split=None, payer=always), sessions=agent_sessions)
    summary = summarize(agent_world, result)
    assert summary["winnable"]["won_first_round"] == 0  # every first complete appeal was refused ...
    assert summary["money"]["recovery_rate"] > 0.5  # ... and persistence still brought most of it back
    routes = {p.action_for(i.item_seq).route for r in result.runs for p in r.packages[1:]
              for i in [type("x", (), {"item_seq": a.item_seq})() for a in p.actions] if p.action_for(i.item_seq).route}
    assert "contract_dispute" in routes


def test_one_round_only_recovers_less(agent_world, agent_sessions, results):
    single = summarize(agent_world, run_evaluation(agent_world, PlaybookAgent, EvalConfig(split=None, max_rounds=1),
                                                   sessions=agent_sessions))
    assert single["money"]["recovered"] < results["playbook"]["money"]["recovered"]


def test_free_text_remarks_are_read():
    assert read_code("nc") == "CV-1-4"
    assert read_code("Patient is not a covered member") == "CV-2-1"
    assert read_code("Please attach investigations justifying requested services. (COMM REQ)") == "SE-1-6"
    assert read_code("not justified") == "MN-1-1"
    assert read_code("الخدمة غير مغطاة حسب وثيقة التأمين") == "CV-1-4"
    assert read_code("تم تقديم المطالبة بعد انتهاء المدة المحددة") == "AD-2-5"
    assert read_code("approval expired") == "AD-2-6"
    assert read_code("MN-1-1; MN-1-1 - Service is not clinically justified") == "MN-1-1"
    assert read_code("0") is None


def _doc(text: str, heading: str = "Plan") -> DocView:
    return DocView("D1", "clinical_note", "Clinic visit note", False, [{"ref": "S5", "heading": heading, "text": text}])


def test_the_reader_needs_a_reason_and_a_statement_of_need():
    services = {1: "MRI LUMBER SPINE WITHOUT CONTRAST", 2: "CBC"}
    justified = _doc("Back pain for 8 weeks despite physiotherapy, no improvement. MRI LUMBER SPINE WITHOUT CONTRAST is "
                     "needed to guide management.")
    assert [h.section for h in reader.justifications([justified], services, 1)] == ["S5"]
    assert reader.justifications([justified], services, 2) == []
    for weak in ("MRI LUMBER SPINE WITHOUT CONTRAST requested to rule out pathology.", "Analgesics advised.",
                 "MRI LUMBER SPINE WITHOUT CONTRAST requested."):
        assert reader.justifications([_doc(weak)], services, 1) == []
    names_with_dots = {1: "CT. BRAIN WITHOUT CONTRAST"}
    acute = _doc("Acute presentation (fall); the examination findings need CT. BRAIN WITHOUT CONTRAST now to exclude a fracture.")
    hit = reader.justifications([acute], names_with_dots, 1)[0]
    assert hit.quote in acute.sections[0]["text"]  # quotes are verbatim


def test_emergency_and_new_condition_reading():
    assert reader.emergencies([_doc("Triage CTAS 2 (emergent). Presenting problem: chest pain.")])
    assert not reader.emergencies([_doc("Triage CTAS 5 (non-urgent). Presenting problem: sore throat.")])
    # negated words are not an emergency; the same words said plainly are
    assert not reader.emergencies([_doc("Stable on arrival, not life-threatening.")])
    assert not reader.emergencies([_doc("No immediate assessment needed; CTAS 4.")])
    assert reader.emergencies([_doc("Hemodynamically unstable on arrival.")])
    assert reader.emergencies([_doc("Stable vitals. Then became unstable, but no fever.")])
    assert reader.new_conditions([_doc("New complaint of ear pain, unrelated to the previous visit.")])
    assert not reader.new_conditions([_doc("Follow-up of ear pain; symptoms unchanged since the last visit.")])


def test_a_vague_documentation_remark_asks_for_the_reason(agent_world, agent_sessions, tenant):
    from rcm.recovery_agent.intake import denied_items
    from rcm.recovery_agent.playbooks import Investigator

    tools = Toolbox(agent_sessions, tenant)
    for case in agent_world.cases:
        issue = next((i for i in case["issues"] if i["family"] == "SE" and i["free_text"]), None)
        if issue is None:
            continue
        view = tools.get_case(case["claim_ref"])
        denied = next(d for d in denied_items(view) if d.item.seq == issue["item_seq"])
        finding = Investigator(tools, view).investigate(denied)
        assert finding.action == ACTION_ASK_REASON
        coded = Investigator(tools, view).investigate(replace(denied, code=issue["true_code"], code_source="payer"))
        assert coded.action in (ACTION_APPEAL, "clinician_task")
        return
    pytest.skip("no free-text documentation denial in this world")


def test_tools_say_when_knowledge_is_missing(agent_world, agent_sessions, tenant):
    tools = Toolbox(agent_sessions, tenant)
    missing = next(p for p in agent_world.payers if p not in agent_world.contracts_on_file)
    on_file = agent_world.contracts_on_file[0]
    day = agent_world.contracts[on_file].effective_from
    code = agent_world.contracts[on_file].prices[0].service_code
    assert tools.contract_price(missing, code, day) is None and tools.clauses(missing, day) == []
    assert tools.contract_price(on_file, code, day) is not None
    assert tools.regulation("CHI-EXEC", "90-13").id == ev.reg_id("CHI-EXEC", "90-13")
    assert tools.usage()["tool_calls"] >= 4


def test_no_approval_on_file_asks_for_a_portal_check_first(agent_world, agent_sessions, tenant):
    case = next(c for c in agent_world.cases if any(i["mechanism"] == "pa_absent" for i in c["issues"]))
    seq = next(i["item_seq"] for i in case["issues"] if i["mechanism"] == "pa_absent")
    package = PlaybookAgent(agent_sessions, tenant).prepare(case["case_id"], case["claim_ref"], 1, [])
    assert package.action_for(seq).action == "obtain_knowledge"
    assert any(t["kind"] == "approval_lookup" and t["item_seq"] == seq for t in package.tasks)
    integrated = PlaybookAgent(agent_sessions, tenant, AgentConfig(approval_lookup=False))  # every approval is on file
    action = integrated.prepare(case["case_id"], case["claim_ref"], 1, []).action_for(seq)
    assert action.action == ACTION_NOT_RECOVERABLE and "approval" in action.note.lower()


def test_every_note_and_task_is_bilingual(agent_world, agent_sessions, tenant):
    """The reviewer reads the agent in Arabic or English: no note or task may exist in one language only."""
    agent = PlaybookAgent(agent_sessions, tenant)
    arabic = re.compile("[؀-ۿ]")
    seen = set()
    for case in agent_world.cases:
        package = agent.prepare(case["case_id"], case["claim_ref"], 1, [])
        for a in package.actions:
            assert a.note and arabic.search(a.note_ar), (a.action, a.note, a.note_ar)
            seen.add(a.action)
        for t in package.tasks:
            assert arabic.search(t.get("text_ar", "")), t
    assert len(seen) >= 4, seen


def test_the_arabic_letter_is_arabic_and_the_verifier_keeps_every_line(agent_world, agent_sessions, tenant):
    """The payer's Arabic name and Arabic evidence lines (quoted record text stays as written), and no line of either
    letter removed by the verifier."""
    from rcm.localize.glossary import arabic_name

    agent = PlaybookAgent(agent_sessions, tenant)
    tools = Toolbox(agent_sessions, tenant)
    latin_head = re.compile(r"^\[\d+\] [A-Za-z]")
    letters = 0
    for case in agent_world.cases[:150]:
        package = agent.prepare(case["case_id"], case["claim_ref"], 1, [])
        assert not [t for t in package.tasks if "removed" in t["text"]], package.tasks
        if not package.letter_ar:
            continue
        letters += 1
        lines = package.letter_ar.split("الأدلة:")[1].strip().splitlines()
        assert lines and not [x for x in lines if latin_head.match(x)], lines
        payer = tools.get_case(case["claim_ref"]).payer
        if arabic_name(payer):  # the English name may only remain inside references such as SYN-BUPA-2025
            assert arabic_name(payer) in package.letter_ar.splitlines()[0]
            assert not re.search(rf"(?<![-\w]){re.escape(payer)}(?![-\w])", package.letter_ar)
    assert letters >= 20


def test_a_reason_read_from_the_payers_words_is_quoted_not_stated_as_the_payers_code():
    from rcm.recovery_agent.drafting import _reason
    from rcm.recovery_agent.intake import DeniedItem

    item = object()
    assert _reason(DeniedItem(item, "MN-1-1", "payer", 10.0, "", None)) == ("MN-1-1", "MN-1-1")
    en, ar = _reason(DeniedItem(item, "MN-1-1", "remark", 10.0, "not justified", None))
    assert "MN-1-1" not in en + ar and '"not justified"' in en and "«not justified»" in ar
    assert _reason(DeniedItem(item, None, "none", 10.0, "", None)) == ("no reason code", "دون رمز سبب")


def test_the_action_sheet_says_what_to_key_in_nphies_from_the_package_only(agent_world, agent_sessions, tenant):
    """The NPHIES re-submission guide: a Communication "re-adjudication" for an appeal with supporting information, a
    cancel (WI) and a corrected claim related to the original as "prior" (with the approval in preAuthRef) for wrong
    information, a Communication about the payer's CommunicationRequest for an information request, and the letter
    only where NPHIES does not reach; nothing on it the package does not hold."""
    agent = PlaybookAgent(agent_sessions, tenant)
    arabic = re.compile("[؀-ۿ]")
    seen = set()
    for case in agent_world.cases[:250]:
        package = agent.prepare(case["case_id"], case["claim_ref"], 1, [])
        if not package.sending():
            assert package.sheet == []
            continue
        assert package.sheet, package.actions
        for step in package.sheet:
            seen.add(step["kind"])
            assert step["title_en"] and arabic.search(step["title_ar"])
            assert all(line["en"] and arabic.search(line["ar"]) for line in step["lines"])
            text = " ".join(line["en"] for line in step["lines"])
            assert set(re.findall(r"DOC-[\w-]+", text)) <= set(package.attachments)
            assert set(step["items"]) <= {a.item_seq for a in package.sending()}
            routes = {a.route for a in package.sending() if a.item_seq in step["items"]}
            if step["kind"] == "resubmission":  # wrong information: cancel (WI), then all services again as "prior"
                assert routes == {"corrected_resubmission"}
                assert "reasonCode WI" in text and f"claim {case['claim_ref']}, relationship \"prior\"" in text
                for ref in package.corrections.get("pa_refs", []):
                    assert f"Claim.insurance.preAuthRef: add {ref}" in text or ref in text
            if step["kind"] == "re_adjudication":  # an appeal with supporting information
                assert routes == {"justified_resubmission"}
                assert "reasonCode: re-adjudication" in text and f"claim {case['claim_ref']}" in text
                assert "contentString" in text and "ClaimItemSequence" in text and "reasonCode WI" not in text
                assert "cancel request" not in text.lower()  # a Communication never comes with a cancel
            if "reasonCode WI" in text:  # a cancel only for a claim nothing of which was paid
                assert not Toolbox(agent_sessions, tenant).get_case(case["claim_ref"]).paid_items
            if step["kind"] == "communication":
                assert "CommunicationRequest" in text and "Communication.payload" in text
    assert {"resubmission", "re_adjudication", "communication", "dispute"} <= seen, seen


def test_a_remark_in_words_is_read_to_its_code_from_the_official_wording_or_the_phrases_payers_use():
    """Phrases measured on real payer remarks (2026-11-03): the official wording without its code, and the short forms."""
    assert read_code("Annual limit/sublimit amount exceeded") == "CV-1-8"  # the official wording, no code
    assert read_code("Service/procedure is not covered") == "CV-1-4"
    assert read_code("SERVICE/SUPPLY MAY BE APPROPRIATE, BUT TOO FREQUENT") == "CV-3-2"
    assert read_code("INVALID AUTHREF NUMBER NOT RELATED TO THE SAME PROVIDER GROUP") == "BE-1-4"
    assert read_code("APPROVAL ALREADY EXIST WITH THE SAME VISA NO") == "AD-2-4"
    assert read_code("UNJUSTIFIED") == "MN-1-1" and read_code("NJ") == "MN-1-1" and read_code("NOT INDICATED") == "MN-1-1"
    assert read_code("NOT SFDA") == "CV-4-10" and read_code("refill too soon") == "CV-4-8"
    assert read_code("خارج الشبكة") == "CV-1-1"
    for noise in ("CASH", "R", "12,", "REJECTED", "DECISION SUBJECT TO CCHI TERMS AND CONDITIONS."):
        assert read_code(noise) is None, noise  # no reason in it: the payer is asked (art. 98)
