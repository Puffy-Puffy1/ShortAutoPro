import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import resume_short_runtime as resume


class LatestProductionSelectionTests(unittest.TestCase):
    def _write_state(self, root: Path, filename: str, payload: dict, modified: float):
        path = root / filename
        path.write_text(json.dumps(payload), encoding="utf-8")
        os.utime(path, (modified, modified))
        return path

    def test_latest_pipeline_state_returns_short_id_not_prefixed_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self._write_state(
                state_dir,
                "production_alpha.json",
                {"short_id": "production_alpha", "production_status": "SUCCESS"},
                100,
            )
            self._write_state(
                state_dir,
                "pipeline_production_alpha.json",
                {"short_id": "production_alpha", "status": "RUNNING"},
                200,
            )

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "production_alpha")

    def test_running_pipeline_state_overrides_stale_evolution_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self._write_state(
                state_dir,
                "reused_short.json",
                {"short_id": "reused_short", "production_status": "SUCCESS"},
                300,
            )
            self._write_state(
                state_dir,
                "pipeline_reused_short.json",
                {"short_id": "reused_short", "status": "RUNNING"},
                200,
            )

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "reused_short")

    def test_pipeline_state_alone_can_identify_an_interrupted_production(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self._write_state(
                state_dir,
                "pipeline_interrupted_01.json",
                {"short_id": "interrupted_01", "status": "RUNNING"},
                300,
            )

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "interrupted_01")

    def test_running_evolution_stage_overrides_older_pipeline_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self._write_state(
                state_dir,
                "pipeline_resuming_case.json",
                {"short_id": "resuming_case", "status": "SUCCESS"},
                100,
            )
            self._write_state(
                state_dir,
                "resuming_case.json",
                {
                    "short_id": "resuming_case",
                    "production_status": "SUCCESS",
                    "stages": {"render_engine_v2.py": {"status": "RUNNING"}},
                },
                300,
            )

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "resuming_case")

    def test_newer_pipeline_success_overrides_older_evolution_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self._write_state(
                state_dir,
                "completed_case.json",
                {"short_id": "completed_case", "production_status": "FAILED"},
                100,
            )
            self._write_state(
                state_dir,
                "pipeline_completed_case.json",
                {"short_id": "completed_case", "status": "SUCCESS"},
                300,
            )

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "completed_case")

    def test_latest_incomplete_skips_newer_successful_productions(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self._write_state(
                state_dir,
                "older_failed.json",
                {"short_id": "older_failed", "production_status": "FAILED"},
                100,
            )
            self._write_state(
                state_dir,
                "newer_success.json",
                {"short_id": "newer_success", "production_status": "SUCCESS"},
                300,
            )
            self._write_state(
                state_dir,
                "current_running.json",
                {"short_id": "current_running", "production_status": "RUNNING"},
                200,
            )

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "current_running")

    def test_latest_production_is_returned_when_every_state_is_successful(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self._write_state(
                state_dir,
                "completed_old.json",
                {"short_id": "completed_old", "production_status": "SUCCESS"},
                100,
            )
            self._write_state(
                state_dir,
                "completed_latest.json",
                {"short_id": "completed_latest", "production_status": "SUCCESS"},
                200,
            )

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "completed_latest")

    def test_evolution_id_starting_with_pipeline_prefix_is_not_misclassified(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self._write_state(
                state_dir,
                "pipeline_project.json",
                {"short_id": "pipeline_project", "production_status": "SUCCESS"},
                300,
            )
            self._write_state(
                state_dir,
                "current_incomplete.json",
                {"short_id": "current_incomplete", "production_status": "FAILED"},
                200,
            )

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "current_incomplete")

    def test_corrupt_newer_pipeline_state_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            good = self._write_state(
                state_dir,
                "pipeline_good_id.json",
                {"short_id": "good_id", "status": "RUNNING"},
                100,
            )
            corrupt = state_dir / "pipeline_corrupt.json"
            corrupt.write_text("{not-json", encoding="utf-8")
            os.utime(corrupt, (400, 400))

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "good_id")

    def test_pipeline_state_without_embedded_short_id_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self._write_state(
                state_dir,
                "pipeline_identityless.json",
                {"status": "RUNNING"},
                400,
            )
            self._write_state(
                state_dir,
                "valid_production.json",
                {"short_id": "valid_production", "production_status": "FAILED"},
                100,
            )

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "valid_production")

    def test_invalid_or_mismatched_state_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self._write_state(
                state_dir,
                "pipeline_bad_name.json",
                {"short_id": "../outside", "status": "RUNNING"},
                300,
            )
            self._write_state(
                state_dir,
                "filename_id.json",
                {"short_id": "different_id", "production_status": "FAILED"},
                200,
            )
            self._write_state(
                state_dir,
                "pipeline_filename_id.json",
                {"short_id": "other_valid_id", "status": "RUNNING"},
                400,
            )
            self._write_state(
                state_dir,
                "pipeline_good_id.json",
                {"short_id": "good_id", "status": "RUNNING"},
                100,
            )

            with mock.patch.object(resume.evo, "STATE_DIR", state_dir):
                self.assertEqual(resume.latest_incomplete(), "good_id")


if __name__ == "__main__":
    unittest.main()
