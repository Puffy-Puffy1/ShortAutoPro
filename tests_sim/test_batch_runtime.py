import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import batch_runtime as br


class FakeProc:
    def __init__(self, code=0, text=""):
        self.returncode = code
        self.stdout = text


class BatchRuntimeTests(unittest.TestCase):
    def sandbox(self):
        tmp = tempfile.TemporaryDirectory()
        base = Path(tmp.name)
        for name in ["queue", "reports/batch", "logs/lotes", ".sap_state", "roteiros", "imagens", "audios", "videos", "manifests"]:
            (base / name).mkdir(parents=True, exist_ok=True)
        for name in ["main.py", "release_artifact_guard.py", "config.sh"]:
            (base / name).write_text("# test\n", encoding="utf-8")
        patches = [
            mock.patch.object(br, "BASE", base),
            mock.patch.object(br, "QUEUE", base / "queue"),
            mock.patch.object(br, "STATE_FILE", base / "queue" / "batch_state.json"),
            mock.patch.object(br, "LOCK_FILE", base / "queue" / ".batch_runtime.lock"),
            mock.patch.object(br, "REPORT_DIR", base / "reports" / "batch"),
            mock.patch.object(br, "LOG_DIR", base / "logs" / "lotes"),
        ]
        for p in patches:
            p.start()
        self.addCleanup(tmp.cleanup)
        for p in reversed(patches):
            self.addCleanup(p.stop)
        return base

    def test_batch_10_has_unique_per_item_identity(self):
        self.sandbox()
        state = br.make_state(10)
        ids = [x["short_id"] for x in state["items"]]
        self.assertEqual(len(ids), 10)
        self.assertEqual(len(set(ids)), 10)
        self.assertEqual([x["index"] for x in state["items"]], list(range(1, 11)))

    def test_validate_state_rejects_unsafe_batch_and_production_ids(self):
        self.sandbox()
        state = br.make_state(1)
        state["items"][0]["short_id"] = "../../outside"
        with self.assertRaisesRegex(RuntimeError, "short_id"):
            br.validate_state(state)

        state = br.make_state(1)
        state["batch_id"] = "../../outside"
        with self.assertRaisesRegex(RuntimeError, "batch_id"):
            br.validate_state(state)

    def test_validate_state_rejects_valid_id_from_another_batch(self):
        self.sandbox()
        state = br.make_state(2)
        state["items"][0]["short_id"] = "some_other_batch_01"
        with self.assertRaisesRegex(RuntimeError, "item_identity"):
            br.validate_state(state)

    def test_validate_state_requires_consistent_unique_item_indices(self):
        self.sandbox()
        state = br.make_state(2)
        state["items"][1]["index"] = 1
        with self.assertRaisesRegex(RuntimeError, "item_index|duplicate_item_index"):
            br.validate_state(state)

    def test_write_report_does_not_create_report_for_cross_batch_item_id(self):
        base = self.sandbox()
        state = br.make_state(1)
        state["items"][0]["short_id"] = "some_other_batch_01"
        with self.assertRaisesRegex(RuntimeError, "item_identity"):
            br.write_report(state)
        self.assertEqual(list((base / "reports" / "batch").glob("*")), [])

    def test_legacy_migration_rejects_unsafe_batch_id_before_artifact_checks(self):
        self.sandbox()
        data = {
            "version": "BATCH_STATE_2.0_CONTIGUOUS",
            "batch_id": "../../outside",
            "total": 2,
            "current": 1,
        }
        with (
            mock.patch.object(br, "release_ok", side_effect=AssertionError("artifact access")),
            mock.patch.object(br, "artifacts_exist", side_effect=AssertionError("artifact access")),
        ):
            with self.assertRaisesRegex(RuntimeError, "batch_id"):
                br.migrate_legacy(data)

    def test_path_helpers_reject_unsafe_production_ids(self):
        self.sandbox()
        with self.assertRaises(ValueError):
            br.artifact_paths("../../outside")
        with self.assertRaises(ValueError):
            br.last_stage("../../outside")
        with self.assertRaises(ValueError):
            br.output_path("../../outside")
        with self.assertRaises(ValueError):
            br.release_ok("../../outside")
        with self.assertRaises(ValueError):
            br.item_short_id("../../outside", 1)

    def test_partial_item_uses_resume_same_short_id(self):
        base = self.sandbox()
        state = br.make_state(2)
        item = state["items"][1]
        sid = item["short_id"]
        (base / "roteiros" / f"scene_map_{sid}.json").write_text("{}", encoding="utf-8")
        with mock.patch.object(br, "release_ok", return_value=False):
            cmd, mode = br.command_for(item)
        self.assertEqual(mode, "resume")
        self.assertEqual(cmd[-2:], ["--short-id", sid])
        self.assertNotIn("--reuse-short-id", cmd)

    def test_clean_env_does_not_leak_previous_short_transients(self):
        self.sandbox()
        with mock.patch.dict(os.environ, {
            "SHORT_ID": "old", "SAP_REUSE_SHORT_ID": "1",
            "SHORT_TOPIC_EXACT": "old topic", "SHORT_ALLOW_REPEAT_TOPIC": "1",
            "KEEP_ME": "yes",
        }, clear=False):
            env = br.clean_env("new")
        self.assertEqual(env["SHORT_ID"], "new")
        self.assertEqual(env["KEEP_ME"], "yes")
        self.assertNotIn("SAP_REUSE_SHORT_ID", env)
        self.assertNotIn("SHORT_TOPIC_EXACT", env)
        self.assertNotIn("SHORT_ALLOW_REPEAT_TOPIC", env)

    def test_failure_in_middle_does_not_stop_later_items_and_recovers(self):
        self.sandbox()
        state = br.make_state(5)
        attempts = {}
        completed = set()

        def release(sid, env=None):
            return sid in completed

        def run(cmd, **kwargs):
            sid = kwargs["env"]["SHORT_ID"]
            idx = int(sid.rsplit("_", 1)[1])
            attempts[idx] = attempts.get(idx, 0) + 1
            if idx == 3 and attempts[idx] == 1:
                return 1, "MEDIA_STAGE_RUNTIME=EXHAUSTED", False
            completed.add(sid)
            return 0, "ok", False

        with (
            mock.patch.object(br, "release_ok", side_effect=release),
            mock.patch.object(br, "run_logged", side_effect=run),
            mock.patch.object(br.time, "sleep"),
            mock.patch.object(br, "last_stage", return_value="6"),
        ):
            rc = br.execute(state, max_attempts=3, recovery_rounds=2)

        self.assertEqual(rc, 0)
        self.assertEqual([x["status"] for x in state["items"]], ["completed"] * 5)
        self.assertEqual(attempts[3], 2)
        self.assertEqual(attempts[4], 1)
        self.assertEqual(attempts[5], 1)

    def test_two_failures_recover_independently(self):
        self.sandbox()
        state = br.make_state(10)
        completed = set()
        attempts = {}

        def release(sid, env=None):
            return sid in completed

        def run(cmd, **kwargs):
            sid = kwargs["env"]["SHORT_ID"]
            idx = int(sid.rsplit("_", 1)[1])
            attempts[idx] = attempts.get(idx, 0) + 1
            if idx == 2 and attempts[idx] == 1:
                return 1, "provider timeout", False
            if idx == 7 and attempts[idx] == 1:
                return 1, "RENDER_INVALID", False
            completed.add(sid)
            return 0, "ok", False

        with (
            mock.patch.object(br, "release_ok", side_effect=release),
            mock.patch.object(br, "run_logged", side_effect=run),
            mock.patch.object(br.time, "sleep"),
            mock.patch.object(br, "last_stage", return_value="6"),
        ):
            rc = br.execute(state, max_attempts=3, recovery_rounds=2)

        self.assertEqual(rc, 0)
        self.assertEqual(sum(x["status"] == "completed" for x in state["items"]), 10)
        self.assertEqual(attempts[2], 2)
        self.assertEqual(attempts[7], 2)

    def test_global_storage_failure_stops_batch(self):
        self.sandbox()
        state = br.make_state(5)
        with (
            mock.patch.object(br, "release_ok", return_value=False),
            mock.patch.object(br, "run_logged", return_value=(1, "STORAGE_LOW", False)),
            mock.patch.object(br.time, "sleep"),
            mock.patch.object(br, "last_stage", return_value="preflight"),
        ):
            rc = br.execute(state, max_attempts=3, recovery_rounds=2)
        self.assertEqual(rc, 1)
        self.assertEqual(state["items"][0]["status"], "blocked_global")
        self.assertEqual(state["items"][1]["status"], "queued")

    def test_legacy_retry_state_migrates_failed_slot_not_completed_prefix(self):
        self.sandbox()
        data = {
            "version": "BATCH_STATE_2.0_CONTIGUOUS", "batch_id": "x",
            "total": 5, "current": 2, "successes": 2, "failures": 1,
            "status": "retry_pending",
        }
        with (
            mock.patch.object(br, "release_ok", side_effect=lambda sid, env=None: sid in {"x_01", "x_02"}),
            mock.patch.object(br, "artifacts_exist", side_effect=lambda sid: sid == "x_03"),
        ):
            out = br.migrate_legacy(data)
        self.assertEqual([x["status"] for x in out["items"]],
                         ["completed", "completed", "retry_pending", "queued", "queued"])
        self.assertEqual(out["items"][2]["short_id"], "x_03")

    def test_completed_item_is_revalidated_before_skip(self):
        base = self.sandbox()
        state = br.make_state(1)
        item = state["items"][0]
        item["status"] = "completed"
        sid = item["short_id"]
        (base / "roteiros" / f"scene_map_{sid}.json").write_text("{}", encoding="utf-8")
        calls = {"run": 0}

        def fake_run(cmd, **kwargs):
            calls["run"] += 1
            return 1, "RELEASE_BLOCK", False

        with (
            mock.patch.object(br, "release_ok", return_value=False),
            mock.patch.object(br, "run_logged", side_effect=fake_run),
            mock.patch.object(br.time, "sleep"),
            mock.patch.object(br, "last_stage", return_value="release"),
        ):
            br.execute(state, max_attempts=1, recovery_rounds=0)

        self.assertEqual(calls["run"], 1)
        self.assertEqual(item["status"], "failed_permanent")
        self.assertEqual(item["error_class"], "RELEASE_BLOCK")

    def test_interrupted_batch_keeps_completed_prefix_and_continues_at_five(self):
        self.sandbox()
        state = br.make_state(10)
        completed = set()
        for item in state["items"][:4]:
            item["status"] = "completed"
            item["release"] = "PUBLISH"
            completed.add(item["short_id"])
        attempts = []

        def release(sid, env=None):
            return sid in completed

        def run(cmd, **kwargs):
            sid = kwargs["env"]["SHORT_ID"]
            attempts.append(sid)
            completed.add(sid)
            return 0, "ok", False

        with (
            mock.patch.object(br, "release_ok", side_effect=release),
            mock.patch.object(br, "run_logged", side_effect=run),
            mock.patch.object(br.time, "sleep"),
            mock.patch.object(br, "last_stage", return_value="release"),
        ):
            rc = br.execute(state, max_attempts=3, recovery_rounds=1)

        self.assertEqual(rc, 0)
        self.assertEqual(len(attempts), 6)
        self.assertTrue(attempts[0].endswith("_05"))
        self.assertTrue(attempts[-1].endswith("_10"))
        self.assertEqual([x["status"] for x in state["items"]], ["completed"] * 10)

    def test_logged_timeout_terminates_process_group(self):
        base = self.sandbox()
        log_path = base / "logs" / "lotes" / "timeout.log"
        code = (
            "import subprocess,sys,time;"
            "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)']);"
            "print(p.pid,flush=True);time.sleep(30)"
        )
        rc, tail, timed_out = br.run_logged(
            [__import__("sys").executable, "-c", code],
            env=os.environ.copy(),
            log_path=log_path,
            timeout=1,
        )
        self.assertTrue(timed_out)
        self.assertNotEqual(rc, 0)
        child_pid = None
        for line in tail.splitlines():
            if line.strip().isdigit():
                child_pid = int(line.strip())
                break
        self.assertIsNotNone(child_pid)
        deadline = __import__("time").time() + 3
        alive = True
        while __import__("time").time() < deadline:
            try:
                os.kill(child_pid, 0)
            except ProcessLookupError:
                alive = False
                break
            __import__("time").sleep(0.05)
        self.assertFalse(alive, f"child process {child_pid} survived process-group timeout")

    @unittest.skipUnless(Path("/proc").is_dir(), "Linux process state required")
    def test_logged_timeout_kills_stubborn_descendant_after_leader_exits(self):
        base = self.sandbox()
        log_path = base / "logs" / "lotes" / "stubborn-timeout.log"
        pid_path = base / "logs" / "lotes" / "stubborn-child.pid"
        child = (
            "import os,signal,time; from pathlib import Path; "
            "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
            f"Path({str(pid_path)!r}).write_text(str(os.getpid())); "
            "time.sleep(30)"
        )
        leader = (
            "import subprocess,sys,time; "
            f"subprocess.Popen([sys.executable,'-c',{child!r}]); "
            "time.sleep(30)"
        )
        returncode, _tail, timed_out = br.run_logged(
            [__import__("sys").executable, "-c", leader],
            env=os.environ.copy(),
            log_path=log_path,
            timeout=1,
        )
        self.assertTrue(timed_out)
        self.assertNotEqual(returncode, 0)
        self.assertTrue(pid_path.is_file(), "stubborn child did not start")
        child_pid = int(pid_path.read_text(encoding="utf-8"))

        try:
            for _ in range(80):
                stat_path = Path(f"/proc/{child_pid}/stat")
                if not stat_path.exists() or stat_path.read_text().split()[2] == "Z":
                    break
                __import__("time").sleep(0.05)
            else:
                self.fail(
                    f"batch timeout left stubborn descendant {child_pid} alive"
                )
        finally:
            try:
                os.kill(child_pid, 9)
            except ProcessLookupError:
                pass

    def test_state_write_is_atomic_and_valid(self):
        self.sandbox()
        state = br.make_state(5)
        br.save_state(state)
        loaded = br.load_state()
        self.assertEqual(loaded["version"], br.VERSION)
        self.assertEqual(len(loaded["items"]), 5)

    def test_active_batch_lock_blocks_second_runner(self):
        self.sandbox()
        with br.BatchLock():
            with self.assertRaises(RuntimeError):
                with br.BatchLock():
                    pass

    def test_stale_lock_file_content_does_not_block_new_runner(self):
        base = self.sandbox()
        lock = base / "queue" / ".batch_runtime.lock"
        lock.write_text('{"pid":999999,"started_at":"old"}', encoding="utf-8")
        with br.BatchLock():
            self.assertTrue(lock.is_file())

    def test_exact_release_short_id_controls_completion(self):
        self.sandbox()
        state = br.make_state(1)
        item = state["items"][0]
        requested = []
        def rel(sid, env=None):
            requested.append(sid)
            return True
        with mock.patch.object(br, "release_ok", side_effect=rel):
            failure = br.run_item(state, item)
        self.assertIsNone(failure)
        self.assertEqual(item["status"], "completed")
        self.assertTrue(requested)
        self.assertTrue(all(sid == item["short_id"] for sid in requested))


if __name__ == "__main__":
    unittest.main()
