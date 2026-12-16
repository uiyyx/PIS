"""Coordinate the starter GUI, cardioBAN reader, and live GUI."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from importlib import import_module
from threading import Thread
from typing import Protocol, runtime_checkable


@runtime_checkable
class _DeviceFoundEvent(Protocol):
    device_name: str


@runtime_checkable
class _SensorSampleEvent(Protocol):
    live_heart_rate: float


@runtime_checkable
class _ReaderErrorEvent(Protocol):
    message: str


class _Controller(Protocol):
    def submit_sensor_sample(self, live_heart_rate: float) -> None: ...

    def start(self, root: tk.Tk) -> object: ...

    def start_met_calculation(self) -> None: ...

    def stop_processing(self) -> None: ...

    def close(self) -> None: ...


class MasterThreadHandler:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self._info_stream = import_module("02_CardioBanBLE_info_stream")
        self._events: queue.Queue[object] = queue.Queue()
        self._stop_event = threading.Event()
        self._met_activation_scheduled = False
        self._reader_thread: Thread | None = None
        self._target_device_name: str | None = None
        self._found_device_name: str | None = None
        self._latest_sensor_sample: _SensorSampleEvent | None = None
        self._controller: _Controller | None = None

        starter_module = import_module("05_starter_gui")
        self._starter = starter_module.StarterGUI(
            root,
            on_device_name_confirmed=self._start_device_search,
            on_start=self._start_live_gui,
        )
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(50, self._process_reader_events)

    def run(self) -> None:
        self.root.mainloop()

    def _start_device_search(self, device_name: str) -> None:
        self._target_device_name = device_name
        self._found_device_name = None
        self._latest_sensor_sample = None
        self._met_activation_scheduled = False
        self._info_stream.report_connection_status(False)
        self._stop_event.clear()

        reader = self._info_stream.LSLCardioBanBLEInfoStream()
        self._reader_thread = Thread(
            target=reader.run,
            args=(
                device_name,
                self._events,
                self._stop_event,
            ),
            name="cardioban-reader",
            daemon=True,
        )
        self._reader_thread.start()

    def _process_reader_events(self) -> None:
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                break

            if self._stop_event.is_set():
                continue

            if isinstance(event, _DeviceFoundEvent):
                self._found_device_name = event.device_name
                self._info_stream.report_connection_status(
                    True,
                    event.device_name,
                )
            elif isinstance(event, _SensorSampleEvent):
                self._latest_sensor_sample = event
                if self._controller is not None and not self._stop_event.is_set():
                    self._controller.submit_sensor_sample(
                        event.live_heart_rate
                    )
                    self._schedule_met_start()
                elif self._controller is None:
                    self._starter.update_live_heart_rate(
                        event.live_heart_rate
                    )
            elif isinstance(event, _ReaderErrorEvent):
                self._info_stream.report_connection_status(False)
                if self._controller is None:
                    self._starter.set_search_error(event.message)

        self.root.after(50, self._process_reader_events)

    def _start_live_gui(
        self,
        profile: dict[str, object],
        device_name: str,
    ) -> None:
        if (
            self._found_device_name is None
            or self._target_device_name is None
            or self._found_device_name.casefold()
            != self._target_device_name.casefold()
            or device_name.casefold() != self._found_device_name.casefold()
        ):
            self._starter.set_search_error(
                "The selected cardioBAN device is no longer ready."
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
            device_name=device_name,
            on_recording_stopped=self.stop_recording,
        )
        self._controller.start(self.root)

        if self._latest_sensor_sample is not None:
            self._controller.submit_sensor_sample(
                self._latest_sensor_sample.live_heart_rate
            )
            self._schedule_met_start()

    def _schedule_met_start(self) -> None:
        if (
            self._met_activation_scheduled
        ):
            return
        self._met_activation_scheduled = True
        self.root.after_idle(
            lambda: self.root.after(100, self._activate_met_calculation)
        )

    def _activate_met_calculation(self) -> None:
        if self._controller is not None and not self._stop_event.is_set():
            self._controller.start_met_calculation()

    def stop_recording(self) -> None:
        """Stop the reader and processor while leaving the live GUI open."""
        if self._stop_event.is_set():
            return
        self._stop_event.set()
        self._info_stream.report_connection_status(False)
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