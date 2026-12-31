import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ri017_fulltext as reader
sys.path.pop(0)


def test_fulltext_replay_scope_and_revocation(tmp_path):
    tmp_path.chmod(0o700)
    calls = []
    def fetch(version, timeout):
        calls.append(version)
        return (b"<article><p>teaser</p><h2>Results</h2><p>First <b>finding</b>.</p>"
                b"<script>ignore</script><h2>References</h2><p>unread</p></article>")
    opts = dict(policy_digest="a"*64, deadline=time.time()+30, allowed=lambda *_: True, fetch=fetch)
    version = "2301.12345v1"
    row = reader.collect(tmp_path, version, **opts)
    assert row["status"] == "pending_admission"
    assert [p["text"] for p in row["paragraphs"]] == ["First finding."]
    assert reader.collect(tmp_path, version, **opts) == row
    assert calls == [version]
    mirror = reader.collect(tmp_path, "2301.12345v2", **opts)
    assert mirror["status"] == "duplicate" and mirror["duplicate_of"] == version
    with pytest.raises(ValueError):
        reader.collect(tmp_path, "https://invalid.example/", **opts)
    opts["allowed"] = lambda *_: False
    with pytest.raises(PermissionError):
        reader.collect(tmp_path, version, **opts)


def test_unreadable_and_exhausted_are_not_negative_evidence(tmp_path):
    tmp_path.chmod(0o700)
    opts = dict(policy_digest="a"*64, deadline=time.time()+30, allowed=lambda *_: True)
    with pytest.raises(PermissionError):
        reader.collect(tmp_path, "2301.12345v1", **opts)
    for i in range(12):
        row = reader.collect(tmp_path, f"2301.12345v{i+1}", fetch=lambda *_: b"metadata", **opts)
        assert row["status"] == "unreadable"
    with pytest.raises(PermissionError):
        reader.collect(tmp_path, "2301.12345v13", fetch=lambda *_: b"", **opts)
