"""Offline renderer benchmark. Serve only the three fixture assets on loopback."""

import argparse
import datetime
import json
import os
import platform
import secrets
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SIZES = [500, 2000, 10000, 25000]
ENGINES = ["svg", "canvas2d", "webgl2", "cached"]
FILES = {
    "index.html": "text/html",
    "benchmark.js": "text/javascript",
    "renderers.js": "text/javascript",
}


def rss(pid):
    # Total resident set of this isolated browser process tree, shared pages included.
    rows = subprocess.check_output(["ps", "-axo", "pid=,ppid=,rss="], text=True)
    processes = [
        tuple(map(int, line.split())) for line in rows.splitlines() if line.strip()
    ]
    family = {pid}
    while True:
        known = len(family)
        family.update(i for i, parent, _ in processes if parent in family)
        if len(family) == known:
            return sum(mem for i, _, mem in processes if i in family)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--chrome",
        default=os.environ.get(
            "ARM_A_CHROMIUM",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ),
    )
    parser.add_argument("--headless", action="store_true")
    parser.add_argument(
        "--manual",
        action="store_true",
        help="Print a temporary local URL for a browser session",
    )
    parser.add_argument("--engines", choices=ENGINES, nargs="+", default=ENGINES)
    parser.add_argument("--sizes", type=int, choices=SIZES, nargs="+", default=SIZES)
    parser.add_argument("--timeout", type=int, default=480)
    args = parser.parse_args()
    prefix = "/" + secrets.token_hex(16) + "/"
    engines = args.engines
    scenarios = [
        (engine, size)
        for index, size in enumerate(args.sizes)
        for engine in engines[index % len(engines) :] + engines[: index % len(engines)]
    ]
    reports = []
    browser = None

    def path():
        if len(reports) == len(scenarios):
            return ""
        engine, size = scenarios[len(reports)]
        return f"{prefix}index.html?run=1&engine={engine}&size={size}"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, data, mime="text/plain"):
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            name = self.path.split("?")[0].removeprefix(prefix)
            if self.path.startswith(prefix) and name in FILES:
                self.reply((ROOT / name).read_bytes(), FILES[name])
            else:
                self.send_error(404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            if self.path != prefix + "report" or not 1 <= length <= 8192 or not path():
                self.send_error(400)
                return
            record = json.loads(self.rfile.read(length))
            if (record["engine"], record["size"]) != scenarios[len(reports)]:
                self.send_error(409)
                return
            if browser:
                record["browserRssKiB"] = rss(browser.pid)
            reports.append(record)
            print(
                record["engine"],
                record["size"],
                record.get("error", record.get("frameMs", {}).get("p95")),
                file=sys.stderr,
                flush=True,
            )
            self.reply(path().encode())

    with (
        HTTPServer(("127.0.0.1", 0), Handler) as server,
        tempfile.TemporaryDirectory() as temp,
    ):
        url = f"http://127.0.0.1:{server.server_port}" + path()
        server.timeout = 0.5
        if args.manual:
            print(url, flush=True)
        else:
            command = [
                args.chrome,
                "--user-data-dir=" + temp + "/profile",
                "--app=" + url,
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-sync",
                "--disable-default-apps",
                "--enable-precise-memory-info",
                "--window-size=1200,840",
            ]
            if args.headless:
                command.extend(["--headless=new", "--enable-unsafe-swiftshader", url])
            browser = subprocess.Popen(
                command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        deadline = time.monotonic() + args.timeout
        try:
            while path() and time.monotonic() < deadline:
                server.handle_request()
                if browser and browser.poll() is not None:
                    break
        finally:
            if browser and browser.poll() is None:
                browser.terminate()
                try:
                    browser.wait(6)
                except subprocess.TimeoutExpired:
                    browser.kill()
                    browser.wait()
        print(
            json.dumps(
                {
                    "schema": "atlas-renderer-lab-v1",
                    "os": platform.platform(),
                    "hostModel": subprocess.check_output(
                        ["sysctl", "-n", "hw.model"], text=True
                    ).strip()
                    if platform.system() == "Darwin"
                    else platform.machine(),
                    "completed": datetime.datetime.now(
                        datetime.timezone.utc
                    ).isoformat(),
                    "mode": "manual"
                    if args.manual
                    else "headless"
                    if args.headless
                    else "headed",
                    "reports": reports,
                },
                separators=(",", ":"),
            )
        )
        if path() or any("error" in row for row in reports):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
