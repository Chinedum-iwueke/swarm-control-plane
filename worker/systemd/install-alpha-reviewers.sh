#!/usr/bin/env bash
set -euo pipefail
((EUID == 0)) || { printf 'Run with sudo bash.\n' >&2; exit 1; }
start=false
case "${1:-}" in
  '') ;;
  --start) start=true ;;
  *) printf 'Usage: %s [--start]\n' "$0" >&2; exit 2 ;;
esac
root=/home/omenka/Projects/swarm-control-plane/worker
unit=invariance-swarm-alpha-reviewer@.service
test -x "$root/.venv/bin/invariance-swarm-worker"
test -x /usr/bin/codex
shared=/var/lib/invariance-swarm/codex-discovery-runtime
test ! -L "$shared"
test ! -L "$shared/auth.json"
test -f "$shared/auth.json"
test -s "$shared/auth.json"
roles=(spec causality)
if [[ -e /etc/invariance-swarm/alpha-method-reviewer.env || -L /etc/invariance-swarm/alpha-method-reviewer.env ]]; then
  roles+=(method)
fi
check_target() {
  local target="$1/auth.json"
  if [[ -L "$target" ]]; then
    [[ "$(readlink "$target")" == "$shared/auth.json" && "$(stat -c %u "$target")" == 0 ]]
  elif [[ -e "$target" ]]; then
    # Only migrate the old empty bind-mount placeholder, never a credential.
    [[ -f "$target" && ! -s "$target" ]]
  fi
}
for role in "${roles[@]}"; do
  environment="/etc/invariance-swarm/alpha-${role}-reviewer.env"
  test ! -L "$environment"
  test -f "$environment"
  test "$(stat -c '%U:%G:%a' "$environment")" = root:root:600
  test "$(sed -n 's/^SWARM_AGENT_SLUG=//p' "$environment")" = "vm1-alpha-${role}-reviewer"
  runtime="/var/lib/invariance-swarm/codex-${role}-reviewer-runtime"
  test ! -L "$runtime"
  check_target "$runtime"
done
systemd-analyze verify "$root/systemd/$unit"
for role in "${roles[@]}"; do
  runtime="/var/lib/invariance-swarm/codex-${role}-reviewer-runtime"
  # Sticky root-owned directory: the worker can manage its own session
  # files but cannot unlink or replace the root-owned credential link.
  install -d -o root -g omenka -m 1770 "$runtime"
  check_target "$runtime"
  if [[ ! -L "$runtime/auth.json" ]]; then
    if [[ -e "$runtime/auth.json" ]]; then
      unlink "$runtime/auth.json"
    fi
    ln -sT "$shared/auth.json" "$runtime/auth.json"
  fi
  test "$runtime/auth.json" -ef "$shared/auth.json"
done
install -d -o omenka -g omenka -m 0700 /home/omenka/Projects/swarm-agent-workspaces
install -o root -g root -m 0644 "$root/systemd/$unit" "/etc/systemd/system/$unit"
systemctl daemon-reload
if $start; then
  systemctl enable --now invariance-swarm-alpha-reviewer@spec.service invariance-swarm-alpha-reviewer@causality.service
fi
printf 'Independent reviewer units installed. start=%s; no scientific receipt is inferred.\n' "$start"
