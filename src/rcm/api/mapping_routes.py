"""Compatibility path for prior authorization reference mappings."""
import sys

from rcm.products.prior_auth import mappings as _implementation

sys.modules[__name__] = _implementation
