import unittest
from unittest.mock import patch

from media_visual_verifier import _local_visual_result


class LocalClipVisualVerifierTests(unittest.TestCase):
    def test_local_clip_accepts_clear_pixel_alignment(self):
        # Four negative prompts follow the primary scene prompt.
        with patch(
            "media_visual_verifier._local_clip_score",
            return_value=[0.34, 0.20, 0.18, 0.17, 0.19],
        ):
            result = _local_visual_result(
                b"mock-image-bytes",
                "image/jpeg",
                [],
                [],
                "A scanned page from the Voynich manuscript",
                "Voynich manuscript illustrated folio",
            )

        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["method"], "local_clip_pixel_alignment")
        self.assertGreaterEqual(result["scene_match"]["score"], 0.22)
        self.assertGreaterEqual(result["scene_match"]["contrastive_margin"], 0.015)

    def test_local_clip_blocks_weak_scene_match(self):
        with patch(
            "media_visual_verifier._local_clip_score",
            return_value=[0.22, 0.21, 0.19, 0.18, 0.20],
        ):
            result = _local_visual_result(
                b"mock-image-bytes",
                "image/jpeg",
                [],
                [],
                "A scanned page from the Voynich manuscript",
                "Voynich manuscript illustrated folio",
            )

        self.assertEqual(result["status"], "BLOCK")
        self.assertEqual(result["reason"], "local_clip_scene_intent_mismatch")

    def test_local_clip_blocks_missing_must_anchor_evidence(self):
        # Scene prompt passes, but the explicit MUST has no positive margin.
        with patch(
            "media_visual_verifier._local_clip_score",
            return_value=[0.34, 0.20, 0.18, 0.17, 0.19, 0.19, 0.20],
        ):
            result = _local_visual_result(
                b"mock-image-bytes",
                "image/jpeg",
                ["open book"],
                [],
                "An open medieval manuscript",
                "open manuscript book",
            )

        self.assertEqual(result["status"], "BLOCK")
        self.assertEqual(result["reason"], "local_clip_must_anchor_not_confirmed")

    def test_local_clip_blocks_visible_avoid_anchor(self):
        # Scene prompt passes, but the avoid element scores as visible.
        with patch(
            "media_visual_verifier._local_clip_score",
            return_value=[0.34, 0.20, 0.18, 0.17, 0.19, 0.15, 0.14, 0.31, 0.20],
        ):
            result = _local_visual_result(
                b"mock-image-bytes",
                "image/jpeg",
                [],
                ["modern computer screen"],
                "An archival manuscript page",
                "manuscript scan",
            )

        self.assertEqual(result["status"], "BLOCK")
        self.assertEqual(result["reason"], "local_clip_avoid_anchor_detected")


if __name__ == "__main__":
    unittest.main()
