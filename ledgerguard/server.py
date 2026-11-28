"""Serve the isolated local demo and its JSON API over loopback."""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from .demo import SAMPLE_CSV, sample_statement, seed
from .ledger import Capture, CaptureConflict, Ledger
from .reconcile import parse_statement, reconcile


STATIC = Path(__file__).with_name("static")
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
MAX_BODY = 192 * 1024


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(8)
        super().setup()

    def log_message(self, format, *args):
        logging.info(format, *args)

    def reply(self, code, body, content_type):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def json_reply(self, code, value):
        self.reply(code, json.dumps(value).encode(), "application/json; charset=utf-8")

    def allowed_host(self):
        host = self.headers.get("Host", "").split(":", 1)[0].lower()
        if host in {"127.0.0.1", "localhost"}:
            return True
        self.json_reply(HTTPStatus.FORBIDDEN, {"error": "Open this app through localhost or 127.0.0.1."})
        return False

    def do_GET(self):
        if not self.allowed_host():
            return
        if self.path in FILES:
            filename, content_type = FILES[self.path]
            self.reply(HTTPStatus.OK, (STATIC / filename).read_bytes(), content_type)
        elif self.path == "/health":
            self.json_reply(HTTPStatus.OK, {"status": "ok"})
        elif self.path == "/api/sample.csv":
            self.reply(HTTPStatus.OK, SAMPLE_CSV.encode(), "text/csv; charset=utf-8")
        elif self.path == "/api/workspace":
            self.json_reply(HTTPStatus.OK, reconcile(self.server.ledger.captures(), sample_statement()))
        else:
            self.json_reply(HTTPStatus.NOT_FOUND, {"error": "This route does not exist."})

    def do_POST(self):
        if not self.allowed_host():
            return
        if self.path not in {"/api/capture", "/api/reconcile"}:
            self.json_reply(HTTPStatus.NOT_FOUND, {"error": "This route does not exist."})
            return
        if self.headers.get_content_type() != "application/json":
            self.json_reply(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Send an application/json request."})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if not 0 < length <= MAX_BODY:
            self.json_reply(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Send a nonempty request of up to 192 KiB."})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if self.path == "/api/capture":
                result = self.server.ledger.capture(Capture.parse(payload))
                code = HTTPStatus.CREATED if result["status"] == "posted" else HTTPStatus.OK
            else:
                if not isinstance(payload, dict) or set(payload) != {"csv"}:
                    raise ValueError("Send the settlement CSV.")
                statement = parse_statement(payload["csv"])
                result = reconcile(self.server.ledger.captures(), statement)
                code = HTTPStatus.OK
        except CaptureConflict as exc:
            self.json_reply(HTTPStatus.CONFLICT, {"error": str(exc)})
        except (ValueError, RecursionError) as exc:
            self.json_reply(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except sqlite3.OperationalError:
            self.json_reply(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "The local ledger is unavailable. Try the same retry key again."})
        else:
            self.json_reply(code, result)


def serve(port):
    with TemporaryDirectory(prefix="ledgerguard-demo-") as folder:
        ledger = Ledger(Path(folder) / "demo.sqlite3")
        seed(ledger)
        with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
            server.ledger = ledger
            print(f"LedgerGuard running at http://127.0.0.1:{server.server_port}", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
