"""Compatibility path; file processing routes belong to the prior authorization product."""
import sys

from rcm.products.prior_auth import batches as _implementation

sys.modules[__name__] = _implementation
