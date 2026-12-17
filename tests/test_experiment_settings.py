from __future__ import annotations

import unittest

from experiment_settings import (
    DEFAULT_EXPERIMENT_LENGTH_MINUTES,
    DEFAULT_RESTING_HR_RETRIEVAL_MINUTES,
    parse_experiment_length_minutes,
    parse_resting_hr_retrieval_minutes,
)


class ExperimentSettingsTests(unittest.TestCase):
    def test_default_duration_is_one_hour(self) -> None:
        self.assertEqual(DEFAULT_EXPERIMENT_LENGTH_MINUTES, 60)

    def test_accepts_positive_whole_minutes(self) -> None:
        self.assertEqual(parse_experiment_length_minutes("25"), 25)
        self.assertEqual(parse_experiment_length_minutes(60.0), 60)

    def test_rejects_nonpositive_fractional_and_nonfinite_values(self) -> None:
        for value in (
            0,
            -1,
            1.5,
            True,
            float("inf"),
            1e308,
            "not a number",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_experiment_length_minutes(value)

    def test_resting_hr_retrieval_defaults_to_15_minutes(self) -> None:
        self.assertEqual(DEFAULT_RESTING_HR_RETRIEVAL_MINUTES, 15)
        self.assertEqual(parse_resting_hr_retrieval_minutes("20"), 20)
        with self.assertRaisesRegex(ValueError, "at least 15 minutes"):
            parse_resting_hr_retrieval_minutes("14")
        with self.assertRaisesRegex(ValueError, "positive whole number"):
            parse_resting_hr_retrieval_minutes("not a number")


if __name__ == "__main__":
    unittest.main()
