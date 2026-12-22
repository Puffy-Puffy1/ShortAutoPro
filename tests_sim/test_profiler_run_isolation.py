import tempfile
import unittest
from pathlib import Path
from unittest import mock

import production_profiler


class ProfilerRunIsolationTests(unittest.TestCase):
    def test_latest_run_is_selected(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp)
            with mock.patch.object(production_profiler, "REPORT_DIR", report_dir):
                production_profiler.begin_run("abc", "run-1")
                production_profiler.record("media_stage", 100, short_id="abc", category="stage")
                production_profiler.begin_run("abc", "run-2")
                production_profiler.record("media_stage", 20, short_id="abc", category="stage")

                self.assertEqual(production_profiler.latest_run_id("abc"), "run-2")
                rows = production_profiler.summarize("abc", run_id="run-2")
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["count"], 1)
                self.assertAlmostEqual(rows[0]["total_seconds"], 20.0)

    def test_history_can_still_aggregate_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp)
            with mock.patch.object(production_profiler, "REPORT_DIR", report_dir):
                production_profiler.begin_run("abc", "run-1")
                production_profiler.record("media_stage", 100, short_id="abc", category="stage")
                production_profiler.begin_run("abc", "run-2")
                production_profiler.record("media_stage", 20, short_id="abc", category="stage")

                rows = production_profiler.summarize("abc")
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["count"], 2)
                self.assertAlmostEqual(rows[0]["total_seconds"], 120.0)

    def test_resource_metrics_are_aggregated_for_render_stages(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(production_profiler, "REPORT_DIR", Path(tmp)):
                production_profiler.begin_run("abc", "run-metrics")
                production_profiler.record(
                    "scene_encode", 2.0, short_id="abc", category="render_process",
                    resource_metrics_available=True, cpu_user_seconds=1.25,
                    cpu_system_seconds=0.25, peak_rss_mb=72.5, sample_count=8,
                )
                production_profiler.record(
                    "scene_encode", 3.0, short_id="abc", category="render_process",
                    resource_metrics_available=True, cpu_user_seconds=1.0,
                    cpu_system_seconds=0.5, peak_rss_mb=80.0, sample_count=9,
                )
                rows = production_profiler.summarize("abc", run_id="run-metrics")
            row = next(item for item in rows if item["name"] == "scene_encode")
            self.assertEqual(row["count"], 2)
            self.assertAlmostEqual(row["cpu_seconds"], 3.0)
            self.assertAlmostEqual(row["peak_rss_mb"], 80.0)
            self.assertEqual(row["resource_samples"], 17)

    def test_profiler_rejects_unsafe_ids_before_path_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_dir = Path(tmp) / "reports"
            with mock.patch.object(production_profiler, "REPORT_DIR", report_dir):
                with self.assertRaises(ValueError):
                    production_profiler._path("../../outside")
                with self.assertRaises(ValueError):
                    production_profiler.begin_run("../outside")
                production_profiler.record("unsafe", 1, short_id="../../outside")
            self.assertFalse(report_dir.exists())

    def test_resume_starts_profile_run(self):
        text = Path("resume_after_semantic_fix.py").read_text(encoding="utf-8")
        self.assertIn("profile_begin_run(sid)", text)
        self.assertIn("PROFILE_RUN_ID=", text)


if __name__ == "__main__":
    unittest.main()
