"""Coordinate the starter GUI, cardioBAN reader, and live GUI."""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from importlib import import_module
from threading import Thread
from typing import Protocol, runtime_checkable

READER_RECONNECT_DELAY_MS = 1000
READER_SHUTDOWN_POLL_MS = 50


@runtime_checkable
class _DeviceFoundEvent(Protocol):
    device_id: str


@runtime_checkable
class _SensorSampleEvent(Protocol):
    live_heart_rate: float | None
    timestamp: float


@runtime_checkable
class _ReaderErrorEvent(Protocol):
    message: str


class _Controller(Protocol):
    def submit_sensor_sample(self, live_heart_rate: float | None) -> None: ...

    def start(self, root: tk.Tk) -> object: ...

    def stop_processing(self) -> None: ...

    def close(self) -> None: ...


class MasterThreadHandler:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self._info_stream = import_module("02_CardioBanBLE_info_stream")
        self._events: queue.Queue[object] = queue.Queue()
        self._stop_event = threading.Event()
        self._reader_thread: Thread | None = None
        self._target_device_id: str | None = None
        self._found_device_id: str | None = None
        self._latest_sensor_sample: _SensorSampleEvent | None = None
        self._controller: _Controller | None = None
        self._resting_hr_retrieval_active = False
        self._awaiting_reconnect_confirmation = False
        self._live_resume_confirmed_at: float | None = None
        self._reconnect_after_id: str | None = None
        self._start_reader_after_id: str | None = None
        self._pending_search_device_id: str | None = None

        starter_module = import_module("05_starter_gui")
        self._starter = starter_module.StarterGUI(
            root,
            on_device_id_confirmed=self._start_device_search,
            on_start=self._start_live_gui,
            on_resting_hr_retrieval_state_changed=(
                self._set_resting_hr_retrieval_active
            ),
        )
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(50, self._process_reader_events)

    def run(self) -> None:
        self.root.mainloop()

    def _start_device_search(self, device_id: str) -> None:
        self._target_device_id = device_id
        self._found_device_id = None
        self._latest_sensor_sample = None
        self._awaiting_reconnect_confirmation = False
        self._info_stream.report_connection_status(False, device_id)
        self._cancel_reader_reconnect()
        if self._start_reader_after_id is not None:
            self.root.after_cancel(self._start_reader_after_id)
            self._start_reader_after_id = None
        self._stop_event.set()
        self._pending_search_device_id = device_id
        self._start_reader_when_previous_stops()

    def _start_reader_when_previous_stops(self) -> None:
        self._start_reader_after_id = None
        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._start_reader_after_id = self.root.after(
                READER_SHUTDOWN_POLL_MS,
                self._start_reader_when_previous_stops,
            )
            return

        device_id = self._pending_search_device_id
        self._pending_search_device_id = None
        if device_id is None:
            return

        self._stop_event.clear()
        self._launch_reader(device_id)

    def _launch_reader(self, device_id: str) -> None:
        reader = self._info_stream.LSLCardioBanInfoStream()
        self._reader_thread = Thread(
            target=reader.run,
            args=(
                device_id,
                self._events,
                self._stop_event,
            ),
            name="cardioban-reader",
            daemon=True,
        )
        self._reader_thread.start()

    def _set_resting_hr_retrieval_active(self, active: bool) -> None:
        self._resting_hr_retrieval_active = active
        if active:
            return

        self._cancel_reader_reconnect()
        connection_ready, _ = self._info_stream.get_connection_status()
        if self._controller is None and not connection_ready:
            self._stop_event.set()

    def _cancel_reader_reconnect(self) -> None:
        if self._reconnect_after_id is not None:
            self.root.after_cancel(self._reconnect_after_id)
            self._reconnect_after_id = None

    def _schedule_reader_reconnect(self) -> None:
        if (
            (
                self._resting_hr_retrieval_active
                or self._controller is not None
            )
            and not self._stop_event.is_set()
            and self._reconnect_after_id is None
        ):
            self._reconnect_after_id = self.root.after(
                READER_RECONNECT_DELAY_MS,
                self._retry_reader_connection,
            )

    def _retry_reader_connection(self) -> None:
        self._reconnect_after_id = None
        if (
            (
                not self._resting_hr_retrieval_active
                and self._controller is None
            )
            or self._stop_event.is_set()
            or self._target_device_id is None
        ):
            return
        connection_ready, _ = self._info_stream.get_connection_status()
        if connection_ready:
            return
        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._reconnect_after_id = self.root.after(
                READER_SHUTDOWN_POLL_MS,
                self._retry_reader_connection,
            )
            return
        self._launch_reader(self._target_device_id)

    def _process_reader_events(self) -> None:
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break

            if self._stop_event.is_set():
                continue

            if isinstance(event, _DeviceFoundEvent):
                self._found_device_id = event.device_id
                self._info_stream.report_connection_status(
                    True,
                    event.device_id,
                )
            elif isinstance(event, _SensorSampleEvent):
                self._latest_sensor_sample = event
                if (
                    self._controller is not None
                    and not self._stop_event.is_set()
                    and not self._awaiting_reconnect_confirmation
                    and (
                        self._live_resume_confirmed_at is None
                        or event.timestamp > self._live_resume_confirmed_at
                    )
                ):
                    self._controller.submit_sensor_sample(
                        event.live_heart_rate
                    )
                elif self._controller is None:
                    self._starter.update_live_heart_rate(
                        event.live_heart_rate,
                        timestamp=getattr(event, "timestamp", None),
                    )
            elif isinstance(event, _ReaderErrorEvent):
                self._info_stream.report_connection_status(
                    False,
                    self._target_device_id,
                )
                if self._controller is not None:
                    self._awaiting_reconnect_confirmation = True
                    self._schedule_reader_reconnect()
                elif self._resting_hr_retrieval_active:
                    self._schedule_reader_reconnect()
                else:
                    self._starter.set_search_error(event.message)

        self.root.after(50, self._process_reader_events)

    def _start_live_gui(
        self,
        profile: dict[str, object],
        device_id: str,
    ) -> None:
        if (
            self._found_device_id is None
            or self._target_device_id is None
            or self._found_device_id != self._target_device_id
            or device_id != self._found_device_id
        ):
            self._starter.set_search_error(
                "The requested CardioBAN BLE address is no longer ready."
            )
            return

        self._starter.dispose()
        for child in self.root.winfo_children():
            child.destroy()

        controller_module = import_module(
            "04_data_processing_and_change_trigger"
        )
        self._controller = controller_module.BiofeedbackController(
            profile,
            connection_ready=True,
            device_id=device_id,
            on_recording_stopped=self.stop_recording,
            on_reconnection_confirmed=self._confirm_live_reconnection,
        )
        self._awaiting_reconnect_confirmation = False
        self._live_resume_confirmed_at = None
        self._controller.start(self.root)

        if self._latest_sensor_sample is not None:
            self._controller.submit_sensor_sample(
                self._latest_sensor_sample.live_heart_rate
            )

    def _confirm_live_reconnection(self) -> bool:
        if (
            self._controller is None
            or not self._awaiting_reconnect_confirmation
            or self._target_device_id is None
        ):
            return False
        connection_ready, connected_device_id = (
            self._info_stream.get_connection_status()
        )
        if (
            not connection_ready
            or connected_device_id != self._target_device_id
        ):
            return False

        self._awaiting_reconnect_confirmation = False
        self._live_resume_confirmed_at = time.monotonic()
        return True

    def stop_recording(self) -> None:
        """Stop the reader and processor while leaving the live GUI open."""
        self._awaiting_reconnect_confirmation = False
        self._cancel_reader_reconnect()
        if self._start_reader_after_id is not None:
            self.root.after_cancel(self._start_reader_after_id)
            self._start_reader_after_id = None
        self._pending_search_device_id = None
        if self._stop_event.is_set():
            return
        self._stop_event.set()
        self._info_stream.report_connection_status(
            False,
            self._target_device_id,
        )
        if self._controller is not None:
            self._controller.stop_processing()

    def close(self) -> None:
        self.stop_recording()
        if self._controller is not None:
            self._controller.close()
        else:
            self._starter.close()


def main() -> None:
    MasterThreadHandler(tk.Tk()).run()


if __name__ == "__main__":
    main()