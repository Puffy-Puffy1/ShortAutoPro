import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "release_gate.py"


class ReleaseGateIdSafetyTests(unittest.TestCase):
    def test_unsafe_short_id_is_rejected_before_release_artifact_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "ShortAutoPro"
            base.mkdir()
            escaped_output = root / "escape_release.json"
            env = os.environ.copy()
            env["SHORTAUTOPRO_BASE"] = str(base)
            env["SHORT_ID"] = "../../escape"

            result = subprocess.run(
                [sys.executable, str(SCRIPT)],
                cwd=str(REPO),
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SHORT_ID_INVALID", result.stderr)
            self.assertFalse(escaped_output.exists())


if __name__ == "__main__":
    unittest.main()
