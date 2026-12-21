"""Verify artifact-producing stages reject unsafe SHORT_ID values before path use."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
STAGES = (
    "audio",
    "legenda_dinamica",
    "speech_director",
    "scene_director",
    "hook_engine",
    "hook_runtime",
    "narrative_director",
    "cold_open_director",
    "used_topic",
    "quality_check",
    "production_supervisor",
    "caption_layout_guard",
    "topic_engine_runtime",
    "topic_engine",
    "production_manifest",
    "storage_manager",
    "audio_finalizer",
    "documentary_director",
    "editorial_continuity",
    "editorial_gate",
    "final_quality",
    "multi_asset_director",
    "professional_edit_director",
    "publish_pack",
    "post_script_truth_lock",
    "publish_integrity_gate",
    "sound_design_engine",
    "source_ledger",
    "motion_director",
    "professional_caption_director",
    "professional_edit_repair",
    "rhythm_director",
    "scene_truth_refiner_6_7",
    "semantic_integrity_gate",
    "scene_lossless_repair",
    "media_master_gate",
    "media_stage_runtime",
    "roteiro",
    "retention_engine",
    "midia",
    "register_topic",
    "professional_quality_gate",
    "v6_professional",
    "video_professional",
    "visual_director",
    "visual_qa",
    "visual_continuity_engine",
    "visual_media_refresh",
    "visual_score_engine",
    "visual_shot_bridge",
    "visual_query_guard",
)

CLI_STAGES = (
    ("shortauto_brain", "prepare"),
    ("shortauto_director_ai",),
    ("shortauto_intelligence_layer", "pre"),
    ("shortauto_repair_engine",),
    ("production_doctor",),
    ("production_center", "status"),
    ("resume_after_semantic_fix",),
    ("shortautopro_evolution_core", "checkpoint", "--stage", "boundary", "--status", "start"),
)


class RuntimeShortIdBoundaryTests(unittest.TestCase):
    def test_shared_validator_accepts_only_canonical_artifact_ids(self):
        import runtime_config

        with patch.dict(os.environ, {"SHORT_ID": "safe_2026-12-21"}):
            self.assertEqual(runtime_config.env_short_id(), "safe_2026-12-21")
        with patch.dict(os.environ, {"SHORT_ID": "A" * 80}):
            self.assertEqual(runtime_config.env_short_id(), "A" * 80)
        for invalid in ("", "../outside", "two/parts", "has.dot", "A" * 81):
            with self.subTest(invalid=invalid), patch.dict(os.environ, {"SHORT_ID": invalid}):
                with self.assertRaises(SystemExit) as raised:
                    runtime_config.env_short_id()
                self.assertIn("SHORT_ID_INVALID", str(raised.exception))

    def test_path_building_stages_reject_unsafe_id_before_initializing_artifacts(self):
        for module in STAGES:
            with self.subTest(module=module), tempfile.TemporaryDirectory() as temp:
                base = Path(temp)
                env = os.environ.copy()
                env.update({
                    "SHORTAUTOPRO_BASE": str(base),
                    "SHORT_ID": "../outside",
                })
                proc = subprocess.run(
                    [sys.executable, "-c", f"import {module}"],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                    check=False,
                )
                self.assertNotEqual(
                    proc.returncode, 0,
                    f"{module} accepted an unsafe SHORT_ID",
                )
                self.assertIn(
                    "SHORT_ID_INVALID",
                    proc.stdout + "\n" + proc.stderr,
                    f"{module} failed for an unrelated reason: {proc.stdout}\n{proc.stderr}",
                )
                self.assertFalse(
                    (base / "audios").exists(),
                    f"{module} created artifacts before ID validation",
                )


    def test_visual_state_helpers_reject_unsafe_ids_before_path_access(self):
        code = """
import os
import visual_engine_unified as unified
import visual_selection_engine_v4 as vse
os.environ["SHORT_ID"] = "../outside"

checks = (
    (unified._sid, ({"short_id": "../outside"},)),
    (unified._state_path, ("../outside",)),
    (unified._selection_path, ("../outside",)),
    (vse.load_state, ("../outside",)),
    (vse.save_state, ("../outside", {})),
    (vse.write_audit, ("../outside", 1, {})),
    (vse.choose_from_context, ({}, {}, "chosen")),
)
for function, args in checks:
    try:
        function(*args)
    except ValueError:
        continue
    raise SystemExit(f"unsafe ID accepted by {function.__name__}")
print("VISUAL_SHORT_ID_BOUNDARY=PASS")
"""
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            env = os.environ.copy()
            env.update({
                "SHORTAUTOPRO_BASE": str(base),
                "SHORT_ID": "safe_default",
                "SAP_VSE4": "1",
            })
            proc = subprocess.run(
                [sys.executable, "-c", code],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                proc.returncode, 0,
                f"visual path boundary failed: {proc.stdout}\\n{proc.stderr}",
            )
            self.assertIn("VISUAL_SHORT_ID_BOUNDARY=PASS", proc.stdout)
            self.assertFalse((base / "temp").exists())
            self.assertFalse((base / "manifests" / "vse4").exists())

    def test_cli_sidecars_reject_unsafe_ids_before_writing_reports(self):
        for module, *command in CLI_STAGES:
            with self.subTest(module=module), tempfile.TemporaryDirectory() as temp:
                base = Path(temp)
                env = os.environ.copy()
                env.update({
                    "SHORTAUTOPRO_BASE": str(base),
                    "SHORT_ID": "safe_default",
                })
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(ROOT / f"{module}.py"),
                        *command,
                        "--short-id",
                        "../outside",
                    ],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=20,
                    check=False,
                )
                self.assertNotEqual(
                    proc.returncode, 0,
                    f"{module} accepted an unsafe CLI SHORT_ID",
                )
                self.assertIn(
                    "SHORT_ID",
                    (proc.stdout + "\n" + proc.stderr).upper(),
                    f"{module} failed for an unrelated reason: {proc.stdout}\\n{proc.stderr}",
                )
                self.assertFalse(
                    (base / "manifests" / "outside.json").exists(),
                    f"{module} wrote an artifact for an unsafe ID",
                )



if __name__ == "__main__":
    unittest.main()
