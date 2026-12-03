import unittest

from story_identity_policy import apply_story_identity_policy


class StoryIdentityPolicyTests(unittest.TestCase):
    def setUp(self):
        self.scenes = [
            {"scene": 1, "segment": "O lançamento que aterrorizou o mundo e iniciou a Corrida Espacial", "query": "old", "must_have": ["rocket"]},
            {"scene": 2, "segment": "A Apollo 11 encerrou essa disputa e realizou o objetivo nacional", "query": "old", "must_have": ["document"]},
            {"scene": 3, "segment": "norte-americano estabelecido em 1961 pelo presidente John F Kennedy de antes", "query": "old", "must_have": ["document"]},
            {"scene": 4, "segment": "de esta década acabar aterrissar um homem na Lua e retorná-lo", "query": "old", "must_have": ["moon"]},
            {"scene": 5, "segment": "em segurança para a Terra Os três astronautas foram recebidos com", "query": "old", "must_have": ["person"]},
            {"scene": 6, "segment": "enormes celebrações nos Estados Unidos e pelo mundo recebendo diversas", "query": "old", "must_have": ["crowd"]},
            {"scene": 7, "segment": "condecorações e homenagens Antecedentes Os Estados Unidos estavam no meio", "query": "old", "must_have": ["architecture"]},
            {"scene": 8, "segment": "da Guerra Fria uma disputa geopolítica com a União Soviética", "query": "old", "must_have": ["map", "apollo 11"]},
            {"scene": 9, "segment": "no final da década de 1950 e início da de 1960", "query": "old", "must_have": ["newspaper", "apollo 11"], "metadata_only_must": ["1950s", "Apollo 11"]},
            {"scene": 10, "segment": "Os soviéticos lançaram em 4 de outubro de 1957", "query": "old", "must_have": ["rocket", "apollo 11"], "metadata_only_must": ["Apollo 11"]},
            {"scene": 11, "segment": "o Sputnik 1 o primeiro satélite artificial da história", "query": "old", "must_have": ["satellite", "apollo 11"], "metadata_only_must": ["Apollo 11"]},
            {"scene": 12, "segment": "Isto causou temores ao redor do mundo", "query": "old", "must_have": ["television", "apollo 11"], "metadata_only_must": ["Apollo 11"]},
        ]
        self.original_segments = [scene["segment"] for scene in self.scenes]

    def test_apollo_and_sputnik_identity_are_scoped_to_the_correct_scenes(self):
        scenes, changes = apply_story_identity_policy(self.scenes, "Apollo 11")
        by_number = {scene["scene"]: scene for scene in scenes}

        self.assertEqual(by_number[1]["metadata_only_must"], ["Sputnik 1"])
        self.assertEqual(by_number[1]["must_have"], ["rocket", "Sputnik 1"])
        self.assertNotIn("Saturn V", by_number[1]["query"])

        self.assertIn("Apollo 11", by_number[2]["metadata_only_must"])
        self.assertEqual(by_number[2]["must_have"], ["astronaut", "Apollo 11"])
        self.assertIn("crew", by_number[2]["query"].lower())
        self.assertEqual(by_number[3]["metadata_only_must"], ["John F. Kennedy"])
        self.assertEqual(by_number[3]["must_have"], ["person", "John F. Kennedy"])
        self.assertIn("John F Kennedy", by_number[3]["query"])

        self.assertEqual(by_number[4]["metadata_only_must"], ["Apollo 11"])
        self.assertEqual(by_number[4]["must_have"], ["astronaut", "Apollo 11"])
        self.assertEqual(by_number[5]["must_have"], ["capsule", "ocean", "Apollo 11"])
        self.assertEqual(by_number[6]["must_have"], ["crowd", "Apollo 11"])
        self.assertEqual(by_number[7]["must_have"], ["medal", "Apollo 11"])

        self.assertEqual(by_number[8]["metadata_only_must"], ["Cold War"])
        self.assertEqual(by_number[8]["must_have"], ["map", "Cold War"])
        self.assertEqual(by_number[9]["metadata_only_must"], [])
        self.assertEqual(by_number[9]["must_have"], ["newspaper"])
        self.assertIn("late 1950s", " ".join(by_number[9]["preferred_visuals"]))

        for number in (10, 11, 12):
            scene = by_number[number]
            self.assertIn("Sputnik 1", scene["metadata_only_must"])
            self.assertNotIn("Apollo 11", scene["must_have"])
            self.assertNotIn("Apollo 11", scene["metadata_only_must"])

        self.assertIn("sputnik_world_reaction", {item["rule"] for item in changes})

    def test_real_apollo11_script_routes_each_phase_to_the_right_visual(self):
        source = [
            {"scene": 1, "segment": "O que realmente aconteceu quando dois astronautas pisaram na Lua em 1969?"},
            {"scene": 2, "segment": "Em 20 de julho daquele ano, a humanidade alcançou a Lua pela primeira vez."},
            {"scene": 3, "segment": "A histórica missão Apollo 11 foi lançada por um foguete Saturno V em 16 de julho."},
            {"scene": 4, "segment": "Os astronautas Neil Armstrong e Buzz Aldrin alunissaram o módulo lunar Eagle."},
            {"scene": 5, "segment": "Armstrong tornou-se o primeiro humano a pisar na superfície lunar"},
            {"scene": 6, "segment": "e falou a famosa frase sobre o pequeno passo."},
            {"scene": 7, "segment": "Michael Collins pilotou sozinho o módulo de comando Columbia em órbita."},
            {"scene": 8, "segment": "Os dois astronautas passaram um total de 21 horas e meia na Lua"},
            {"scene": 9, "segment": "e coletaram 21,5 quilogramas de material."},
            {"scene": 10, "segment": "Eles passaram duas horas e quinze minutos fora da espaçonave."},
            {"scene": 11, "segment": "A missão encerrou a Corrida Espacial."},
        ]
        original = [scene["segment"] for scene in source]

        scenes, changes = apply_story_identity_policy(source, "Apollo 11")
        by_number = {scene["scene"]: scene for scene in scenes}
        rules = {item["rule"] for item in changes}

        # The hook and date context are part of Apollo 11, not generic space imagery.
        for number in (1, 2):
            self.assertEqual(by_number[number]["metadata_only_must"], ["Apollo 11"])
            self.assertIn("Apollo 11", by_number[number]["query"])
            self.assertTrue(
                {"museum display", "spacesuit exhibition", "mannequin"}.issubset(
                    set(by_number[number]["avoid"])
                )
            )

        # Saturn V launch must not be illustrated by the Eagle lunar module.
        self.assertEqual(by_number[3]["query"],
            "Apollo 11 Saturn V rocket launch Kennedy Space Center 16 July 1969 historical NASA photograph")
        self.assertEqual(by_number[3]["must_have"], ["rocket", "Apollo 11"])
        self.assertEqual(by_number[3]["metadata_only_must"], ["Apollo 11"])
        self.assertIn("apollo_11_saturn_v_launch", rules)

        self.assertIn("apollo_11_eagle_landing", rules)
        self.assertEqual(by_number[4]["metadata_only_must"], ["Apollo 11"])
        self.assertEqual(by_number[5]["metadata_only_must"], ["Apollo 11"])
        self.assertIn("apollo_11_armstrong_first_step", rules)
        self.assertEqual(by_number[6]["metadata_only_must"], ["Apollo 11"])
        self.assertIn("apollo_11_collins_lunar_orbit", rules)
        self.assertEqual(by_number[7]["metadata_only_must"], ["Apollo 11"])
        self.assertIn("apollo_11_lunar_sample_collection", rules)
        self.assertEqual(by_number[9]["must_have"], ["astronaut", "rock", "Apollo 11"])
        self.assertEqual(by_number[9]["metadata_only_must"], ["Apollo 11"])
        self.assertIn("apollo_11_extravehicular_activity", rules)
        self.assertEqual(by_number[10]["metadata_only_must"], ["Apollo 11"])
        self.assertIn("apollo_11_space_race_context", rules)
        self.assertEqual(by_number[11]["metadata_only_must"], ["Apollo 11"])
        self.assertIn("mission control", by_number[11]["query"].lower())
        self.assertIn("Gemini", by_number[11]["avoid"])

        # Policy enriches scene contracts but never rewrites or mutates narration.
        self.assertEqual([scene["segment"] for scene in scenes], original)
        self.assertEqual([scene["segment"] for scene in source], original)

    def test_saturn_v_launch_rule_wins_over_generic_apollo11_identity(self):
        source = [{
            "scene": 1,
            "segment": "A Apollo 11 foi lançada pelo foguete Saturno V em 16 de julho de 1969.",
            "query": "old lunar module query",
            "must_have": ["spacecraft"],
        }]

        scenes, changes = apply_story_identity_policy(source, "Apollo 11")

        self.assertEqual(scenes[0]["must_have"], ["rocket", "Apollo 11"])
        self.assertIn("Saturn V rocket launch", scenes[0]["query"])
        self.assertNotIn("lunar module Eagle", scenes[0]["query"])
        self.assertIn("apollo_11_saturn_v_launch", {item["rule"] for item in changes})

    def test_sample_collection_cannot_fall_back_to_modern_mars_rover_imagery(self):
        source = [{
            "scene": 1,
            "segment": "Os astronautas coletaram 21,5 quilogramas de amostras e rochas lunares.",
            "query": "old",
            "must_have": ["rock"],
        }]

        scenes, changes = apply_story_identity_policy(source, "Apollo 11")
        scene = scenes[0]

        self.assertIn("Apollo 11", scene["metadata_only_must"])
        self.assertIn("astronaut", scene["must_have"])
        self.assertIn("rock", scene["must_have"])
        self.assertIn("Mars", scene["avoid"])
        self.assertIn("Perseverance", scene["avoid"])
        self.assertIn(
            "apollo_11_lunar_sample_collection",
            {item["rule"] for item in changes},
        )

    def test_unrelated_pre_mission_history_does_not_inherit_apollo_identity(self):
        source = [
            {"scene": 1, "segment": "A Guerra Fria opunha Estados Unidos e União Soviética."},
            {"scene": 2, "segment": "O Sputnik 1 foi lançado em 1957."},
            {"scene": 3, "segment": "Apollo 11 alcançou a Lua."},
        ]

        scenes, _ = apply_story_identity_policy(source, "Apollo 11")

        self.assertEqual(scenes[0]["metadata_only_must"], ["Cold War"])
        self.assertEqual(scenes[1]["metadata_only_must"], ["Sputnik 1"])
        self.assertEqual(scenes[2]["metadata_only_must"], ["Apollo 11"])

    def test_cold_war_context_can_span_adjacent_scene_segments(self):
        source = [
            {
                "scene": 1,
                "segment": "Antecedentes. Os Estados Unidos estavam no meio da Guerra Fria",
                "query": "old",
                "must_have": ["globe"],
            },
            {
                "scene": 2,
                "segment": "uma disputa geopolítica com a União Soviética",
                "query": "old",
                "must_have": ["table"],
            },
        ]

        scenes, _ = apply_story_identity_policy(source, "Apollo 11")
        by_number = {scene["scene"]: scene for scene in scenes}

        self.assertEqual(by_number[1]["must_have"], ["map", "Cold War"])
        self.assertEqual(by_number[1]["metadata_only_must"], ["Cold War"])
        self.assertEqual(by_number[2]["must_have"], ["globe", "Cold War"])
        self.assertEqual(by_number[2]["metadata_only_must"], ["Cold War"])
        for scene in scenes:
            self.assertNotIn("Apollo 11", scene["must_have"])

    def test_sputnik_launch_segment_prefers_launch_vehicle_over_satellite_display(self):
        source = [{
            "scene": 1,
            "segment": (
                "Os soviéticos lançaram em 4 de outubro de 1957 o Sputnik 1 "
                "o primeiro satélite artificial da história"
            ),
            "query": "old",
            "must_have": ["satellite"],
        }]

        scenes, _ = apply_story_identity_policy(source, "Apollo 11")

        self.assertEqual(scenes[0]["must_have"], ["rocket", "Sputnik 1"])
        self.assertIn("launch vehicle", scenes[0]["query"])
        self.assertEqual(scenes[0]["metadata_only_must"], ["Sputnik 1"])

    def test_policy_replaces_stale_wrong_scene_anchors(self):
        scenes, _ = apply_story_identity_policy(self.scenes, "Apollo 11")
        by_number = {scene["scene"]: scene for scene in scenes}
        self.assertNotIn("architecture", by_number[7]["must_have"])
        self.assertNotIn("television", by_number[12]["must_have"])
        self.assertNotIn("Apollo 11", by_number[8]["must_have"])
        self.assertNotIn("Apollo 11", by_number[10]["metadata_only_must"])

    def test_narration_is_never_rewritten_and_input_is_not_mutated(self):
        scenes, _ = apply_story_identity_policy(self.scenes, "Apollo 11")
        self.assertEqual([scene["segment"] for scene in scenes], self.original_segments)
        self.assertEqual([scene["segment"] for scene in self.scenes], self.original_segments)
        self.assertNotIn("metadata_only_must", self.scenes[1])

    def test_other_topics_are_left_unchanged(self):
        scenes, changes = apply_story_identity_policy(self.scenes, "mistérios históricos")
        self.assertEqual(changes, [])
        self.assertEqual(scenes, self.scenes)


if __name__ == "__main__":
    unittest.main()
