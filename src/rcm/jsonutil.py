"""JSON helpers shared by the API and the batch report."""

from __future__ import annotations

import math


def json_safe(value):
    """Replace NaN and infinity (not valid JSON) with None, recursively."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value
