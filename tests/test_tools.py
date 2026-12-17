import unittest

from tools import evaluate_athlete


class ScreeningTests(unittest.TestCase):
    def test_strict_boundaries(self):
        for age, pb, meets in ((19, 109.99, True), (20, 109, False),
                               (19, 110, False), (21, 111, False)):
            with self.subTest(age=age, pb=pb):
                result = evaluate_athlete(age, pb)
                expected = ("meets_illustrative_thresholds" if meets
                            else "does_not_meet_illustrative_thresholds")
                self.assertEqual(result, {
                    "status": expected, "missing_fields": [], "invalid_fields": [],
                })

    def test_missing_values(self):
        self.assertEqual(evaluate_athlete(), {
            "status": "missing_information",
            "missing_fields": ["age", "pb_seconds"],
            "invalid_fields": [],
        })

    def test_invalid_values_and_types(self):
        for value in (True, "19", 19.0, 0, -1, [], float("nan")):
            with self.subTest(age=value):
                self.assertEqual(evaluate_athlete(value, 109)["invalid_fields"], ["age"])
        for value in (False, "109", 0, -1, {}, float("inf"), float("nan")):
            with self.subTest(pb=value):
                self.assertEqual(evaluate_athlete(19, value)["invalid_fields"], ["pb_seconds"])

    def test_simultaneous_missing_and_invalid_fields(self):
        self.assertEqual(evaluate_athlete(pb_seconds="unknown"), {
            "status": "invalid_input", "missing_fields": ["age"],
            "invalid_fields": ["pb_seconds"],
        })
