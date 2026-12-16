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

    def test_w_displays_without_unnecessary_trailing_zero(self) -> None:
        gui_module = importlib.import_module("03_gui")

        self.assertEqual(gui_module._format_metric_value("W", 1.0), "1")
        self.assertEqual(gui_module._format_metric_value("W", 1.2), "1.2")


if __name__ == "__main__":
    unittest.main()
