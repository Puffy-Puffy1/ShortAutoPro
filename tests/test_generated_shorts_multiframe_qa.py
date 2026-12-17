import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import media_engine_v2


class GeneratedVideoMultiframeQATests(unittest.TestCase):
    def _run_video_qa(self, verification_results):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "generated.mp4"
            video.write_bytes(b"fixture-video")
            extracted = []

            def fake_run(command, **kwargs):
                if command[0] == "ffprobe":
                    return subprocess.CompletedProcess(command, 0, stdout="10.0", stderr="")
                frame = Path(command[-1])
                frame.write_bytes(b"fixture-frame")
                extracted.append(command[command.index("-ss") + 1])
                return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

            with patch.object(media_engine_v2.subprocess, "run", side_effect=fake_run), \
                 patch("media_visual_verifier.verify_image_requirements", side_effect=verification_results) as verify:
                result = media_engine_v2._verify_scene_pixels(
                    video, ["forest"], ["cartoon"], "A forest documentary scene",
                    {"tipo": "video"},
                )
            return result, extracted, verify.call_count

    def test_video_requires_three_distributed_frames_to_pass(self):
        passed = {"status": "PASS", "method": "fixture"}
        result, timestamps, calls = self._run_video_qa([passed, passed, passed])
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["method"], "gemini_video_multiframe")
        self.assertEqual(calls, 3)
        self.assertEqual(timestamps, ["1.000", "5.000", "9.000"])
        self.assertEqual(
            [row["timestamp_seconds"] for row in result["video_samples"]["samples"]],
            [1.0, 5.0, 9.0],
        )

    def test_any_failed_frame_blocks_the_entire_clip(self):
        passed = {"status": "PASS", "method": "fixture"}
        blocked = {"status": "BLOCK", "reason": "scene_intent_mismatch"}
        result, timestamps, calls = self._run_video_qa([passed, blocked])
        self.assertEqual(result["status"], "BLOCK")
        self.assertEqual(result["reason"], "video_frame_visual_qa_failed")
        self.assertEqual(result["failed_sample"], 2)
        self.assertEqual(calls, 2)
        self.assertEqual(timestamps, ["1.000", "5.000"])

    def test_frame_extraction_failure_blocks_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "generated.mp4"
            video.write_bytes(b"fixture-video")

            def fake_run(command, **kwargs):
                if command[0] == "ffprobe":
                    return subprocess.CompletedProcess(command, 0, stdout="10.0", stderr="")
                return subprocess.CompletedProcess(command, 1, stdout="", stderr="decode failed")

            with patch.object(media_engine_v2.subprocess, "run", side_effect=fake_run), \
                 patch("media_visual_verifier.verify_image_requirements") as verify:
                result = media_engine_v2._verify_scene_pixels(
                    video, ["forest"], ["cartoon"], "A forest documentary scene",
                    {"tipo": "video"},
                )
            self.assertEqual(result["status"], "BLOCK")
            self.assertEqual(result["reason"], "video_frame_extraction_failed")
            verify.assert_not_called()


if __name__ == "__main__":
    unittest.main()
