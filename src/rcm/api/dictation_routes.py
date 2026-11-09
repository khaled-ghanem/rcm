"""Compatibility path; implementation is owned by rcm.products.documentation.api."""
import sys

from rcm.products.documentation import api as _implementation

sys.modules[__name__] = _implementation
