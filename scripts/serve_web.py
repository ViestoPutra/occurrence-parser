"""Local development server: static web app + the same API as Vercel.

    python scripts/serve_web.py            # http://127.0.0.1:8000
    python scripts/serve_web.py --port 5000

No dependencies beyond the standard library.  The API handlers are the exact
objects ``api/*.py`` uses on Vercel, so local behaviour matches production.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"

sys.path.insert(0, str(ROOT))

from occurrence_parser import webapi  # noqa: E402


class DevHandler(SimpleHTTPRequestHandler):
    server_version = f"OccurrenceParserDev/{webapi.APP_VERSION}"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(WEB), **kwargs)

    # ------------------------------------------------------------------ verbs
    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(204, b"", "text/plain")

    def do_GET(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/"):
            endpoint = path.rstrip("/").rsplit("/", 1)[-1]
            if endpoint == "health":
                self._send_json(200, webapi.health_payload())
            else:
                self._send_json(405, {"ok": False, "error": "Gunakan POST."})
            return
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        if not path.startswith("/api/"):
            self._send_json(404, {"ok": False, "error": "Bukan endpoint API."})
            return

        endpoint = path.rstrip("/").rsplit("/", 1)[-1]
        try:
            payload = self._read_json()
            body = webapi.dispatch(endpoint, payload)
        except webapi.ApiError as exc:
            self._send_json(exc.status, {"ok": False, "error": str(exc)})
        except json.JSONDecodeError as exc:
            self._send_json(400, {"ok": False, "error": f"JSON tidak valid: {exc.msg}"})
        except Exception as exc:  # noqa: BLE001 - always answer with JSON
            self._send_json(500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        else:
            self._send_json(200, body)

    # --------------------------------------------------------------- helpers
    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise webapi.ApiError("Header Content-Length tidak valid.") from exc
        if length > webapi.MAX_BODY_BYTES:
            raise webapi.ApiError("Body terlalu besar (maks 8 MB).", status=413)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            raise webapi.ApiError("Body kosong; kirim JSON.")
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise webapi.ApiError("Body harus berupa objek JSON.")
        return payload

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in webapi.CORS_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        if self.path.startswith("/api/"):
            print(f"  api  {self.path} -> {args[1] if len(args) > 1 else ''}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve the occurrence parser web app.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if not (WEB / "index.html").exists():
        raise SystemExit(
            "web/index.html tidak ditemukan. Jalankan: python scripts/build_web.py"
        )

    server = ThreadingHTTPServer((args.host, args.port), DevHandler)
    url = f"http://{args.host}:{args.port}"
    print(f"Occurrence Parser siap di {url}")
    print("Tekan Ctrl+C untuk berhenti.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBerhenti.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
