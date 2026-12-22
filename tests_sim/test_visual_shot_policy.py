import unittest
from pathlib import Path

from visual_shot_policy import (
    fallback_shot, normalize_narrative_role, normalize_shot_type,
    normalize_visual_mode, resolve_shot_type,
)


class VisualShotPolicyTests(unittest.TestCase):
    def test_normalizes_common_director_labels(self):
        self.assertEqual(normalize_shot_type("wide shot"), "wide")
        self.assertEqual(normalize_shot_type("close-up"), "closeup")
        self.assertEqual(normalize_shot_type("macro"), "detail")
        self.assertEqual(normalize_shot_type("portrait"), "portrait")
        self.assertEqual(normalize_shot_type("security footage"), "")

    def test_scene_director_requests_and_persists_visual_metadata(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / "scene_director.py").read_text(encoding="utf-8")
        self.assertIn("- visual_mode:", source)
        self.assertIn("- shot_type:", source)
        self.assertIn("- narrative_role:", source)
        self.assertIn('"visual_mode": visual_mode', source)
        self.assertIn('"shot_type": shot_type', source)
        self.assertIn('"narrative_role": narrative_role', source)

    def test_visual_directors_receive_selected_style_and_scene_roles(self):
        root = Path(__file__).resolve().parents[1]
        documentary = (root / "documentary_director.py").read_text(encoding="utf-8")
        visual = (root / "visual_director.py").read_text(encoding="utf-8")
        self.assertIn("SAP_STUDIO_STYLE", documentary)
        self.assertIn('"narrative_role": limpar(cena.get("narrative_role", ""))', documentary)
        self.assertIn("SAP_STUDIO_STYLE", visual)
        self.assertIn('"narrative_role": clean(scene.get("narrative_role"))', visual)
        self.assertIn("não imponha estética documental", documentary.lower())
        self.assertIn("não imponha estética documental", visual.lower())

    def test_normalizes_scene_visual_modes_and_aliases(self):
        self.assertEqual(normalize_visual_mode("human context"), "human_context")
        self.assertEqual(normalize_visual_mode("portrait"), "human_context")
        self.assertEqual(normalize_visual_mode("map"), "map_context")
        self.assertEqual(normalize_visual_mode("archival"), "archive")
        self.assertEqual(normalize_visual_mode("chart"), "map_context")
        self.assertEqual(normalize_visual_mode("document_context"), "document_context")
        self.assertEqual(normalize_visual_mode("memorial_context"), "memorial_context")
        self.assertEqual(normalize_visual_mode("abstract_context"), "abstract_context")
        self.assertEqual(normalize_visual_mode("cta_reuse"), "cta_reuse")
        self.assertEqual(normalize_visual_mode("unknown style"), "")
        self.assertEqual(normalize_shot_type("silhouette"), "medium")

    def test_narrative_role_uses_supported_value_or_boundary_fallback(self):
        self.assertEqual(normalize_narrative_role("turning point", 4, 12), "turning_point")
        self.assertEqual(normalize_narrative_role("unknown", 1, 12), "hook")
        self.assertEqual(normalize_narrative_role("unknown", 12, 12), "conclusion")
        self.assertEqual(normalize_narrative_role("unknown", 6, 12), "development")

    def test_candidate_has_priority_over_original(self):
        self.assertEqual(
            resolve_shot_type("wide shot", "medium", 2, "environment", "medium"),
            "wide",
        )

    def test_original_is_preserved_when_candidate_is_invalid(self):
        self.assertEqual(
            resolve_shot_type("generic", "close up", 3, "object", "wide"),
            "closeup",
        )

    def test_environment_fallback_varies_framing(self):
        first = fallback_shot(1, "environment", "")
        second = fallback_shot(2, "environment", first)
        self.assertEqual(first, "wide")
        self.assertEqual(second, "medium")

    def test_human_context_prefers_stable_portrait(self):
        self.assertEqual(fallback_shot(4, "human_context", "portrait"), "portrait")

    def test_documentary_fallback_uses_detail_and_medium(self):
        self.assertEqual(fallback_shot(1, "document", ""), "medium")
        self.assertEqual(fallback_shot(2, "evidence", "medium"), "detail")


if __name__ == "__main__":
    unittest.main()
