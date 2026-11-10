"""Which recovery agent a deployment runs, from the settings: the hybrid agent when a language model is usable (the
local Qwen by default, rcm/services/llm_engine.py), else the rule-only playbook agent. Both produce the same packages;
the hybrid one reads more (shorthand, free text) and every statement it adds still passes `verify.py`.

The API never waits for the model (docs/DECISIONS.md, the architect's decision): the playbook agent makes the
package at once and the hybrid agent, when there is a model, refines it in the background (`refiner_factory`).
`agent_factory` stays for the evaluation scripts, which run either agent in full."""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session, sessionmaker

from rcm.advice.llm import LlmClient
from rcm.config import Settings
from rcm.platform.clinical_text import bind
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
    return lambda sessions, tenant: HybridAgent(sessions, tenant, reader=bind(reader, tenant), writer=bind(writer, tenant))


def refiner_factory(settings: Settings) -> Callable[[sessionmaker[Session], str], PlaybookAgent] | None:
    """The model-assisted agent that refines a rule-made package in the background; None without a model."""
    reader, writer = model_clients(settings)
    if reader is None:
        return None
    # bound to the tenant: an external model reads its text only when the clinical-text guard allows it
    return lambda sessions, tenant: HybridAgent(sessions, tenant, reader=bind(reader, tenant), writer=bind(writer, tenant))


def reviewer_client(settings: Settings) -> LlmClient | None:
    """The clinical reviewer's model (C28, C33): only when the owner switched it on, and only a strong hosted model
    (the writer); a small local model never reviews clinical necessity."""
    if settings.recovery_reviewer != "on":
        return None
    provider = settings.llm_provider if settings.recovery_llm == "auto" else settings.recovery_llm
    if provider not in ("anthropic", "gemini"):
        return None
    return model_clients(settings)[1]
