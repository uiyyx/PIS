"""In-memory profile and GUI boundary for processing/feedback workers."""

from __future__ import annotations

import json
import math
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

from biofeedback_metrics import (
    BURDEN_THRESHOLD,
    MET_TARGET,
    SITTING_WEIGHT,
    STANDING_WEIGHT,
    SedentaryBurdenTracker,
    estimate_met,
)
from cardioban_device import normalize_ble_address
from experiment_settings import (
    DEFAULT_EXPERIMENT_LENGTH_MINUTES,
    parse_experiment_length_minutes,
)

Action = Literal["sit", "stand"]
INITIAL_PROFILE_KEYS = (
    "Gender",
    "SexAtBirth",
    "Age",
    "RestHeartRate",
    "HRmaxEstimated",
    "BLEAddress",
)
GUI_PROFILE_KEYS = ("Gender", "Age", "RestHeartRate")
RECORD_INTERVAL_SECONDS = 30.0


class _GUI(Protocol):
    def update_metrics(self, **values: object) -> None: ...

    def show_action(self, action: Action) -> None: ...

    def log_burden_update(self, old_value: float, new_value: float) -> None: ...

    def close(self) -> None: ...

    def update_connection_status(
        self,
        ready: bool,
        device_id: str | None = None,
    ) -> None: ...


class BiofeedbackController:
    """Keep initial participant data in memory and expose GUI update methods."""

    def __init__(
        self,
        initial_profile: Mapping[str, object],
        *,
        connection_ready: bool = False,
        device_id: str | None = None,
        on_recording_stopped: Callable[[], None] | None = None,
        on_reconnection_confirmed: Callable[[], bool] | None = None,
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
        for key in (
            "RestHeartRateSource",
            "RestHeartRateRetrievalMinutes",
            "RestHeartRateValidCoverage",
        ):
            if key in initial_profile:
                self.profile[key] = initial_profile[key]
        if "ParticipantID" in initial_profile:
            self.profile["ParticipantID"] = initial_profile["ParticipantID"]
        self.hrmax = float(self.profile["HRmaxEstimated"])
        self.hrrest = float(self.profile["RestHeartRate"])
        self.burden_settings = {
            "WStand": float(
                initial_profile.get("WStand", STANDING_WEIGHT)
            ),
            "WSit": float(initial_profile.get("WSit", SITTING_WEIGHT)),
            "WTarget": float(initial_profile.get("WTarget", MET_TARGET)),
            "Threshold": float(
                initial_profile.get("Threshold", BURDEN_THRESHOLD)
            ),
        }
        self.experiment_length_minutes = parse_experiment_length_minutes(
            initial_profile.get(
                "ExperimentLengthMinutes",
                DEFAULT_EXPERIMENT_LENGTH_MINUTES,
            )
        )
        if not all(
            math.isfinite(value) and value > 0
            for value in self.burden_settings.values()
        ):
            raise ValueError(
                "W Stand, W Sit, W Target, and Threshold must be positive "
                "finite numbers."
            )
        self.connection_ready = connection_ready
        self.device_id = normalize_ble_address(
            device_id or str(self.profile["BLEAddress"])
        )
        if self.device_id != normalize_ble_address(
            str(self.profile["BLEAddress"])
        ):
            raise ValueError(
                "The connected BLE address does not match the participant "
                "profile's requested address."
            )
        self._on_recording_stopped = on_recording_stopped
        self._on_reconnection_confirmed = on_reconnection_confirmed
        self.actions: list[dict[str, object]] = []
        self._burden_tracker = SedentaryBurdenTracker(
            target_met=self.burden_settings["WTarget"],
            sitting_weight=self.burden_settings["WSit"],
            standing_weight=self.burden_settings["WStand"],
            threshold=self.burden_settings["Threshold"],
        )
        self._state_lock = threading.Lock()
        self.experiment_data: dict[str, object] = {
            "participant": self.profile.copy(),
            "device_ble_address": device_id,
            "HRmax_estimated": self.hrmax,
            "HRrest_estimated": self.hrrest,
            "start_time": None,
            "end_time": None,
            "experiment_length_minutes": self.experiment_length_minutes,
            "actions": self.actions,
            "initial_position": "sit",
            "latest_position": "sit",
            "met_value": None,
            "sedentary_burden": self._burden_tracker.value,
            "burden_settings": self.burden_settings.copy(),
            "time_series": [],
        }
        self.gui: _GUI | None = None
        self._unsubscribe_connection_status: Callable[[], None] | None = None
        self._sensor_samples: queue.Queue[tuple[float | None, float]] = (
            queue.Queue()
        )
        self._worker_stop = threading.Event()
        self._processing_thread: Thread | None = None
        self._recording_monotonic_start: float | None = None
        self._next_record_at = RECORD_INTERVAL_SECONDS

    def start(self, root: tk.Tk) -> _GUI:
        """Create the GUI and initialize it with the in-memory profile."""
        from importlib import import_module

        self._recording_monotonic_start = time.monotonic()
        gui_module = import_module("03_gui")
        gui_type = gui_module.BiofeedbackGUI
        self.gui = gui_type(
            root,
            initial_values={
                key: self.profile[key] for key in GUI_PROFILE_KEYS
            }
            | {
                "SedentaryBurden": self._burden_tracker.value,
                "W": self._burden_tracker.current_weight,
                "BurdenCountdownSeconds": None,
            },
            burden_threshold=self._burden_tracker.threshold,
            experiment_length_minutes=self.experiment_length_minutes,
            connection_ready=self.connection_ready,
            device_id=self.device_id,
            on_action_confirmed=self._record_action,
            on_start_time=self._record_start_time,
            on_end_time=self._record_end_time,
            on_recording_stopped=self._recording_stopped,
            on_reconnection_confirmed=self._on_reconnection_confirmed,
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
            self._burden_tracker.confirm_position(action)
            self.experiment_data["latest_position"] = (
                self._burden_tracker.position
            )
            weight = self._burden_tracker.current_weight
            self.actions.append(
                {
                    "action": action,
                    "seconds_from_start": elapsed_seconds,
                    "confirmed_at": confirmed_at,
                }
            )
        if self.gui is not None:
            self.gui.update_metrics(W=weight)

    def submit_sensor_sample(self, live_heart_rate: float | None) -> None:
        """Queue a one-second mean BPM estimate for background processing."""
        if self.gui is None:
            raise RuntimeError("Start the controller before submitting samples")
        if live_heart_rate is not None and (
            not math.isfinite(live_heart_rate) or live_heart_rate <= 0
        ):
            raise ValueError("Heart rate must be a positive finite value.")
        self._sensor_samples.put((live_heart_rate, time.monotonic()))

    def _process_sensor_samples(self) -> None:
        while not self._worker_stop.is_set():
            try:
                live_heart_rate, sample_time = self._sensor_samples.get(
                    timeout=0.1
                )
            except queue.Empty:
                continue
            if self.gui is None or self._worker_stop.is_set():
                continue

            met = (
                estimate_met(live_heart_rate, self.hrrest, self.hrmax)
                if live_heart_rate is not None
                else None
            )
            with self._state_lock:
                previous_burden = self._burden_tracker.value
                action_to_show = self._burden_tracker.update(met)
                burden_was_recalculated = (
                    self._burden_tracker.last_update_recalculated
                )
                burden = self._burden_tracker.value
                weight = self._burden_tracker.current_weight
                countdown = self._burden_tracker.seconds_until_update
                self.experiment_data["met_value"] = met
                self.experiment_data["sedentary_burden"] = burden
                self.experiment_data["latest_position"] = (
                    self._burden_tracker.position
                )
                self._record_measurement(
                    sample_time,
                    live_heart_rate,
                    met,
                    burden,
                )

            if burden_was_recalculated:
                self.gui.log_burden_update(previous_burden, burden)
            self.gui.update_metrics(
                LiveHeartRate=live_heart_rate,
                MET=round(met, 2) if met is not None else None,
                W=weight,
                SedentaryBurden=round(burden, 2),
                BurdenCountdownSeconds=countdown,
            )
            if action_to_show is not None:
                self.gui.show_action(action_to_show)

    def _record_measurement(
        self,
        sample_time: float,
        heart_rate_bpm: float | None,
        met: float | None,
        burden: float,
    ) -> None:
        if self._recording_monotonic_start is None:
            return
        elapsed = sample_time - self._recording_monotonic_start
        if elapsed < self._next_record_at:
            return
        measurements = self.experiment_data["time_series"]
        if not isinstance(measurements, list):
            raise TypeError("Experiment time series must be a list.")
        measurements.append(
            {
                "time_sec": round(elapsed, 1),
                "hr_bpm": heart_rate_bpm,
                "MET_estimated": met,
                "sedentary_burden": burden,
                "position": self._burden_tracker.position,
            }
        )
        self._next_record_at = elapsed + RECORD_INTERVAL_SECONDS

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
        device_id: str | None = None,
    ) -> None:
        """Forward a BLE connection-status event to the live GUI."""
        if device_id is not None:
            device_id = device_id.strip() or None
        if ready and device_id is None:
            raise ValueError("A BLE address is required when CardioBAN is ready")

        self.connection_ready = ready
        self.device_id = device_id
        if self.gui is not None:
            self.gui.update_connection_status(ready, device_id)
            if not ready:
                self.gui.update_metrics(BurdenCountdownSeconds=None)

    def _unsubscribe_from_connection_status(self) -> None:
        unsubscribe = self._unsubscribe_connection_status
        self._unsubscribe_connection_status = None
        if unsubscribe is not None:
            unsubscribe()

    def stop_processing(self) -> None:
        """Stop background processing without closing the live GUI."""
        self._worker_stop.set()
        self._unsubscribe_from_connection_status()
        if self.gui is not None:
            self.gui.update_metrics(BurdenCountdownSeconds=None)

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