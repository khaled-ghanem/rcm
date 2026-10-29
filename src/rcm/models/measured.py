"""What the prior-authorization model was measured at, shown in place of a back-test on synthetic answers.

A synthetic tenant's payer answers are drawn at random per payer and category (ml/make_demo_export.py), so how many of
them the model "caught" says nothing about it: every demo showed about one rejection in ten caught, against 46%
measured. The hold-out of the general model (months it never saw, with a real hospital's answers) is what such a
number means, so a synthetic tenant gets that instead (docs/service_review.md: real numbers only, with their source).
"""

from __future__ import annotations

import math
from typing import Any


def holdout(metrics: dict[str, Any] | None) -> dict | None:
    """{lines, precision, recall, alert_share} of a model's hold-out at its alert policy; None when not recorded."""
    valid = (metrics or {}).get("valid") or {}
    policy, cut = valid.get("policy") or {}, valid.get("cut") or {}
    try:
        values = {"lines": int(cut["n"]), "precision": float(policy["precision"]), "recall": float(policy["recall"]),
                  "alert_share": float(policy["alerts_per_1000"]) / 1000}
    except (KeyError, TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in values.values()):  # a model with no alerts at its policy: nothing to say
        return None
    return {k: (v if k == "lines" else round(v, 4)) for k, v in values.items()}


def measured_for(service: Any, tenant: str) -> dict | None:
    """The hold-out of the model the tenant is scored with (a synthetic tenant: the general one); None without one."""
    if service is None:
        return None
    try:
        with service.for_tenant(tenant) as active:
            return holdout(active.predictor.full.metrics)
    except Exception:  # no model loaded: nothing to show rather than a failed page
        return None
