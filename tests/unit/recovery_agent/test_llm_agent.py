import json
import re

import pytest

from rcm.advice.llm import cost_usd, new_usage
from rcm.recovery_agent.agent import PlaybookAgent
from rcm.recovery_agent.evaluation.harness import EvalConfig, run_evaluation
from rcm.recovery_agent.evaluation.metrics import summarize
from rcm.recovery_agent.llm_agent import HybridAgent
from rcm.recovery_agent.llm_assist import POLISH_SYSTEM, READER_SYSTEM, REMARK_SYSTEM, LlmReader, polish
from rcm.recovery_agent.tools import DocView
from rcm.world.base import BasePopulation
from rcm.world.synthetic import WorldConfig, generate_world


class FakeLlm:
    """Reads shorthand the way a good model would; `lies=True` makes it quote things that are not in the record."""

    model = "claude-haiku-5-5"

    def __init__(self, lies: bool = False, polish_with: str = "") -> None:
        self.lies, self.polish_with, self.usage = lies, polish_with, new_usage()

    def generate_json(self, system, prompt, schema=None):
        self.usage["calls"] += 1
        self.usage["input_tokens"] += len(prompt) // 4
        self.usage["output_tokens"] += 50
        if system == READER_SYSTEM:
            body = json.loads(prompt)
            first = body["service"].split()[0]
            if self.lies:
                s = body["record"][0]
                return json.dumps({"quotes": [{"doc_ref": s["doc_ref"], "section": s["section"],
                                               "quote": f"failed six weeks of therapy, {first} essential"}]})
            quotes = [{"doc_ref": s["doc_ref"], "section": s["section"], "quote": sentence}
                      for s in body["record"] for sentence in re.split(r"(?<=\.)\s+", s["text"])
                      if "->" in sentence and first in sentence]
            return json.dumps({"quotes": quotes})
        if system == REMARK_SYSTEM:
            remark = json.loads(prompt)["remark"].lower()
            return json.dumps({"code": "CV-1-4" if "cash" in remark else "", "confidence": 0.9})
        if system == POLISH_SYSTEM:
            return json.dumps({"letter": "Dear claims team,\n" + prompt + self.polish_with})
        raise AssertionError("unexpected system prompt")


@pytest.fixture(scope="module")
def shorthand_world(world_fixtures):
    base = BasePopulation.from_frame(world_fixtures.make_clean_frame(), source={"path": "synthetic test frame"})
    return generate_world(base, WorldConfig(seed=11, claims=600, rates=dict(world_fixtures.BOOSTED), shorthand_share=0.6))


def _run(world, factory):
    return summarize(world, run_evaluation(world, factory, EvalConfig(split=None, staff=False)))


@pytest.mark.slow
def test_the_model_reads_shorthand_the_rules_miss_and_invents_nothing(shorthand_world):
    rules = _run(shorthand_world, PlaybookAgent)
    hybrid = _run(shorthand_world, lambda s, t: HybridAgent(s, t, reader=FakeLlm()))
    liar = _run(shorthand_world, lambda s, t: HybridAgent(s, t, reader=FakeLlm(lies=True)))
    mn = "necessity_documented"
    assert hybrid["by_mechanism"][mn]["won"] > rules["by_mechanism"][mn]["won"]
    assert hybrid["money"]["recovered"] > rules["money"]["recovered"]
    for summary in (rules, hybrid, liar):
        assert summary["safety"] == {"invented_statements": 0, "unsupported_letter_tokens": 0}
    assert liar["by_mechanism"][mn]["won"] == rules["by_mechanism"][mn]["won"]  # a lying reader gains nothing
    assert hybrid["usage"]["llm_calls"] > 0 and rules["usage"]["llm_calls"] == 0


def test_quotes_must_be_verbatim_and_name_the_service():
    doc = DocView("D1", "clinical_note", "Note", False,
                  [{"ref": "S2", "heading": "History", "text": "c/o LBP x8/52, failed physio -> MRI. Seen in clinic."}])
    services = {1: "MRI LUMBER SPINE", 2: "CBC"}
    hits = LlmReader(FakeLlm()).justifications([doc], services, 1)
    assert [h.quote for h in hits] == ["c/o LBP x8/52, failed physio -> MRI."]
    assert LlmReader(FakeLlm()).justifications([doc], services, 2) == []
    assert LlmReader(FakeLlm(lies=True)).justifications([doc], services, 1) == []


def test_polish_keeps_facts_or_falls_back():
    letter = "Claim CLM-000001: approval PA-000002 valid until 2025-03-01 [1].\n\nEvidence:\n[1] Approval PA-000002."
    assert polish(FakeLlm(), letter).startswith("Dear claims team")
    assert polish(FakeLlm(polish_with=" Pay SAR 5000."), letter) == letter  # a new number: rejected
    assert polish(FakeLlm(polish_with=" See [2]."), letter) == letter  # a new marker: rejected


def test_cost_is_reported():
    usage = {"calls": 1, "input_tokens": 2_000_000, "output_tokens": 1_000_000}
    assert cost_usd("claude-haiku-5-5", usage) == pytest.approx(0.7)
    assert cost_usd("unknown-model", usage) is None
