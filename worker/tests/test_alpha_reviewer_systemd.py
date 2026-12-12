import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def test_reviewer_service_is_isolated_bounded_and_read_only():
    unit = (ROOT / "systemd/invariance-swarm-alpha-reviewer@.service").read_text()
    for setting in (
        "User=omenka", "ProtectSystem=strict", "ProtectHome=read-only",
        "NoNewPrivileges=true", "CapabilityBoundingSet=", "MemoryMax=2G",
        "MemoryHigh=1G", "CPUQuota=100%", "OOMPolicy=stop", "TasksMax=128",
        "KillMode=control-group", "EnvironmentFile=/etc/invariance-swarm/alpha-%i-reviewer.env",
        "Environment=SWARM_CODEX_HOME=/var/lib/invariance-swarm/codex-%i-reviewer-runtime",
        "ReadWritePaths=/var/lib/invariance-swarm/codex-%i-reviewer-runtime",
        "ReadOnlyPaths=/var/lib/invariance-swarm/codex-discovery-runtime",
        "ExecStartPre=/usr/bin/test /var/lib/invariance-swarm/codex-%i-reviewer-runtime/auth.json -ef /var/lib/invariance-swarm/codex-discovery-runtime/auth.json",
        "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK",
    ):
        assert setting in unit
    assert "ReadWritePaths=/etc/invariance-swarm/codex-worker" not in unit
    assert "BindReadOnlyPaths=/var/lib/invariance-swarm/codex-discovery-runtime/auth.json" not in unit
    assert "BindReadOnlyPaths=/etc/invariance-swarm/codex-worker/auth.json:" not in unit
    assert "MemoryDenyWriteExecute=true" not in unit
    assert "Repository access remains read-only and networkless" in unit


def test_installer_is_explicit_and_preserves_existing_credentials():
    path = ROOT / "systemd/install-alpha-reviewers.sh"
    subprocess.run(["bash", "-n", str(path)], check=True)
    script = path.read_text()
    assert "start=false" in script
    assert "if $start; then" in script
    assert 'test ! -L "$environment"' in script
    assert 'roles+=(method)' in script
    assert 'install -d -o root -g omenka -m 1770 "$runtime"' in script
    assert "/etc/invariance-swarm/codex-worker" not in script
    assert "root:root:600" in script
    assert "cp " not in script
    assert "disable" not in script


@pytest.mark.parametrize("existing", ["missing", "empty", "credential", "foreign_link"])
def test_reviewer_link_migration_and_atomic_rotation(tmp_path, existing):
    # Exercise the installer's actual guard and migration without privileges.
    script = (ROOT / "systemd/install-alpha-reviewers.sh").read_text()
    guard = script[script.index("check_target()"):script.index("for role in")]
    guard = guard.replace('== 0 ]]', f'== {os.getuid()} ]]')
    migration = script[script.rindex('  check_target "$runtime"'):].split("\ndone")[0]
    shared, runtime = tmp_path / "shared", tmp_path / "runtime"
    shared.mkdir()
    runtime.mkdir()
    auth, link = shared / "auth.json", runtime / "auth.json"
    auth.write_text("first")
    if existing == "foreign_link":
        link.symlink_to(tmp_path / "wrong")
    elif existing != "missing":
        link.write_text("" if existing == "empty" else "retain")
    command = ["bash", "-euc", guard + migration]
    env = dict(os.environ, shared=str(shared), runtime=str(runtime))
    result = subprocess.run(command, env=env)
    if existing == "credential":
        assert result.returncode and link.read_text() == "retain"
    elif existing == "foreign_link":
        assert result.returncode and link.readlink() == tmp_path / "wrong"
    else:
        assert result.returncode == 0 and link.samefile(auth)
        inode = link.lstat().st_ino
        replacement = shared / "replacement"
        replacement.write_text("second")
        replacement.replace(auth)
        assert link.samefile(auth) and link.read_text() == "second"
        subprocess.run(command, env=env, check=True)
        assert link.lstat().st_ino == inode
