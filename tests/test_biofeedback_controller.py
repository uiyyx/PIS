from __future__ import annotations

import importlib
import threading
import time
import unittest


class _FakeGUI:
    def __init__(self) -> None:
        self.metric_updates: list[dict[str, object]] = []
        self.actions: list[str] = []
        self.burden_updates: list[tuple[float, float]] = []

    def update_metrics(self, **values: object) -> None:
        self.metric_updates.append(values)

    def show_action(self, action: str) -> None:
        self.actions.append(action)

    def log_burden_update(self, old_value: float, new_value: float) -> None:
        self.burden_updates.append((old_value, new_value))


class BiofeedbackControllerTests(unittest.TestCase):
    def _make_controller(self):
        module = importlib.import_module(
            "04_data_processing_and_change_trigger"
        )
        controller = module.BiofeedbackController(
            {
                "Gender": 1,
                "SexAtBirth": "male",
                "Age": 40,
                "RestHeartRate": 60.0,
                "HRmaxEstimated": 180.0,
                "BLEAddress": "00:80:E1:26:9B:7A",
                "ParticipantID": "test",
            },
            connection_ready=True,
            device_id="00:80:E1:26:9B:7A",
        )
        gui = _FakeGUI()
        controller.gui = gui
        controller._recording_monotonic_start = time.monotonic() - 31.0
        worker = threading.Thread(
            target=controller._process_sensor_samples,
            daemon=True,
        )
        controller._processing_thread = worker
        worker.start()
        return controller, gui, worker

    def test_uses_session_specific_burden_settings(self) -> None:
        module = importlib.import_module(
            "04_data_processing_and_change_trigger"
        )
        profile = {
            "Gender": 1,
            "SexAtBirth": "male",
            "Age": 40,
            "RestHeartRate": 60.0,
            "HRmaxEstimated": 180.0,
            "BLEAddress": "00:80:E1:26:9B:7A",
            "WStand": 1.35,
            "WSit": 0.9,
            "WTarget": 1.7,
            "Threshold": 2.25,
        }

        controller = module.BiofeedbackController(profile)

        self.assertEqual(controller._burden_tracker.standing_weight, 1.35)
        self.assertEqual(controller._burden_tracker.sitting_weight, 0.9)
        self.assertEqual(controller._burden_tracker.target_met, 1.7)
        self.assertEqual(controller._burden_tracker.threshold, 2.25)
        self.assertEqual(
            controller.experiment_data["burden_settings"],
            {
                "WStand": 1.35,
                "WSit": 0.9,
                "WTarget": 1.7,
                "Threshold": 2.25,
            },
        )

    def test_experiment_length_defaults_and_saves_session_override(self) -> None:
        module = importlib.import_module(
            "04_data_processing_and_change_trigger"
        )
        profile = {
            "Gender": 1,
            "SexAtBirth": "male",
            "Age": 40,
            "RestHeartRate": 60.0,
            "HRmaxEstimated": 180.0,
            "BLEAddress": "00:80:E1:26:9B:7A",
        }

        default_controller = module.BiofeedbackController(profile)
        self.assertEqual(default_controller.experiment_length_minutes, 60)
        self.assertEqual(
            default_controller.experiment_data["experiment_length_minutes"],
            60,
        )

        profile["ExperimentLengthMinutes"] = 25
        custom_controller = module.BiofeedbackController(profile)
        self.assertEqual(custom_controller.experiment_length_minutes, 25)
        self.assertEqual(
            custom_controller.experiment_data["experiment_length_minutes"],
            25,
        )

    def test_persists_resting_hr_measurement_metadata(self) -> None:
        module = importlib.import_module(
            "04_data_processing_and_change_trigger"
        )
        profile = {
            "Gender": 1,
            "SexAtBirth": "male",
            "Age": 40,
            "RestHeartRate": 62.5,
            "HRmaxEstimated": 180.0,
            "BLEAddress": "00:80:E1:26:9B:7A",
            "RestHeartRateSource": "ecg-measured",
            "RestHeartRateRetrievalMinutes": 15,
            "RestHeartRateValidCoverage": 0.94,
        }

        controller = module.BiofeedbackController(profile)

        self.assertEqual(
            controller.experiment_data["participant"]["RestHeartRateSource"],
            "ecg-measured",
        )
        self.assertEqual(
            controller.experiment_data["participant"][
                "RestHeartRateRetrievalMinutes"
            ],
            15,
        )
        self.assertEqual(
            controller.experiment_data["participant"][
                "RestHeartRateValidCoverage"
            ],
            0.94,
        )

    def test_updates_live_hr_met_burden_and_30_second_record(self) -> None:
        controller, gui, worker = self._make_controller()
        try:
            controller.submit_sensor_sample(130.0)
            deadline = time.monotonic() + 2.0
            while not gui.metric_updates and time.monotonic() < deadline:
                time.sleep(0.01)

            self.assertTrue(gui.metric_updates)
            update = gui.metric_updates[-1]
            self.assertEqual(update["LiveHeartRate"], 130.0)
            self.assertAlmostEqual(update["MET"], 6.25)
            self.assertEqual(update["W"], 1.0)
            self.assertEqual(update["SedentaryBurden"], 0.0)
            self.assertEqual(update["BurdenCountdownSeconds"], 29)
            self.assertEqual(len(controller.experiment_data["time_series"]), 1)
            self.assertEqual(
                controller.experiment_data["time_series"][0]["hr_bpm"],
                130.0,
            )
        finally:
            controller.stop_processing()
            worker.join(timeout=1.0)

    def test_missing_heart_rate_clears_live_metrics_without_burden_growth(
        self,
    ) -> None:
        controller, gui, worker = self._make_controller()
        try:
            controller.submit_sensor_sample(None)
            deadline = time.monotonic() + 2.0
            while not gui.metric_updates and time.monotonic() < deadline:
                time.sleep(0.01)

            self.assertTrue(gui.metric_updates)
            update = gui.metric_updates[-1]
            self.assertIsNone(update["LiveHeartRate"])
            self.assertIsNone(update["MET"])
            self.assertEqual(update["SedentaryBurden"], 0.0)
            self.assertEqual(update["BurdenCountdownSeconds"], 29)
        finally:
            controller.stop_processing()
            worker.join(timeout=1.0)

    def test_invalid_interval_is_not_logged_as_a_burden_update(self) -> None:
        controller, gui, worker = self._make_controller()
        try:
            for _ in range(30):
                controller.submit_sensor_sample(None)

            deadline = time.monotonic() + 2.0
            while len(gui.metric_updates) < 30 and time.monotonic() < deadline:
                time.sleep(0.01)

            self.assertEqual(len(gui.metric_updates), 30)
            self.assertEqual(gui.burden_updates, [])
        finally:
            controller.stop_processing()
            worker.join(timeout=1.0)

    def test_countdown_resets_when_burden_interval_is_processed(self) -> None:
        controller, gui, worker = self._make_controller()
        try:
            for _ in range(30):
                controller.submit_sensor_sample(60.0)

            deadline = time.monotonic() + 2.0
            while len(gui.metric_updates) < 30 and time.monotonic() < deadline:
                time.sleep(0.01)

            self.assertEqual(len(gui.metric_updates), 30)
            update = gui.metric_updates[-1]
            self.assertEqual(update["BurdenCountdownSeconds"], 30)
            self.assertEqual(update["SedentaryBurden"], 0.25)
            self.assertEqual(gui.burden_updates, [(0.0, 0.25)])
        finally:
            controller.stop_processing()
            worker.join(timeout=1.0)

    def test_weight_changes_after_recommended_action_is_confirmed(self) -> None:
        controller, gui, worker = self._make_controller()
        controller._burden_tracker.threshold = 0.25
        try:
            for _ in range(30):
                controller.submit_sensor_sample(60.0)

            deadline = time.monotonic() + 2.0
            while not gui.actions and time.monotonic() < deadline:
                time.sleep(0.01)

            self.assertEqual(gui.actions, ["stand"])
            self.assertEqual(gui.burden_updates, [(0.0, 0.25)])
            self.assertEqual(gui.metric_updates[-1]["W"], 1.0)
            self.assertEqual(gui.metric_updates[-1]["SedentaryBurden"], 0.25)
            self.assertEqual(
                controller.experiment_data["latest_position"],
                "sit",
            )
            self.assertNotIn("current_position", controller.experiment_data)

            controller._record_action("stand", 60.0, "confirmed")

            self.assertEqual(gui.metric_updates[-1], {"W": 1.2})
            self.assertEqual(
                controller.experiment_data["latest_position"],
                "stand",
            )
        finally:
            controller.stop_processing()
            worker.join(timeout=1.0)


if __name__ == "__main__":
    unittest.main()
