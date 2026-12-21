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


if __name__ == "__main__":
    unittest.main()
