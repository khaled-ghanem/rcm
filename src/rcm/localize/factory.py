from __future__ import annotations

from sqlalchemy.orm import Session, sessionmaker

from rcm.config import Settings
from rcm.localize.translator import GoogleBatchTranslator, NameLocalizer
from rcm.logging import get_logger

log = get_logger(__name__)


def make_localizer(settings: Settings, sessions: sessionmaker[Session]) -> NameLocalizer:
    """Glossary and remembered translations always work; machine translation only when enabled and the package is there."""
    translator = None
    if settings.translate_names:
        try:
            translator = GoogleBatchTranslator()
        except ImportError:
            log.warning("deep_translator is not installed: names that are not in the glossary stay in English")
    return NameLocalizer(sessions, translator, settings.translate_budget_seconds)
