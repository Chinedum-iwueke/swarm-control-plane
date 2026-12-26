"""VM2 entrypoint. The socket directory is private to the operator and API."""

import os
from pathlib import Path

import uvicorn

from .app import create_app
from .config import MissionControlSettings


def main():
    os.umask(0o077)
    token = Path("/tmp/mission-control.token")
    token.write_bytes(Path("/run/secrets/orchestrator_secret").read_bytes())
    settings = MissionControlSettings(orchestrator_token_file=token, hosted=True)
    app = create_app(settings)
    uvicorn.run(app, uds="/socket/mission.sock", access_log=False, proxy_headers=False)


if __name__ == "__main__":
    main()
