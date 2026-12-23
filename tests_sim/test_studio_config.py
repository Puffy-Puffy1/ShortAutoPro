#!/usr/bin/env python3
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from studio_config import STYLES, apply_studio_config, build_studio_config


class StudioConfigTests(unittest.TestCase):
    def test_short_profile_keeps_vertical_short_defaults(self):
        config = build_studio_config("short", 45, theme="ciência")
        self.assertEqual(config["orientation"], "portrait")
        self.assertEqual((config["width"], config["height"], config["fps"]), (1080, 1920, 30))
        self.assertEqual(config["scene_count"], 24)
        self.assertEqual((config["script_min_words"], config["script_max_words"]), (105, 125))

    def test_short_profiles_double_scene_density(self):
        self.assertEqual(build_studio_config("short", 30)["scene_count"], 16)
        self.assertEqual(build_studio_config("short", 45)["scene_count"], 24)
        self.assertEqual(build_studio_config("short", 60)["scene_count"], 32)

    def test_auto_style_routes_by_topic_and_is_not_documentary_default(self):
        self.assertEqual(build_studio_config("short", 45)["style"], "storytelling")
        self.assertEqual(build_studio_config("short", 45, theme="ciência")["style"], "educational")
        self.assertEqual(build_studio_config("short", 45, exact_topic="História do Egito Antigo")["style"], "historical")
        self.assertEqual(build_studio_config("short", 45, exact_topic="Terror em casas abandonadas")["style"], "horror")
        unknown_topic_style = build_studio_config(
            "short", 45, exact_topic="A origem do futebol moderno"
        )["style"]
        self.assertIn(
            unknown_topic_style, {"storytelling", "cinematic", "educational"}
        )
        self.assertEqual(
            unknown_topic_style,
            build_studio_config(
                "short", 45, exact_topic="A origem do futebol moderno"
            )["style"],
        )
        self.assertEqual(build_studio_config("short", 45, theme="história", style="documentary")["style"], "documentary")

    def test_long_profiles_are_landscape_and_scale_scene_and_script_budget(self):
        ten = build_studio_config("long", 10, theme="história")
        twenty = build_studio_config("long", 20, theme="história")
        self.assertEqual(ten["orientation"], "landscape")
        self.assertEqual((ten["width"], ten["height"], ten["fps"]), (1280, 720, 24))
        self.assertEqual(ten["scene_count"], 30)
        self.assertEqual(twenty["scene_count"], 60)
        self.assertGreater(twenty["script_min_words"], ten["script_min_words"])
        self.assertGreater(twenty["script_max_output_tokens"], ten["script_max_output_tokens"])

    def test_scene_director_preserves_exact_source_order_integrity(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scene_director.py").read_text(encoding="utf-8")
        self.assertIn(
            "from scene_segment_integrity import retain_source_ordered_scenes",
            source,
        )
        self.assertIn(
            "scenes, trailing_scenes_dropped, source_order_valid = retain_source_ordered_scenes(",
            source,
        )
        self.assertIn("SCENE_DIRECTOR_AI=FALLBACK_LOCAL", source)
        self.assertNotIn("SCENE_DIRECTOR_AI=FAIL_OPEN", source)

    def test_script_length_validator_respects_short_and_long_ranges(self):
        from studio_config import script_length_valid

        self.assertTrue(script_length_valid(112, 105, 125))
        self.assertFalse(script_length_valid(1300, 105, 125))
        self.assertTrue(script_length_valid(1300, 1288, 1512))
        self.assertFalse(script_length_valid(125, 1288, 1512))
        self.assertFalse(script_length_valid("invalid", 105, 125))

    def test_unsupported_duration_is_rejected(self):
        with self.assertRaises(ValueError):
            build_studio_config("long", 8)
        with self.assertRaises(ValueError):
            build_studio_config("short", 90)

    def test_topic_and_theme_are_mutually_exclusive(self):
        with self.assertRaises(ValueError):
            build_studio_config("short", 45, theme="ciência", exact_topic="Buraco negro")

    def test_selected_style_is_exported_to_pipeline_environment(self):
        for style in sorted(STYLES):
            with self.subTest(style=style):
                config = build_studio_config("short", 45, style=style)
                with patch.dict(os.environ, {}, clear=True):
                    apply_studio_config(config)
                    self.assertEqual(os.environ["SAP_STUDIO_STYLE"], config["style"])
                    self.assertEqual(os.environ["SAP_STUDIO_FORMAT"], "short")
                    self.assertEqual(os.environ["SHORT_QTD_CENAS"], "24")

    def test_free_mode_removes_cloud_key_after_config_is_loaded(self):
        config = build_studio_config("short", 30)
        with patch.dict(os.environ, {"GEMINI_API_KEY": "must-not-leak"}, clear=False):
            apply_studio_config(config)
            self.assertNotIn("GEMINI_API_KEY", os.environ)
            self.assertEqual(os.environ["SAP_FREE_MODE"], "1")
            self.assertEqual(os.environ["SAP_STUDIO_FORMAT"], "short")

    def test_explicit_cloud_mode_preserves_existing_key(self):
        config = build_studio_config("long", 10, cloud_ai=True)
        with patch.dict(os.environ, {"GEMINI_API_KEY": "provided"}, clear=False):
            apply_studio_config(config)
            self.assertEqual(os.environ["GEMINI_API_KEY"], "provided")
            self.assertEqual(os.environ["SAP_FREE_MODE"], "0")


if __name__ == "__main__":
    unittest.main()
