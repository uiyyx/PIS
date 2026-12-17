from __future__ import annotations

import importlib
import unittest


class GUIMetricFormattingTests(unittest.TestCase):
    def test_gender_displays_as_a_label(self) -> None:
        gui_module = importlib.import_module("03_gui")

        self.assertEqual(gui_module._format_metric_value("Gender", 1), "Male")

    def test_heart_rate_displays_as_integer(self) -> None:
        gui_module = importlib.import_module("03_gui")

        self.assertEqual(
            gui_module._format_metric_value("LiveHeartRate", 77.6),
            "78",
        )

    def test_starter_and_resting_hr_current_rate_displays_as_integer(self) -> None:
        starter_module = importlib.import_module("05_starter_gui")

        self.assertEqual(
            starter_module._format_current_heart_rate(77.6),
            "78 bpm",
        )
        self.assertEqual(
            starter_module._format_current_heart_rate(77.4),
            "77 bpm",
        )
        self.assertEqual(
            starter_module._format_current_heart_rate(None),
            "— bpm",
        )

    def test_w_displays_without_unnecessary_trailing_zero(self) -> None:
        gui_module = importlib.import_module("03_gui")

        self.assertEqual(gui_module._format_metric_value("W", 1.0), "1")
        self.assertEqual(gui_module._format_metric_value("W", 1.2), "1.2")

    def test_burden_progress_scale_places_threshold_at_two_thirds(self) -> None:
        gui_module = importlib.import_module("03_gui")

        self.assertAlmostEqual(
            gui_module._burden_progress_fraction(15.0, 15.0),
            2 / 3,
        )
        self.assertAlmostEqual(
            gui_module._burden_progress_fraction(30.0, 30.0),
            2 / 3,
        )
        self.assertEqual(
            gui_module._burden_progress_fraction(22.5, 15.0),
            1.0,
        )
        self.assertEqual(
            gui_module._burden_progress_fraction(45.0, 15.0),
            1.0,
        )

    def test_burden_progress_requires_positive_threshold(self) -> None:
        gui_module = importlib.import_module("03_gui")

        with self.assertRaises(ValueError):
            gui_module._burden_progress_fraction(0.0, 0.0)

    def test_time_remaining_rounds_up_to_whole_minutes(self) -> None:
        gui_module = importlib.import_module("03_gui")

        self.assertEqual(gui_module._minutes_remaining(3600.0), 60)
        self.assertEqual(gui_module._minutes_remaining(3540.0), 59)
        self.assertEqual(gui_module._minutes_remaining(0.1), 1)
        self.assertEqual(gui_module._minutes_remaining(-1.0), 0)


if __name__ == "__main__":
    unittest.main()
