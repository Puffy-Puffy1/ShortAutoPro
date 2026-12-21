import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import production_health
import production_watchdog
import production_recovery
import main as canonical


class ProductionWatchdogHealthTests(unittest.TestCase):
    def test_short_id_validation_accepts_safe_ids(self):
        for sid in ("20261220_173000_123456_ab12cd", "manual_run-02", "a"):
            self.assertEqual(canonical.validate_short_id(sid), sid)

    def test_short_id_validation_rejects_path_segments_and_unsafe_chars(self):
        for sid in ("../escape", "folder/name", r"folder\\name", "..", "id with spaces", "x" * 81, ""):
            with self.subTest(short_id=sid):
                with self.assertRaises(ValueError):
                    canonical.validate_short_id(sid)

    def test_run_lock_rejects_unsafe_short_id_before_creating_lock_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(canonical, "LOCK_DIR", Path(tmp) / "locks"):
                with self.assertRaises(ValueError):
                    canonical.RunLock("../outside")
                self.assertFalse((Path(tmp) / "outside.lock").exists())

    def test_recovery_rejects_unsafe_short_id_without_writing_outside_report_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.object(production_recovery, "BASE", base), \
                 mock.patch.object(production_recovery, "REPORT_DIR", base / "reports" / "production"):
                report = production_recovery.repair("../escape")
            self.assertEqual(report["status"], "BLOCKED")
            self.assertTrue(report["reason"].startswith("short_id_invalid:"))
            self.assertFalse((base / "reports" / "escape.json").exists())

    def test_recovery_accepts_safe_short_id(self):
        for sid in ("manual_run-02", "a", "20261221_143000"):
            with self.subTest(short_id=sid):
                self.assertEqual(production_recovery._validated_short_id(sid), sid)

    def test_watchdog_rejects_unsafe_id_before_state_or_report_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.object(production_watchdog, "BASE", base), \
                 mock.patch.object(production_watchdog, "REPORT_DIR", base / "reports" / "production"), \
                 mock.patch.object(production_watchdog, "_pid_from_lock", side_effect=AssertionError("path access")):
                with self.assertRaises(ValueError):
                    production_watchdog.inspect("../../outside")
            self.assertFalse((base / "reports" / "outside.json").exists())

    def test_watchdog_heartbeat_ignores_unsafe_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            report_dir = base / "reports" / "production"
            with mock.patch.object(production_watchdog, "BASE", base), \
                 mock.patch.object(production_watchdog, "REPORT_DIR", report_dir):
                production_watchdog.record_heartbeat({"short_id": "../../outside", "status": "RUNNING"})
            self.assertFalse(report_dir.exists())

    def test_health_snapshot_rejects_unsafe_id_before_reading_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.object(production_health, "BASE", base), \
                 mock.patch.object(production_health, "REPORT_DIR", base / "reports" / "production"), \
                 mock.patch.object(production_health, "_read_json", side_effect=AssertionError("path access")):
                with self.assertRaises(ValueError):
                    production_health.snapshot("../../outside", "test")
            self.assertFalse((base / "reports" / "outside.json").exists())

    def test_health_contract_tracks_canonical_v2_runtime_not_retired_runtimes(self):
        self.assertIn("media_engine_v2.py", production_health.CORE_FILES)
        self.assertIn("render_plan_v2.py", production_health.CORE_FILES)
        self.assertIn("render_preflight.py", production_health.CORE_FILES)
        self.assertIn("render_engine_v2.py", production_health.CORE_FILES)
        self.assertNotIn("media_stage_runtime.py", production_health.CORE_FILES)
        self.assertNotIn("video_professional.py", production_health.CORE_FILES)
        self.assertNotIn("v6_professional.py", production_health.CORE_FILES)

    def test_missing_canonical_renderer_blocks_health(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in production_health.CORE_FILES:
                if name == "render_engine_v2.py":
                    continue
                path = base / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("# test\\n", encoding="utf-8")
            with (
                mock.patch.object(production_health, "BASE", base),
                mock.patch.object(production_health, "REPORT_DIR", base / "reports" / "production"),
                mock.patch.object(production_health.shutil, "which", return_value="/bin/tool"),
                mock.patch.object(
                    production_health.shutil,
                    "disk_usage",
                    return_value=SimpleNamespace(free=2 * 1024 * 1024 * 1024),
                ),
            ):
                report = production_health.snapshot("missing-renderer", "test")
            self.assertEqual(report["status"], "BLOCKED")
            self.assertIn("render_engine_v2.py", report["core_files"]["missing"])

    def test_watchdog_detects_stale_orphaned_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sid = "stale"
            state_dir = base / ".sap_state"
            state_dir.mkdir(parents=True)
            heartbeat = (datetime.now().astimezone() - timedelta(hours=2)).isoformat(timespec="seconds")
            (state_dir / f"pipeline_{sid}.json").write_text(
                json.dumps({
                    "short_id": sid,
                    "status": "RUNNING",
                    "heartbeat_at": heartbeat,
                    "current_stage": "media_stage_runtime.py",
                }),
                encoding="utf-8",
            )
            report_dir = base / "reports" / "production"
            with mock.patch.object(production_watchdog, "BASE", base), \
                 mock.patch.object(production_watchdog, "REPORT_DIR", report_dir), \
                 mock.patch.object(production_watchdog, "_pid_from_lock", return_value=123), \
                 mock.patch.object(production_watchdog, "_pid_alive", return_value=False), \
                 mock.patch.dict(os.environ, {"SAP_WATCHDOG_STALE_SECONDS": "120"}, clear=False):
                report = production_watchdog.inspect(sid)
            self.assertEqual(report["status"], "STALE")
            self.assertTrue(any(item["severity"] == "BLOCK" for item in report["issues"]))

    def test_health_snapshot_is_healthy_when_core_contract_is_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in production_health.CORE_FILES:
                path = base / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("# test\n", encoding="utf-8")
            report_dir = base / "reports" / "production"
            with mock.patch.object(production_health, "BASE", base), \
                 mock.patch.object(production_health, "REPORT_DIR", report_dir), \
                 mock.patch.object(production_health.shutil, "which", return_value="/bin/tool"), \
                 mock.patch.object(
                     production_health.shutil,
                     "disk_usage",
                     return_value=SimpleNamespace(free=2 * 1024 * 1024 * 1024),
                 ):
                report = production_health.snapshot("health", "test")
            self.assertEqual(report["status"], "HEALTHY")
            self.assertTrue((report_dir / "production_health_health.json").is_file())


if __name__ == "__main__":
    unittest.main()
