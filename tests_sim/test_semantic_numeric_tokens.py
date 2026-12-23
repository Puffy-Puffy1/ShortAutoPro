import unittest

from semantic_numeric_tokens import numeric_tokens, scene_numeric_tokens


class SemanticNumericTokenTests(unittest.TestCase):
    def test_decimal_comma_is_canonicalized(self):
        self.assertEqual(numeric_tokens("2,10 kg"), {"2.10"})

    def test_split_decimal_is_rejoined_only_when_source_backed(self):
        self.assertEqual(
            scene_numeric_tokens("aproximadamente 2 10 kg de ouro", {"2.10"}),
            {"2.10"},
        )

    def test_unverified_integer_pair_is_not_reinterpreted(self):
        self.assertEqual(
            scene_numeric_tokens("foram encontrados 2 10 objetos", {"2", "1599"}),
            {"2", "10"},
        )

    def test_independent_unsupported_number_survives_decimal_recovery(self):
        self.assertEqual(
            scene_numeric_tokens("2 10 kg e mais 10 objetos", {"2.10"}),
            {"2.10", "10"},
        )

    def test_time_and_grouped_thousands_keep_existing_behavior(self):
        self.assertEqual(numeric_tokens("às 19:06 havia 4 500 registros"), {"19", "06", "4500"})


if __name__ == "__main__":
    unittest.main()
