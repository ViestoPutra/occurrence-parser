"""Google AI Studio (Gemini) client built on the standard library.

Only two endpoints are used:

* ``GET  {base_url}/models``                          -> available model IDs;
* ``POST {base_url}/models/{model}:generateContent``  -> structured JSON.

The API key is passed as a query parameter, exactly like Google's own REST
examples.  It is never echoed in an error message, log line or warning, because
the web app forwards user-owned keys.

``urllib`` is used instead of ``requests`` so the Vercel functions ship with
zero third-party dependencies.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from ..config import GEMINI_API_KEY, GEMINI_BASE_URL, GEMINI_MODEL, LLM_TIMEOUT_SECONDS


class GeminiError(RuntimeError):
    """Raised when Gemini is unreachable or returns an unusable answer."""


@dataclass(frozen=True)
class GeminiModel:
    """One entry of ``GET /models`` with the ``models/`` prefix stripped."""

    id: str
    display_name: str = ""
    description: str = ""
    input_token_limit: int | None = None
    output_token_limit: int | None = None
    methods: tuple[str, ...] = ()

    @property
    def supports_generate(self) -> bool:
        return not self.methods or "generateContent" in self.methods


def _error_message(exc: urllib.error.HTTPError) -> str:
    """Extract Google's error message without ever exposing the URL/key."""
    try:
        payload = json.loads(exc.read().decode("utf-8", errors="replace"))
    except Exception:  # noqa: BLE001 - the body may be HTML or empty
        return f"HTTP {exc.code}"
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            message = str(error.get("message", "")).strip()
            if message:
                return message[:400]
    return f"HTTP {exc.code}"


def _open_json(request: urllib.request.Request, timeout: int) -> dict:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = _error_message(exc)
        hint = ""
        if exc.code in (400, 403):
            hint = " Periksa apakah API key valid dan Gemini API sudah aktif."
        elif exc.code == 429:
            hint = " Kuota gratis habis atau terlalu banyak permintaan; coba lagi nanti."
        elif exc.code == 404:
            hint = " Nama model mungkin tidak tersedia untuk key ini."
        raise GeminiError(
            f"Gemini menolak permintaan (HTTP {exc.code}): {detail}.{hint}".strip()
        ) from exc
    except urllib.error.URLError as exc:
        raise GeminiError(
            f"Tidak bisa menghubungi Gemini: {exc.reason}. Periksa koneksi internet."
        ) from exc
    except TimeoutError as exc:  # pragma: no cover - platform dependent
        raise GeminiError("Permintaan ke Gemini melewati batas waktu.") from exc

    try:
        payload = json.loads(raw)
    except ValueError as exc:
        raise GeminiError("Respons Gemini bukan JSON.") from exc
    if not isinstance(payload, dict):
        raise GeminiError("Bentuk respons Gemini tidak dikenal.")
    return payload


def _extract_text(payload: dict) -> str:
    """Pull the answer text out of a ``generateContent`` response."""
    prompt_feedback = payload.get("promptFeedback")
    if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
        raise GeminiError(
            "Gemini memblokir permintaan "
            f"({prompt_feedback['blockReason']}). Coba potongan teks lain."
        )

    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise GeminiError("Respons Gemini tidak memuat 'candidates'.")

    first = candidates[0]
    if not isinstance(first, dict):
        raise GeminiError("Isi 'candidates' tidak dikenal.")

    content = first.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    texts: list[str] = []
    for part in parts or []:
        if isinstance(part, dict) and isinstance(part.get("text"), str):
            texts.append(part["text"])

    if texts:
        return "".join(texts)

    reason = str(first.get("finishReason", "") or "").strip()
    if reason and reason != "STOP":
        raise GeminiError(
            f"Gemini berhenti tanpa jawaban (finishReason={reason}). "
            "Coba model lain atau potongan teks yang lebih kecil."
        )
    raise GeminiError("Respons Gemini tidak memuat teks jawaban.")


class GeminiClient:
    """Thin wrapper around the Generative Language REST API."""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = GEMINI_BASE_URL,
        timeout: int = LLM_TIMEOUT_SECONDS,
    ) -> None:
        self.api_key = (api_key or GEMINI_API_KEY or "").strip()
        self.base_url = (base_url or "").rstrip("/")
        self.timeout = timeout

    # ------------------------------------------------------------------ http
    def _url(self, path: str, params: dict[str, str] | None = None) -> str:
        if not self.base_url:
            raise GeminiError("Base URL Gemini kosong.")
        if not self.api_key:
            raise GeminiError(
                "API key Gemini belum diisi. Ambil key gratis di "
                "https://aistudio.google.com/apikey lalu tempel di pengaturan."
            )
        query = {"key": self.api_key}
        query.update(params or {})
        return f"{self.base_url}/{path.lstrip('/')}?{urllib.parse.urlencode(query)}"

    def list_models(self) -> list[GeminiModel]:
        request = urllib.request.Request(
            self._url("models", {"pageSize": "200"}),
            headers={"Accept": "application/json"},
        )
        payload = _open_json(request, min(self.timeout, 30))

        items = payload.get("models")
        if not isinstance(items, list):
            raise GeminiError("Respons /models Gemini tidak memuat daftar model.")

        models: list[GeminiModel] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            raw_name = str(item.get("name", "") or "")
            model_id = raw_name.rsplit("/", 1)[-1]
            if not model_id:
                continue
            methods = item.get("supportedGenerationMethods")
            models.append(
                GeminiModel(
                    id=model_id,
                    display_name=str(item.get("displayName", "") or ""),
                    description=str(item.get("description", "") or ""),
                    input_token_limit=item.get("inputTokenLimit"),
                    output_token_limit=item.get("outputTokenLimit"),
                    methods=tuple(str(method) for method in methods or ()),
                )
            )
        models.sort(key=lambda model: model.id)
        return [model for model in models if model.supports_generate]

    def generate(
        self,
        prompt: str,
        *,
        model: str | None = None,
        system_instruction: str | None = None,
        temperature: float = 0.0,
        response_schema: dict | None = None,
        max_output_tokens: int | None = None,
    ) -> str:
        """Return the raw answer text for one prompt."""
        chosen = (model or GEMINI_MODEL or "").strip()
        if not chosen:
            raise GeminiError("Model Gemini belum dipilih.")

        generation_config: dict[str, object] = {"temperature": temperature}
        if response_schema is not None:
            generation_config["responseMimeType"] = "application/json"
            generation_config["responseSchema"] = response_schema
        if max_output_tokens is not None:
            generation_config["maxOutputTokens"] = int(max_output_tokens)

        body: dict[str, object] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": generation_config,
        }
        if system_instruction:
            body["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        request = urllib.request.Request(
            self._url(f"models/{urllib.parse.quote(chosen, safe='')}:generateContent"),
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        payload = _open_json(request, self.timeout)
        return _extract_text(payload)


__all__ = ["GeminiClient", "GeminiError", "GeminiModel"]
