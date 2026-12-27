import tempfile
import unittest
from pathlib import Path

import collector
import monitor

NOW = 1800000000
DAY = 86400


def sample():
    return {
        "containers": {
            name: {
                "health": "healthy",
                "state": "running",
                "id": name,
                "policy": "unless-stopped",
            }
            for name in (
                "swarm-api",
                "swarm-mission-control",
                "swarm-postgres",
                "swarm-redis",
            )
        },
        "available": True,
        "projection": NOW,
        "time": NOW,
        "cursor": "abc:10",
        "db": {
            "leases": 0,
            "time": NOW,
            "enforcement": True,
            "replay": {
                "heartbeat": NOW,
                "position": 10,
                "epoch": "abc",
                "floor": 1,
                "ceiling": 10,
                "retained": 10,
            },
            "agents": [
                {
                    "slug": "test",
                    "identity": "w",
                    "credential": "c",
                    "credential_end": None,
                    "rotation": "active",
                    "identity_end": NOW + DAY * 5,
                    "subject_ok": True,
                    "package_ok": True,
                    "charter_ok": True,
                    "grants": {"api": NOW + DAY * 14},
                    "required": ["api"],
                }
            ],
        },
    }


class Watch(unittest.TestCase):
    def test_recovery_fences(self):
        s = sample()
        name = "swarm-api"
        target = s["containers"][name]
        target["health"] = "unhealthy"
        state = {}
        for elapsed, action in [(0, "observing"), (30, "observing"), (60, "restart")]:
            s["time"] = s["db"]["time"] = NOW + elapsed
            self.assertEqual(collector.decide(state, s, name), action)
        state[name]["restarts"] = [NOW - 900, NOW - 700]
        self.assertEqual(collector.decide(state, s, name), "limited")
        s["db"]["leases"] = 1
        self.assertFalse(collector.eligible(s, name))
        s["db"]["leases"] = 0
        target["state"] = "exited"
        self.assertFalse(collector.eligible(s, name))
        self.assertFalse(collector.eligible(s, "worker"))
        target["state"] = "running"
        s["db"]["time"] -= 120
        self.assertFalse(collector.eligible(s, name))

    def test_no_cascade(self):
        s = sample()
        name = "swarm-mission-control"
        s["containers"][name]["health"] = "unhealthy"
        self.assertTrue(collector.eligible(s, name))
        s["containers"]["swarm-api"]["health"] = "unhealthy"
        self.assertFalse(collector.eligible(s, name))

    def test_deadline_windows_and_cached_outage(self):
        for day in (30, 14, 7, 1, 0):
            self.assertEqual(monitor.window(NOW + day * DAY, NOW), day)
        self.assertIsNone(monitor.window(None, NOW))
        a = sample()["db"]["agents"][0]
        issues = monitor.evaluate({}, {}, NOW, {"agents": [a]}, False)
        self.assertIn("vm2/transport", issues)
        self.assertIn(f"test/identity/{a['identity_end']}/7", issues)
        self.assertIn(f"test/grant/api/{a['grants']['api']}/14", issues)
        a.update(
            identity_end=NOW,
            credential_end=NOW,
            rotation="overlap",
            overlap=NOW,
            package_ok=False,
        )
        issues = monitor.evaluate({}, {}, NOW, {"agents": [a]}, False)
        for kind in ("identity", "credential", "rotation overlap"):
            self.assertIn(f"test/{kind}/{NOW}/0", issues)
        self.assertIn("test/package_ok", issues)

    def test_replay_and_skew(self):
        s = sample()
        s["db"]["replay"].update(retained=9, lag=30)
        s["time"] += 100
        issues = monitor.evaluate(s, {}, NOW, {}, True)
        for key in ("vm2/clock", "gap", "lag"):
            self.assertIn(key, issues)

    def test_retry_dedup_escalate_and_persist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = monitor.connect(root)
            sent = []

            def fail(*args):
                raise OSError()

            def capture(folder, row, kind, when):
                sent.append((row[0], kind))

            with self.assertRaises(OSError):
                monitor.record(db, root, sample(), {}, NOW, True, fail)
            db.close()
            db = monitor.connect(root)
            monitor.record(db, root, sample(), {}, NOW + 2, True, capture)
            count = len(sent)
            self.assertGreater(count, 0)
            monitor.record(db, root, sample(), {}, NOW + 5, True, capture)
            self.assertEqual(len(sent), count)
            db.execute("UPDATE alerts SET ack=1 WHERE id=1")
            db.commit()
            monitor.record(db, root, sample(), {}, NOW + 3700, True, capture)
            self.assertNotIn((1, "escalated"), sent)
            self.assertIn((2, "escalated"), sent)
            db.close()

    def test_soak_retains_outage_and_recovery_receipts(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = monitor.connect(root)
            with patch("builtins.print"):
                monitor.record(db, root, sample(), {}, NOW, True)
                monitor.record(db, root, {}, {}, NOW + 30, False)
                monitor.record(db, root, sample(), {}, NOW + 60, True)
            row = db.execute(
                "SELECT id,delivered,resolved FROM alerts WHERE key='vm2/transport'"
            ).fetchone()
            self.assertEqual(row[1:], (NOW + 30, NOW + 60))
            self.assertTrue((root / "inbox" / f"{row[0]}-delivered.json").is_file())
            with patch("monitor.time.time", return_value=NOW + 72 * 3600):
                report = monitor.report(db)
            self.assertEqual(report["status"], "review required")
            self.assertEqual(report["max_sample_interval_seconds"], 30)
            self.assertEqual(report["unhealthy_samples"], 1)
            db.close()

    def test_actual_restart_path_rechecks_hold_and_container_id(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def unhealthy(delay):
                data = sample()
                data["time"] = data["db"]["time"] = NOW + delay
                data["db"]["replay"]["heartbeat"] = NOW + delay
                data["containers"]["swarm-mission-control"].update(
                    health="unhealthy", id="exact-id"
                )
                return data

            replaced = unhealthy(60)
            replaced["containers"]["swarm-mission-control"]["id"] = "changed"
            with (
                patch.object(collector, "DATA", root),
                patch.object(collector, "run") as run,
                patch.object(
                    collector,
                    "collect",
                    side_effect=[
                        unhealthy(0),
                        unhealthy(60),
                        replaced,
                        unhealthy(90),
                        unhealthy(90),
                        unhealthy(120),
                    ],
                ),
                patch("builtins.print"),
            ):
                collector.main()
                collector.main()
                run.assert_not_called()
                collector.main()
                run.assert_called_once_with(
                    "docker", "restart", "--time", "15", "exact-id", timeout=40
                )
                (root / "hold").touch()
                collector.main()
                self.assertEqual(run.call_count, 1)
