"""Adapter registry and automatic format detection."""

from __future__ import annotations

from .adapter import PaperAdapter
from .adapters import (
    GenericAdapter,
    HulcrAdapter,
    ManualAdapter,
    PfeifferAdapter,
    ProszynskiAdapter,
)
from .config import DETECTION_THRESHOLD

#: Registration order is also the display order in the UI.
_ADAPTERS: tuple[PaperAdapter, ...] = (
    HulcrAdapter(),
    PfeifferAdapter(),
    ProszynskiAdapter(),
    GenericAdapter(),
    ManualAdapter(),
)

_BY_ID = {adapter.adapter_id: adapter for adapter in _ADAPTERS}


def all_adapters(include_fallback: bool = True) -> tuple[PaperAdapter, ...]:
    if include_fallback:
        return _ADAPTERS
    return tuple(adapter for adapter in _ADAPTERS if not adapter.fallback)


def get_adapter(adapter_id: str) -> PaperAdapter | None:
    return _BY_ID.get(adapter_id)


def get_adapter_or_raise(adapter_id: str) -> PaperAdapter:
    adapter = get_adapter(adapter_id)
    if adapter is None:
        raise KeyError(
            f"Adapter {adapter_id!r} tidak terdaftar. "
            f"Tersedia: {sorted(_BY_ID)}"
        )
    return adapter


def detect_adapters(markdown: str) -> list[tuple[PaperAdapter, float]]:
    """Score every non-fallback adapter, best first."""
    scored = [
        (adapter, adapter.detect(markdown))
        for adapter in all_adapters(include_fallback=False)
    ]
    scored.sort(key=lambda item: (-item[1], item[0].adapter_id))
    return scored


def best_adapter(
    markdown: str, threshold: float = DETECTION_THRESHOLD
) -> tuple[PaperAdapter, float] | None:
    """Return the best match, or ``None`` when confidence is too low."""
    scored = detect_adapters(markdown)
    if not scored or scored[0][1] < threshold:
        return None
    return scored[0]
