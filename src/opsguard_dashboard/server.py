"""Loopback-only, read-only HTTP server with an explicit file allowlist."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

from .catalog import ReportCatalog

ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


def make_server(catalog: ReportCatalog, port: int = 8765) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return  # Do not log paths or user data.

        def send(
            self, status: int, body: bytes, content_type: str, download: str | None = None
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; "
                "style-src 'self'; connect-src 'self'; img-src 'self' data:; "
                "object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            )
            if download:
                self.send_header("Content-Disposition", f'attachment; filename="{download}"')
            self.end_headers()
            self.wfile.write(body)

        def json(self, status: int, data: object, download: str | None = None) -> None:
            self.send(
                status,
                json.dumps(data, allow_nan=False).encode(),
                "application/json; charset=utf-8",
                download,
            )

        def do_GET(self) -> None:
            expected = {
                f"127.0.0.1:{self.server.server_port}",
                f"localhost:{self.server.server_port}",
            }
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            if host not in expected or (origin and origin != f"http://{host}"):
                self.json(403, {"error": "This dashboard accepts same-origin local requests only."})
                return
            path = urlsplit(self.path).path
            if path in ASSETS:
                name, content_type = ASSETS[path]
                content = files("opsguard_dashboard").joinpath("static", name).read_bytes()
                self.send(200, content, content_type)
            elif path == "/api/catalog":
                self.json(200, catalog.refresh())
            else:
                parts = path.strip("/").split("/")
                if (
                    len(parts) in {3, 4}
                    and parts[0] == "api"
                    and parts[1] in {"runs", "comparisons"}
                ):
                    kind = "run" if parts[1] == "runs" else "comparison"
                    item = catalog.detail(parts[2], kind)
                    if item and (len(parts) == 3 or parts[3] == "download"):
                        self.json(
                            200,
                            item["report"] if len(parts) == 4 else item,
                            f"opsguard-{kind}-{parts[2]}.json" if len(parts) == 4 else None,
                        )
                        return
                self.json(404, {"error": "Report or resource not found."})

        def do_POST(self) -> None:
            self.json(405, {"error": "This dashboard is read-only."})

        do_PUT = do_POST
        do_DELETE = do_POST
        do_PATCH = do_POST

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument("--golden", type=Path, default=Path("data/golden/v1/questions.jsonl"))
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    try:
        server = make_server(ReportCatalog(args.reports, args.golden), args.port)
    except OSError:
        print("Could not start the local dashboard. Try another --port.")
        return 2
    print(f"OpsGuard dashboard: http://127.0.0.1:{args.port}", flush=True)
    print("Read-only saved reports. No model calls. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
