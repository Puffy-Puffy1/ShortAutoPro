import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import render_plan_v2


class RenderPlanV2Tests(unittest.TestCase):
    def write_inputs(self, base: Path, sid: str) -> None:
        routes = base / "roteiros"
        routes.mkdir(parents=True, exist_ok=True)
        scenes = [
            {"scene": 1, "scene_id": "01", "segment": "Abertura", "words": 8},
            {"scene": 2, "scene_id": "02", "segment": "Desenvolvimento", "words": 12},
            {"scene": 3, "scene_id": "03", "segment": "Encerramento", "words": 10},
        ]
        motion = [
            {
                "scene": 1, "visual_mode": "environment", "shot_type": "wide", "narrative_role": "hook",
                "media_type": "photo", "motion_profile": "wide_drift_right",
                "zoom_start": 1.015, "zoom_end": 1.045, "pan": "right",
                "intensity": 2,
            },
            {
                "scene": 2, "visual_mode": "human_context", "shot_type": "portrait", "narrative_role": "evidence",
                "media_type": "photo", "motion_profile": "portrait_push",
                "zoom_start": 1.0, "zoom_end": 1.035, "pan": "center",
                "intensity": 2,
            },
            {
                "scene": 3, "visual_mode": "environment", "shot_type": "wide", "narrative_role": "conclusion",
                "media_type": "video", "motion_profile": "native_video",
                "zoom_start": 1.0, "zoom_end": 1.0, "pan": "none",
                "intensity": 0,
            },
        ]
        (routes / f"scene_map_{sid}.json").write_text(
            json.dumps({"short_id": sid, "scenes": scenes}),
            encoding="utf-8",
        )
        (routes / f"motion_plan_{sid}.json").write_text(
            json.dumps({
                "short_id": sid,
                "version": "4.0",
                "scene_count": len(motion),
                "scenes": motion,
            }),
            encoding="utf-8",
        )

    def test_plan_is_deterministic_and_preserves_motion_director_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sid = "PLAN_TEST"
            self.write_inputs(base, sid)
            with mock.patch.object(render_plan_v2, "BASE", base):
                self.assertEqual(render_plan_v2.main(sid), 0)
                output = base / "roteiros" / f"pro_edit_plan_{sid}.json"
                first = output.read_text(encoding="utf-8")
                plan = json.loads(first)
                self.assertEqual(render_plan_v2.main(sid), 0)
                second = output.read_text(encoding="utf-8")

            self.assertEqual(first, second)
            self.assertEqual(plan["motion_source_version"], "4.0")
            self.assertEqual(plan["scene_count"], 3)
            self.assertEqual(plan["scenes"][0]["narrative_role"], "hook")\n            self.assertEqual(plan["scenes"][0]["motion_profile"], "wide_drift_right")
            self.assertEqual(plan["scenes"][0]["pan"], "right")
            self.assertAlmostEqual(plan["scenes"][0]["zoom_end"], 1.045)
            self.assertEqual(plan["scenes"][1]["shot_type"], "portrait")\n            self.assertEqual(plan["scenes"][1]["narrative_role"], "evidence")
            self.assertEqual(plan["scenes"][1]["pan"], "center")
            self.assertEqual(plan["scenes"][2]["media_type"], "video")\n            self.assertEqual(plan["scenes"][2]["narrative_role"], "conclusion")
            self.assertEqual(plan["scenes"][2]["pan"], "none")
            self.assertEqual(plan["scenes"][2]["zoom_start"], 1.0)
            self.assertEqual(plan["scenes"][2]["zoom_end"], 1.0)

    def test_plan_fails_closed_when_motion_plan_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sid = "MISSING_MOTION"
            routes = base / "roteiros"
            routes.mkdir()
            (routes / f"scene_map_{sid}.json").write_text(
                json.dumps({"scenes": [{"scene": 1, "scene_id": "01"}]}),
                encoding="utf-8",
            )
            with unittest.mock.patch.object(render_plan_v2, "BASE", base):
                self.assertEqual(render_plan_v2.main(sid), 1)
            self.assertFalse((routes / f"pro_edit_plan_{sid}.json").exists())

    def test_plan_rejects_motion_plan_with_different_scene_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sid = "MISMATCH"
            self.write_inputs(base, sid)
            motion_path = base / "roteiros" / f"motion_plan_{sid}.json"
            motion = json.loads(motion_path.read_text(encoding="utf-8"))
            motion["scenes"].pop()
            motion_path.write_text(json.dumps(motion), encoding="utf-8")
            with unittest.mock.patch.object(render_plan_v2, "BASE", base):
                self.assertEqual(render_plan_v2.main(sid), 1)
            self.assertFalse((base / "roteiros" / f"pro_edit_plan_{sid}.json").exists())


if __name__ == "__main__":
    unittest.main()
