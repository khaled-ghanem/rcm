"""Compatibility path for prior authorization rules."""
import sys

from rcm.products.prior_auth import rules as _implementation

sys.modules[__name__] = _implementation
