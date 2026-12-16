"""In-memory profile and GUI boundary for processing/feedback workers."""

from __future__ import annotations

import json
import queue
import re
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from threading import Thread
from typing import Literal, Protocol


Action = Literal["sit", "stand"]
INITIAL_PROFILE_KEYS = ("Gender", "Age", "RestHeartRate")
GUI_PROFILE_KEYS = ("Gender", "Age", "RestHeartRate")
MET_INCREMENT_PER_TICK = 5.0
MET_UPDATE_INTERVAL_SECONDS = 1.0


class _GUI(Protocol):
    def update_metrics(self, **values: object) -> None: ...

    def show_action(self, action: Action) -> None: ...

    def close(self) -> None: ...

    def update_connection_status(
        self,
        ready: bool,
        device_name: str | None = None,
    ) -> None: ...


class BiofeedbackController:
    """Keep initial participant data in memory and expose GUI update methods."""

    def __init__(
        self,
        initial_profile: Mapping[str, object],
        *,
        met_threshold: float = 20.0,
        connection_ready: bool = False,
        device_name: str | None = None,
        on_recording_stopped: Callable[[], None] | None = None,
    ) -> None:
        missing = set(INITIAL_PROFILE_KEYS) - set(initial_profile)
        if missing:
            raise ValueError(
                "Missing initial profile value(s): "
                + ", ".join(sorted(missing))
            )

        self.profile: dict[str, object] = {
            key: initial_profile[key] for key in INITIAL_PROFILE_KEYS
        }
        if "ParticipantID" in initial_profile:
            self.profile["ParticipantID"] = initial_profile["ParticipantID"]
        self.met_threshold = float(met_threshold)
        self.connection_ready = connection_ready
        self.device_name = device_name
        self._on_recording_stopped = on_recording_stopped
        self.actions: list[dict[str, object]] = []
        self._met_value = 0.0
        self._activity_state: Action = "sit"
        self._pending_action: Action | None = None
        self._state_lock = threading.Lock()
        self.experiment_data: dict[str, object] = {
            "participant": self.profile.copy(),
            "device_name": device_name,
            "start_time": None,
            "end_time": None,
            "actions": self.actions,
            "initial_position": "sit",
            "current_position": "sit",
            "met_value": self._met_value,
        }
        self.gui: _GUI | None = None
        self._unsubscribe_connection_status: Callable[[], None] | None = None
        self._sensor_samples: queue.Queue[float] = queue.Queue()
        self._worker_stop = threading.Event()
        self._met_started = threading.Event()
        self._met_start_lock = threading.Lock()
        self._processing_thread: Thread | None = None

    def start(self, root: tk.Tk) -> _GUI:
        """Create the GUI and initialize it with the in-memory profile."""
        from importlib import import_module

        gui_module = import_module("03_gui")
        gui_type = gui_module.BiofeedbackGUI
        self.gui = gui_type(
            root,
            initial_values={
                key: self.profile[key] for key in GUI_PROFILE_KEYS
            },
            met_threshold=self.met_threshold,
            connection_ready=self.connection_ready,
            device_name=self.device_name,
            on_action_confirmed=self._record_action,
            on_start_time=self._record_start_time,
            on_end_time=self._record_end_time,
            on_recording_stopped=self._recording_stopped,
            on_save_and_exit=self.save_experiment_data,
            on_close=self._unsubscribe_from_connection_status,
        )
        info_stream = import_module("02_CardioBanBLE_info_stream")
        self._unsubscribe_connection_status = (
            info_stream.subscribe_connection_status(
                self.update_connection_status
            )
        )
        self._processing_thread = Thread(
            target=self._process_sensor_samples,
            name="cardioban-processing",
            daemon=True,
        )
        self._processing_thread.start()
        return self.gui

    def _record_start_time(self, start_time: str) -> None:
        self.experiment_data["start_time"] = start_time

    def _record_end_time(self, end_time: str) -> None:
        self.experiment_data["end_time"] = end_time

    def _record_action(
        self,
        action: Action,
        elapsed_seconds: float,
        confirmed_at: str,
    ) -> None:
        with self._state_lock:
            self._activity_state = action
            self._pending_action = None
            self.experiment_data["current_position"] = action
            self.actions.append(
                {
                    "action": action,
                    "seconds_from_start": elapsed_seconds,
                    "confirmed_at": confirmed_at,
                }
            )

    def submit_sensor_sample(self, live_heart_rate: float) -> None:
        """Queue a one-second mean BPM estimate for background processing."""
        if self.gui is None:
            raise RuntimeError("Start the controller before submitting samples")
        self._sensor_samples.put(live_heart_rate)

    def start_met_calculation(self) -> None:
        """Begin the placeholder MET calculation after the live GUI is shown."""
        if self.gui is None:
            raise RuntimeError("Start the controller before starting MET")

        with self._met_start_lock:
            if self._met_started.is_set():
                return
            with self._state_lock:
                self._met_value = 0.0
                self._activity_state = "sit"
                self._pending_action = None
                self.experiment_data["current_position"] = "sit"
                self.experiment_data["met_value"] = self._met_value
            self.gui.update_metrics(MET=self._met_value)
            self._met_started.set()

    def _process_sensor_samples(self) -> None:
        next_met_update: float | None = None
        while not self._worker_stop.is_set():
            if self._met_started.is_set() and next_met_update is None:
                next_met_update = (
                    time.monotonic() + MET_UPDATE_INTERVAL_SECONDS
                )

            timeout = 0.1
            if next_met_update is not None:
                timeout = max(
                    0.0,
                    min(timeout, next_met_update - time.monotonic()),
                )
            try:
                live_heart_rate = self._sensor_samples.get(timeout=timeout)
            except queue.Empty:
                pass
            else:
                if self.gui is not None and not self._worker_stop.is_set():
                    self.gui.update_metrics(LiveHeartRate=live_heart_rate)

            now = time.monotonic()
            if next_met_update is not None and now >= next_met_update:
                while now >= next_met_update:
                    action_to_show: Action | None = None
                    with self._state_lock:
                        previous_met = self._met_value
                        if self._activity_state == "sit":
                            self._met_value += MET_INCREMENT_PER_TICK
                        else:
                            self._met_value = max(
                                0.0,
                                self._met_value - MET_INCREMENT_PER_TICK,
                            )
                        self.experiment_data["met_value"] = self._met_value

                        if self._pending_action is None:
                            if (
                                self._activity_state == "sit"
                                and self._met_value > self.met_threshold
                            ):
                                self._pending_action = "stand"
                                action_to_show = "stand"
                            elif (
                                self._activity_state == "stand"
                                and previous_met > 0
                                and self._met_value == 0
                            ):
                                self._pending_action = "sit"
                                action_to_show = "sit"
                    next_met_update += MET_UPDATE_INTERVAL_SECONDS
                    if self.gui is not None:
                        self.gui.update_metrics(MET=self._met_value)
                        if action_to_show is not None:
                            self.gui.show_action(action_to_show)

    def trigger_action(self, action: Action) -> None:
        """Forward a processing-worker sit/stand action to the GUI."""
        if self.gui is None:
            raise RuntimeError("Start the controller before triggering feedback")
        with self._state_lock:
            if self._pending_action is not None:
                raise RuntimeError("A position change is already awaiting confirmation")
            self._pending_action = action
        self.gui.show_action(action)

    def save_experiment_data(self) -> None:
        """Save the stopped experiment as a JSON file in the ExpData folder."""
        if self.experiment_data["end_time"] is None:
            raise RuntimeError("Stop the recording before saving experiment data")

        worker = self._processing_thread
        if worker is not None and worker.is_alive():
            worker.join(timeout=1.0)
            if worker.is_alive():
                raise RuntimeError("The processing worker did not stop in time")

        participant_id = self.profile.get("ParticipantID")
        if not isinstance(participant_id, str) or not participant_id.strip():
            raise ValueError("A participant ID is required to save experiment data")
        safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", participant_id).strip("_-")
        if not safe_id:
            raise ValueError("Participant ID cannot be used in a filename")
        if safe_id.upper() in {
            "CON",
            "PRN",
            "AUX",
            "NUL",
            *(f"COM{index}" for index in range(1, 10)),
            *(f"LPT{index}" for index in range(1, 10)),
        }:
            safe_id = f"participant_{safe_id}"

        start_time = self.experiment_data["start_time"]
        if not isinstance(start_time, str):
            raise ValueError("Experiment start time is missing")
        start_date = datetime.fromisoformat(start_time).date().isoformat()
        if getattr(sys, "frozen", False):
            application_directory = Path(sys.executable).resolve().parent
        else:
            application_directory = Path(__file__).resolve().parent
        output_directory = application_directory / "ExpData"
        output_directory.mkdir(parents=True, exist_ok=True)

        filename_stem = f"ExpData_{safe_id}_{start_date}"
        payload = json.dumps(self.experiment_data, indent=2, ensure_ascii=False)
        suffix = 0
        while True:
            suffix_text = f"_{suffix}" if suffix else ""
            output_path = output_directory / f"{filename_stem}{suffix_text}.json"
            try:
                with output_path.open("x", encoding="utf-8") as output_file:
                    output_file.write(payload)
                    output_file.write("\n")
            except FileExistsError:
                suffix += 1
                continue
            return

    def update_connection_status(
        self,
        ready: bool,
        device_name: str | None = None,
    ) -> None:
        """Forward a BLE connection-status event to the live GUI."""
        if device_name is not None:
            device_name = device_name.strip() or None
        if ready and device_name is None:
            raise ValueError("A device name is required when cardioBAN is ready")

        self.connection_ready = ready
        self.device_name = device_name
        if self.gui is not None:
            self.gui.update_connection_status(ready, device_name)

    def _unsubscribe_from_connection_status(self) -> None:
        unsubscribe = self._unsubscribe_connection_status
        self._unsubscribe_connection_status = None
        if unsubscribe is not None:
            unsubscribe()

    def stop_processing(self) -> None:
        """Stop background processing without closing the live GUI."""
        self._worker_stop.set()
        self._unsubscribe_from_connection_status()

    def _recording_stopped(self) -> None:
        try:
            if self._on_recording_stopped is not None:
                self._on_recording_stopped()
        finally:
            self.stop_processing()

    def close(self) -> None:
        self.stop_processing()
        if self.gui is not None:
            self.gui.close()