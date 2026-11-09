"""The hybrid agent: the playbook agent with a language model where the rules run out.

A cheap model reads what rules cannot (free-text remarks, shorthand in clinical records); a strong model may polish
the letters. Both are optional and checked (`llm_assist`): with no model, or when a model fails, the agent behaves
exactly like the playbook agent. The cost of every call is reported in the package's usage.
"""

from __future__ import annotations

from dataclasses import replace

from sqlalchemy.orm import Session, sessionmaker

from rcm.advice.llm import LlmClient, cost_usd
from rcm.recovery_agent.agent import AgentConfig, PlaybookAgent
from rcm.recovery_agent.intake import DeniedItem, denied_items
from rcm.recovery_agent.llm_assist import LlmReader, LlmRemarkReader, polish
from rcm.recovery_agent.playbooks import Investigator
from rcm.recovery_agent.tools import CaseView, Toolbox
from rcm.recovery_agent.types import Package


class HybridAgent(PlaybookAgent):
    name = "hybrid-v1"

    def __init__(self, sessions: sessionmaker[Session], tenant_id: str, config: AgentConfig | None = None,
                 reader: LlmClient | None = None, writer: LlmClient | None = None) -> None:
        super().__init__(sessions, tenant_id, config)
        self.reader, self.writer = reader, writer
        self._read = LlmReader(reader) if reader else None
        self._remarks = LlmRemarkReader(reader) if reader else None

    def _investigator(self, tools: Toolbox, case: CaseView) -> Investigator:
        fallback = self._read.justifications if self._read else None
        return Investigator(tools, case, self.config.approval_lookup, fallback)

    def _denied(self, case: CaseView) -> list[DeniedItem]:
        out = denied_items(case)
        if self._remarks is None:
            return out
        return [replace(d, code=code, code_source="remark") if d.code is None and (code := self._remarks.read(d.remark))
                else d for d in out]

    def _finish(self, package: Package) -> Package:
        if self.writer is not None and package.letter_en:  # a correction alone has no letter to polish
            package.letter_en = polish(self.writer, package.letter_en)
            package.letter_ar = polish(self.writer, package.letter_ar)
        calls = tokens_in = tokens_out = 0
        cost = 0.0
        for client in {id(c): c for c in (self.reader, self.writer) if c is not None}.values():
            usage = getattr(client, "usage", None)
            if not usage:
                continue
            calls += usage["calls"]
            tokens_in += usage["input_tokens"]
            tokens_out += usage["output_tokens"]
            cost += cost_usd(client.model, usage) or 0.0
            usage.update({"calls": 0, "input_tokens": 0, "output_tokens": 0})  # per package from here on
        package.usage.update(llm_calls=calls, input_tokens=tokens_in, output_tokens=tokens_out, llm_cost_usd=round(cost, 6))
        return package
