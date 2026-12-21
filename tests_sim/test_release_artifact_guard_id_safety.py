import tempfile
import unittest
from pathlib import Path
from unittest import mock

import release_artifact_guard


class ReleaseArtifactGuardIdSafetyTests(unittest.TestCase):
    def test_unsafe_id_is_blocked_before_any_artifact_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with (
                mock.patch.object(release_artifact_guard, "BASE", base),
                mock.patch.object(release_artifact_guard, "MANIFESTS", base / "manifests"),
                mock.patch.object(
                    release_artifact_guard,
                    "load_dict",
                    side_effect=AssertionError("artifact read must not occur"),
                ),
            ):
                self.assertEqual(
                    release_artifact_guard.validate("../../outside"),
                    (False, "short_id_invalid"),
                )
            self.assertFalse((base / "outside.json").exists())

    def test_empty_id_keeps_specific_block_reason(self):
        self.assertEqual(
            release_artifact_guard.validate(""),
            (False, "short_id_empty"),
        )

    def test_valid_production_ids_reach_artifact_validation(self):
        with mock.patch.object(release_artifact_guard, "load_dict", return_value={} ) as load:
            ok, reason = release_artifact_guard.validate("production_run-01")
        self.assertFalse(ok)
        self.assertEqual(reason, "release_files_missing_or_invalid")
        self.assertEqual(load.call_count, 3)


if __name__ == "__main__":
    unittest.main()
