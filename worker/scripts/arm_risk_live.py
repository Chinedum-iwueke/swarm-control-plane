"""Public Bybit linear confirmed candles through VPS1, no account access."""

import json
import os
import sys
import time
from pathlib import Path

from bt.institutional.arm_a_transport import vps1


def collect(folder, seconds):
    topic = "kline.1.BTCUSDT"
    deadline = time.monotonic() + seconds
    with vps1() as client:
        while time.monotonic() < deadline:
            try:
                ws = client.connect()
                ws.send(json.dumps({"op": "subscribe", "args": [topic]}))
                ping = time.monotonic()
                while time.monotonic() < deadline:
                    msg = json.loads(ws.recv())
                    if time.monotonic() - ping > 15:
                        ws.send(json.dumps({"op": "ping"}))
                        ping = time.monotonic()
                    if msg.get("topic") != topic:
                        continue
                    row = next(
                        (item for item in msg["data"] if item["confirm"] is True), None
                    )
                    if row is None:
                        continue
                    payload = dict(
                        symbol="BTCUSDT",
                        start=row["start"],
                        end=row["end"],
                        prices=[row[k] for k in ("open", "high", "low", "close")],
                        exchange=msg["ts"],
                        received=time.time_ns() // 1000000,
                    )
                    from bt.institutional.arm_a_competency import signature

                    key = (
                        Path(os.environ["ARM_A_SIGNING_KEY_FILE"]).read_bytes().strip()
                    )
                    payload["proof"] = signature(key, "Q05/bar", payload)
                    path = folder / f"{row['start']}.json"
                    if path.exists():
                        continue
                    temp = path.with_suffix(".tmp")
                    temp.write_text(json.dumps(payload))
                    temp.rename(path)
                    print(row["start"], payload["received"] - row["end"], flush=True)
                ws.close()
            except Exception as exc:
                print(type(exc).__name__, flush=True)
                time.sleep(1)


if __name__ == "__main__":
    os.umask(0o077)
    collect(Path(sys.argv[1]), int(sys.argv[2]))
