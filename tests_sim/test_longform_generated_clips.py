import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import longform_generated
import longform_runtime
import main
from generative_video_poc.manifest import _canonical, _sha256


def make_manifest(root: Path, *, kind="longform", broken_timeline=False):
    project_id = "fixture-project"
    project_root = root / project_id
    project_root.mkdir(parents=True)
    project = {
        "kind": kind,
        "target_duration_seconds": 20,
        "aspect_ratio": "16:9" if kind == "longform" else "9:16",
        "width": 1280 if kind == "longform" else 720,
        "height": 720 if kind == "longform" else 1280,
        "clip_seconds": 10,
        "prompt_template": "Documentary visual for scene {clip_index}",
        "clip_prompts": [],
    }
    clips = []
    for index in (1, 2):
        media = project_root / f"clip_{index:02d}.mp4"
        media.write_bytes((f"fixture-video-{index}").encode())
        start = 10 if index == 2 else 0
        if broken_timeline and index == 2:
            start = 11
        clips.append({
            "clip_index": index,
            "start_seconds": start,
            "duration_seconds": 10,
            "prompt": f"Documentary visual for scene {index}",
            "path": str(media),
            "sha256": _sha256(media),
            "size_bytes": media.stat().st_size,
            "ffprobe": {
                "status": "GENERATED_AND_PROBED",
                "duration_seconds": 10.0,
                "width": 1280,
                "height": 720,
                "video_codec": "h264",
            },
        })
    payload = {
        "schema_version": "shortautopro-generated-clips-v1",
        "project_id": project_id,
        "created_at": "2026-12-16T00:00:00+00:00",
        "project": project,
        "clip_count": 2,
        "clips": clips,
    }
    payload["integrity_sha256"] = hashlib.sha256(_canonical(payload)).hexdigest()
    manifest_path = project_root / "generated_manifest.json"
    manifest_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return manifest_path, payload


class LongformGeneratedClipTests(unittest.TestCase):
    def test_loads_only_complete_16_by_9_contiguous_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = make_manifest(Path(tmp))
            payload, identity = longform_generated.load_longform_generated_manifest(path)
            self.assertEqual(payload["project"]["kind"], "longform")
            self.assertEqual(identity["clip_count"], 2)
            self.assertEqual(identity["target_duration_seconds"], 20)
            self.assertEqual(len(identity["file_sha256"]), 64)

    def test_rejects_shorts_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = make_manifest(Path(tmp), kind="shorts")
            with self.assertRaisesRegex(ValueError, "longform project"):
                longform_generated.load_longform_generated_manifest(path)

    def test_rejects_gaps_in_manifest_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = make_manifest(Path(tmp), broken_timeline=True)
            with self.assertRaisesRegex(ValueError, "timeline is not contiguous"):
                longform_generated.load_longform_generated_manifest(path)

    def test_splits_overlapping_clips_and_records_each_visual_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = make_manifest(Path(tmp))
            manifest, _ = longform_generated.load_longform_generated_manifest(path)

            def fake_ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b"x" * 2048)
                return SimpleNamespace(returncode=0)

            verifier = lambda *args: {"status": "PASS", "method": "fixture", "video_samples": {"samples": [1, 2, 3]}}
            contract = {"scene_intent": "A factual documentary scene about this chapter", "must": ["historic street"], "avoid": ["modern cars"]}
            with patch.object(longform_generated.subprocess, "run", side_effect=fake_ffmpeg) as ffmpeg:
                segments, evidence = longform_generated.prepare_chapter_clip_segments(
                    manifest, contract, 5.0, 10.0, Path(tmp) / "chapter_01", verifier
                )
            self.assertEqual(len(segments), 2)
            self.assertEqual(len(evidence), 2)
            self.assertEqual(evidence[0]["chapter_overlap_duration_seconds"], 5.0)
            self.assertEqual(evidence[1]["chapter_overlap_duration_seconds"], 5.0)
            self.assertEqual(ffmpeg.call_count, 2)

    def test_visual_uncertainty_blocks_generated_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = make_manifest(Path(tmp))
            manifest, _ = longform_generated.load_longform_generated_manifest(path)
            contract = {"scene_intent": "A factual documentary scene about this chapter", "must": ["historic street"], "avoid": ["modern cars"]}
            with patch.object(longform_generated.subprocess, "run") as ffmpeg:
                with self.assertRaisesRegex(RuntimeError, "generated_clip_visual_qa_failed"):
                    longform_generated.prepare_chapter_clip_segments(
                        manifest, contract, 0.0, 10.0, Path(tmp) / "chapter_01",
                        lambda *args: {"status": "BLOCK", "reason": "scene_intent_mismatch"},
                    )
            ffmpeg.assert_not_called()

    def test_chapter_contract_requires_exact_source_evidence(self):
        source = "A cidade foi fundada em 1890. O porto ligava a região às rotas comerciais."
        narration = " ".join(["A história documentada explica como a cidade cresceu e mudou ao longo dos anos."] * 15)
        response = {
            "narration": narration,
            "summary": "A cidade cresceu ao redor do porto.",
            "visual_queries": ["historic city", "old harbor", "merchant ships", "archival map", "stone buildings"],
            "visual_contract": {
                "scene_intent": "A documentary view of the historic city and its commercial harbor.",
                "must": [
                    {"anchor": "historic city", "source_evidence": "A cidade foi fundada em 1890."},
                    {"anchor": "commercial harbor", "source_evidence": "O porto ligava a região às rotas comerciais."},
                ],
                "avoid": ["modern skyline"],
            },
        }
        with patch.object(longform_runtime, "gemini", return_value=json.dumps(response, ensure_ascii=False)):
            data = longform_runtime.chapter_script(
                "História da cidade", source, {"chapter": 1, "title": "Origens", "objective": "Explicar a fundação"},
                200, [], require_visual_contract=True,
            )
        self.assertEqual(len(data["visual_contract"]["must"]), 2)
        self.assertEqual(data["visual_contract"]["evidence"][0]["source_evidence"], "A cidade foi fundada em 1890.")

    def test_changed_manifest_is_rejected_when_resuming_existing_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_root = root / "state"
            state_root.mkdir()
            state_path = state_root / "resume-check.json"
            state_path.write_text(json.dumps({
                "topic": "Tema factual",
                "generated_media_manifest": {
                    "manifest_path": str(root / "old.json"),
                    "file_sha256": "old-sha",
                },
            }), encoding="utf-8")
            with patch.object(longform_runtime, "RUN_ROOT", state_root), \
                 patch.object(longform_runtime, "MEDIA_ROOT", root / "media"), \
                 patch.object(longform_runtime, "require_runtime"), \
                 patch.object(longform_runtime, "safe_profile", return_value={}), \
                 patch.object(longform_runtime, "load_longform_generated_manifest", return_value=(
                     {}, {"manifest_path": str(root / "new.json"), "file_sha256": "new-sha", "target_duration_seconds": 900}
                 )):
                with self.assertRaisesRegex(RuntimeError, "manifesto de clipes mudou"):
                    longform_runtime.execute(
                        "Tema factual", 15, 6, "true_crime",
                        existing_id="resume-check", generated_clips_manifest=str(root / "new.json"),
                    )

    def test_manifest_duration_must_match_requested_longform_before_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_root = root / "state"
            state_root.mkdir()
            with patch.object(longform_runtime, "RUN_ROOT", state_root), \
                 patch.object(longform_runtime, "MEDIA_ROOT", root / "media"), \
                 patch.object(longform_runtime, "require_runtime"), \
                 patch.object(longform_runtime, "safe_profile", return_value={}), \
                 patch.object(longform_runtime, "load_longform_generated_manifest", return_value=(
                     {}, {"manifest_path": str(root / "manifest.json"), "file_sha256": "sha", "target_duration_seconds": 20}
                 )):
                with self.assertRaisesRegex(RuntimeError, "manifest duration does not match"):
                    longform_runtime.execute(
                        "Tema factual", 15, 6, "true_crime",
                        existing_id="duration-check", generated_clips_manifest=str(root / "manifest.json"),
                    )

    def test_official_cli_forwards_generated_manifest_opt_in(self):
        argv = [
            "main.py", "longform", "run", "--topic", "História documentada",
            "--generated-clips-manifest", "/tmp/generated_manifest.json",
        ]
        with (
            patch.object(sys, "argv", argv),
            patch.object(main, "source_config"),
            patch.object(main, "setup_env"),
            patch.object(main, "run_group", return_value=SimpleNamespace(returncode=0)) as run_group,
        ):
            self.assertEqual(main.cli(), 0)
        command = run_group.call_args.args[0]
        self.assertIn("--generated-clips-manifest", command)
        self.assertIn("/tmp/generated_manifest.json", command)


if __name__ == "__main__":
    unittest.main()
