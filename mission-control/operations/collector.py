"""VM2 local watchdog. Never restart workers, stopped containers or databases."""

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("STATE_DIRECTORY", "/var/lib/mc-watch"))
SOCKET = "/srv/invariance/swarm/control-plane-runtime/data/mission-control/mission.sock"


def run(*command, stdin=None, timeout=8):
    return subprocess.run(
        command,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    ).stdout.strip()


def write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, sort_keys=True))
    temp.replace(path)


def units():
    lines = run(
        "systemctl",
        "list-units",
        "--all",
        "--plain",
        "--no-legend",
        "--no-pager",
        "invariance-swarm-*.service",
        "hermes-telegram-gateway.service",
        "mc-renew.timer",
    )
    return {
        line.split()[0]: line.split()[2]
        for line in lines.splitlines()
        if len(line.split()) >= 3
    }


def database():
    return json.loads(
        run(
            "docker",
            "exec",
            "-i",
            "swarm-postgres",
            "sh",
            "-ec",
            'exec psql -XqAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"',
            stdin=(ROOT / "observations.sql").read_text(),
        )
    )


def containers():
    fmt = "{{.Name}} {{.Id}} {{.State.Status}} {{.State.Health.Status}} {{.HostConfig.RestartPolicy.Name}} {{.State.StartedAt}}"
    return {
        name.lstrip("/"): {
            "id": cid,
            "state": state,
            "health": health,
            "policy": policy,
            "started": start,
        }
        for name, cid, state, health, policy, start in (
            line.split()
            for line in run(
                "docker",
                "inspect",
                "--format",
                fmt,
                "swarm-api",
                "swarm-mission-control",
                "swarm-postgres",
                "swarm-redis",
            ).splitlines()
        )
    }


def eligible(sample, name):
    db = sample.get("db") or {}
    services = sample.get("containers", {})
    target = services.get(name, {})
    if (
        not db
        or abs(db["time"] - sample["time"]) > 10
        or target.get("state") != "running"
        or target.get("policy") != "unless-stopped"
    ):
        return False
    if not all(
        services.get(key, {}).get("health") == "healthy"
        for key in ("swarm-postgres", "swarm-redis")
    ):
        return False
    replay = db.get("replay") or {}
    age = sample["time"] - (replay.get("heartbeat") or 0)
    if name == "swarm-api":
        return db.get("leases") == 0 and (target["health"] == "unhealthy" or age > 60)
    return (
        name == "swarm-mission-control"
        and services["swarm-api"]["health"] == "healthy"
        and 0 <= age < 15
        and target["health"] == "unhealthy"
    )


def decide(state, sample, name):
    now = sample["time"]
    row = state.setdefault(name, {"restarts": []})
    row["restarts"] = [t for t in row["restarts"] if now - t < 3600]
    if not eligible(sample, name):
        row.pop("since", None)
        return "idle"
    cid = sample["containers"][name]["id"]
    if row.get("cid") != cid or now - row.get("last", 0) > 90:
        row.update(cid=cid, since=now)
    row["last"] = now
    if now - row.setdefault("since", now) < 60:
        return "observing"
    if len(row["restarts"]) >= 2 or (
        row["restarts"] and now - row["restarts"][-1] < 600
    ):
        return "limited"
    return "restart"


def collect():
    sample = {"time": time.time(), "errors": []}
    for key, reader in (("db", database), ("containers", containers), ("units", units)):
        try:
            sample[key] = reader()
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            sample["errors"].append(key + "-" + type(exc).__name__)
    try:
        view = json.loads(
            run(
                "curl",
                "--max-time",
                "4",
                "-fsS",
                "--unix-socket",
                SOCKET,
                "http://localhost/api/hosted/summary",
            )
        )
        sample["projection"] = datetime.fromisoformat(
            view["provenance"]["generated_at"].replace("Z", "+00:00")
        ).timestamp()
        sample["cursor"] = view["work_revision"]
        sample["available"] = view["replay_available"]
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        sample["errors"].append("projection-" + type(exc).__name__)
    return sample


def main():
    os.umask(0o077)
    state_file = DATA / "recovery.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}
    sample = collect()
    queue = Path("/var/lib/mc-renew")
    sample["renewals"] = [
        item.name
        for item in queue.glob("*.*")
        if item.suffix == ".failed"
        or (item.suffix == ".pending" and time.time() - item.stat().st_mtime > 240)
    ]
    sample["recovery"] = {}
    for name in ("swarm-api", "swarm-mission-control"):
        action = decide(state, sample, name)
        if (DATA / "hold").exists():
            action = "held"
            state[name].pop("since", None)
        sample["recovery"][name] = action
        if action == "restart":
            fresh = collect()
            if (
                not eligible(fresh, name)
                or fresh["containers"][name]["id"] != state[name]["cid"]
                or (DATA / "hold").exists()
            ):
                sample["recovery"][name] = "cancelled"
                continue
            state[name]["restarts"].append(time.time())
            state[name].pop("since", None)
            write(state_file, state)
            write(DATA / "snapshot.json", sample)
            print("Recovery requested", name, flush=True)
            run("docker", "restart", "--time", "15", state[name]["cid"], timeout=40)
            break
    write(state_file, state)
    write(DATA / "snapshot.json", sample)


if __name__ == "__main__":
    main()
