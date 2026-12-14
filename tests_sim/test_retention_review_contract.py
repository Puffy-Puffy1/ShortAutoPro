import sys
import unittest
from unittest import mock

import main
import production_recovery
import resume_short_runtime
import retention_engine


class RetentionReviewContractTests(unittest.TestCase):
    def test_retention_engine_review_keeps_exit_20_contract(self):
        report = {
            "retention_score": 75.2,
            "threshold": 78.0,
            "status": "REVIEW",
            "issues": [],
        }
        with mock.patch.object(sys, "argv", ["retention_engine.py", "--repair", "--enforce"]),              mock.patch.object(retention_engine, "score", side_effect=[dict(report), dict(report)]),              mock.patch.object(retention_engine, "repair_pacing", return_value=[]),              mock.patch.object(retention_engine, "atomic"):
            rc = retention_engine.main()
        self.assertEqual(rc, 20)

    def test_retention_engine_block_remains_fatal(self):
        report = {
            "retention_score": 62.0,
            "threshold": 78.0,
            "status": "BLOCK",
            "issues": ["critical"],
        }
        with mock.patch.object(sys, "argv", ["retention_engine.py", "--enforce"]),              mock.patch.object(retention_engine, "score", return_value=dict(report)),              mock.patch.object(retention_engine, "atomic"):
            rc = retention_engine.main()
        self.assertEqual(rc, 1)

    def test_canonical_pipeline_uses_v2_and_does_not_invoke_legacy_stage6(self):
        calls = []

        class FakePipeline:
            sid = "case"

            def run(self, title, script, *args, **kwargs):
                calls.append((title, script, args, kwargs))
                return 0

        main.stages_before_render(FakePipeline())
        scripts = [x[1] for x in calls]
        self.assertIn("media_engine_v2.py", scripts)
        self.assertIn("render_plan_v2.py", scripts)
        self.assertIn("retention_engine.py", scripts)
        self.assertNotIn("media_stage_runtime.py", scripts)

        plan_index = scripts.index("render_plan_v2.py")
        retention_index = scripts.index("retention_engine.py")
        speech_index = scripts.index("speech_director.py")
        self.assertLess(plan_index, retention_index)
        self.assertLess(retention_index, speech_index)
        retention_call = calls[retention_index]
        self.assertEqual(retention_call[2], ("--repair",))

    def test_release_gate_rejects_missing_or_malformed_retention_evidence(self):
        import release_gate

        self.assertEqual(
            release_gate.retention_report_issues({}),
            ["retention_report_missing"],
        )
        self.assertEqual(
            release_gate.retention_report_issues({"retention_score": 80}),
            ["retention_report_invalid"],
        )
        self.assertEqual(
            release_gate.retention_report_issues({"retention_score": 80, "status": "PASS"}),
            [],
        )

    def test_pre_render_recovery_repairs_only_v2_inputs(self):
        source = open(production_recovery.__file__, encoding="utf-8").read()
        self.assertIn("media_engine_v2.py", source)
        self.assertIn("render_plan_v2.py", source)
        self.assertNotIn("retention_engine.py", source)
        self.assertNotIn("media_stage_runtime.py", source)

    def test_resume_requires_frozen_v2_manifest(self):
        import hashlib
        import json
        import tempfile
        from pathlib import Path
        import media_engine_v2

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            sid = "case"
            (base / "roteiros").mkdir(parents=True)
            (base / "manifests").mkdir(parents=True)
            (base / "imagens" / f"short_{sid}").mkdir(parents=True)
            plan = {
                "schema_version": "render-plan-v2",
                "short_id": sid,
                "scenes": [{"scene_id": str(i)} for i in range(1, 13)],
            }
            (base / "roteiros" / f"pro_edit_plan_{sid}.json").write_text(
                json.dumps(plan), encoding="utf-8"
            )
            rows = []
            for i in range(1, 13):
                asset = base / "imagens" / f"short_{sid}" / f"scene_{i:02d}.jpg"
                asset.write_bytes(b"x" * 2000)
                digest = hashlib.sha256(asset.read_bytes()).hexdigest()
                rows.append({
                    "scene_id": str(i),
                    "scene_number": i,
                    "asset": {
                        "validated": True,
                        "checksum_sha256": digest,
                        "path": str(asset),
                    },
                })
            manifest = {
                "schema_version": "media-manifest-v2",
                "engine_version": "2.0.1",
                "short_id": sid,
                "immutable": True,
                "scene_count": 12,
                "scenes": rows,
            }
            manifest["integrity_sha256"] = media_engine_v2._manifest_integrity(manifest)
            (base / "manifests" / f"media_{sid}.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            with mock.patch.object(resume_short_runtime, "BASE", base),                  mock.patch.dict(sys.modules, {"media_engine_v2": media_engine_v2}):
                self.assertTrue(resume_short_runtime.consolidation_plan_ok(sid))

            manifest["immutable"] = False
            (base / "manifests" / f"media_{sid}.json").write_text(
                json.dumps(manifest), encoding="utf-8"
            )
            with mock.patch.object(resume_short_runtime, "BASE", base):
                self.assertFalse(resume_short_runtime.consolidation_plan_ok(sid))



class RetentionPacingActionTests(unittest.TestCase):
    def test_missing_retention_report_is_unavailable_not_a_pacing_defect(self):
        import release_gate

        self.assertEqual(
            release_gate.retention_report_issues({}),
            ["retention_report_missing"],
        )
        self.assertEqual(
            release_gate.retention_repair_actions({}, 75.0),
            ["retention_analysis_unavailable"],
        )

    def test_malformed_retention_report_never_requests_pacing_repair(self):
        import release_gate

        report = {"retention_score": 140, "status": "PASS"}
        self.assertEqual(
            release_gate.retention_report_issues(report),
            ["retention_report_invalid"],
        )
        self.assertEqual(
            release_gate.retention_repair_actions(report, 75.0),
            ["retention_analysis_unavailable"],
        )

    def test_explicit_retention_block_cannot_be_hidden_by_weighted_score(self):
        import release_gate

        blocked = {"retention_score": 62.0, "status": "BLOCK"}
        review = {"retention_score": 74.0, "status": "REVIEW"}

        self.assertEqual(release_gate.retention_report_issues(blocked), [])
        self.assertEqual(
            release_gate.retention_release_blockers(blocked),
            ["retention_report_blocked"],
        )
        self.assertEqual(release_gate.retention_release_blockers(review), [])
        # A measured low score remains eligible for the existing bounded repair.
        self.assertEqual(
            release_gate.retention_repair_actions(blocked, 62.0),
            ["repair_pacing"],
        )

    def test_single_release_decision_never_hides_critical_blockers(self):
        import release_gate

        retention_blockers = release_gate.retention_release_blockers(
            {"retention_score": 62.0, "status": "BLOCK"}
        )
        self.assertEqual(
            release_gate.release_decision(96.0, retention_blockers),
            "BLOCK",
        )
        self.assertEqual(release_gate.release_decision(96.0, []), "PUBLISH")
        self.assertEqual(release_gate.release_decision(84.0, []), "ACCEPTABLE")
        self.assertEqual(release_gate.release_decision(74.0, []), "REPAIR")
        self.assertEqual(release_gate.release_decision(60.0, []), "BLOCK")

    def test_measured_low_retention_requests_pacing_repair(self):
        import release_gate

        report = {"retention_score": 74.0, "status": "REVIEW"}
        self.assertEqual(
            release_gate.retention_repair_actions(report, 74.0),
            ["repair_pacing"],
        )

    def test_measured_healthy_retention_does_not_request_pacing_repair(self):
        import release_gate

        report = {"retention_score": 88.0, "status": "PASS"}
        self.assertEqual(
            release_gate.retention_repair_actions(report, 88.0),
            [],
        )

    def test_pass_below_release_band_does_not_request_unperformed_repair(self):
        import release_gate

        # The retention engine passes at 78.0; the release score's 80-point
        # band must not independently request a repair the engine did not run.
        report = {"retention_score": 78.8, "threshold": 78.0, "status": "PASS"}
        self.assertEqual(
            release_gate.retention_repair_actions(report, 78.8),
            [],
        )

    def test_review_below_retention_threshold_requests_pacing_repair(self):
        import release_gate

        report = {"retention_score": 77.9, "threshold": 78.0, "status": "REVIEW"}
        self.assertEqual(
            release_gate.retention_repair_actions(report, 77.9),
            ["repair_pacing"],
        )


    def test_pacing_repair_changes_timing_without_rewriting_content(self):
        import json
        import tempfile
        from pathlib import Path

        scene = {
            "scene_id": "1",
            "segment": "A expedição alcançou a montanha durante a madrugada.",
            "narration": "A expedição alcançou a montanha durante a madrugada.",
            "query": "archival expedition in snowy mountains",
            "must_have": ["mountain", "snow"],
            "avoid": ["modern buildings"],
            "pace_multiplier": 1.0,
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            plan_path = Path(temp_dir) / "edit_plan.json"
            plan_path.write_text(
                json.dumps({"scenes": [scene]}),
                encoding="utf-8",
            )

            with mock.patch.object(retention_engine, "PLAN", plan_path):
                changes = retention_engine.repair_pacing(
                    {"issues": ["pacing_variety_low"]}
                )

            updated = json.loads(plan_path.read_text(encoding="utf-8"))

        updated_scene = updated["scenes"][0]
        self.assertEqual(updated_scene["pace_multiplier"], 0.88)
        self.assertEqual(
            {key: value for key, value in updated_scene.items() if key != "pace_multiplier"},
            {key: value for key, value in scene.items() if key != "pace_multiplier"},
        )
        self.assertEqual(len(changes), 1)
        self.assertEqual(updated["retention_repair"]["changes"], changes)


if __name__ == "__main__":
    unittest.main()
