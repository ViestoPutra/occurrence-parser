"""Adapters: three paper-specific wrappers, one generic fallback, one manual."""

from .generic import GenericAdapter
from .hulcr import HulcrAdapter
from .manual import ManualAdapter
from .pfeiffer import PfeifferAdapter
from .proszynski import ProszynskiAdapter

__all__ = [
    "GenericAdapter",
    "HulcrAdapter",
    "ManualAdapter",
    "PfeifferAdapter",
    "ProszynskiAdapter",
]
