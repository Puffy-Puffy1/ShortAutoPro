import unittest

from script_geography_guard import normalize_dyatlov_geographic_terms


class ScriptGeographyGuardTests(unittest.TestCase):
    def test_dyatlov_named_mountain_uses_encosta_not_costa(self):
        original = (
            "O evento aconteceu na costa leste da montanha Kholat Syakhl, "
            "nos montes Urais."
        )

        corrected, events = normalize_dyatlov_geographic_terms(
            original, "Incidente do Passo Dyatlov"
        )

        self.assertEqual(
            corrected,
            "O evento aconteceu na encosta leste da montanha Kholat Syakhl, "
            "nos montes Urais.",
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["rule"], "DYATLOV_MOUNTAIN_SLOPE_NOT_COAST")
        self.assertEqual(events[0]["replacements"], 1)

    def test_rule_is_idempotent(self):
        corrected, _ = normalize_dyatlov_geographic_terms(
            "costa leste da montanha Kholat Syakhl",
            "Incidente do Passo Dyatlov",
        )

        second, events = normalize_dyatlov_geographic_terms(
            corrected, "Incidente do Passo Dyatlov"
        )

        self.assertEqual(second, corrected)
        self.assertEqual(events, [])

    def test_rule_does_not_touch_other_topics_or_coastal_geography(self):
        text = "A costa leste da montanha Kholat Syakhl foi citada em outro tema."

        unchanged, events = normalize_dyatlov_geographic_terms(
            text, "documentário de geografia"
        )

        self.assertEqual(unchanged, text)
        self.assertEqual(events, [])

    def test_rule_only_matches_the_complete_named_mountain_phrase(self):
        text = "A costa leste do litoral foi atingida pelo vento."

        unchanged, events = normalize_dyatlov_geographic_terms(
            text, "Incidente do Passo Dyatlov"
        )

        self.assertEqual(unchanged, text)
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main()
