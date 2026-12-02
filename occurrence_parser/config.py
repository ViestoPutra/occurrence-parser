"""Paths and tunables shared by the application.

Everything can be overridden with environment variables so the project can be
moved without editing code.
"""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent


def _path_from_env(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default.resolve()


#: Folder that contains the hand-written legacy parsers (not modified here).
LEGACY_DIR = _path_from_env("OCCURRENCE_LEGACY_DIR", PROJECT_ROOT / "pythonOnly")

#: Folder with Markdown that has already been converted from PDF.
SAMPLE_DIR = _path_from_env(
    "OCCURRENCE_SAMPLE_DIR", PROJECT_ROOT / "data" / "hasil convert md"
)

#: An adapter must score at least this much to be selected automatically.
DETECTION_THRESHOLD = float(os.environ.get("OCCURRENCE_DETECTION_THRESHOLD", "0.20"))

#: Two adapters closer than this are reported as an ambiguous match.
DETECTION_MARGIN = float(os.environ.get("OCCURRENCE_DETECTION_MARGIN", "0.05"))

#: A legacy parser run is killed after this many seconds.
PARSE_TIMEOUT_SECONDS = int(os.environ.get("OCCURRENCE_PARSE_TIMEOUT", "300"))

#: Try the generic candidate adapter when no specific adapter passes the
#: detection threshold.  Rows are always flagged for manual review.
GENERIC_FALLBACK = os.environ.get(
    "OCCURRENCE_GENERIC_FALLBACK", "1"
).strip().casefold() not in {"0", "false", "no", "off"}

#: Default PDF converter: ``auto`` (Marker when available, else PyMuPDF),
#: ``marker`` (require Marker), or ``pymupdf`` (fast, no OCR).
PDF_BACKEND = os.environ.get("OCCURRENCE_PDF_BACKEND", "auto").strip().casefold()

#: Marker conversion mode. ``fast`` is the only practical option on CPU.
MARKER_MODE = os.environ.get("OCCURRENCE_MARKER_MODE", "fast").strip().casefold()

#: Marker can take several minutes per page on CPU; allow a generous default.
MARKER_TIMEOUT_SECONDS = int(os.environ.get("OCCURRENCE_MARKER_TIMEOUT", "7200"))

#: Optional Marker page range (e.g. ``"0-2"``) for quick spot checks.
MARKER_PAGE_RANGE = os.environ.get("OCCURRENCE_MARKER_PAGE_RANGE", "").strip()

#: Optional LLM fallback through Google AI Studio (Gemini).
#: Disabled by default: the deterministic pipeline never touches the network
#: unless the operator opts in.  In the web app the key is supplied per request
#: by the browser, so the server never stores it.
LLM_ENABLED = os.environ.get(
    "OCCURRENCE_LLM_ENABLED", "0"
).strip().casefold() not in {"", "0", "false", "no", "off"}

#: Google AI Studio key (https://aistudio.google.com/apikey).  Either name
#: works; ``GEMINI_API_KEY`` is the convention used by Google's own SDKs.
GEMINI_API_KEY = (
    os.environ.get("OCCURRENCE_GEMINI_API_KEY")
    or os.environ.get("GEMINI_API_KEY")
    or ""
).strip()

#: Model used when the caller does not pick one.
GEMINI_MODEL = (
    os.environ.get("OCCURRENCE_GEMINI_MODEL")
    or os.environ.get("GEMINI_MODEL")
    or "gemini-2.5-flash"
).strip()

#: Generative Language API root (no trailing slash).
GEMINI_BASE_URL = os.environ.get(
    "OCCURRENCE_GEMINI_BASE_URL",
    "https://generativelanguage.googleapis.com/v1beta",
).strip().rstrip("/")

#: Per-request timeout.  A chunk is small, so this can stay below the PDF
#: conversion timeout.
LLM_TIMEOUT_SECONDS = int(
    os.environ.get("OCCURRENCE_LLM_TIMEOUT", os.environ.get("OCCURRENCE_GEMINI_TIMEOUT", "120"))
)

#: Maximum characters sent per request.  Keeps prompts small and preserves
#: quota; treatments are grouped until this limit.
LLM_MAX_CHARS = int(os.environ.get("OCCURRENCE_LLM_MAX_CHARS", "12000"))

#: Deterministic output is the whole point; do not turn this up.
LLM_TEMPERATURE = float(os.environ.get("OCCURRENCE_LLM_TEMPERATURE", "0"))

#: Where validated LLM responses are cached, keyed by chunk + model + prompt.
LLM_CACHE_DIR = _path_from_env(
    "OCCURRENCE_LLM_CACHE_DIR", PROJECT_ROOT / "data" / "llm_cache"
)
