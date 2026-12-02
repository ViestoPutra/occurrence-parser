"""Orchestrate the optional Gemini parsing pass.

This is called only when the deterministic pipeline produced zero rows (or when
the caller explicitly asks for AI-only mode).  It performs four steps:

1. split the Markdown into treatment-sized chunks;
2. ask Gemini for a JSON array per chunk (with a local cache);
3. validate every row deterministically;
4. de-duplicate and assign stable ``LLM-####`` identifiers.

Any failure is reported as a warning.  The caller never receives an exception.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    LLM_CACHE_DIR,
    LLM_ENABLED,
    LLM_MAX_CHARS,
    LLM_TEMPERATURE,
    LLM_TIMEOUT_SECONDS,
)
from . import cache
from .chunker import build_chunks
from .gemini import GeminiClient, GeminiError
from .postprocess import finalize
from .prompt import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    build_prompt,
    build_repair_prompt,
    response_schema,
)
from .validate import validate_records

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


@dataclass
class LLMResult:
    records: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    model: str | None = None
    chunks: int = 0
    cached_chunks: int = 0
    used: bool = False


def run_llm_fallback(
    markdown: str,
    *,
    client: GeminiClient | None = None,
    api_key: str | None = None,
    model: str | None = None,
    cache_dir: Path | None = None,
    max_chars: int | None = None,
    enabled: bool | None = None,
    source_name: str = "paper.md",
) -> LLMResult:
    """Try to extract records with Gemini.  Never raises."""
    active = LLM_ENABLED if enabled is None else enabled
    if not active:
        return LLMResult(
            warnings=[
                "LLM fallback nonaktif. Aktifkan opsi AI di pengaturan untuk "
                "memakai Gemini."
            ]
        )

    key = (api_key or GEMINI_API_KEY or "").strip()
    if not key and client is None:
        return LLMResult(
            warnings=[
                "API key Gemini belum diisi. Ambil key gratis di "
                "https://aistudio.google.com/apikey lalu tempel di pengaturan."
            ],
            used=True,
        )

    chunks = build_chunks(markdown, max_chars or LLM_MAX_CHARS)
    if not chunks:
        return LLMResult(
            warnings=["LLM fallback tidak dijalankan: teks kosong."],
            used=True,
        )

    result = LLMResult(chunks=len(chunks), used=True)
    client = client or GeminiClient(api_key=key, timeout=LLM_TIMEOUT_SECONDS)
    result.model = (model or GEMINI_MODEL or "").strip() or None
    if result.model is None:
        result.warnings.append("Model Gemini belum dipilih.")
        return result

    raw_records: list[dict] = []
    failed_chunks = 0

    for index, chunk in enumerate(chunks, start=1):
        cache_key = cache.cache_key(result.model, PROMPT_VERSION, chunk)

        cached = cache.load(cache_dir, cache_key)
        if cached is not None:
            result.cached_chunks += 1
            raw_records.extend(cached)
            continue

        try:
            answer = client.generate(
                build_prompt(chunk, source_name),
                model=result.model,
                system_instruction=SYSTEM_PROMPT,
                temperature=LLM_TEMPERATURE,
                response_schema=response_schema(),
            )
        except GeminiError as exc:
            failed_chunks += 1
            result.warnings.append(f"Chunk {index}/{len(chunks)} gagal: {exc}")
            cache.append_audit(
                cache_dir,
                {
                    "source": source_name,
                    "model": result.model,
                    "chunk": index,
                    "chunk_chars": len(chunk),
                    "error": str(exc),
                },
            )
            continue

        parsed = _parse_json_array(answer)
        if parsed is None:
            # One repair attempt: many models wrap JSON in prose or fences.
            try:
                repaired = client.generate(
                    build_repair_prompt(answer),
                    model=result.model,
                    system_instruction=SYSTEM_PROMPT,
                    temperature=0,
                    response_schema=response_schema(),
                )
            except GeminiError as exc:
                failed_chunks += 1
                result.warnings.append(
                    f"Chunk {index}/{len(chunks)} menghasilkan JSON tidak valid "
                    f"dan gagal diperbaiki: {exc}"
                )
                continue
            parsed = _parse_json_array(repaired)

        if parsed is None:
            failed_chunks += 1
            result.warnings.append(
                f"Chunk {index}/{len(chunks)} tidak berisi JSON yang bisa dibaca."
            )
            continue

        cache.save(cache_dir, cache_key, parsed)
        cache.append_audit(
            cache_dir,
            {
                "source": source_name,
                "model": result.model,
                "chunk": index,
                "chunk_chars": len(chunk),
                "records": len(parsed),
                "prompt_version": PROMPT_VERSION,
            },
        )
        raw_records.extend(parsed)

    validation = validate_records(raw_records)
    result.records, duplicates = finalize(validation.records)

    if validation.dropped:
        result.warnings.append(
            f"{validation.dropped} baris LLM dibuang karena scientificName "
            "bukan nama binomial."
        )
    if duplicates:
        result.warnings.append(f"{duplicates} baris LLM duplikat digabung.")
    for issue in _unique(validation.issues):
        result.warnings.append(issue)

    if result.records:
        result.warnings.append(
            f"Gemini ({result.model}) menghasilkan {len(result.records)} baris "
            f"dari {len(chunks)} chunk ({result.cached_chunks} dari cache). "
            "Semua baris ber-flag llm_unverified dan wajib direview."
        )
    elif failed_chunks < len(chunks):
        result.warnings.append(
            "Model tidak mengembalikan baris occurrence. Ini bisa benar untuk "
            "paper data/checklist yang tidak memuat record tingkat spesimen."
        )

    return result


def _parse_json_array(text: str) -> list[dict] | None:
    """Extract a JSON array from a possibly chatty model answer."""
    if not isinstance(text, str):
        return None

    raw = _CODE_FENCE_RE.sub("", text.strip()).strip()
    candidates = [raw]

    start = raw.find("[")
    end = raw.rfind("]")
    if start != -1 and end > start:
        candidates.append(raw[start : end + 1])

    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        candidates.append("[" + raw[start : end + 1] + "]")

    for candidate in candidates:
        try:
            payload = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(payload, dict):
            for key in ("records", "occurrences", "data", "results"):
                value = payload.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
            return [payload]
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
    return None


def _unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        output.append(value)
    return output


__all__ = ["LLMResult", "run_llm_fallback"]
