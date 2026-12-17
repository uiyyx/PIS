from __future__ import annotations

import importlib
import queue
import threading
import unittest
from types import SimpleNamespace


class _FakeRoot:
    def __init__(self) -> None:
        self.callbacks = []

    def after(self, delay_ms: int, callback):
        self.callbacks.append((delay_ms, callback))
        return f"after-{len(self.callbacks)}"


class MasterThreadHandlerReconnectTests(unittest.TestCase):
    def _make_handler(self):
        module = importlib.import_module("01_master_thread_handler")
        handler = object.__new__(module.MasterThreadHandler)
        handler.root = _FakeRoot()
        handler._resting_hr_retrieval_active = True
        handler._reconnect_after_id = "scheduled"
        handler._stop_event = threading.Event()
        handler._controller = None
        handler._target_device_id = "00:80:E1:26:9B:7A"
        handler._live_resume_confirmed_at = None
        handler._reader_thread = None
        handler._info_stream = SimpleNamespace(
            get_connection_status=lambda: (False, None)
        )
        handler.reconnect_attempts = []
        handler._launch_reader = handler.reconnect_attempts.append
        return handler

    def test_retries_selected_device_during_resting_hr_retrieval(self) -> None:
        handler = self._make_handler()

        handler._retry_reader_connection()

        self.assertEqual(
            handler.reconnect_attempts,
            ["00:80:E1:26:9B:7A"],
        )
        self.assertIsNone(handler._reconnect_after_id)

    def test_waits_for_previous_reader_before_reconnecting(self) -> None:
        handler = self._make_handler()
        reader_thread = SimpleNamespace(is_alive=lambda: True)
        handler._reader_thread = reader_thread

        handler._retry_reader_connection()

        self.assertEqual(handler.reconnect_attempts, [])
        self.assertEqual(len(handler.root.callbacks), 1)
        self.assertEqual(handler.root.callbacks[0][0], 50)

        reader_thread.is_alive = lambda: False
        handler.root.callbacks[0][1]()

        self.assertEqual(
            handler.reconnect_attempts,
            ["00:80:E1:26:9B:7A"],
        )

    def test_does_not_reconnect_after_retrieval_has_ended(self) -> None:
        handler = self._make_handler()
        handler._resting_hr_retrieval_active = False

        handler._retry_reader_connection()

        self.assertEqual(handler.reconnect_attempts, [])

    def test_retries_selected_device_during_live_experiment(self) -> None:
        handler = self._make_handler()
        handler._resting_hr_retrieval_active = False
        handler._controller = SimpleNamespace()

        handler._retry_reader_connection()

        self.assertEqual(
            handler.reconnect_attempts,
            ["00:80:E1:26:9B:7A"],
        )

    def test_confirmation_requires_the_selected_live_device(self) -> None:
        handler = self._make_handler()
        handler._resting_hr_retrieval_active = False
        handler._controller = SimpleNamespace()
        handler._awaiting_reconnect_confirmation = True
        handler._info_stream.get_connection_status = (
            lambda: (True, "00:80:E1:26:9B:7A")
        )

        self.assertTrue(handler._confirm_live_reconnection())
        self.assertFalse(handler._awaiting_reconnect_confirmation)
        self.assertIsNotNone(handler._live_resume_confirmed_at)

        handler._awaiting_reconnect_confirmation = True
        handler._info_stream.get_connection_status = (
            lambda: (True, "00:80:E1:26:9B:7B")
        )
        self.assertFalse(handler._confirm_live_reconnection())
        self.assertTrue(handler._awaiting_reconnect_confirmation)

    def test_live_disconnect_schedules_reconnect_and_pauses_sample_delivery(
        self,
    ) -> None:
        handler = self._make_handler()
        handler._reconnect_after_id = None
        handler._resting_hr_retrieval_active = False
        submitted_samples = []
        handler._controller = SimpleNamespace(
            submit_sensor_sample=submitted_samples.append
        )
        handler._info_stream.report_connection_status = (
            lambda ready, device_id=None: (ready, device_id)
        )
        handler._events = queue.Queue()
        handler._events.put(SimpleNamespace(message="reader disconnected"))

        handler._process_reader_events()

        self.assertTrue(handler._awaiting_reconnect_confirmation)
        self.assertEqual(handler.root.callbacks[0][0], 1000)

        handler._events.put(
            SimpleNamespace(live_heart_rate=70.0, timestamp=100.0)
        )
        handler._process_reader_events()
        self.assertEqual(submitted_samples, [])

        handler._awaiting_reconnect_confirmation = False
        handler._events.put(
            SimpleNamespace(live_heart_rate=72.0, timestamp=101.0)
        )
        handler._process_reader_events()
        self.assertEqual(submitted_samples, [72.0])

    def test_discards_live_samples_created_before_resume_confirmation(
        self,
    ) -> None:
        handler = self._make_handler()
        submitted_samples = []
        handler._controller = SimpleNamespace(
            submit_sensor_sample=submitted_samples.append
        )
        handler._awaiting_reconnect_confirmation = False
        handler._live_resume_confirmed_at = 100.0
        handler._events = queue.Queue()
        handler._events.put(
            SimpleNamespace(live_heart_rate=70.0, timestamp=100.0)
        )
        handler._events.put(
            SimpleNamespace(live_heart_rate=72.0, timestamp=101.0)
        )

        handler._process_reader_events()

        self.assertEqual(submitted_samples, [72.0])

    def test_disconnect_status_retains_selected_ble_address(self) -> None:
        handler = self._make_handler()
        handler._events = queue.Queue()
        handler._events.put(SimpleNamespace(message="reader disconnected"))
        reported_statuses = []
        handler._info_stream.report_connection_status = (
            lambda ready, device_id=None: reported_statuses.append(
                (ready, device_id)
            )
        )
        handler._starter = SimpleNamespace(
            set_search_error=lambda message: self.fail(message)
        )

        handler._process_reader_events()

        self.assertEqual(
            reported_statuses,
            [(False, "00:80:E1:26:9B:7A")],
        )
        self.assertIsNotNone(handler._reconnect_after_id)


if __name__ == "__main__":
    unittest.main()
