"""Refresh subscription model inventory without issuing inference requests."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile


def models(request):
    request("initialize", {"clientInfo": {"name": "swarm_catalog", "version": "1"}})
    cursor = None
    entries = {}
    for _ in range(10):
        page = request("model/list", {"includeHidden": True, "limit": 100, "cursor": cursor})
        for row in page["data"]:
            key = row["id"]
            if not isinstance(key, str) or not key or len(key) > 128:
                raise ValueError("Invalid model id")
            entries[key] = {"hidden": row.get("hidden"), "default": row.get("isDefault")}
        cursor = page.get("nextCursor")
        if not cursor:
            if not entries:
                raise ValueError("Empty model list")
            return entries
    raise ValueError("Incomplete model catalog")


def refresh(binary, home, target, selected):
    with subprocess.Popen([binary, "app-server"], text=True, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={"CODEX_HOME": str(home), "HOME": os.environ["HOME"], "PATH": os.environ["PATH"]}) as proc:
        seq = 0

        def request(method, params):
            nonlocal seq
            seq += 1
            print(json.dumps(dict(id=seq, method=method, params=params)), file=proc.stdin, flush=True)
            for line in proc.stdout:
                reply = json.loads(line)
                if reply.get("id") == seq:
                    if "error" in reply:
                        raise RuntimeError("Codex catalog request failed")
                    return reply["result"]
            raise RuntimeError("Codex catalog stream closed")

        try:
            entries = models(request)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    record = dict(observed_at=datetime.now(timezone.utc).isoformat(), models=entries,
                  configured=selected, listed=selected in entries, source="codex:model/list")
    with tempfile.NamedTemporaryFile(mode="w", dir=target.parent, delete=False) as tmp:
        json.dump(record, tmp)
    os.replace(tmp.name, target)
    print(json.dumps(record))
    return selected in entries


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", default="codex")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not refresh(args.binary, Path(os.environ["SWARM_CODEX_HOME"]), args.output,
                   os.environ["SWARM_CODEX_MODEL"]):
        raise SystemExit("Configured model missing from worker catalog")
