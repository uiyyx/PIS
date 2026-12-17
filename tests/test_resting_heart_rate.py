from __future__ import annotations

import unittest

from resting_heart_rate import (
    InsufficientRestingHeartRateData,
    RestingHeartRateEstimator,
)


class RestingHeartRateEstimatorTests(unittest.TestCase):
    def test_uses_median_of_final_five_minutes_after_rest(self) -> None:
        estimator = RestingHeartRateEstimator(15, started_at=100.0)
        for second in range(900):
            heart_rate = 135.0 if second < 600 else 62.0
            if second == 700:
                heart_rate = 180.0
            estimator.add_sample(
                heart_rate,
                timestamp=100.0 + second,
            )

        result = estimator.estimate()

        self.assertEqual(result.heart_rate_bpm, 62.0)
        self.assertEqual(result.valid_samples, 300)
        self.assertEqual(result.expected_samples, 300)
        self.assertEqual(result.valid_fraction, 1.0)

    def test_rejects_insufficient_valid_measurement_coverage(self) -> None:
        estimator = RestingHeartRateEstimator(15, started_at=0.0)
        for second in range(600, 900):
            heart_rate = 70.0 if second < 809 else None
            estimator.add_sample(heart_rate, timestamp=float(second))

        with self.assertRaises(InsufficientRestingHeartRateData) as context:
            estimator.estimate()

        self.assertEqual(context.exception.valid_samples, 209)
        self.assertEqual(context.exception.expected_samples, 300)

    def test_ignores_invalid_and_pre_session_samples(self) -> None:
        estimator = RestingHeartRateEstimator(15, started_at=0.0)
        estimator.add_sample(250.0, timestamp=-1.0)
        for second in range(600, 900):
            estimator.add_sample(
                float("nan") if second % 5 == 0 else 68.0,
                timestamp=float(second),
            )

        result = estimator.estimate()

        self.assertEqual(result.heart_rate_bpm, 68.0)
        self.assertEqual(result.valid_samples, 240)

    def test_ignores_duplicate_sample_timestamps(self) -> None:
        estimator = RestingHeartRateEstimator(15, started_at=0.0)
        estimator.add_sample(60.0, timestamp=600.0)
        estimator.add_sample(180.0, timestamp=600.0)
        for second in range(601, 900):
            estimator.add_sample(60.0, timestamp=float(second))

        result = estimator.estimate()

        self.assertEqual(result.heart_rate_bpm, 60.0)
        self.assertEqual(result.valid_samples, 300)

    def test_paused_time_is_excluded_from_countdown_and_measurement(self) -> None:
        estimator = RestingHeartRateEstimator(15, started_at=0.0)
        estimator.pause(timestamp=100.0)
        estimator.add_sample(180.0, timestamp=110.0)

        self.assertEqual(estimator.elapsed_seconds(timestamp=120.0), 100.0)

        estimator.resume(timestamp=130.0)
        self.assertEqual(estimator.elapsed_seconds(timestamp=130.0), 100.0)
        estimator.add_sample(180.0, timestamp=129.0)
        for active_second in range(600, 900):
            estimator.add_sample(
                66.0,
                timestamp=float(active_second + 30),
            )

        result = estimator.estimate()

        self.assertEqual(result.heart_rate_bpm, 66.0)
        self.assertEqual(result.valid_samples, 300)


if __name__ == "__main__":
    unittest.main()
