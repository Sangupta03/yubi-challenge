"""Local web desk: serves the report and values uploaded CSV files.

Uploads are written under fixed file names into a temporary folder that is deleted afterwards.
"""
from __future__ import annotations

import json
import secrets
import tempfile
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .data import load_market
from .engine import Engine
from .report import build

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
KEEP_RESULTS = 5
FILES = ("bonds", "trades", "curve")


def value_upload(payload: dict) -> str:
    """CSV texts in, report HTML out. Raises ValueError with a readable message."""
    if not isinstance(payload, dict) or not all(isinstance(payload.get(k), str) for k in FILES):
        raise ValueError("choose all three files: bonds.csv, trades.csv and curve.csv")
    level = float(payload.get("level", 0.90))
    with tempfile.TemporaryDirectory() as folder:
        for name in FILES:
            Path(folder, f"{name}.csv").write_text(payload[name], encoding="utf-8", newline="")
        market = load_market(folder)
        engine = Engine(market, level=level)
        engine.warm_up()
        return build(engine, level, "your uploaded data")[1]


class ReportHandler(SimpleHTTPRequestHandler):
    """The report is the front page; /api/value prices uploaded files."""

    def __init__(self, *args, results: dict, **kwargs):
        self.results = results
        super().__init__(*args, **kwargs)

    def _send(self, status: int, body: str, kind: str = "application/json") -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/ping":
            return self._send(200, '{"upload": true}')
        if path.startswith("/result/"):
            page = self.results.get(path.removeprefix("/result/"))
            if page is None:
                return self._send(404, '{"error": "result expired, upload again"}')
            return self._send(200, page, "text/html")
        if path == "/":
            self.path = "/report.html"
        return super().do_GET()

    def do_POST(self):
        if urlsplit(self.path).path != "/api/value":
            return self._send(404, '{"error": "not found"}')
        # other websites must not be able to post to this local server
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc != self.headers.get("Host"):
            return self._send(403, '{"error": "cross-site request refused"}')
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._send(415, '{"error": "expected JSON"}')
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._send(411, '{"error": "missing length"}')
        if not 0 < length <= MAX_UPLOAD_BYTES:
            self.close_connection = True
            return self._send(413, '{"error": "files are larger than 10 MB in total"}')
        try:
            page = value_upload(json.loads(self.rfile.read(length)))
        except (ValueError, KeyError, TypeError) as exc:
            return self._send(400, json.dumps({"error": str(exc)}))
        except Exception:  # never drop the connection on odd input
            self.log_error("upload failed")
            return self._send(400, '{"error": "could not read these files, check the CSV format"}')
        key = secrets.token_hex(8)
        self.results[key] = page
        while len(self.results) > KEEP_RESULTS:
            self.results.pop(next(iter(self.results)))
        return self._send(200, json.dumps({"url": f"/result/{key}"}))


def make_server(folder: str, host: str, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), partial(ReportHandler, directory=folder, results={}))


def serve_report(folder: str, host: str, port: int) -> int:
    """Serve until Ctrl+C and try to open the report in a browser."""
    with make_server(folder, host, port) as server:
        url = f"http://localhost:{server.server_port}"
        print(f"\nview the report at  {url}\npress Ctrl+C to stop", flush=True)
        webbrowser.open(url)   # does nothing where there is no browser, e.g. in Docker
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")
    return 0
