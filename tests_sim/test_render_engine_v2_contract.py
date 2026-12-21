import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import render_engine_v2 as engine


class RenderEngineV2ContractTests(unittest.TestCase):
    def test_render_lock_blocks_a_second_render_for_same_short_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.object(engine, "BASE", base):
                with engine.RenderLock("same_short"):
                    contender = engine.RenderLock("same_short")
                    with self.assertRaisesRegex(RuntimeError, "RENDER_LOCK_ACTIVE"):
                        contender.__enter__()
                    self.assertIsNone(contender.handle)

                with engine.RenderLock("same_short"):
                    self.assertTrue(
                        (base / ".locks" / "renders" / "same_short.lock").is_file()
                    )

    def test_render_lock_allows_different_short_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.object(engine, "BASE", base):
                with engine.RenderLock("short_one"):
                    with engine.RenderLock("short_two"):
                        self.assertTrue(
                            (base / ".locks" / "renders" / "short_one.lock").is_file()
                        )
                        self.assertTrue(
                            (base / ".locks" / "renders" / "short_two.lock").is_file()
                        )

    def test_render_lock_rejects_unsafe_id_before_creating_lock_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.object(engine, "BASE", base):
                with self.assertRaisesRegex(RuntimeError, "RENDER_INPUT_INVALID:short_id"):
                    engine.RenderLock("../outside")
            self.assertFalse((base / ".locks").exists())

    def test_prepare_render_attempt_recovers_failed_state_without_changing_job_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job / "state.json").write_text(
                json.dumps({
                    "job_id": "retry_case:render_001",
                    "status": "FAILED",
                    "history": [{"status": "FAILED", "at": "2026-12-21T00:00:00+00:00"}],
                    "error_code": "FFMPEG_FAILED",
                }),
                encoding="utf-8",
            )

            state = engine.prepare_render_attempt(job)

            self.assertEqual(state["status"], "VALIDATING_INPUT")
            self.assertEqual(state["job_id"], "retry_case:render_001")
            self.assertIsNone(state["error_code"])
            self.assertEqual(
                [entry["status"] for entry in state["history"][-3:]],
                ["RECOVERY_PENDING", "RETRYING", "VALIDATING_INPUT"],
            )

    def test_prepare_render_attempt_recovers_every_interrupted_stage(self):
        interrupted = (
            "VALIDATING_INPUT",
            "READY",
            "RENDERING",
            "RENDERED",
            "VALIDATING_OUTPUT",
        )
        for previous_status in interrupted:
            with self.subTest(previous_status=previous_status), tempfile.TemporaryDirectory() as tmp:
                job = Path(tmp)
                (job / "state.json").write_text(
                    json.dumps({
                        "job_id": "interrupted_case:render_001",
                        "status": previous_status,
                        "history": [{"status": previous_status, "at": "2026-12-21T00:00:00+00:00"}],
                    }),
                    encoding="utf-8",
                )

                state = engine.prepare_render_attempt(job)

                self.assertEqual(state["status"], "VALIDATING_INPUT")
                self.assertEqual(state["job_id"], "interrupted_case:render_001")
                statuses = [entry["status"] for entry in state["history"]]
                self.assertIn("RENDER_INTERRUPTED", [entry.get("error_code") for entry in state["history"]])
                self.assertEqual(statuses[-4:], ["FAILED", "RECOVERY_PENDING", "RETRYING", "VALIDATING_INPUT"])

    def test_prepare_render_attempt_starts_created_job_normally(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job / "state.json").write_text(
                json.dumps({"job_id": "fresh_case:render_001", "status": "CREATED", "history": []}),
                encoding="utf-8",
            )

            state = engine.prepare_render_attempt(job)

            self.assertEqual(state["status"], "VALIDATING_INPUT")
            self.assertEqual(state["job_id"], "fresh_case:render_001")
            self.assertEqual([entry["status"] for entry in state["history"]], ["VALIDATING_INPUT"])

    def test_cancelled_render_cannot_be_restarted_implicitly(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            cancelled = {
                "job_id": "cancelled_case:render_001",
                "status": "CANCELLED",
                "history": [{"status": "CANCELLED", "at": "2026-12-21T00:00:00+00:00"}],
            }
            (job / "state.json").write_text(json.dumps(cancelled), encoding="utf-8")

            with self.assertRaisesRegex(RuntimeError, "RENDER_RESUME_INVALID:state:CANCELLED"):
                engine.prepare_render_attempt(job)

            self.assertEqual(json.loads((job / "state.json").read_text(encoding="utf-8")), cancelled)

    def test_state_machine_rejects_arbitrary_transition(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job / "state.json").write_text(json.dumps({"job_id":"x","status":"CREATED","history":[]}), encoding="utf-8")
            with self.assertRaises(RuntimeError):
                engine.transition(job, "PASSED")

    def test_retry_preserves_job_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job / "state.json").write_text(json.dumps({"job_id":"SID:render_001","status":"FAILED","history":[]}), encoding="utf-8")
            engine.transition(job, "RECOVERY_PENDING")
            engine.transition(job, "RETRYING")
            engine.transition(job, "RENDERING")
            state = json.loads((job / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["job_id"], "SID:render_001")

    def test_real_media_guard_rejects_placeholder_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sid = "guard"
            media = base / "imagens" / f"short_{sid}"
            media.mkdir(parents=True)
            (base / "roteiros").mkdir()
            (base / "audios").mkdir()
            (base / "videos").mkdir()
            (base / "manifests").mkdir()
            (media / "scene_01_placeholder.jpg").write_bytes(b"x" * 2048)
            scenes = [{"scene":1,"segment":"a","words":1}]
            (base / "roteiros" / f"scene_map_{sid}.json").write_text(json.dumps({"scenes":scenes}), encoding="utf-8")
            (base / "roteiros" / f"pro_edit_plan_{sid}.json").write_text(json.dumps({"scenes":[{"scene":1,"pace_multiplier":1}]}), encoding="utf-8")
            asset = media / "scene_01_placeholder.jpg"
            import hashlib
            (base / "manifests" / f"media_{sid}.json").write_text(json.dumps({
                "schema_version":"media-manifest-v2","short_id":sid,"immutable":True,"scene_count":1,
                "scenes":[{"scene_id":"1","scene_number":1,"query":"a","must_have":[],"avoid":[],
                           "asset":{"path":str(asset),"validated":True,
                                    "checksum_sha256":hashlib.sha256(asset.read_bytes()).hexdigest()}}]
            }), encoding="utf-8")
            (base / "audios" / f"short_{sid}.mp3").write_bytes(b"x")
            with mock.patch.object(engine, "BASE", base), mock.patch.object(engine, "audio_duration", return_value=1.0):
                with self.assertRaisesRegex(RuntimeError, "REAL_MEDIA_MISSING"):
                    engine.build_job(sid)

    def test_parse_ass_strips_override_tags_for_remotion_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            ass = Path(tmp) / "captions.ass"
            ass.write_text(
                r"""[Script Info]
ScriptType: v4.00+
[V4+ Styles]
Format: Name,Fontname
Style: Dynamic,Arial
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
Dialogue: 0,0:00:00.00,0:00:01.00,Dynamic,,0,0,0,,Antes {\c&H00D9E7FF&\b1}destaque{\c&HFFFFFF&\b1} depois\Nsegunda linha
""",
                encoding="utf-8",
            )
            cues = engine.parse_ass(ass)
            self.assertEqual(cues[0]["text"], "Antes destaque depois\nsegunda linha")

    def test_render_identity_binds_canonical_topic_and_validated_render(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sid = "identity_case"
            job = base / "render_jobs" / sid / "render_001"
            job.mkdir(parents=True)
            (base / "roteiros").mkdir()
            (base / "manifests").mkdir()
            topic = "Caso histórico validado"
            (base / "roteiros" / f"used_topic_{sid}.txt").write_text(topic, encoding="utf-8")
            (job / "job.json").write_text(json.dumps({"short_id": sid, "render_id": "render_001"}), encoding="utf-8")
            (job / "manifest.json").write_text(json.dumps({"short_id": sid, "assets": []}), encoding="utf-8")
            (job / "timeline.json").write_text(json.dumps({"short_id": sid, "scenes": []}), encoding="utf-8")
            (job / "render_report.json").write_text(json.dumps({"status": "PASSED", "short_id": sid}), encoding="utf-8")
            final = base / "videos" / f"short_v6_{sid}.mp4"
            final.parent.mkdir(parents=True)
            final.write_bytes(b"validated mp4 bytes")
            with mock.patch.object(engine, "BASE", base):
                output = engine.write_render_identity(sid, job, final)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(payload["short_id"], sid)
            self.assertEqual(payload["topic_sha256"], hashlib.sha256(topic.encode("utf-8")).hexdigest())
            self.assertEqual(payload["final_video_sha256"], engine.sha256(final))
            self.assertEqual(payload["render_id"], "render_001")

    def test_ffprobe_contract_is_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job/"job.json").write_text(json.dumps({"short_id":"x","render_id":"render_001","duration_target":10}), encoding="utf-8")
            (job/"manifest.json").write_text(json.dumps({"short_id":"x","assets":[{"validation_status":"FROZEN_LOCAL"}]}), encoding="utf-8")
            output = job/"bad.mp4"
            output.write_bytes(b"x"*600000)
            fake = mock.Mock(returncode=0, stdout=json.dumps({"streams":[],"format":{"duration":"10"}}), stderr="")
            with mock.patch.object(engine, "run_cmd", return_value=fake):
                report=engine.ffprobe_validator(output,job)
            self.assertEqual(report["quality_gate"], "FAIL")
            self.assertIn("VIDEO_STREAM_MISSING", report["errors"])


if __name__ == "__main__":
    unittest.main()
