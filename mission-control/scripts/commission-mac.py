"""Run from mission-control on macOS. Only the synthetic benchmark and renderer files are served."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import secrets
import sys
import subprocess
import time
from urllib.parse import urlsplit

assets = Path("src/hermes_mission_control/static")
files = {"/static/" + path.relative_to(assets).as_posix(): path
         for path in assets.rglob("*") if path.is_file() and not path.is_symlink()}
files["/commission.js"] = Path("scripts/commission-workspaces.js")


class Probe(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith(("/api/overview/events", "/commission.js", self.server.route)):
            print("probe", self.path.replace(self.server.route, "/benchmark"), flush=True)
        if self.path in ("/api/overview/events", "/api/overview/events?cursor=41"):
            resume = "?" in self.path
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for event in ([41, 42] if resume else [41]):
                self.wfile.write(f'id: {event}\nevent: overview.changed\ndata: {{"replay_available":true}}\n\n'.encode())
                self.wfile.flush()
            time.sleep(2 if resume else 0.25)
            return
        demo = self.path == self.server.route + "?demo=1"
        path = files.get(urlsplit(self.path).path)
        if self.path == self.server.route:
            path = Path("scripts/commission-atlas.html")
        if demo:
            path = assets / "index.html"
        if path is None:
            return self.send_error(404)
        body = path.read_bytes()
        if demo:
            body = body.replace(b"</body>", b'<script src="/commission.js"></script></body>')
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(str(path))[0])
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        print("report received", flush=True)
        if self.path != self.server.route:
            return self.send_error(404)
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size < 1024:
            return self.send_error(400)
        result = json.loads(self.rfile.read(size))
        self.send_response(204)
        self.end_headers()
        self.server.result = result


if __name__ == "__main__":
    browsers = sys.argv[1:] or ["Safari", "Google Chrome"]
    if set(browsers) - {"Safari", "Google Chrome"}:
        raise SystemExit("Expected Safari or Google Chrome")
    failed = []
    ThreadingHTTPServer.request_queue_size = 64
    for browser in browsers:
        with ThreadingHTTPServer(("127.0.0.1", 0), Probe) as server:
            server.timeout = 1
            server.route = "/" + secrets.token_hex(16)
            server.result = None
            subprocess.run(["open", "-a", browser, f"http://127.0.0.1:{server.server_port}{server.route}"], check=True)
            deadline = time.monotonic() + 60
            while server.result is None and time.monotonic() < deadline:
                server.handle_request()
            print(browser, server.result, flush=True)

            result = server.result or {}
            views = result.get("views", [])
            if not (
                not result.get("failure") and result.get("hidden") is False and result.get("fps", 0) >= 59.5
                and [row[0] for row in views] == ["tasks", "agents", "swarm", "command"]
                and all(row[2] for row in views)
                and result.get("fallback") == "Polling"
                and result.get("resumed") == "Stream connected"
                and result.get("events") == ["41", "42"]
            ):
                failed.append(browser)
    if failed:
        raise SystemExit("Commissioning failed for " + ", ".join(failed))
