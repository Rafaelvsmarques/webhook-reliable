"""Loopback-only web service and dashboard."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

from .core import Ledger, LabError, sign, DEMO_SECRET, MAX_BODY, ID_PATTERN

STATIC = Path(__file__).parent / "static"


class LabServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, ledger):
        if address[0] != "127.0.0.1":
            raise ValueError("This lab only binds to loopback.")
        self.ledger = ledger
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "WebhookLab/0.1"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *_args):
        pass

    def _send(self, status, body, mime):
        try:
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass

    def _json(self, status, payload):
        self._send(status, json.dumps(payload).encode(), "application/json; charset=utf-8")

    def _host(self):
        if self.headers.get("Host") not in {f"localhost:{self.server.server_port}", f"127.0.0.1:{self.server.server_port}"}:
            raise LabError(400, "Invalid Host header.")
        origin = self.headers.get("Origin")
        if origin and origin != "http://" + self.headers["Host"]:
            raise LabError(403, "Cross-origin requests are not enabled.")

    def _body(self):
        if self.headers.get_content_type() != "application/json":
            raise LabError(415, "Expected application/json.")
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 1 <= size <= MAX_BODY:
            raise LabError(413, "Invalid body size.")
        try:
            body = self.rfile.read(size)
        except TimeoutError:
            raise LabError(408, "Request body timed out.")
        if len(body) != size:
            raise LabError(400, "Incomplete request body.")
        return body

    def do_GET(self):
        try:
            self._host()
            path = self.path.split("?", 1)[0]
            assets = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                      "/app.css": ("app.css", "text/css")}
            if path in assets:
                filename, mime = assets[path]
                self._send(200, (STATIC / filename).read_bytes(), mime + "; charset=utf-8")
            elif path == "/health":
                self._json(200, {"status": "ok"})
            elif path == "/api/metrics":
                self._json(200, self.server.ledger.metrics())
            elif path == "/api/events":
                self._json(200, self.server.ledger.list_events())
            elif path.startswith("/api/events/") and ID_PATTERN.fullmatch(path.removeprefix("/api/events/")):
                self._json(200, self.server.ledger.trace(path.removeprefix("/api/events/")))
            else:
                raise LabError(404, "Unknown route.")
        except LabError as exc:
            self._json(exc.status, {"error": str(exc)})
        except sqlite3.Error:
            self._json(503, {"error": "Local database unavailable."})

    def do_POST(self):
        try:
            self._host()
            ledger = self.server.ledger
            body = self._body()
            if self.path == "/webhooks":
                status, report = ledger.intake(self.headers.get("X-Webhook-Id"),
                                              self.headers.get("X-Webhook-Timestamp"),
                                              self.headers.get("X-Webhook-Signature"), body)
                self._json(status, report)
            elif self.path == "/api/demo":
                # O painel local assina no servidor um evento fictício de esquema restrito.
                try:
                    event = json.loads(body)
                except (ValueError, RecursionError):
                    raise LabError(400, "Invalid JSON.")
                if not isinstance(event, dict) or set(event) != {"event_type", "mode"}:
                    raise LabError(400, "Expected event_type and mode.")
                event_id = uuid.uuid4().hex
                timestamp = str(int(ledger.clock()))
                signed_body = json.dumps({**event, "ref": "demo-" + event_id[:10]}, ensure_ascii=True).encode()
                status, result = ledger.intake(event_id, timestamp, sign(ledger.secret, event_id, timestamp, signed_body), signed_body)
                self._json(status, result)
            elif self.path == "/api/process":
                try:
                    payload = json.loads(body)
                except (ValueError, RecursionError):
                    raise LabError(400, "Expected an empty JSON object.")
                if payload != {}:
                    raise LabError(400, "Expected an empty JSON object.")
                self._json(200, {"results": ledger.process_due()})
            else:
                raise LabError(404, "Unknown route.")
        except LabError as exc:
            self._json(exc.status, {"error": str(exc)})
        except sqlite3.Error:
            self._json(503, {"error": "Local database unavailable."})


def main():
    parser = argparse.ArgumentParser(description="Local synthetic webhook reliability lab")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--db", default="webhook-lab.db")
    args = parser.parse_args()
    secret = os.environ.get("WEBHOOK_LAB_SECRET", DEMO_SECRET).encode()
    ledger = Ledger(args.db, secret)
    with LabServer(("127.0.0.1", args.port), ledger) as server:
        print(f"Webhook Reliable: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
