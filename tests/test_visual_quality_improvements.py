import unittest

import media_engine_v2
from render_engine_v2 import allocate_scene_durations
from visual_quality_policy_v1 import signature_for_candidate


class VisualQualityImprovementTests(unittest.TestCase):
    def test_acquisition_requires_720p_equivalent_source_area(self):
        self.assertIsNotNone(
            media_engine_v2._resolution_issue({"width": 640, "height": 360})
        )
        self.assertIsNone(
            media_engine_v2._resolution_issue({"width": 720, "height": 1280})
        )
        self.assertIsNone(
            media_engine_v2._resolution_issue({"width": 1920, "height": 1080})
        )

    def test_near_duplicate_assets_are_ranked_after_distinct_alternatives(self):
        previous = {
            "description": (
                "snowy winter mountain forest hiking trail cold landscape"
            )
        }
        previous_signature = signature_for_candidate(previous)
        candidates = [
            {
                "id": "near-duplicate",
                "source": "Pexels",
                "description": (
                    "snowy winter mountain forest hiking trail cold landscape "
                    "scenic image"
                ),
                "score": 120,
            },
            {
                "id": "distinct",
                "source": "Wikimedia",
                "description": "historic stone cabin remote village mountain shelter",
                "score": 20,
            },
        ]
        ranked = media_engine_v2._rank_candidates_by_visual_diversity(
            candidates,
            {
                "segment": "The hikers reach a stone cabin in the mountains.",
                "query": "stone cabin mountain hikers",
            },
            [previous_signature],
        )
        self.assertEqual(ranked[0]["id"], "distinct")
        self.assertIn("_sap_visual_quality", ranked[0])

    def test_first_scene_preserves_provider_candidate_order(self):
        candidates = [
            {"id": "provider-first", "source": "Pexels", "description": "generic mountain image", "score": 40},
            {"id": "provider-second", "source": "Wikimedia", "description": "specific historic cabin photo", "score": 15},
        ]
        ranked = media_engine_v2._rank_candidates_by_visual_diversity(
            candidates,
            {"segment": "A cabin appears in the mountain landscape.", "query": "historic cabin mountain"},
            [],
        )
        self.assertEqual(
            [item["id"] for item in ranked],
            ["provider-first", "provider-second"],
        )

    def test_scene_durations_keep_a_floor_without_changing_total_runtime(self):
        weights = [0.2, 0.2, 0.2, 0.2, 100.0, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2, 0.2]
        durations = allocate_scene_durations(45.0, weights)
        self.assertEqual(len(durations), len(weights))
        self.assertAlmostEqual(sum(durations), 45.0, places=6)
        self.assertGreaterEqual(min(durations), 1.149)

    def test_short_timelines_scale_the_minimum_safely(self):
        durations = allocate_scene_durations(4.0, [1.0] * 10)
        self.assertAlmostEqual(sum(durations), 4.0, places=6)
        self.assertTrue(all(value > 0 for value in durations))


if __name__ == "__main__":
    unittest.main()
