#!/usr/bin/env python3
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from creative_style_profiles import (
    build_scene_overlay,
    continuous_camera_effect,
    normalize_creative_style,
    style_settings,
)
from render_v2.ffmpeg_visual_renderer import _ffmpeg_has_drawtext, _build_xfade_filter_chain, _overlay_filters
from studio_config import build_studio_config
from subtitle_style_policy import style_header


class CreativeStyleTests(unittest.TestCase):
    def test_style_aliases_are_normalized(self):
        self.assertEqual(normalize_creative_style("Vox Explainer"), "vox_explainer")
        self.assertEqual(normalize_creative_style("one-take"), "one_take")
        self.assertIsNone(normalize_creative_style("cinematic"))

    def test_vox_explainer_is_a_supported_short_profile(self):
        config = build_studio_config("short", 45, theme="energia solar", style="vox_explainer")
        self.assertEqual(config["style"], "vox_explainer")
        self.assertEqual((config["width"], config["height"], config["fps"]), (1080, 1920, 30))

    def test_paper_supports_all_existing_short_durations(self):
        for duration in (30, 45, 60):
            with self.subTest(duration=duration):
                self.assertEqual(build_studio_config("short", duration, style="paper")["style"], "paper")

    def test_creative_styles_are_rejected_for_long_form(self):
        for style in ("vox_explainer", "paper", "one_take"):
            with self.subTest(style=style):
                with self.assertRaisesRegex(ValueError, "perfis curtos"):
                    build_studio_config("long", 10, style=style)

    def test_overlay_is_derived_from_script_segment(self):
        source = "A energia solar converte luz em eletricidade por meio de células fotovoltaicas."
        overlay = build_scene_overlay("vox_explainer", source, 3)
        self.assertEqual(overlay["eyebrow"], "EXPLICAÇÃO · 03")
        self.assertLessEqual(len(overlay["headline"]), 42)
        self.assertIn(overlay["headline"].rstrip("…"), source)

    def test_one_take_camera_path_meets_at_scene_boundary(self):
        first = continuous_camera_effect(0.0, 0.5)
        second = continuous_camera_effect(0.5, 1.0)
        self.assertAlmostEqual(first["zoom_end"], second["zoom_start"])
        self.assertAlmostEqual(first["pan_end"], second["pan_start"])
        self.assertEqual(first["pan"], "continuous")

    def test_paper_and_one_take_use_supported_transitions(self):
        self.assertEqual(style_settings("paper")["transition"], "wipeleft")
        self.assertEqual(style_settings("one_take")["transition"], "fade")

    def test_xfade_graph_uses_cumulative_offsets(self):
        graph, output = _build_xfade_filter_chain([2.0, 2.0, 2.0], "fade", 0.2, fps=30)
        self.assertEqual(output, "[mix2]")
        self.assertIn("offset=2.000000", graph)
        self.assertIn("offset=3.800000", graph)
        self.assertEqual(graph.count("xfade="), 2)

    def test_overlay_filters_gracefully_fall_back_without_drawtext(self):
        with tempfile.TemporaryDirectory() as tmp, patch(
            "render_v2.ffmpeg_visual_renderer._ffmpeg_has_drawtext", return_value=False
        ):
            filters = _overlay_filters(
                {"overlay": {"eyebrow": "VOX", "headline": "Título de teste"}},
                "vox_explainer", 1080, 1920, Path(tmp), 1,
            )
        self.assertIn("drawbox=", filters)
        self.assertNotIn("drawtext=", filters)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is required for native filter smoke tests")
    def test_vox_and_paper_overlay_filters_compile_with_ffmpeg(self):
        for style in ("vox_explainer", "paper", "one_take"):
            with self.subTest(style=style), tempfile.TemporaryDirectory() as tmp:
                scene = {
                    "overlay": {"eyebrow": "EXPLICAÇÃO · 01", "headline": "Como a energia chega até sua casa."}
                }
                filters = _overlay_filters(scene, style, 1080, 1920, Path(tmp), 1)
                if _ffmpeg_has_drawtext():
                    self.assertIn("drawtext=", filters)
                else:
                    self.assertNotIn("drawtext=", filters)
                    self.assertIn("drawbox=", filters)
                result = subprocess.run(
                    [
                        "ffmpeg", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", "color=c=black:s=1080x1920:r=30:d=1",
                        "-vf", filters, "-frames:v", "1", "-f", "null", "-",
                    ],
                    capture_output=True, text=True, check=False, timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is required for native filter smoke tests")
    def test_xfade_graph_runs_through_ffmpeg(self):
        graph, output = _build_xfade_filter_chain([1.2, 1.0], "fade", 0.2, fps=30)
        result = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=red:s=640x480:r=30:d=1.2",
                "-f", "lavfi", "-i", "color=c=blue:s=640x480:r=30:d=1.0",
                "-filter_complex", graph, "-map", output, "-t", "2.0",
                "-f", "null", "-",
            ],
            capture_output=True, text=True, check=False, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_xfade_rejects_invalid_or_overlong_transitions(self):
        with self.assertRaises(ValueError):
            _build_xfade_filter_chain([1.0], "fade", 0.2)
        with self.assertRaises(ValueError):
            _build_xfade_filter_chain([1.0, 1.0], "unknown", 0.2)
        with self.assertRaises(ValueError):
            _build_xfade_filter_chain([0.1, 1.0], "fade", 0.2)

    def test_caption_headers_are_themed_without_changing_default(self):
        with patch.dict(os.environ, {"SAP_STUDIO_STYLE": "paper", "SAP_STUDIO_WIDTH": "1080", "SAP_STUDIO_HEIGHT": "1920"}):
            paper = style_header()
        self.assertIn("Style: Dynamic,Montserrat,66", paper)
        self.assertIn("&H003B2B1D", paper)
        with patch.dict(os.environ, {"SAP_STUDIO_STYLE": "vox_explainer", "SAP_STUDIO_WIDTH": "1080", "SAP_STUDIO_HEIGHT": "1920"}):
            vox = style_header()
        self.assertIn("&H00071B33", vox)


if __name__ == "__main__":
    unittest.main()
