"""Local web server for the lineage map. Standard library only.

  python -m lineage.server
"""
from __future__ import annotations

import argparse
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import views
from .views import BadRequest

HERE = Path(__file__).resolve().parent
STATIC, RESULTS = HERE / "static", HERE.parent / "results"
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript"}
LONGEST_QUERY = 5000  # characters
one_at_a_time = threading.Lock()  # a build uses a whole core, so requests take turns


def evidence() -> dict:
    """The few saved results that the page quotes."""
    accuracy, running, public, cause = (json.loads((RESULTS / f"{name}.json").read_text())
                                        for name in ("accuracy", "running", "public_queries", "rootcause"))
    return {
        "labelled": accuracy["queries"], "scores": accuracy["scores"], "checked": running["checked"],
        "missed": running["queries_with_a_missed_dependency"],
        "public": {suite: {key: found[key] for key in ("queries", "supported")}
                   | {"missed": len(found["queries_with_a_missed_dependency"])}
                   for suite, found in public["summary"].items()},
        "cause": {condition: {method: methods[method]["first"] for method in ("ranking", "nearest", "furthest")}
                  for condition, methods in cause["accuracy"].items()},
        "cases": cause["cases_with_an_alert"],
    }


ROUTES = {
    "/api/warehouse": lambda ask: views.warehouse(),
    "/api/trace": lambda ask: views.trace(ask("table"), ask("column")),
    "/api/break": lambda ask: views.break_source(ask("table"), ask("kind"), ask("column")),
    "/api/analyse": lambda ask: views.analyse_text(ask("sql")),
    "/api/evidence": lambda ask: evidence(),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path in ROUTES:
            query = parse_qs(url.query)
            try:
                if len(query.get("sql", [""])[0]) > LONGEST_QUERY:
                    raise BadRequest(f"The query is longer than {LONGEST_QUERY} characters.")
                with one_at_a_time:
                    self.reply_json(200, ROUTES[url.path](lambda name: query.get(name, [""])[0]))
            except BadRequest as problem:
                self.reply_json(400, {"error": str(problem)})
            return
        file = STATIC / (url.path.lstrip("/") or "index.html")
        if file.parent != STATIC or file.suffix not in TYPES or not file.is_file():
            self.reply_json(404, {"error": "Not found."})
            return
        self.reply(200, TYPES[file.suffix], file.read_bytes())

    def reply_json(self, status: int, body: dict) -> None:
        self.reply(status, "application/json", json.dumps(body).encode())

    def reply(self, status: int, kind: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


def start(port: int = 0) -> ThreadingHTTPServer:
    """Port 0 picks a free one. The socket is already listening when this returns."""
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Open the lineage map in your browser.")
    parser.add_argument("--port", type=int, default=0, help="default: any free port")
    parser.add_argument("--no-open", action="store_true", help="do not open a browser")
    args = parser.parse_args()
    server = start(args.port)
    link = f"http://127.0.0.1:{server.server_port}/"
    print(f"Data Lineage is running at {link}  (Ctrl+C to stop)", flush=True)
    if not args.no_open:
        webbrowser.open(link)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
