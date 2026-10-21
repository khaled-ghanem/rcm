"""Language selection for user-facing strings."""

from __future__ import annotations

from types import ModuleType

from rcm.explain import strings_ar, strings_en

SUPPORTED_LANGUAGES = ("en", "ar")
DEFAULT_LANGUAGE = "en"
_MODULES = {"en": strings_en, "ar": strings_ar}


def strings(lang: str = DEFAULT_LANGUAGE) -> ModuleType:
    """Strings module for `lang`; an unknown code falls back to English."""
    return _MODULES.get(lang, strings_en)
