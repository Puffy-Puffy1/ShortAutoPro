import tempfile
import unittest
from pathlib import Path

from edge_tts_adapter import _text_chunks
from render_v2.hyperframes_visual_renderer import _safe_asset
from tts_engine_policy import select_tts_engine


class MediaToolchainAdapterTests(unittest.TestCase):
    def test_auto_tts_prefers_piper_only_when_model_is_present(self):
        self.assertEqual(
            select_tts_engine(
                "auto", piper_executable_available=True,
                piper_model_available=True, edge_executable_available=True,
            ),
            "piper",
        )

    def test_auto_tts_falls_back_to_edge_when_piper_model_is_missing(self):
        self.assertEqual(
            select_tts_engine(
                "auto", piper_executable_available=True,
                piper_model_available=False, edge_executable_available=True,
            ),
            "edge",
        )

    def test_auto_tts_uses_edge_when_piper_executable_is_missing(self):
        self.assertEqual(
            select_tts_engine(
                "auto", piper_executable_available=False,
                piper_model_available=True, edge_executable_available=True,
            ),
            "edge",
        )

    def test_auto_tts_keeps_piper_diagnostic_when_no_engine_is_installed(self):
        self.assertEqual(
            select_tts_engine(
                "auto", piper_executable_available=False,
                piper_model_available=False, edge_executable_available=False,
            ),
            "piper",
        )

    def test_explicit_tts_choice_is_not_overridden(self):
        self.assertEqual(
            select_tts_engine(
                "kokoro", piper_executable_available=False,
                piper_model_available=False, edge_executable_available=True,
            ),
            "kokoro",
        )

    def test_edge_tts_splits_long_text_without_losing_words(self):
        source = ("Uma frase de teste com pontuação. " * 260).strip()
        chunks = _text_chunks(source)
        self.assertTrue(chunks)
        self.assertTrue(all(0 < len(chunk) <= 2800 for chunk in chunks))
        self.assertEqual(" ".join(chunks).split(), source.split())

    def test_edge_tts_splits_oversized_directed_chunks_without_losing_words(self):
        from edge_tts_adapter import _text_chunks

        source = " ".join(["palavra"] * 900)
        parts = _text_chunks(source)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(part) <= 2800 for part in parts))
        self.assertEqual(" ".join(parts).split(), source.split())

    def test_hyperframes_asset_must_stay_inside_frozen_public_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            job = Path(temp)
            assets = job / "public" / "assets"
            assets.mkdir(parents=True)
            valid = assets / "scene_001.jpg"
            valid.write_bytes(b"valid asset")
            self.assertEqual(_safe_asset(job, "assets/scene_001.jpg"), valid.resolve())
            with self.assertRaisesRegex(RuntimeError, "ASSET_SCOPE_INVALID"):
                _safe_asset(job, "../../outside.jpg")

    def test_hyperframes_rejects_symlinked_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            job = Path(temp)
            assets = job / "public" / "assets"
            assets.mkdir(parents=True)
            outside = job / "outside.jpg"
            outside.write_bytes(b"outside")
            link = assets / "scene_001.jpg"
            link.symlink_to(outside)
            with self.assertRaisesRegex(RuntimeError, "ASSET_SYMLINK"):
                _safe_asset(job, "assets/scene_001.jpg")


if __name__ == "__main__":
    unittest.main()
