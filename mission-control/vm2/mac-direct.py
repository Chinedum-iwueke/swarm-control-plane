"""Mac login service. Relay browser sockets directly to VM2's forced SSH command."""

import os
import socket
import subprocess
from pathlib import Path

home = Path.home()
os.umask(0o077)
command = [
    "/usr/bin/ssh",
    "-T",
    "-F",
    "/dev/null",
    "-i",
    str(home / ".ssh/mc-vm2-only"),
    "-o",
    "IdentitiesOnly=yes",
    "-o",
    "StrictHostKeyChecking=yes",
    "-o",
    "BatchMode=yes",
    "-o",
    "ClearAllForwardings=yes",
    "-o",
    "ConnectTimeout=8",
    "-o",
    "ServerAliveInterval=10",
    "-o",
    "ServerAliveCountMax=2",
    "-o",
    "ControlMaster=auto",
    "-o",
    "ControlPersist=60",
    "-S",
    str(home / ".ssh/mc-vm2-only.sock"),
    "omenka@100.112.117.59",
]

with socket.create_server(("127.0.0.1", 8792), backlog=32) as listener:
    listener.settimeout(2)
    children = set()
    while True:
        children = {child for child in children if child.poll() is None}
        try:
            client, _ = listener.accept()
        except socket.timeout:
            continue
        with client:
            if len(children) < 24:
                children.add(subprocess.Popen(command, stdin=client, stdout=client))
