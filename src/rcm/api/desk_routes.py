"""Compatibility path for the Recovery physician desk."""
import sys

from rcm.products.recovery import desk_api as _implementation

sys.modules[__name__] = _implementation
