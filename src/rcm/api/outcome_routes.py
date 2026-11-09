"""Compatibility path for Insights and historical outcomes exports."""
import sys

from rcm.products.insights import api as _implementation

sys.modules[__name__] = _implementation
