"""Boundary tests for the canonical script-generation runtime."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ScriptRuntimeBoundaryTests(unittest.TestCase):
    def run_probe(self, overrides: dict[str, str], source: str) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env.update(overrides)
        return subprocess.run(
            [sys.executable, "-c", source],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    def test_unsafe_short_id_is_rejected_before_runtime_starts(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_probe(
                {
                    "SHORTAUTOPRO_BASE": tmp,
                    "SHORT_ID": "../outside",
                },
                "import script_runtime",
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SCRIPT_RUNTIME_ID_INVALID", result.stdout + result.stderr)
            self.assertFalse((Path(tmp).parent / "topic_../outside.txt").exists())

    def test_malformed_recovery_limit_uses_safe_default(self):
        result = self.run_probe(
            {
                "SHORT_ID": "safe_id",
                "SAP_SCRIPT_TOPIC_RECOVERIES": "several",
            },
            "import script_runtime; print(script_runtime.MAX_TOPIC_RECOVERIES)",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip().splitlines()[-1], "3")

    def test_recovery_limit_is_clamped_to_supported_range(self):
        for value, expected in (("0", "1"), ("99", "5")):
            with self.subTest(value=value):
                result = self.run_probe(
                    {
                        "SHORT_ID": "safe_id",
                        "SAP_SCRIPT_TOPIC_RECOVERIES": value,
                    },
                    "import script_runtime; print(script_runtime.MAX_TOPIC_RECOVERIES)",
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout.strip().splitlines()[-1], expected)


if __name__ == "__main__":
    unittest.main()
