"""Standalone Recovery entry point; the suite and demo keep their existing factory."""
from rcm.api.app import create_app
from rcm.config import get_settings


def create_recovery_app():
    settings = get_settings()
    return create_app(settings.model_copy(update={"product_profile": "recovery"}))
