"""Organization agreement acceptance is not patient consent; training is separately authorized and off by default."""

from __future__ import annotations

from rcm.platform.errors import ApiError
from rcm.platform.privacy.models import DataPolicy


def require_processing(sessions, settings, tenant: str, *, training: bool = False) -> None:
    strict = settings.privacy_enforce
    if strict is None:
        strict = settings.env == "prod" and settings.product_profile not in {"suite", "control"}  # one service each
    if not strict or tenant == settings.demo_tenant:
        return
    with sessions() as db:
        policy = db.get(DataPolicy, tenant)
        if policy is None:
            raise ApiError(403, "privacy_policy_required", "Record the organization's processing agreement and lawful basis first")
        if training and (not policy.training_allowed or not policy.training_reference):
            raise ApiError(403, "training_not_authorized", "Model training needs a separately documented authorization")
