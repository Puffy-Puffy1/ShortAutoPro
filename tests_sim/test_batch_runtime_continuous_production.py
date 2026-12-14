import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import batch_runtime as br


class BatchRuntimeCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        for name in ("queue", "reports/batch", "logs/lotes", ".sap_state", "roteiros", "imagens", "audios", "videos", "manifests"):
            (self.base / name).mkdir(parents=True, exist_ok=True)
        for name in ("main.py", "release_artifact_guard.py", "config.sh"):
            (self.base / name).write_text("# test\n", encoding="utf-8")
        self.patches = [
            mock.patch.object(br, "BASE", self.base),
            mock.patch.object(br, "QUEUE", self.base / "queue"),
            mock.patch.object(br, "STATE_FILE", self.base / "queue" / "batch_state.json"),
            mock.patch.object(br, "LOCK_FILE", self.base / "queue" / ".batch_runtime.lock"),
            mock.patch.object(br, "REPORT_DIR", self.base / "reports" / "batch"),
            mock.patch.object(br, "LOG_DIR", self.base / "logs" / "lotes"),
        ]
        for patcher in self.patches:
            patcher.start()

    def tearDown(self):
        for patcher in reversed(self.patches):
            patcher.stop()
        self.temp.cleanup()

    def test_state_has_ten_unique_items(self):
        state = br.make_state(10)
        self.assertEqual(len(state["items"]), 10)
        self.assertEqual(len({x["short_id"] for x in state["items"]}), 10)
        self.assertTrue(all(x["status"] == "queued" for x in state["items"]))
        br.save_state(state)
        self.assertEqual(len(json.loads(br.STATE_FILE.read_text())["items"]), 10)

    def test_partial_item_uses_exact_resume(self):
        state = br.make_state(2)
        item = state["items"][1]
        sid = item["short_id"]
        (self.base / "roteiros" / f"scene_map_{sid}.json").write_text("{}")
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return 0, "ok", False

        with mock.patch.object(br, "release_ok", side_effect=[False, False, True]), mock.patch.object(br, "run_logged", side_effect=fake_run):
            br.run_item(state, item, recovering=True)

        self.assertEqual(calls[0][-3:], ["resume", "--short-id", sid])
        self.assertEqual(item["status"], "completed")

    def test_fresh_item_uses_canonical_run_command(self):
        state = br.make_state(1)
        item = state["items"][0]
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return 0, "ok", False

        with mock.patch.object(br, "release_ok", side_effect=[False, False, True]), mock.patch.object(br, "run_logged", side_effect=fake_run):
            br.run_item(state, item)

        self.assertEqual(Path(calls[0][-2]).resolve(), (self.base / "main.py").resolve())
        self.assertEqual(calls[0][-1], "run")
        self.assertEqual(item["status"], "completed")

    def test_middle_failure_does_not_stop_later_items_and_recovers(self):
        state = br.make_state(5)
        seen = []

        def fake_item(current, item, recovering=False):
            seen.append((item["index"], recovering))
            if item["index"] == 3 and not recovering:
                item.update(status="retry_pending", attempts=1, error_class="MEDIA_PROVIDER_TIMEOUT")
            else:
                item.update(status="completed", attempts=item.get("attempts", 0) + 1, release="PUBLISH")
            br.save_state(current)
            return None

        with mock.patch.object(br, "run_item", side_effect=fake_item), mock.patch.object(br, "write_report", return_value=(Path("a"), Path("b"))), mock.patch.object(br.time, "sleep"):
            result = br.execute(state, max_attempts=3, recovery_rounds=2)

        self.assertEqual(result, 0)
        self.assertEqual([x["status"] for x in state["items"]], ["completed"] * 5)
        self.assertIn((4, False), seen)
        self.assertIn((3, True), seen)

    def test_interrupted_completed_items_are_not_repeated(self):
        state = br.make_state(10)
        for item in state["items"][:4]:
            item["status"] = "completed"
        called = []

        def fake_item(current, item, recovering=False):
            called.append(item["index"])
            item["status"] = "completed"
            br.save_state(current)
            return None

        with mock.patch.object(br, "release_ok", return_value=True), mock.patch.object(br, "run_item", side_effect=fake_item), mock.patch.object(br, "write_report", return_value=(Path("a"), Path("b"))):
            self.assertEqual(br.execute(state, max_attempts=3, recovery_rounds=2), 0)

        self.assertEqual(called, list(range(5, 11)))

    def test_clean_env_drops_cross_video_transients(self):
        with mock.patch.dict(os.environ, {"SHORT_ID": "old", "SAP_REUSE_SHORT_ID": "1", "SHORT_TOPIC_EXACT": "old-topic", "KEEP_ME": "1"}, clear=False):
            env = br.clean_env("new")
        self.assertEqual(env["SHORT_ID"], "new")
        self.assertNotIn("SAP_REUSE_SHORT_ID", env)
        self.assertNotIn("SHORT_TOPIC_EXACT", env)
        self.assertEqual(env["KEEP_ME"], "1")


if __name__ == "__main__":
    unittest.main()
