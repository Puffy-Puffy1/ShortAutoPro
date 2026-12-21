import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import longform_runtime
import main


class LongformCliContractTests(unittest.TestCase):
    def test_run_id_accepts_safe_identifiers(self):
        self.assertEqual(longform_runtime.validate_run_id("long_20261216_abc-123"), "long_20261216_abc-123")

    def test_automatic_run_ids_are_unique_within_the_same_second(self):
        ticks = iter([
            "20261221_200000_000001",
            "20261221_200000_000002",
        ])

        def fake_now():
            stamp = next(ticks)
            return SimpleNamespace(strftime=lambda _format: stamp)

        with patch.object(longform_runtime, "datetime", SimpleNamespace(now=fake_now)):
            first = longform_runtime.run_id("História documentada")
            second = longform_runtime.run_id("História documentada")

        self.assertNotEqual(first, second)
        self.assertEqual(longform_runtime.validate_run_id(first), first)
        self.assertEqual(longform_runtime.validate_run_id(second), second)

    def test_run_id_rejects_path_segments_and_separators(self):
        for value in ("../escape", "a/b", r"a\\b", ".", "..", " "):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    longform_runtime.validate_run_id(value)

    def test_longform_lock_blocks_a_second_writer_for_the_same_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with patch.object(longform_runtime, "BASE", base):
                with longform_runtime.LongformRunLock("long_run_01"):
                    contender = longform_runtime.LongformRunLock("long_run_01")
                    with self.assertRaisesRegex(RuntimeError, "LONGFORM_LOCK_ACTIVE"):
                        contender.__enter__()
                    self.assertIsNone(contender.handle)

                with longform_runtime.LongformRunLock("long_run_01"):
                    self.assertTrue(
                        (base / ".locks" / "longform" / "long_run_01.lock").is_file()
                    )

    def test_longform_lock_allows_different_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with patch.object(longform_runtime, "BASE", base):
                with longform_runtime.LongformRunLock("long_run_one"):
                    with longform_runtime.LongformRunLock("long_run_two"):
                        self.assertTrue(
                            (base / ".locks" / "longform" / "long_run_one.lock").is_file()
                        )
                        self.assertTrue(
                            (base / ".locks" / "longform" / "long_run_two.lock").is_file()
                        )

    def test_longform_lock_rejects_unsafe_id_before_creating_lock_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with patch.object(longform_runtime, "BASE", base):
                with self.assertRaises(ValueError):
                    longform_runtime.LongformRunLock("../outside")
            self.assertFalse((base / ".locks").exists())

    def test_execute_rejects_concurrent_same_run_before_starting_stages(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with patch.object(longform_runtime, "BASE", base), \
                 patch.object(longform_runtime, "require_runtime") as require_runtime:
                with longform_runtime.LongformRunLock("duplicate_run"):
                    with self.assertRaisesRegex(RuntimeError, "LONGFORM_LOCK_ACTIVE"):
                        longform_runtime.execute(
                            "Tema factual", 15, 6, "true_crime",
                            existing_id="duplicate_run",
                        )
                require_runtime.assert_not_called()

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

    def test_resume_rejects_changed_minutes_chapters_or_profile(self):
        original = {
            "run_id": "immutable_run",
            "topic": "Tema factual",
            "target_minutes": 15,
            "chapter_count": 6,
            "profile": "true_crime",
            "status": "PARTIAL",
            "chapters": [],
        }
        requests = (
            (20, 6, "true_crime", "target_minutes"),
            (15, 8, "true_crime", "chapter_count"),
            (15, 6, "documentary", "profile"),
        )

        for minutes, chapters, profile, field in requests:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                state_root = root / "state"
                state_root.mkdir()
                state_path = state_root / "immutable_run.json"
                original_text = json.dumps(original)
                state_path.write_text(original_text, encoding="utf-8")

                with (
                    patch.object(longform_runtime, "BASE", root),
                    patch.object(longform_runtime, "RUN_ROOT", state_root),
                    patch.object(longform_runtime, "MEDIA_ROOT", root / "media"),
                    patch.object(longform_runtime, "require_runtime"),
                    patch.object(longform_runtime, "safe_profile", return_value={}),
                ):
                    with self.assertRaisesRegex(
                        RuntimeError, f"LONGFORM_RESUME_CONFIG_MISMATCH:{field}"
                    ):
                        longform_runtime.execute(
                            "Tema factual", minutes, chapters, profile,
                            existing_id="immutable_run",
                        )

                self.assertEqual(state_path.read_text(encoding="utf-8"), original_text)
                self.assertFalse((root / "media" / "immutable_run").exists())

    def test_resume_rejects_corrupt_or_non_object_state_without_overwriting(self):
        for invalid_text in ("{not-json", "[]"):
            with self.subTest(state=invalid_text), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                state_root = root / "state"
                state_root.mkdir()
                state_path = state_root / "corrupt_run.json"
                state_path.write_text(invalid_text, encoding="utf-8")

                with (
                    patch.object(longform_runtime, "BASE", root),
                    patch.object(longform_runtime, "RUN_ROOT", state_root),
                    patch.object(longform_runtime, "MEDIA_ROOT", root / "media"),
                    patch.object(longform_runtime, "require_runtime"),
                    patch.object(longform_runtime, "safe_profile", return_value={}),
                ):
                    with self.assertRaisesRegex(RuntimeError, "LONGFORM_STATE_INVALID"):
                        longform_runtime.execute(
                            "Tema factual", 15, 6, "true_crime",
                            existing_id="corrupt_run",
                        )

                self.assertEqual(state_path.read_text(encoding="utf-8"), invalid_text)
                self.assertFalse((root / "media" / "corrupt_run").exists())

    def test_resume_rejects_mismatched_or_missing_saved_run_identity(self):
        states = (
            {
                "run_id": "different_run",
                "topic": "Tema factual",
                "target_minutes": 15,
                "chapter_count": 6,
                "profile": "true_crime",
            },
            {
                "run_id": "identity_run",
                "target_minutes": 15,
                "chapter_count": 6,
                "profile": "true_crime",
            },
        )

        for state in states:
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                state_root = root / "state"
                state_root.mkdir()
                state_path = state_root / "identity_run.json"
                original_text = json.dumps(state)
                state_path.write_text(original_text, encoding="utf-8")

                with (
                    patch.object(longform_runtime, "BASE", root),
                    patch.object(longform_runtime, "RUN_ROOT", state_root),
                    patch.object(longform_runtime, "MEDIA_ROOT", root / "media"),
                    patch.object(longform_runtime, "require_runtime"),
                    patch.object(longform_runtime, "safe_profile", return_value={}),
                ):
                    with self.assertRaisesRegex(RuntimeError, "LONGFORM_STATE_INVALID"):
                        longform_runtime.execute(
                            "Tema factual", 15, 6, "true_crime",
                            existing_id="identity_run",
                        )

                self.assertEqual(state_path.read_text(encoding="utf-8"), original_text)
                self.assertFalse((root / "media" / "identity_run").exists())

    def test_latest_run_id_skips_disappearing_corrupt_and_mismatched_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid = root / "valid_run.json"
            valid.write_text(
                json.dumps({"run_id": "valid_run", "topic": "Tema válido"}),
                encoding="utf-8",
            )
            os.utime(valid, (100, 100))

            corrupt = root / "corrupt_run.json"
            corrupt.write_text("{not-json", encoding="utf-8")
            os.utime(corrupt, (400, 400))

            mismatched = root / "mismatched_name.json"
            mismatched.write_text(
                json.dumps({"run_id": "different_run", "topic": "Outro tema"}),
                encoding="utf-8",
            )
            os.utime(mismatched, (300, 300))

            missing = root / "disappeared.json"

            class StateDirectory:
                def is_dir(self):
                    return True

                def glob(self, _pattern):
                    return iter((missing, corrupt, mismatched, valid))

            with patch.object(longform_runtime, "RUN_ROOT", StateDirectory()):
                self.assertEqual(longform_runtime.latest_run_id(), "valid_run")

    def test_latest_run_id_returns_newest_valid_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            older = root / "older_run.json"
            older.write_text(
                json.dumps({"run_id": "older_run", "topic": "Tema antigo"}),
                encoding="utf-8",
            )
            os.utime(older, (100, 100))
            newer = root / "newer_run.json"
            newer.write_text(
                json.dumps({"run_id": "newer_run", "topic": "Tema novo"}),
                encoding="utf-8",
            )
            os.utime(newer, (200, 200))

            with patch.object(longform_runtime, "RUN_ROOT", root):
                self.assertEqual(longform_runtime.latest_run_id(), "newer_run")

    def _make_saved_chapter(self, root: Path, *, generated=False):
        chapter = {"chapter": 1, "title": "Origens", "objective": "Explicar a origem"}
        output = root / "chapter.mp4"
        output.write_bytes(b"x" * 120_000)
        chapter_json = root / "chapter.json"
        data = {
            **chapter,
            "narration": "Narração factual do capítulo.",
            "summary": "Resumo factual do capítulo.",
            "visual_queries": ["query one", "query two", "query three", "query four", "query five"],
        }
        if generated:
            data["visual_contract"] = {"scene_intent": "Documentary view of the historic city"}
            data["generated_clip_evidence"] = [{"clip_index": 1, "status": "PASS"}]
        chapter_json.write_text(json.dumps(data), encoding="utf-8")
        credits_json = root / "credits.json"
        credits_json.write_text("[]", encoding="utf-8")
        speech = root / "speech.wav"
        speech.write_bytes(b"wav")
        item = {
            "chapter": 1,
            "status": "PASS",
            "video": str(output),
            "duration": 60.0,
        }
        return item, chapter, output, chapter_json, credits_json, speech

    def test_saved_chapter_is_reused_only_after_probe_and_json_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_saved_chapter(Path(tmp))
            item, chapter, output, chapter_json, credits_json, speech = paths
            expected_probe = {
                "duration": 60.0,
                "width": 1920,
                "height": 1080,
                "video_codec": "h264",
                "audio_codec": "aac",
            }
            with patch.object(longform_runtime, "probe_video", return_value=expected_probe) as probe:
                self.assertTrue(longform_runtime.validate_saved_chapter(
                    item, chapter, output, chapter_json, credits_json, None, speech
                ))
            probe.assert_called_once_with(output)

    def test_saved_chapter_is_rebuilt_when_mp4_fails_technical_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            item, chapter, output, chapter_json, credits_json, speech = self._make_saved_chapter(Path(tmp))
            invalid_probe = {
                "duration": 60.0,
                "width": 1280,
                "height": 720,
                "video_codec": "h264",
                "audio_codec": "aac",
            }
            with patch.object(longform_runtime, "probe_video", return_value=invalid_probe):
                self.assertFalse(longform_runtime.validate_saved_chapter(
                    item, chapter, output, chapter_json, credits_json, None, speech
                ))

    def test_saved_chapter_is_rebuilt_when_chapter_identity_or_credits_are_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            item, chapter, output, chapter_json, credits_json, speech = self._make_saved_chapter(Path(tmp))
            expected_probe = {
                "duration": 60.0, "width": 1920, "height": 1080,
                "video_codec": "h264", "audio_codec": "aac",
            }
            chapter["title"] = "Título diferente"
            with patch.object(longform_runtime, "probe_video", return_value=expected_probe):
                self.assertFalse(longform_runtime.validate_saved_chapter(
                    item, chapter, output, chapter_json, credits_json, None, speech
                ))
                chapter["title"] = "Origens"
                credits_json.write_text("{invalid", encoding="utf-8")
                self.assertFalse(longform_runtime.validate_saved_chapter(
                    item, chapter, output, chapter_json, credits_json, None, speech
                ))

    def test_generated_chapter_reuse_requires_visual_evidence_and_valid_speech(self):
        with tempfile.TemporaryDirectory() as tmp:
            item, chapter, output, chapter_json, credits_json, speech = self._make_saved_chapter(
                Path(tmp), generated=True
            )
            expected_probe = {
                "duration": 60.0, "width": 1920, "height": 1080,
                "video_codec": "h264", "audio_codec": "aac",
            }
            with (
                patch.object(longform_runtime, "probe_video", return_value=expected_probe),
                patch.object(longform_runtime, "audio_duration", return_value=60.0),
            ):
                self.assertTrue(longform_runtime.validate_saved_chapter(
                    item, chapter, output, chapter_json, credits_json, {"clips": [1]}, speech
                ))
                speech.unlink()
                self.assertFalse(longform_runtime.validate_saved_chapter(
                    item, chapter, output, chapter_json, credits_json, {"clips": [1]}, speech
                ))

    def test_longform_download_copy_replaces_destination_only_after_complete_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "final.mp4"
            target = root / "Downloads" / "ShortAutoPro_LONG_run.mp4"
            target.parent.mkdir()
            source.write_bytes(b"complete-video" * 20_000)
            target.write_bytes(b"previous-complete-copy")

            self.assertTrue(longform_runtime.atomic_copy_file(source, target))
            self.assertEqual(target.read_bytes(), source.read_bytes())
            self.assertFalse(list(target.parent.glob(f".{target.name}.*.tmp")))

    def test_longform_download_copy_preserves_previous_destination_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "final.mp4"
            target = root / "Downloads" / "ShortAutoPro_LONG_run.mp4"
            target.parent.mkdir()
            source.write_bytes(b"complete-video" * 20_000)
            target.write_bytes(b"previous-complete-copy")

            def fail_mid_copy(src, dst, length=0):
                dst.write(src.read(64))
                raise OSError("simulated disk full")

            with patch.object(longform_runtime.shutil, "copyfileobj", side_effect=fail_mid_copy):
                self.assertFalse(longform_runtime.atomic_copy_file(source, target))

            self.assertEqual(target.read_bytes(), b"previous-complete-copy")
            self.assertFalse(list(target.parent.glob(f".{target.name}.*.tmp")))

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
