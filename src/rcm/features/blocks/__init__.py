"""Importing this package registers every built-in feature block."""

from rcm.features.blocks import clinical, core, price, request, target_enc, text  # noqa: F401
from rcm.features.blocks.base import FeatureBlock, block_for, register_block, registered_groups

__all__ = ["FeatureBlock", "block_for", "register_block", "registered_groups"]
