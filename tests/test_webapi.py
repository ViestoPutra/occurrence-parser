"""Tests for the HTTP-facing helpers shared by Vercel and the dev server."""

from __future__ import annotations

import http.client
import importlib.util
import json
import threading
from http.server import ThreadingHTTPServer

import pytest

from occurrence_parser import webapi
from occurrence_parser.config import PROJECT_ROOT
from occurrence_parser.schema import COLUMNS

PROSZYNKI = PROJECT_ROOT / "pythonOnly" / "proszynki" / "paper.md"


def test_health_payload_describes_the_contract() -> None:
    payload = webapi.health_payload()

    assert payload["ok"] is True
    assert payload["columns"] == list(COLUMNS)
    assert payload["llm"]["provider"] == "gemini"
    ids = [adapter["id"] for adapter in payload["adapters"]]
    assert ids == ["hulcr", "pfeiffer", "proszynski", "generic", "manual"]
    assert payload["baselines"]["proszynski"]["rows"] == 61


def test_parse_payload_runs_the_deterministic_pipeline() -> None:
    markdown = PROSZYNKI.read_text(encoding="utf-8-sig")

    payload = webapi.parse_payload(
        {
            "markdown": markdown,
            "source_name": "proszynski.md",
            "adapter": "auto",
        }
    )

    assert payload["ok"] is True
    assert payload["adapter_id"] == "proszynski"
    assert len(payload["rows"]) == 61
    assert payload["stats"]["rows"] == 61
    assert set(payload["rows"][0]) == set(COLUMNS)


def test_parse_payload_rejects_empty_text() -> None:
    with pytest.raises(webapi.ApiError, match="kosong"):
        webapi.parse_payload({"markdown": "   "})


def test_chunks_payload_splits_and_clamps() -> None:
    markdown = PROSZYNKI.read_text(encoding="utf-8-sig")

    payload = webapi.chunks_payload({"markdown": markdown, "max_chars": 500})

    assert payload["ok"] is True
    assert payload["count"] == len(payload["chunks"])
    assert payload["count"] > 1
    # Clamped to the documented minimum of 2000 characters.
    assert payload["max_chars"] == 2000


def test_validate_payload_flags_deduplicates_and_assigns_ids() -> None:
    record = {
        "scientificName": "Aus bus Smith, 2020",
        "locality": "Bali",
        "decimalLatitude": "-8.5",
        "decimalLongitude": "115.2",
        "date": "12.iii.2010",
    }

    payload = webapi.validate_payload({"records": [record, dict(record)]})

    assert payload["ok"] is True
    assert payload["duplicates"] == 1
    assert len(payload["rows"]) == 1
    assert payload["rows"][0]["occurrenceID"] == "LLM-0001"
    assert "llm_unverified" in payload["rows"][0]["qc_flags"]


def test_validate_payload_requires_an_array() -> None:
    with pytest.raises(webapi.ApiError, match="array"):
        webapi.validate_payload({"records": "not a list"})


def test_dispatch_unknown_endpoint_is_404() -> None:
    with pytest.raises(webapi.ApiError) as excinfo:
        webapi.dispatch("nope", {})

    assert excinfo.value.status == 404


def test_safe_static_path_blocks_traversal() -> None:
    root = PROJECT_ROOT / "web"

    assert webapi.safe_static_path(root, "/") == (root / "index.html").resolve()
    assert webapi.safe_static_path(root, "/app.js") == (root / "app.js").resolve()
    assert webapi.safe_static_path(root, "/../README.md") is None
    assert webapi.safe_static_path(root, "/%2e%2e/README.md") is None


@pytest.mark.parametrize("name", ["health", "parse", "chunks", "validate"])
def test_vercel_entrypoints_expose_a_handler(name: str) -> None:
    path = PROJECT_ROOT / "api" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"vercel_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert issubclass(module.handler, webapi.ApiHandler)
    assert module.handler.endpoint == name


def test_http_handler_answers_with_json_and_cors() -> None:
    class Handler(webapi.ApiHandler):
        endpoint = "parse"

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection(
            "127.0.0.1", server.server_port, timeout=10
        )
        body = json.dumps(
            {
                "markdown": (
                    "## Aus bus Smith, 2020\n\n"
                    "Type: INDONESIA. Bali, Ubud, 12.iii.2010, "
                    "leg. A. Collector (MZB).\n"
                ),
                "adapter": "auto",
            }
        )
        connection.request(
            "POST",
            "/api/parse",
            body=body,
            headers={"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        payload = json.loads(response.read())

        assert response.status == 200
        assert response.getheader("Access-Control-Allow-Origin") == "*"
        assert payload["ok"] is True
        assert payload["columns"] == list(COLUMNS)

        connection.request("OPTIONS", "/api/parse")
        preflight = connection.getresponse()
        preflight.read()
        assert preflight.status == 204
        connection.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
