"""Regression tests for malformed and out-of-range supervisor configuration."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ProductionSupervisorConfigTests(unittest.TestCase):
    def load_config(self, overrides: dict[str, str]) -> dict[str, int]:
        env = os.environ.copy()
        env.update(overrides)
        source = (
            "import json, production_supervisor as s; "
            "print(json.dumps({"
            "'scene_count': s.QTD_CENAS, "
            "'width': s.EXPECTED_WIDTH, "
            "'height': s.EXPECTED_HEIGHT, "
            "'fps': s.EXPECTED_FPS, "
            "'duration': s.TARGET_DURATION, "
            "'script_min': s.SCRIPT_MIN_WORDS, "
            "'script_max': s.SCRIPT_MAX_WORDS"
            "}))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", source],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_malformed_numeric_settings_fall_back_to_defaults(self):
        config = self.load_config({
            "SHORT_QTD_CENAS": "many",
            "SAP_STUDIO_WIDTH": "wide",
            "SAP_STUDIO_HEIGHT": "",
            "SAP_STUDIO_FPS": "fast",
            "SAP_STUDIO_DURATION_SECONDS": "long",
            "SAP_STUDIO_SCRIPT_MIN_WORDS": "lots",
            "SAP_STUDIO_SCRIPT_MAX_WORDS": "few",
        })
        self.assertEqual(config, {
            "scene_count": 12,
            "width": 1080,
            "height": 1920,
            "fps": 30,
            "duration": 45,
            "script_min": 105,
            "script_max": 125,
        })

    def test_numeric_settings_are_bounded_and_word_range_remains_consistent(self):
        config = self.load_config({
            "SHORT_QTD_CENAS": "1000",
            "SAP_STUDIO_WIDTH": "1",
            "SAP_STUDIO_HEIGHT": "99999",
            "SAP_STUDIO_FPS": "1",
            "SAP_STUDIO_DURATION_SECONDS": "0",
            "SAP_STUDIO_SCRIPT_MIN_WORDS": "1000",
            "SAP_STUDIO_SCRIPT_MAX_WORDS": "80",
        })
        self.assertEqual(config["scene_count"], 80)
        self.assertEqual(config["width"], 480)
        self.assertEqual(config["height"], 3840)
        self.assertEqual(config["fps"], 20)
        self.assertEqual(config["duration"], 1)
        self.assertEqual(config["script_min"], 1000)
        self.assertEqual(config["script_max"], 1000)


if __name__ == "__main__":
    unittest.main()
