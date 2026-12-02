"""Local cache and audit log for LLM responses.

The cache key is ``sha256(model + prompt version + chunk)``.  Re-running the
same paper with the same model therefore costs nothing, which keeps the free
Gemini quota usable.  Every request is also appended to ``audit.jsonl`` so it
is possible to see what was sent, when, and how many rows came back.

The cache is a local development convenience.  On Vercel the filesystem is
read-only, so writes are skipped silently and the browser keeps its own
in-memory cache for the duration of a session.

Cache and log failures are swallowed: a read-only or full disk must never break
parsing.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from ..config import LLM_CACHE_DIR


def cache_key(model: str, prompt_version: str, chunk: str) -> str:
    digest = hashlib.sha256()
    digest.update(model.encode("utf-8", errors="replace"))
    digest.update(b"\x00")
    digest.update(prompt_version.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(chunk.encode("utf-8", errors="replace"))
    return digest.hexdigest()


def _path(cache_dir: Path | None, key: str) -> Path:
    return Path(cache_dir or LLM_CACHE_DIR) / f"{key}.json"


def load(cache_dir: Path | None, key: str) -> list[dict] | None:
    path = _path(cache_dir, key)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    records = payload.get("records") if isinstance(payload, dict) else None
    return records if isinstance(records, list) else None


def save(cache_dir: Path | None, key: str, records: list[dict]) -> None:
    path = _path(cache_dir, key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "records": records,
                    "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except OSError:
        return


def append_audit(cache_dir: Path | None, entry: dict) -> None:
    path = Path(cache_dir or LLM_CACHE_DIR) / "audit.jsonl"
    payload = dict(entry)
    payload.setdefault(
        "timestamp", datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except OSError:
        return


__all__ = ["append_audit", "cache_key", "load", "save"]
