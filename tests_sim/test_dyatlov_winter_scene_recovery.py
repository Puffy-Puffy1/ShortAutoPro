import unittest

import media_engine_v2


class DyatlovWinterSceneRecoveryTests(unittest.TestCase):
    def test_generic_winter_mountain_scene_inherits_dyatlov_ural_context(self):
        scene = {
            "scene": 5,
            "segment": "de fevereiro de 1959 o evento aconteceu na encosta leste",
            "query": "harsh winter blizzard in remote mountain wilderness",
            "visual_mode": "environment",
            "avoid": ["wrong person", "unrelated event"],
        }

        normalized = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "Incidente do Passo Dyatlov"
        )

        self.assertIsNotNone(normalized)
        self.assertEqual(
            scene["query"],
            "Mountain lakes and clouds over snowy peaks in Urals.jpg",
        )
        self.assertEqual(
            scene["location"],
            "Prepolar Urals near Saranpaul, Khanty-Mansi Autonomous Okrug, Russia",
        )
        self.assertIn("modern geographic context", scene["era"])
        self.assertIn("not as a photograph of Kholat Syakhl", scene["visual_evidence_note"])
        self.assertEqual(scene["avoid"], ["wrong person", "unrelated event"])

        searches = media_engine_v2._targeted_visual_search_queries(
            scene["query"],
            [],
            avoid=scene["avoid"],
            scene_context=(
                "Scene: de fevereiro de 1959 o evento aconteceu na encosta leste"
                "\nASSUNTO: Incidente do Passo Dyatlov"
            ),
        )
        self.assertEqual(
            searches,
            [
                "Mountain lakes and clouds over snowy peaks in Urals.jpg",
                "snowy mountain peaks Saranpaul Khanty Mansi Russia",
                "Prepolar Urals snowy mountain peaks landscape",
            ],
        )

    def test_search_rejects_book_cover_noise_but_allows_requested_books(self):
        book_cover = {
            "title": "MY MOUNTAIN TOPS",
            "description": "Book cover with library classification label",
            "tipo": "image",
            "url": "https://example.test/cover.jpg",
        }
        self.assertTrue(
            media_engine_v2._is_non_photographic_asset(
                book_cover, "Prepolar Urals snowy mountain landscape"
            )
        )
        self.assertFalse(
            media_engine_v2._is_non_photographic_asset(
                book_cover, "historical book cover about mountain exploration"
            )
        )

    def test_dyatlov_cemetery_memorial_drops_geographic_mountain_must(self):
        scene = {
            "scene": 3,
            "segment": "O memorial do grupo Dyatlov tem nove placas com retratos.",
            "query": "snowy mountain memorial cross with nine portrait plaques",
            "visual_mode": "environment",
            "must_have": ["mountain", "cross", "nine portrait plaques"],
        }

        normalized = media_engine_v2._normalize_dyatlov_memorial_cross_scene(
            scene, "Incidente do Passo Dyatlov"
        )

        self.assertIsNotNone(normalized)
        self.assertEqual(
            scene["must_have"],
            ["nine portrait plaques", "memorial"],
        )
        self.assertEqual(
            scene["main_subject"],
            "grave memorial with nine portrait plaques for the Dyatlov group",
        )
        self.assertEqual(scene["visual_mode"], "memorial_context")
        self.assertIn("not a mountain memorial", scene["visual_evidence_note"])

    def test_generic_winter_mountain_scene_does_not_inherit_for_unrelated_topic(self):
        scene = {
            "segment": "A equipe atravessou uma montanha durante o inverno.",
            "query": "harsh winter blizzard in remote mountain wilderness",
            "visual_mode": "environment",
        }

        normalized = media_engine_v2._normalize_dyatlov_ural_winter_scene(
            scene, "documentário de geografia"
        )

        self.assertIsNone(normalized)
        self.assertEqual(
            scene["query"],
            "harsh winter blizzard in remote mountain wilderness",
        )


if __name__ == "__main__":
    unittest.main()
