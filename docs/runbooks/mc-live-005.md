# MC-LIVE-005 · VM2 operational deployment

## Boundaries

VM2 hosts the Mission Control web app, dashboard projections and replay
reader. The API process runs the PostgreSQL dispatcher. The independent
swarm-mission-control container refreshes its projection even at zero
subscribers. Docker starts both containers after host startup unless an
operator explicitly stops them. A failing health check alone does not
restart a running process. The projection retries upstream reads. External
failure detection and automated recovery are MC-LIVE-008.

The VM2 app listens only on the Unix socket under
`/srv/invariance/swarm/control-plane-runtime/data/mission-control`.
The directory is accessible only to the operator and API group. Treat
membership as operator access. The API mounts it read-only and accepts
authenticated GET requests for two fixed resources under
`/v1/mission-control/hosted`, summary and dashboard. The summary contains
health, version and counts. Changes to mandates, campaigns and proposals
still use their existing authorization paths.

On the Mac use http://127.0.0.1:8790/?view=work. The companion serves
the matching UI, relays the VM2 dashboard, maintains local browser SSE
and retains its existing private library, inbox and local research tools.
The Mac can be off while VM2 continues collecting events and building
snapshots. No local files or credentials are copied from Mac to VM2.

From a workstation with existing operator SSH access run
`bash mission-control/vm2/connect.sh vm2` and use
http://127.0.0.1:8792/?view=work while connected. This opens the VM2 UI
directly. Use a trusted single-user workstation. Keep the Mac library,
local copilot and uploads on the Mac. VM2 uses an isolated temporary
scratch directory and has no Mac library or Mac Codex credentials.
The private web entrypoint does not provide Internet or mobile access.

## Reproduce this release

The overlay targets the exact API image and Mac base pinned in build.sh
and mac-stage.sh. Never overwrite a newer deployment. For a later base
review upstream changes, hashes and runtime paths before staging. Use an
empty release directory. The offline package source is the Mission Control
virtual environment with python-multipart 0.0.32. Validate checksums before
building. From the repository root run

```sh
stage=$(mktemp -d)
bash mission-control/vm2/stage.sh "$stage"
tar --exclude=__pycache__ --exclude='*.pyc' -C "$stage" -cf - . |
  ssh vm2 'umask 077; mkdir ~/mc005 && cd ~/mc005 && tar xf - && sha256sum --quiet -c checksums'
ssh vm2 'bash ~/mc005/build.sh'
```

Confirm the live operator UID, the API GID, the external control network
and the existing secret file. The verified installation uses 1000 and
10001. On VM2 use

```sh
cd ~/mc005
sudo install -d -m0750 -o 1000 -g 10001 /srv/invariance/swarm/control-plane-runtime/data/mission-control
docker compose -p swarm-mission-control -f compose.yaml up -d --no-build
sudo systemctl start invariance-swarm-control-plane-backup.service
```

Confirm the new dump and successful backup manifest. Check for active
leases. Run `bash api-release.sh` from that directory. It installs
api-socket.yaml as the production override, migrates to c03b4471a2d3,
recreates only the API and checks authentication and replay. The service
will report degraded health until the new API is available. Verify the
projection clock and revision advance without a browser. Check the health
and restart policies with docker inspect. Check that no UDP or TCP port
was published for the Mission Control container.

Run the following from the repository root for the Mac companion.

```sh
bash mission-control/vm2/mac-stage.sh
ssh mac2 'bash -s' < mission-control/vm2/mac-cutover.sh
```

The installer verifies the old and new file hashes. Existing environment
settings are backed up only on Mac. Confirm projection_host is VM2 and
the patch_base matches the last applied projection_version. Observe agent,
fleet and execution source clocks separately from projection health.

## Rollback

First restore the companion files and configuration on Mac. This restores
the prior dashboard polling behavior. Leave its private data untouched.

```sh
root="$HOME/Library/Application Support/Hermes Mission Control"
cp -Rp "$HOME/mc005/backup/." "$root/venv/lib/python3.9/site-packages/hermes_mission_control/"
cp -p "$root/mission-control.env.pre-mc005" "$root/mission-control.env"
launchctl kickstart -k "gui/$(id -u)/com.invariance.hermes-mission-control"
```

When the Mac is independent, stop the new service on VM2. To roll back
the API check current leases first and confirm the running revision
still matches this release. Preserve pending and retained replay rows.

```sh
docker compose -p swarm-mission-control -f ~/mc005/compose.yaml stop mission
cd /srv/invariance/swarm/control-plane-runtime
mv compose.override.yaml ~/mc005/disabled-socket.yaml
docker tag invariance-swarm-api:before-mc005 invariance-swarm-api:0.4.0
docker compose up -d --no-deps --force-recreate --wait api
```

The old API will not drain the new outbox. Monitor disk usage until the
dispatcher is restored. Database rollback is a separate maintenance
procedure in the MC-LIVE-001 through 004 runbooks.

## Commissioning record · 2026-12-26 UTC

The pre-migration backup and manifest completed at revision b8d47e4ae8dd.
The deployed database reached c03b4471a2d3 with 33 publication triggers.
A live sample showed 24 dispatched rows, zero pending and a replay
heartbeat age of 0.76 seconds. Both containers reported healthy with
unless-stopped and Docker enabled at boot. The deployed file manifests
matched on both hosts. Image IDs were 9c1d1d4b0d5f for Mission Control
and 4fff67643f1d for the API. The previous API was 9ea019164b2f.

The Mission Control container restarted and rebuilt its projection with
a new revision epoch. Snapshots advanced without a browser. An unprivileged
socket probe failed and anonymous API access returned HTTP 401. Docker
published no Mission Control ports. Chromium through the private tunnel
observed revisions 24 and 25, two patch responses and no page errors.
The companion confirmed VM2 as its source, read a 2,958,191-byte dashboard
and a 3,941-byte follow-up patch, then reported HTTP 200 with replay
available on the event stream. These samples are point checks. Agents,
fleet health and execution telemetry reported stale source clocks.

The previous API image passed health and task reads against the migrated
database in an isolated one-off container. The Mac backup restored into
a temporary package, matched the old manifest and imported successfully.
Production stayed on the new release. No host reboot, physical Mac sleep
test, live rollback or extended availability soak was performed.

## Direct Mac access commissioned 2026-12-26

On the configured Mac use http://127.0.0.1:8792/?view=work directly.
The user LaunchAgent `local.mission-control.vm2-direct` starts at login.
It runs `mission-control/vm2/mac-direct.py` installed as
`~/.local/lib/mc-direct/relay.py` and opens SSH on demand. Keep the private
network connected. Port 8792 is reserved for this service on that Mac.
The manual connect script above is for other operator workstations.

The dedicated Mac key `~/.ssh/mc-vm2-only` is restricted on VM2 to the
Mac private address and a forced nc command for mission.sock. No shell
or forwarding is permitted. Treat local access to 8792 as operator access.
Check `~/.local/lib/mc-direct/errors.log` if the connection fails.
To disable, unload the login agent with
`launchctl bootout gui/$(id -u)/local.mission-control.vm2-direct`,
move its plist out of ~/Library/LaunchAgents and terminate any remaining
dedicated SSH master. For revocation remove only the corresponding
mc-vm2-mac-only public key entry on VM2 and verify existing sessions ended.
