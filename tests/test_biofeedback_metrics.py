from __future__ import annotations

import unittest

from biofeedback_metrics import (
    SedentaryBurdenTracker,
    estimate_hrmax,
    estimate_met,
)


class BiofeedbackMetricsTests(unittest.TestCase):
    def test_estimates_hrmax_for_selected_sex_at_birth(self) -> None:
        self.assertAlmostEqual(estimate_hrmax(40, "female"), 170.8)
        self.assertAlmostEqual(estimate_hrmax(40, "male"), 180.0)

    def test_estimates_and_clamps_met(self) -> None:
        self.assertAlmostEqual(estimate_met(130.0, 60.0, 200.0), 5.5)
        self.assertEqual(estimate_met(20.0, 60.0, 200.0), 1.0)
        self.assertEqual(estimate_met(300.0, 60.0, 200.0), 12.0)

    def test_requires_hrmax_above_resting_heart_rate(self) -> None:
        with self.assertRaises(ValueError):
            estimate_met(100.0, 100.0, 100.0)

    def test_burden_uses_mean_met_per_half_minute(self) -> None:
        tracker = SedentaryBurdenTracker()
        action = None
        for met in [1.0] * 20 + [2.0] * 9:
            action = tracker.update(met)
        self.assertEqual(tracker.seconds_until_update, 1)

        action = tracker.update(None)

        self.assertIsNone(action)
        self.assertEqual(tracker.seconds_until_update, 30)
        expected_mean = (20.0 + 18.0) / 29.0
        self.assertAlmostEqual(
            tracker.value,
            (1.5 - expected_mean) * 0.5,
        )
        self.assertEqual(tracker.position, "sit")

    def test_posture_changes_only_after_action_confirmation(self) -> None:
        tracker = SedentaryBurdenTracker(threshold=0.25)
        self.assertEqual(tracker.current_weight, 1.0)

        self.assertEqual(self._send_interval(tracker, 1.0), "stand")
        self.assertAlmostEqual(tracker.value, 0.25)
        self.assertEqual(tracker.position, "sit")
        self.assertEqual(tracker.current_weight, 1.0)

        tracker.confirm_position("stand")
        self.assertEqual(tracker.position, "stand")
        self.assertEqual(tracker.current_weight, 1.2)

        self.assertIsNone(self._send_interval(tracker, 1.0))
        self.assertAlmostEqual(tracker.value, 0.4)
        self.assertEqual(tracker.position, "stand")

        self.assertEqual(self._send_interval(tracker, 3.0), "sit")
        self.assertEqual(tracker.value, 0.0)
        self.assertEqual(tracker.position, "stand")
        self.assertEqual(tracker.current_weight, 1.2)

        tracker.confirm_position("sit")
        self.assertEqual(tracker.position, "sit")
        self.assertEqual(tracker.current_weight, 1.0)

        self.assertIsNone(self._send_interval(tracker, None))
        self.assertEqual(tracker.value, 0.0)
        self.assertEqual(tracker.position, "sit")
        self.assertEqual(tracker.current_weight, 1.0)

    def test_rejects_confirmation_without_matching_recommendation(self) -> None:
        tracker = SedentaryBurdenTracker()

        with self.assertRaises(ValueError):
            tracker.confirm_position("stand")

    def test_interval_without_valid_met_does_not_change_burden(self) -> None:
        tracker = SedentaryBurdenTracker(threshold=10.0)
        self._send_interval(tracker, 1.0)
        previous_value = tracker.value

        self.assertIsNone(self._send_interval(tracker, None))
        self.assertEqual(tracker.value, previous_value)
        self.assertFalse(tracker.last_update_recalculated)

    @staticmethod
    def _send_interval(
        tracker: SedentaryBurdenTracker,
        met: float | None,
    ) -> str | None:
        action = None
        for _ in range(30):
            interval_action = tracker.update(met)
            if interval_action is not None:
                action = interval_action
        return action


if __name__ == "__main__":
    unittest.main()
