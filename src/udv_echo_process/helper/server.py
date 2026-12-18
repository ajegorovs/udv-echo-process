"""Localhost-only HTTP server serving the helper UI and JSON API."""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from pydantic import ValidationError

from udv_echo_process.helper.backend import HelperRefusal
from udv_echo_process.helper.service import HelperService
from udv_echo_process.helper.store import PresetStoreError

MAX_BODY_BYTES = 512 * 1024
DEFAULT_INDEX = Path(__file__).resolve().parent / "static" / "index.html"


class HelperHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        service: HelperService,
        index_path: Path = DEFAULT_INDEX,
        quiet: bool = False,
    ) -> None:
        self.service = service
        self.index_path = Path(index_path)
        self.quiet = quiet
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server: HelperHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: object) -> None:
        if not self.server.quiet:
            message = format % args
            sys.stderr.write(f"{self.address_string()} - {message}\n")

    def _json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, code: str, detail: str | None = None) -> None:
        payload = {"ok": False, "error": code}
        if detail and detail != code:
            payload["detail"] = detail
        self._json(status, payload)

    def _require_loopback_host(self) -> None:
        host_header = self.headers.get("Host")
        if not host_header:
            raise HelperRefusal("host_missing", "Host header is required.")
        parsed = urlparse("//" + host_header)
        if parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise HelperRefusal("host_not_loopback", "Host must be a loopback address.")

    def _require_post_origin(self) -> None:
        self._require_loopback_host()
        content_type = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise HelperRefusal(
                "unsupported_media_type", "Content-Type must be application/json."
            )
        origin = self.headers.get("Origin")
        if origin is None:
            return
        parsed_origin = urlparse(origin)
        host = self.headers.get("Host")
        if (
            parsed_origin.scheme not in ("http", "https")
            or parsed_origin.hostname not in ("127.0.0.1", "localhost", "::1")
            or not host
            or parsed_origin.netloc.lower() != host.lower()
        ):
            raise HelperRefusal(
                "origin_not_allowed", "Origin must match the loopback helper origin."
            )

    def _read_raw_body(self) -> bytes:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise HelperRefusal("content_length_missing", "Content-Length is required.")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise HelperRefusal("content_length_invalid", "Invalid Content-Length.") from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise HelperRefusal("request_too_large", "Request body is too large.")
        return self.rfile.read(length)

    def _parse_json_body(self, raw: bytes) -> dict:
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HelperRefusal("json_invalid", f"Request body is not JSON: {exc}") from exc
        if not isinstance(body, dict):
            raise HelperRefusal("json_object_required", "Request body must be a JSON object.")
        return body

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        try:
            self._require_loopback_host()
            if path in ("/", "/index.html"):
                data = self.server.index_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            elif path == "/api/state":
                self._json(200, self.server.service.state())
            elif path == "/api/health":
                self._json(200, {"ok": True})
            else:
                self._error(404, "not_found", f"No route for {path}.")
        except HelperRefusal as exc:
            self._error(403, exc.code, exc.detail)
        except Exception as exc:  # noqa: BLE001 - local API boundary
            self._error(500, "internal_error", f"{type(exc).__name__}: {exc}")

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        service = self.server.service
        routes = {
            "/api/apply": service.apply,
            "/api/read": service.read_configuration,
            "/api/presets/save": service.save_preset,
            "/api/presets/load": service.load_preset,
            "/api/run": service.run,
        }
        handler = routes.get(path)
        if handler is None:
            self._error(404, "not_found", f"No route for {path}.")
            return
        try:
            raw = self._read_raw_body()
            self._require_post_origin()
            body = self._parse_json_body(raw)
            self._json(200, handler(body))
        except HelperRefusal as exc:
            status = 415 if exc.code == "unsupported_media_type" else (403 if exc.code in ("host_missing", "host_not_loopback", "origin_not_allowed") else 400)
            self._error(status, exc.code, exc.detail)
        except PresetStoreError as exc:
            status = 404 if exc.code == "preset_not_found" else 400
            self._error(status, exc.code, exc.detail)
        except ValidationError as exc:
            self._error(400, "validation_error", str(exc))
        except ValueError as exc:
            self._error(400, "invalid_request", str(exc))
        except Exception as exc:  # noqa: BLE001 - local API boundary
            self._error(500, "internal_error", f"{type(exc).__name__}: {exc}")


def create_server(
    service: HelperService,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    index_path: Path = DEFAULT_INDEX,
    quiet: bool = False,
) -> HelperHTTPServer:
    """Bind the local helper server; tests pass ``port=0`` for an ephemeral port."""
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("The helper API is localhost-only; refusing a non-loopback host.")
    return HelperHTTPServer((host, port), service, index_path=index_path, quiet=quiet)
