import unittest

from scene_segment_integrity import retain_source_ordered_scenes


class SceneSegmentIntegrityTests(unittest.TestCase):
    def test_valid_segments_form_an_exact_ordered_script_partition(self):
        script = "A polícia divulgou o vídeo em 2013. Funcionários encontraram o corpo."
        scenes = [
            {"segment": "A polícia divulgou o vídeo em 2013."},
            {"segment": "Funcionários encontraram o corpo."},
        ]

        retained, dropped, valid = retain_source_ordered_scenes(script, scenes)

        self.assertTrue(valid)
        self.assertEqual(dropped, 0)
        self.assertEqual(retained, scenes)

    def test_trailing_ai_filler_is_discarded_after_full_script_coverage(self):
        script = "A polícia divulgou o vídeo em 2013. Funcionários encontraram o corpo."
        scenes = [
            {"segment": "A polícia divulgou o vídeo em 2013."},
            {"segment": "Funcionários encontraram o corpo."},
            {"segment": "Extra closing scene to complete 3 segments."},
            {"segment": "Final concluding view of the historic building."},
        ]

        retained, dropped, valid = retain_source_ordered_scenes(script, scenes)

        self.assertTrue(valid)
        self.assertEqual(dropped, 2)
        self.assertEqual(
            [scene["segment"] for scene in retained],
            [
                "A polícia divulgou o vídeo em 2013.",
                "Funcionários encontraram o corpo.",
            ],
        )

    def test_invented_text_before_script_completion_invalidates_ai_segmentation(self):
        script = "A polícia divulgou o vídeo em 2013. Funcionários encontraram o corpo."
        scenes = [
            {"segment": "A polícia divulgou o vídeo em 2013."},
            {"segment": "Uma teoria paranormal foi comprovada."},
            {"segment": "Funcionários encontraram o corpo."},
        ]

        retained, dropped, valid = retain_source_ordered_scenes(script, scenes)

        self.assertFalse(valid)
        self.assertEqual(retained, [])
        self.assertEqual(dropped, 0)

    def test_missing_or_reordered_script_words_invalidate_ai_segmentation(self):
        script = "A polícia divulgou o vídeo em 2013. Funcionários encontraram o corpo."
        scenes = [
            {"segment": "Funcionários encontraram o corpo."},
            {"segment": "A polícia divulgou o vídeo em 2013."},
        ]

        retained, dropped, valid = retain_source_ordered_scenes(script, scenes)

        self.assertFalse(valid)
        self.assertEqual(retained, [])
        self.assertEqual(dropped, 0)

    def test_comparison_ignores_case_and_punctuation_only(self):
        script = "A Polícia divulgou o vídeo em 2013."
        scenes = [{"segment": "a polícia DIVULGOU o vídeo, em 2013!"}]

        retained, dropped, valid = retain_source_ordered_scenes(script, scenes)

        self.assertTrue(valid)
        self.assertEqual(dropped, 0)
        self.assertEqual(retained, scenes)


if __name__ == "__main__":
    unittest.main()
