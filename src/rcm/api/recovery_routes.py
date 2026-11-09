"""Compatibility path; implementation is owned by rcm.products.recovery.api."""
import sys

from rcm.products.recovery import api as _implementation

sys.modules[__name__] = _implementation
