import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import resume_short_runtime as resume

ROOT = Path(__file__).resolve().parents[1]


class ExtremeResumeHarmonyRound8Tests(unittest.TestCase):
    def test_resume_render_probe_uses_guarded_output(self):
        text = (ROOT / "resume_short_runtime.py").read_text(encoding="utf-8")
        self.assertIn("check_output_group", text)
        self.assertNotIn("subprocess.check_output(", text)

    def test_resume_download_export_is_atomic_and_size_verified(self):
        text = (ROOT / "resume_short_runtime.py").read_text(encoding="utf-8")
        self.assertIn("shutil.copyfileobj(src, dst, length=1024 * 1024)", text)
        self.assertIn("os.fsync(dst.fileno())", text)
        self.assertIn('raise RuntimeError("exportação resume incompleta")', text)
        self.assertIn("os.replace(tmp, target)", text)
        self.assertNotIn("shutil.copy2(final, target)", text)

    def test_resume_latest_state_scan_tolerates_disappearing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing_stat = root / "missing_stat.json"
            missing_read = root / "missing_read.json"
            valid = root / "valid_id.json"
            valid.write_text(
                json.dumps({"short_id": "valid_id", "production_status": "FAILED"}),
                encoding="utf-8",
            )

            class StateDirectory:
                def is_dir(self):
                    return True

                def glob(self, _pattern):
                    return iter((missing_stat, missing_read, valid))

            original_stat = Path.stat
            original_read_text = Path.read_text

            def stat_with_disappearing_file(path, *args, **kwargs):
                if path == missing_stat:
                    raise FileNotFoundError(path)
                return original_stat(path, *args, **kwargs)

            def read_with_disappearing_file(path, *args, **kwargs):
                if path == missing_read:
                    raise FileNotFoundError(path)
                return original_read_text(path, *args, **kwargs)

            with (
                patch.object(resume.evo, "STATE_DIR", StateDirectory()),
                patch.object(Path, "stat", new=stat_with_disappearing_file),
                patch.object(Path, "read_text", new=read_with_disappearing_file),
            ):
                self.assertEqual(resume.latest_incomplete(), "valid_id")


if __name__ == "__main__":
    unittest.main()
