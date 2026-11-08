"""Compatibility path; implementation is owned by rcm.products.claims.api."""
import sys

from rcm.products.claims import api as _implementation

sys.modules[__name__] = _implementation
