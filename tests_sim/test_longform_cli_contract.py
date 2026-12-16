import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import longform_runtime
import main


class LongformCliContractTests(unittest.TestCase):
    def test_run_id_accepts_safe_identifiers(self):
        self.assertEqual(longform_runtime.validate_run_id("long_20261216_abc-123"), "long_20261216_abc-123")

    def test_run_id_rejects_path_segments_and_separators(self):
        for value in ("../escape", "a/b", r"a\\b", ".", "..", " "):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    longform_runtime.validate_run_id(value)

    def test_execute_rejects_unsafe_existing_run_id_before_creating_run(self):
        with patch.object(longform_runtime, "require_runtime"), patch.object(longform_runtime, "safe_profile", return_value={}):
            with self.assertRaises(ValueError):
                longform_runtime.execute(
                    "Tema seguro",
                    15,
                    None,
                    "true_crime",
                    existing_id="../escape",
                )

    def test_resume_rejects_unsafe_run_id(self):
        with self.assertRaises(ValueError):
            longform_runtime.resume("../escape")

    def test_main_dispatches_longform_run_command(self):
        argv = [
            "main.py", "longform", "run",
            "--topic", "História documentada",
            "--minutes", "15",
            "--chapters", "6",
            "--profile", "true_crime",
        ]
        with (
            patch.object(sys, "argv", argv),
            patch.object(main, "source_config"),
            patch.object(main, "setup_env"),
            patch.object(main, "run_group", return_value=SimpleNamespace(returncode=0)) as run_group,
        ):
            self.assertEqual(main.cli(), 0)
        command = run_group.call_args.args[0]
        self.assertIn("longform_runtime.py", command[1])
        self.assertEqual(command[2], "run")
        self.assertIn("--topic", command)
        self.assertIn("História documentada", command)
        self.assertIn("--minutes", command)
        self.assertIn("15", command)
        self.assertIn("--chapters", command)
        self.assertIn("6", command)

    def test_main_dispatches_longform_resume(self):
        argv = ["main.py", "longform", "resume", "--run-id", "long_safe-123"]
        with (
            patch.object(sys, "argv", argv),
            patch.object(main, "source_config"),
            patch.object(main, "setup_env"),
            patch.object(main, "run_group", return_value=SimpleNamespace(returncode=0)) as run_group,
        ):
            self.assertEqual(main.cli(), 0)
        command = run_group.call_args.args[0]
        self.assertEqual(command[-2:], ["--run-id", "long_safe-123"])


if __name__ == "__main__":
    unittest.main()
