"""Which recovery agent a deployment runs, from the settings: the hybrid agent when a language model is usable (the
local Qwen by default, rcm/services/llm_engine.py), else the rule-only playbook agent. Both produce the same packages;
the hybrid one reads more (shorthand, free text) and every statement it adds still passes `verify.py`."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session, sessionmaker

from rcm.advice.llm import LlmClient
from rcm.config import Settings
from rcm.recovery_agent.agent import PlaybookAgent
from rcm.recovery_agent.llm_agent import HybridAgent
from rcm.services.llm_engine import clients


def model_clients(settings: Settings) -> tuple[LlmClient | None, LlmClient | None]:
    """(reader, writer) for the agent: `recovery_llm` when it names a provider, else the suite's `llm_provider`."""
    provider = settings.llm_provider if settings.recovery_llm == "auto" else settings.recovery_llm
    return clients(settings, provider)


def agent_factory(settings: Settings) -> Callable[[sessionmaker[Session], str], PlaybookAgent]:
    reader, writer = model_clients(settings)
    if reader is None:
        return PlaybookAgent
    return lambda sessions, tenant: HybridAgent(sessions, tenant, reader=reader, writer=writer)
