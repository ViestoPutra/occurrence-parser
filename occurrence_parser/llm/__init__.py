"""Optional LLM parsing through Google AI Studio (Gemini).

The deterministic adapters stay the primary path.  This package is only used
when they produce zero rows *and* the caller explicitly opts in, or when the
operator selects AI-only mode.

Nothing here is imported by the core pipeline at module import time, so an
offline machine or a missing key cannot break normal parsing.
"""

from __future__ import annotations

from .fallback import LLMResult, run_llm_fallback
from .gemini import GeminiClient, GeminiError, GeminiModel

__all__ = [
    "GeminiClient",
    "GeminiError",
    "GeminiModel",
    "LLMResult",
    "run_llm_fallback",
]
