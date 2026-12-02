"""HTTP-facing helpers shared by the Vercel functions and the local server.

The same code runs in three places:

* ``api/*.py`` on Vercel (thin ``BaseHTTPRequestHandler`` subclasses);
* ``scripts/serve_web.py`` for local development;
* ``tests/test_webapi.py`` without any socket at all.

Every response is JSON.  The API is stateless and never stores an API key: the
browser talks to Gemini directly, so the server only ever parses text.
"""

from __future__ import annotations

import json
import platform
import time
import urllib.parse
from collections import Counter
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

from .config import GEMINI_MODEL, LLM_MAX_CHARS, PROJECT_ROOT
from .export import split_flags
from .llm.chunker import build_chunks
from .llm.postprocess import finalize
from .llm.prompt import PROMPT_VERSION
from .llm.validate import validate_records
from .pipeline import run_pipeline
from .registry import all_adapters
from .schema import COLUMNS

APP_NAME = "occurrence-parser"
APP_VERSION = "2.0.0"

#: Vercel caps request bodies at 4.5 MB; stay below it.
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_TEXT_CHARS = 3_000_000
MAX_RECORDS = 20_000

CORS_HEADERS: dict[str, str] = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
}


class ApiError(ValueError):
    """A client error with an HTTP status code."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------- helpers
def _require_text(payload: dict, key: str = "markdown") -> str:
    value = payload.get(key)
    if not isinstance(value, str):
        raise ApiError(f"Field '{key}' harus berupa teks.")
    if not value.strip():
        raise ApiError(f"Field '{key}' kosong.")
    if len(value) > MAX_TEXT_CHARS:
        raise ApiError(
            f"Teks terlalu panjang ({len(value):,} karakter; maks "
            f"{MAX_TEXT_CHARS:,}). Pecah paper menjadi beberapa bagian."
        )
    return value


def _stats(records: list[dict[str, str]]) -> dict[str, Any]:
    counter: Counter[str] = Counter()
    flagged = 0
    for record in records:
        flags = split_flags(record.get("qc_flags", ""))
        if flags:
            flagged += 1
        counter.update(flags)
    return {
        "rows": len(records),
        "flagged": flagged,
        "flags": [{"flag": flag, "count": count} for flag, count in counter.most_common()],
    }


def _adapter_info() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for adapter in all_adapters():
        if adapter.fallback:
            continue
        items.append(
            {
                "id": adapter.adapter_id,
                "name": adapter.display_name,
                "description": adapter.description,
                "variants": [
                    {"id": variant.id, "label": variant.label, "description": variant.description}
                    for variant in adapter.variants
                ],
            }
        )
    manual = next((a for a in all_adapters() if a.adapter_id == "manual"), None)
    if manual is not None:
        items.append(
            {
                "id": manual.adapter_id,
                "name": manual.display_name,
                "description": manual.description,
                "variants": [],
            }
        )
    return items


def _baselines() -> dict[str, Any]:
    path = PROJECT_ROOT / "tests" / "baselines.json"
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------- endpoints
def health_payload() -> dict[str, Any]:
    return {
        "ok": True,
        "app": APP_NAME,
        "version": APP_VERSION,
        "python": platform.python_version(),
        "columns": list(COLUMNS),
        "adapters": _adapter_info(),
        "llm": {
            "provider": "gemini",
            "default_model": GEMINI_MODEL,
            "prompt_version": PROMPT_VERSION,
            "max_chars": LLM_MAX_CHARS,
        },
        "baselines": _baselines(),
    }


def parse_payload(payload: dict) -> dict[str, Any]:
    """Run the deterministic pipeline.  Never calls Gemini."""
    markdown = _require_text(payload)
    source_name = str(payload.get("source_name") or "paper.md")[:200]
    adapter_id = str(payload.get("adapter") or "auto")
    variant = payload.get("variant")
    if variant is not None:
        variant = str(variant) or None
    use_cleaner = payload.get("clean", True)
    if not isinstance(use_cleaner, bool):
        use_cleaner = True

    started = time.perf_counter()
    result = run_pipeline(
        markdown,
        source_name=source_name,
        adapter_id=adapter_id,
        variant=variant,
        use_cleaner=use_cleaner,
    )
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    adapter_names = {item["id"]: item["name"] for item in _adapter_info()}
    detection = [
        {
            "id": item_id,
            "score": round(score, 4),
            "name": adapter_names.get(item_id, item_id),
        }
        for item_id, score in result.detection
    ]

    return {
        "ok": True,
        "source_name": source_name,
        "adapter_id": result.adapter_id,
        "adapter_name": result.adapter_name,
        "variant": result.variant,
        "columns": list(COLUMNS),
        "rows": result.records,
        "warnings": result.warnings,
        "detection": detection,
        "stats": _stats(result.records),
        "elapsed_ms": elapsed_ms,
        "chars": len(markdown),
    }


def chunks_payload(payload: dict) -> dict[str, Any]:
    """Split text the same way the CLI does, for browser-side Gemini calls."""
    markdown = _require_text(payload)
    try:
        max_chars = int(payload.get("max_chars") or LLM_MAX_CHARS)
    except (TypeError, ValueError):
        max_chars = LLM_MAX_CHARS
    max_chars = max(2000, min(max_chars, 60_000))

    chunks = build_chunks(markdown, max_chars)
    return {
        "ok": True,
        "count": len(chunks),
        "chars": sum(len(chunk) for chunk in chunks),
        "max_chars": max_chars,
        "chunks": chunks,
    }


def validate_payload(payload: dict) -> dict[str, Any]:
    """Validate, flag, de-duplicate and identify raw LLM rows."""
    raw = payload.get("records")
    if not isinstance(raw, list):
        raise ApiError("Field 'records' harus berupa array.")
    if len(raw) > MAX_RECORDS:
        raise ApiError(f"Terlalu banyak baris (maks {MAX_RECORDS:,}).")

    prefix = str(payload.get("prefix") or "LLM")[:12].strip() or "LLM"

    validation = validate_records(raw)
    records, duplicates = finalize(validation.records, prefix=prefix)

    return {
        "ok": True,
        "rows": records,
        "columns": list(COLUMNS),
        "dropped": validation.dropped,
        "duplicates": duplicates,
        "issues": list(dict.fromkeys(validation.issues)),
        "stats": _stats(records),
    }


_DISPATCH = {
    "parse": parse_payload,
    "chunks": chunks_payload,
    "validate": validate_payload,
}


def dispatch(endpoint: str, payload: dict) -> dict[str, Any]:
    if endpoint == "health":
        return health_payload()
    handler = _DISPATCH.get(endpoint)
    if handler is None:
        raise ApiError(f"Endpoint tidak dikenal: {endpoint}", status=404)
    return handler(payload)


# ----------------------------------------------------------------- http server
class ApiHandler(BaseHTTPRequestHandler):
    """Base class for ``api/*.py``.  Subclasses set :attr:`endpoint`."""

    endpoint = ""
    server_version = f"{APP_NAME}/{APP_VERSION}"
    protocol_version = "HTTP/1.1"

    # Vercel logs every line otherwise, including paths with query strings.
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    # ------------------------------------------------------------------ verbs
    def do_OPTIONS(self) -> None:  # noqa: N802 - http.server naming
        self._send(204, b"", "text/plain; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        if self.endpoint != "health":
            self._send_json(405, {"ok": False, "error": "Gunakan POST."})
            return
        self._send_json(200, health_payload())

    def do_POST(self) -> None:  # noqa: N802
        try:
            payload = self._read_json()
            body = dispatch(self.endpoint, payload)
        except ApiError as exc:
            self._send_json(exc.status, {"ok": False, "error": str(exc)})
        except json.JSONDecodeError as exc:
            self._send_json(400, {"ok": False, "error": f"JSON tidak valid: {exc.msg}"})
        except Exception as exc:  # noqa: BLE001 - always answer with JSON
            self._send_json(
                500,
                {
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"[:500],
                },
            )
        else:
            self._send_json(200, body)

    # ----------------------------------------------------------------- helpers
    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise ApiError("Header Content-Length tidak valid.") from exc
        if length > MAX_BODY_BYTES:
            raise ApiError("Body terlalu besar (maks 8 MB).", status=413)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            raise ApiError("Body kosong; kirim JSON.")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise ApiError("Body harus UTF-8.") from exc
        if not isinstance(payload, dict):
            raise ApiError("Body harus berupa objek JSON.")
        return payload

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in CORS_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(body)


def safe_static_path(root: Path, url_path: str) -> Path | None:
    """Resolve a URL path under ``root``, refusing traversal attempts."""
    decoded = urllib.parse.unquote(url_path.split("?", 1)[0])
    if decoded in ("", "/"):
        decoded = "/index.html"
    candidate = (root / decoded.lstrip("/")).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        return None
    return candidate


__all__ = [
    "ApiError",
    "ApiHandler",
    "CORS_HEADERS",
    "dispatch",
    "health_payload",
    "parse_payload",
    "chunks_payload",
    "validate_payload",
    "safe_static_path",
]
