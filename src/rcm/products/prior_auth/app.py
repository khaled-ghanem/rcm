"""Prediction API deployment entry point, including licensed PA and claims-check endpoints."""
from rcm.api.app import create_app
from rcm.config import get_settings


def create_prediction_app():
    settings = get_settings()
    return create_app(settings.model_copy(update={"product_profile": "prediction"}))
