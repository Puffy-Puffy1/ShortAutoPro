import unittest

from story_identity_policy import apply_story_identity_policy


class StoryIdentityPolicyTests(unittest.TestCase):
    def setUp(self):
        self.scenes = [
            {"scene": 1, "segment": "Em plena Guerra Fria,", "query": "old query", "must_have": ["map"]},
            {"scene": 2, "segment": "um lançamento soviético causou temores", "query": "old query", "must_have": ["rocket"]},
            {"scene": 3, "segment": "ao redor do mundo inteiro.", "query": "earth globe view", "must_have": ["globe"]},
            {"scene": 4, "segment": "Os Estados Unidos estavam no meio dessa disputa geopolítica", "query": "old query", "must_have": ["flag"]},
            {"scene": 5, "segment": "no final da década de 1950 e início da de 1960.", "query": "old query", "must_have": ["car"]},
            {"scene": 6, "segment": "Os soviéticos lançaram em 4 de outubro de 1957 o Sputnik 1,", "query": "old query", "must_have": ["satellite"]},
            {"scene": 7, "segment": "o primeiro satélite artificial da história.", "query": "old query", "must_have": ["Earth"]},
            {"scene": 8, "segment": "Anos depois, a Apollo 11 encerrou a Corrida Espacial", "query": "old query", "must_have": ["rocket"]},
            {"scene": 9, "segment": "o objetivo nacional estabelecido em 1961 pelo presidente John F. Kennedy", "query": "old query", "must_have": ["microphone"]},
            {"scene": 10, "segment": "aterrissar um homem na Lua e retorná-lo em segurança para a Terra.", "query": "old query", "must_have": ["astronaut"]},
            {"scene": 11, "segment": "Os três astronautas foram recebidos com enormes celebrações nos Estados Unidos e pelo mundo,", "query": "old query", "must_have": ["confetti"]},
            {"scene": 12, "segment": "recebendo diversas condecorações e homenagens. Comente o que acha!", "query": "old query", "must_have": ["medal"]},
        ]
        self.original_segments = [s["segment"] for s in self.scenes]

    def test_apollo_11_story_receives_historical_identity_anchors(self):
        scenes, changes = apply_story_identity_policy(self.scenes, "Apollo 11")
        by_number = {s["scene"]: s for s in scenes}

        self.assertIn("Sputnik 1", by_number[2]["metadata_only_must"])
        self.assertIn("Soviet Union", by_number[2]["metadata_only_must"])
        self.assertIn("Sputnik 1", by_number[6]["metadata_only_must"])
        self.assertIn("Sputnik 1", by_number[7]["metadata_only_must"])
        self.assertIn("Apollo 11", by_number[8]["metadata_only_must"])
        self.assertIn("Saturn V", by_number[8]["metadata_only_must"])
        self.assertIn("John F. Kennedy", by_number[9]["metadata_only_must"])
        self.assertIn("1961", by_number[9]["metadata_only_must"])
        for number in (10, 11, 12):
            self.assertIn("Apollo 11", by_number[number]["metadata_only_must"])

        self.assertIn("Apollo 11", by_number[10]["query"])
        self.assertIn("John F Kennedy", by_number[9]["query"])
        self.assertTrue(changes)

    def test_identity_anchors_are_also_metadata_requirements(self):
        scenes, _ = apply_story_identity_policy(self.scenes, "Apollo 11")
        for scene in scenes:
            metadata = scene.get("metadata_only_must", [])
            self.assertTrue(set(metadata).issubset(set(scene["must_have"])))

    def test_narration_is_never_rewritten_and_input_is_not_mutated(self):
        scenes, _ = apply_story_identity_policy(self.scenes, "Apollo 11")
        self.assertEqual([s["segment"] for s in scenes], self.original_segments)
        self.assertEqual([s["segment"] for s in self.scenes], self.original_segments)
        self.assertNotIn("metadata_only_must", self.scenes[8])

    def test_other_topics_are_left_unchanged(self):
        scenes, changes = apply_story_identity_policy(self.scenes, "mistérios históricos")
        self.assertEqual(changes, [])
        self.assertEqual(scenes, self.scenes)


if __name__ == "__main__":
    unittest.main()
