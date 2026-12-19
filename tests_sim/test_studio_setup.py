#!/usr/bin/env python3
import shutil
import stat
import tempfile
import unittest
from pathlib import Path

from tools.ensure_local_config import ensure_local_config


ROOT = Path(__file__).resolve().parents[1]


class TermuxFreshInstallConfigTests(unittest.TestCase):
    def test_tracked_template_contains_no_active_assignments(self):
        template = ROOT / "config.example.sh"
        self.assertTrue(template.is_file())
        active = [
            line.strip()
            for line in template.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        self.assertEqual(active, [])

    def test_creates_private_config_from_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shutil.copy2(ROOT / "config.example.sh", base / "config.example.sh")

            created = ensure_local_config(base)

            self.assertTrue(created)
            config = base / "config.sh"
            self.assertEqual(
                config.read_bytes(),
                (base / "config.example.sh").read_bytes(),
            )
            self.assertEqual(stat.S_IMODE(config.stat().st_mode), 0o600)

    def test_existing_user_config_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            shutil.copy2(ROOT / "config.example.sh", base / "config.example.sh")
            config = base / "config.sh"
            original = b'export GEMINI_API_KEY="local-secret-value"\n'
            config.write_bytes(original)

            created = ensure_local_config(base)

            self.assertFalse(created)
            self.assertEqual(config.read_bytes(), original)

    def test_missing_template_fails_without_creating_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                ensure_local_config(base)
            self.assertFalse((base / "config.sh").exists())

    def test_termux_installer_runs_config_bootstrap_before_preflight(self):
        setup = (ROOT / "termux_setup.sh").read_text(encoding="utf-8")
        bootstrap = 'python "$BASE/tools/ensure_local_config.py" --base "$BASE"'
        self.assertIn(bootstrap, setup)
        self.assertLess(setup.index(bootstrap), setup.index('bash "$BASE/preflight_check.sh"'))

    def test_preflight_and_health_check_track_the_bootstrap_tool(self):
        preflight = (ROOT / "preflight_check.sh").read_text(encoding="utf-8")
        health = (ROOT / "health_check.sh").read_text(encoding="utf-8")
        self.assertIn("tools/ensure_local_config.py", preflight)
        self.assertIn("tools/ensure_local_config.py", health)


if __name__ == "__main__":
    unittest.main()
