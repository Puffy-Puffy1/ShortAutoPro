import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import client_job_runner as cjr


class ClientJobStatusReportingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.old_base = cjr.BASE
        self.old_jobs = cjr.JOBS
        self.old_profile_run = cjr.PROFILE_RUN
        cjr.BASE = self.base
        cjr.JOBS = self.base / "reports" / "evolution" / "client_jobs"
        cjr.PROFILE_RUN = self.base / "profile_run.sh"
        cjr.PROFILE_RUN.write_text("#!/usr/bin/env bash\n", encoding="utf-8")

    def tearDown(self):
        cjr.BASE = self.old_base
        cjr.JOBS = self.old_jobs
        cjr.PROFILE_RUN = self.old_profile_run
        self.temp.cleanup()

    def test_client_job_lock_blocks_a_second_runner_for_same_job(self):
        with cjr.ClientJobLock("job_lock"):
            contender = cjr.ClientJobLock("job_lock")
            with self.assertRaisesRegex(RuntimeError, "CLIENT_JOB_LOCK_ACTIVE"):
                contender.__enter__()
            self.assertIsNone(contender.handle)

        with cjr.ClientJobLock("job_lock"):
            self.assertTrue((self.base / ".locks" / "client_jobs" / "job_lock.lock").is_file())

    def test_client_job_lock_allows_different_jobs(self):
        with cjr.ClientJobLock("job_one"):
            with cjr.ClientJobLock("job_two"):
                self.assertTrue((self.base / ".locks" / "client_jobs" / "job_one.lock").is_file())
                self.assertTrue((self.base / ".locks" / "client_jobs" / "job_two.lock").is_file())

    def test_client_job_lock_validates_id_before_creating_lock_directory(self):
        with self.assertRaises(ValueError):
            cjr.ClientJobLock("../outside")
        self.assertFalse((self.base / ".locks").exists())

    def test_runner_reloads_current_job_state_after_acquiring_lock(self):
        stored_job = {
            "job_id": "job_fresh",
            "client": "teste",
            "topic": "Caso real",
            "topic_mode": "exact",
            "quantity": 1,
            "language": "pt-BR",
            "profile": "default",
            "status": "PASS",
            "items": [{
                "index": 1,
                "short_id": "client_job_fresh_001",
                "status": "PASS",
            }],
        }
        stale_snapshot = json.loads(json.dumps(stored_job))
        stale_snapshot["status"] = "QUEUED"
        stale_snapshot["items"][0]["status"] = "PENDING"
        path = cjr.JOBS / "job_fresh.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(stored_job), encoding="utf-8")

        with mock.patch.object(cjr, "output_ok", return_value=True):
            rc = cjr.run_job(path, stale_snapshot, execute=False)

        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(rc, 0)
        self.assertEqual(saved["status"], "PASS")
        self.assertEqual(saved["items"][0]["status"], "PASS")

    def test_explicit_job_id_cannot_traverse_outside_jobs_directory(self):
        outside = self.base / "outside.json"
        original = '{"safe": true}'
        outside.write_text(original, encoding="utf-8")
        cjr.JOBS.mkdir(parents=True)
        with self.assertRaises(SystemExit):
            cjr.load_job("../outside")
        self.assertEqual(outside.read_text(encoding="utf-8"), original)

    def test_default_job_discovery_rejects_symlink_escape(self):
        cjr.JOBS.mkdir(parents=True)
        outside = self.base / "outside.json"
        outside.write_text('{"safe": true}', encoding="utf-8")
        (cjr.JOBS / "linked.json").symlink_to(outside)
        with self.assertRaises(SystemExit):
            cjr.load_job(None)

    def test_unsafe_production_id_is_rejected_before_job_status_is_written(self):
        job = {
            "job_id": "job_safe",
            "client": "teste",
            "topic": "Caso real",
            "quantity": 1,
            "language": "pt-BR",
            "profile": "default",
            "status": "QUEUED",
            "items": [{"index": 1, "short_id": "../outside", "status": "PENDING"}],
        }
        path = cjr.JOBS / "job_safe.json"
        path.parent.mkdir(parents=True)
        original = json.dumps(job)
        path.write_text(original, encoding="utf-8")
        with self.assertRaises(SystemExit):
            cjr.run_job(path, job, execute=True)
        self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_output_check_fails_closed_for_unsafe_short_id(self):
        cjr.BASE = self.base
        self.assertFalse(cjr.output_ok("../outside"))

    def test_job_file_name_must_match_validated_job_id(self):
        job = {
            "job_id": "job_expected",
            "client": "teste",
            "topic": "Caso real",
            "quantity": 1,
            "language": "pt-BR",
            "profile": "default",
            "items": [],
        }
        path = cjr.JOBS / "different_name.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(job), encoding="utf-8")
        with self.assertRaises(SystemExit):
            cjr.run_job(path, job, execute=False)

    def test_dry_run_preserves_pass_when_all_items_already_approved(self):
        job = {
            "job_id": "job_done",
            "client": "teste",
            "topic": "Caso real",
            "topic_mode": "exact",
            "quantity": 1,
            "language": "pt-BR",
            "profile": "true_crime",
            "status": "PASS",
            "items": [
                {
                    "index": 1,
                    "short_id": "client_job_done_001",
                    "status": "PASS",
                }
            ],
        }
        path = cjr.JOBS / "job_done.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(job), encoding="utf-8")

        with patch.object(cjr, "output_ok", return_value=True):
            rc = cjr.run_job(path, job, execute=False)

        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(rc, 0)
        self.assertEqual(saved["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
