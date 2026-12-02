"""Tests for the stdlib Gemini client (no real network calls)."""

from __future__ import annotations

import io
import json
import urllib.error

import pytest

from occurrence_parser.llm import gemini
from occurrence_parser.llm.gemini import GeminiClient, GeminiError


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args) -> bool:
        return False


def test_generate_posts_structured_request(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    def fake_urlopen(request, timeout=0):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse(
            {
                "candidates": [
                    {
                        "content": {"parts": [{"text": "[{\"scientificName\": \"Aus bus\"}]"}]},
                        "finishReason": "STOP",
                    }
                ]
            }
        )

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)

    client = GeminiClient(api_key="SECRET-KEY", timeout=42)
    answer = client.generate(
        "extract",
        model="gemini-2.5-flash",
        system_instruction="rules",
        response_schema={"type": "ARRAY"},
    )

    assert answer == '[{"scientificName": "Aus bus"}]'
    assert "models/gemini-2.5-flash:generateContent" in captured["url"]
    assert "key=SECRET-KEY" in captured["url"]
    assert captured["timeout"] == 42
    body = captured["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "rules"
    assert body["contents"][0]["parts"][0]["text"] == "extract"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["responseSchema"] == {"type": "ARRAY"}


def test_list_models_filters_non_generative_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_urlopen(request, timeout=0):
        return FakeResponse(
            {
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "displayName": "Gemini 2.5 Flash",
                        "supportedGenerationMethods": ["generateContent"],
                    },
                    {
                        "name": "models/text-embedding-004",
                        "supportedGenerationMethods": ["embedContent"],
                    },
                ]
            }
        )

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)

    models = GeminiClient(api_key="SECRET").list_models()

    assert [model.id for model in models] == ["gemini-2.5-flash"]
    assert models[0].supports_generate is True


def test_blocked_prompt_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request, timeout=0):
        return FakeResponse({"promptFeedback": {"blockReason": "SAFETY"}})

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(GeminiError, match="SAFETY"):
        GeminiClient(api_key="SECRET").generate("x", model="gemini-2.5-flash")


def test_http_error_never_leaks_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request, timeout=0):
        raise urllib.error.HTTPError(
            url=request.full_url,
            code=400,
            msg="Bad Request",
            hdrs=None,
            fp=io.BytesIO(
                json.dumps({"error": {"message": "API key not valid"}}).encode("utf-8")
            ),
        )

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(GeminiError) as excinfo:
        GeminiClient(api_key="SECRET-KEY").generate("x", model="gemini-2.5-flash")

    message = str(excinfo.value)
    assert "API key not valid" in message
    assert "SECRET-KEY" not in message


def test_missing_key_raises_before_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request, timeout=0):  # pragma: no cover - must not run
        raise AssertionError("network should not be called without a key")

    monkeypatch.setattr(gemini.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(GeminiError, match="API key"):
        GeminiClient(api_key="").generate("x", model="gemini-2.5-flash")
