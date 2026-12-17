"""Collect participant data and report the selected device to the master."""

from __future__ import annotations

import math
import queue
import tkinter as tk
from collections.abc import Callable
from importlib import import_module
from tkinter import messagebox, ttk

from biofeedback_metrics import (
    BURDEN_THRESHOLD,
    MET_TARGET,
    SITTING_WEIGHT,
    STANDING_WEIGHT,
    estimate_hrmax,
)
from cardioban_device import normalize_ble_address
from connection_recovery_dialog import ConnectionRecoveryDialog
from experiment_settings import (
    DEFAULT_EXPERIMENT_LENGTH_MINUTES,
    DEFAULT_RESTING_HR_RETRIEVAL_MINUTES,
    parse_experiment_length_minutes,
    parse_resting_hr_retrieval_minutes,
)
from gui_branding import create_application_header
from resting_heart_rate import (
    InsufficientRestingHeartRateData,
    RestingHeartRateEstimator,
    RestingHeartRateResult,
    RESTING_HR_MEASUREMENT_SECONDS,
    RESTING_HR_SETTLING_SECONDS,
)
from scrollable_frame import ScrollableFrame

GENDER_CODES = {
    "Female": 2,
    "Male": 1,
}

# For testing purposes: pre-fill the editable BLE address field.
DEFAULT_BLE_ADDRESS_FOR_TESTING = "00:80:E1:26:9B:7A"

ConnectionStatusUpdate = tuple[bool, str | None]


def _format_current_heart_rate(heart_rate: int | float | None) -> str:
    if heart_rate is None:
        return "— bpm"
    return f"{heart_rate:.0f} bpm"


class RestingHeartRateWindow:
    def __init__(
        self,
        parent: tk.Tk,
        *,
        duration_minutes: int,
        maximum_heart_rate: float,
        connection_ready: bool,
        device_id: str | None,
        on_start: Callable[[RestingHeartRateResult], None],
        on_close: Callable[[], None],
    ) -> None:
        self._duration_minutes = duration_minutes
        self._maximum_heart_rate = maximum_heart_rate
        self._on_start = on_start
        self._on_close = on_close
        self._window = tk.Toplevel(parent)
        self._window.title("Resting Heart Rate | CardioBAN - IISM | KIT")
        self._window.protocol("WM_DELETE_WINDOW", self.close)
        self._window.rowconfigure(0, weight=1)
        self._window.columnconfigure(0, weight=1)

        self._scrollable = ScrollableFrame(self._window, padding=24)
        self._scrollable.grid(row=0, column=0, sticky="nsew")
        self._frame = self._scrollable.content
        self._frame.columnconfigure(0, weight=1)
        header, self._logo_image = create_application_header(
            parent,
            self._frame,
            "Resting Heart Rate",
        )
        header.grid(row=0, column=0, sticky="w", pady=(0, 16))

        connection_frame = ttk.LabelFrame(
            self._frame,
            text="Bio-Signal Connection",
            padding=10,
        )
        connection_frame.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(connection_frame, text="Connection:").grid(
            row=0, column=0, sticky="w", padx=(0, 10), pady=2
        )
        self._connection_status_label = ttk.Label(connection_frame)
        self._connection_status_label.grid(
            row=0, column=1, sticky="w", pady=2
        )
        self._device_id_label = ttk.Label(connection_frame)
        self._device_id_label.grid(
            row=1, column=0, columnspan=2, sticky="w", pady=2
        )

        ttk.Label(
            self._frame,
            text=(
                "Please sit down, lean back, and get comfortable. Relax "
                "mentally, do not speak, and move as little as possible. "
                "We will measure your resting heart rate; after this phase, "
                "the experiment will start."
            ),
            wraplength=640,
            justify="left",
        ).grid(row=2, column=0, sticky="ew", pady=(0, 16))

        self._time_remaining = tk.StringVar()
        ttk.Label(
            self._frame,
            textvariable=self._time_remaining,
            font=("Segoe UI", 26, "bold"),
        ).grid(row=3, column=0, pady=(0, 8))

        self._progress = ttk.Progressbar(
            self._frame,
            mode="determinate",
            maximum=duration_minutes * 60,
        )
        self._progress.grid(row=4, column=0, sticky="ew", pady=(0, 16))

        self._phase = tk.StringVar()
        ttk.Label(
            self._frame,
            textvariable=self._phase,
            font=("Segoe UI", 11, "bold"),
        ).grid(row=5, column=0, sticky="w", pady=4)
        self._live_heart_rate = tk.StringVar(value="— bpm")
        live_frame = ttk.Frame(self._frame)
        live_frame.grid(row=6, column=0, sticky="ew", pady=4)
        ttk.Label(live_frame, text="Current heart rate:").pack(side="left")
        ttk.Label(
            live_frame,
            textvariable=self._live_heart_rate,
            font=("Segoe UI", 11, "bold"),
        ).pack(side="left", padx=(8, 0))

        self._status = tk.StringVar(
            value="The resting period is in progress."
        )
        ttk.Label(
            self._frame,
            textvariable=self._status,
            wraplength=640,
            justify="left",
        ).grid(row=7, column=0, sticky="ew", pady=(12, 16))

        button_frame = ttk.Frame(self._frame)
        button_frame.grid(row=8, column=0, sticky="ew")
        for column in range(2):
            button_frame.columnconfigure(column, weight=1)
        self._start_button = ttk.Button(
            button_frame,
            text="Start Experiment",
            command=self._start_experiment,
            state="disabled",
        )
        self._start_button.grid(
            row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6)
        )
        self._repeat_button = ttk.Button(
            button_frame,
            text="Repeat Measurement",
            command=self._restart_measurement,
            state="disabled",
        )
        self._repeat_button.grid(
            row=1, column=0, sticky="ew", padx=(0, 6)
        )
        ttk.Button(
            button_frame,
            text="Cancel",
            command=self.close,
        ).grid(row=1, column=1, sticky="ew", padx=(6, 0))

        self._result: RestingHeartRateResult | None = None
        self._after_id: str | None = None
        self._closed = False
        self._connection_ready = False
        self._paused = False
        self._waiting_for_confirmation = False
        self._measurement_finished = False
        self._connection_popup_pending = False
        self._device_id = device_id
        self._connection_dialog: ConnectionRecoveryDialog | None = None
        self.update_connection_status(connection_ready, device_id)
        self._begin_measurement()
        self._window.grab_set()
        self._scrollable.fit_content_to_screen(minimum_width=600)
        self._window.maxsize(
            self._window.winfo_screenwidth(),
            self._window.winfo_screenheight(),
        )
        self._window.resizable(True, True)
        self._window.state("zoomed")

    def add_sample(
        self,
        heart_rate: float | None,
        *,
        timestamp: float | None = None,
    ) -> None:
        if (
            self._closed
            or self._result is not None
            or not self._connection_ready
            or self._paused
            or self._waiting_for_confirmation
        ):
            return
        self._estimator.add_sample(heart_rate, timestamp=timestamp)
        self._live_heart_rate.set(_format_current_heart_rate(heart_rate))

    def update_connection_status(
        self,
        ready: bool,
        device_id: str | None,
    ) -> None:
        if ready and (device_id is None or not device_id.strip()):
            raise ValueError("A BLE address is required when CardioBAN is ready")

        if device_id is not None:
            self._device_id = device_id
        self._connection_ready = ready
        self._connection_status_label.configure(
            text="Connected" if ready else "Disconnected",
            foreground="#2e7d32" if ready else "#b71c1c",
        )
        self._device_id_label.configure(
            text=(
                f"BLE address: {self._device_id}"
                if self._device_id
                else "BLE address: —"
            )
        )

        if not ready:
            self._waiting_for_confirmation = False
            if not self._paused:
                self._paused = True
                self._estimator.pause()
                self._start_button.configure(state="disabled")
                self._repeat_button.configure(state="disabled")
                self._live_heart_rate.set("— bpm")
                self._status.set(
                    "Connection lost. The timer is paused while "
                    "reconnection is attempted."
                )
                self._schedule_connection_lost_popup()
            self._update_connection_dialog()
            return

        if self._paused:
            self._waiting_for_confirmation = True
            self._start_button.configure(state="disabled")
            self._repeat_button.configure(state="disabled")
            self._status.set(
                "Connection restored. Confirm to continue the recording."
            )
        elif self._result is not None:
            self._start_button.configure(state="normal")
        self._update_connection_dialog()

    def _schedule_connection_lost_popup(self) -> None:
        if self._connection_popup_pending:
            return
        self._connection_popup_pending = True
        self._window.after_idle(self._show_connection_lost_popup)

    def _show_connection_lost_popup(self) -> None:
        self._connection_popup_pending = False
        if self._closed or self._connection_dialog is not None:
            return
        self._connection_dialog = ConnectionRecoveryDialog(
            self._window,
            device_id=self._device_id,
            on_confirm=self._resume_recording,
            on_cancel=self.close,
            cancel_text="Cancel Resting Phase",
        )
        self._update_connection_dialog()

    def _update_connection_dialog(self) -> None:
        if self._connection_dialog is not None:
            self._connection_dialog.update_connection_status(
                self._connection_ready and self._waiting_for_confirmation,
                self._device_id,
            )

    def _destroy_connection_dialog(self, *, restore_parent_grab: bool) -> None:
        dialog = self._connection_dialog
        self._connection_dialog = None
        if dialog is not None:
            dialog.destroy(restore_parent_grab=restore_parent_grab)

    def _begin_measurement(self) -> None:
        self._estimator = RestingHeartRateEstimator(
            self._duration_minutes
        )
        self._result = None
        self._measurement_finished = False
        self._start_button.configure(state="disabled")
        self._repeat_button.configure(state="disabled")
        self._status.set("Please remain still while your heart rate is recorded.")
        self._tick()

    def _tick(self) -> None:
        elapsed = self._estimator.elapsed_seconds()
        duration_seconds = self._duration_minutes * 60
        remaining = max(0, duration_seconds - elapsed)
        total_remaining = int(math.ceil(remaining))
        self._time_remaining.set(
            f"{total_remaining // 60:02d}:{total_remaining % 60:02d}"
        )
        self._progress.configure(value=min(elapsed, duration_seconds))

        measurement_start = max(
            RESTING_HR_SETTLING_SECONDS,
            duration_seconds - RESTING_HR_MEASUREMENT_SECONDS,
        )
        if elapsed >= measurement_start:
            self._phase.set("Measurement period: please keep resting.")
        else:
            self._phase.set(
                "Quiet resting period: please stay seated and relaxed."
            )

        if remaining <= 0:
            self._finish_measurement()
            return
        self._after_id = self._window.after(250, self._tick)

    def _finish_measurement(self) -> None:
        self._after_id = None
        self._measurement_finished = True
        self._progress.configure(
            value=self._duration_minutes * 60
        )
        try:
            result = self._estimator.estimate()
        except InsufficientRestingHeartRateData as error:
            self._status.set(
                f"{error} Check the sensor contact and repeat the "
                "resting phase."
            )
            self._repeat_button.configure(
                state="normal" if self._connection_ready else "disabled"
            )
            return

        if result.heart_rate_bpm >= self._maximum_heart_rate:
            self._status.set(
                "The estimate is not below the participant's estimated "
                "maximum heart rate. Check the sensor contact and repeat "
                "the resting phase."
            )
            self._repeat_button.configure(
                state="normal" if self._connection_ready else "disabled"
            )
            return

        self._result = result
        self._status.set(
            f"Estimated resting heart rate: {result.heart_rate_bpm:g} bpm "
            f"({result.valid_fraction:.0%} valid signal coverage). "
            "Select Start Experiment when ready."
        )
        self._start_button.configure(
            state="normal" if self._connection_ready else "disabled"
        )
        self._repeat_button.configure(
            state="normal" if self._connection_ready else "disabled"
        )

    def _restart_measurement(self) -> None:
        if self._connection_ready and not self._paused:
            self._begin_measurement()

    def _resume_recording(self) -> None:
        if (
            not self._connection_ready
            or not self._waiting_for_confirmation
        ):
            return
        self._estimator.resume()
        self._paused = False
        self._waiting_for_confirmation = False
        self._destroy_connection_dialog(restore_parent_grab=True)
        self._start_button.configure(
            state="normal" if self._result is not None else "disabled"
        )
        self._repeat_button.configure(
            state=(
                "normal"
                if self._measurement_finished and self._result is None
                else "disabled"
            )
        )
        self._status.set(
            "Connection restored. Recording resumed."
            if self._result is None
            else (
                f"Estimated resting heart rate: "
                f"{self._result.heart_rate_bpm:g} bpm "
                f"({self._result.valid_fraction:.0%} valid signal coverage). "
                "Select Start Experiment when ready."
            )
        )

    def _start_experiment(self) -> None:
        if (
            self._result is not None
            and self._connection_ready
            and not self._paused
            and not self._waiting_for_confirmation
        ):
            self._on_start(self._result)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._after_id is not None:
            self._window.after_cancel(self._after_id)
            self._after_id = None
        self._destroy_connection_dialog(restore_parent_grab=False)
        if self._window.grab_current() is not None:
            self._window.grab_release()
        self._window.destroy()
        self._on_close()


class StarterGUI:
    def __init__(
        self,
        root: tk.Tk,
        *,
        on_device_id_confirmed: Callable[[str], None],
        on_start: Callable[[dict[str, object], str], None],
        on_resting_hr_retrieval_state_changed: (
            Callable[[bool], None] | None
        ) = None,
    ) -> None:
        self.root = root
        self._on_device_id_confirmed = on_device_id_confirmed
        self._on_start = on_start
        self._on_resting_hr_retrieval_state_changed = (
            on_resting_hr_retrieval_state_changed
        )
        self._connection_updates: queue.Queue[ConnectionStatusUpdate] = (
            queue.Queue()
        )
        self._connection_ready = False
        self._connected_device_id: str | None = None
        self._device_id_confirmed = False
        self._search_started = False
        self._search_error: str | None = None
        self._disposed = False
        self._poll_after_id: str | None = None
        self._unsubscribe_connection_status: Callable[[], None] | None = None
        self._resting_hr_window: RestingHeartRateWindow | None = None
        self._pending_profile: dict[str, object] | None = None
        self._pending_device_id: str | None = None

        root.title("Experiment Set-up | CardioBAN - IISM | KIT Karlsruhe")
        root.rowconfigure(0, weight=1)
        root.columnconfigure(0, weight=1)
        self._scrollable = ScrollableFrame(root, padding=24)
        self._scrollable.grid(row=0, column=0, sticky="nsew")
        self.frame = self._scrollable.content
        self.frame.columnconfigure(0, weight=1)

        header_frame, self._logo_image = create_application_header(
            root,
            self.frame,
            "Experiment Set-up",
        )
        header_frame.grid(row=0, column=0, sticky="w", pady=(0, 16))

        participant_frame = ttk.LabelFrame(
            self.frame,
            text="Participant Info",
            padding=12,
        )
        participant_frame.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        participant_frame.columnconfigure(1, weight=1)

        self.gender = tk.IntVar(value=0)
        self.age = tk.StringVar()
        self.rest_heart_rate = tk.StringVar()
        self.participant_id = tk.StringVar()
        ttk.Label(participant_frame, text="Participant ID").grid(
            row=0, column=0, sticky="w", padx=(0, 14), pady=6
        )
        ttk.Entry(
            participant_frame,
            textvariable=self.participant_id,
        ).grid(row=0, column=1, sticky="ew", pady=6)

        ttk.Label(participant_frame, text="Gender (at birth)").grid(
            row=1, column=0, sticky="w", padx=(0, 14), pady=6
        )
        gender_frame = ttk.Frame(participant_frame)
        gender_frame.grid(row=1, column=1, sticky="w", pady=6)
        for label, code in GENDER_CODES.items():
            ttk.Radiobutton(
                gender_frame,
                text=label,
                variable=self.gender,
                value=code,
            ).pack(side="left", padx=(0, 8))

        for row, (label, variable) in enumerate(
            (
                ("Age", self.age),
                ("Resting Heart Rate (bpm)", self.rest_heart_rate),
            ),
            start=2,
        ):
            ttk.Label(participant_frame, text=label).grid(
                row=row, column=0, sticky="w", padx=(0, 14), pady=6
            )
            entry = ttk.Entry(participant_frame, textvariable=variable)
            entry.grid(row=row, column=1, sticky="ew", pady=6)
            if variable is self.rest_heart_rate:
                self._rest_heart_rate_entry = entry

        connection_frame = ttk.LabelFrame(
            self.frame,
            text="Connection and Experiment Start",
            padding=12,
        )
        connection_frame.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        connection_frame.columnconfigure(1, weight=1)

        ttk.Label(connection_frame, text="BLE Device Address").grid(
            row=0, column=0, sticky="w", padx=(0, 14), pady=6
        )
        self.target_device_id = tk.StringVar(
            value=DEFAULT_BLE_ADDRESS_FOR_TESTING
        )
        self._device_id_entry = ttk.Entry(
            connection_frame,
            textvariable=self.target_device_id,
        )
        self._device_id_entry.grid(row=0, column=1, sticky="ew", pady=6)
        self._confirm_button = ttk.Button(
            connection_frame,
            text="Confirm BLE Address and Search",
            command=self._confirm_device_id,
        )
        self._confirm_button.grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(8, 6)
        )

        ttk.Label(connection_frame, text="Connection:").grid(
            row=2, column=0, sticky="w", padx=(0, 14), pady=6
        )
        self._connection_status = tk.StringVar(
            value="Enter the BLE address, then confirm to search."
        )
        self._connection_status_label = ttk.Label(
            connection_frame,
            textvariable=self._connection_status,
            foreground="#9a6700",
        )
        self._connection_status_label.grid(
            row=2, column=1, sticky="w", pady=6
        )
        self._connected_device_value = tk.StringVar(
            value="Connected BLE address: —"
        )
        ttk.Label(
            connection_frame,
            textvariable=self._connected_device_value,
        ).grid(row=3, column=1, sticky="w", pady=6)

        self._live_heart_rate = tk.StringVar(value="— bpm")
        ttk.Label(connection_frame, text="Current Heart Rate:").grid(
            row=4, column=0, sticky="w", padx=(0, 14), pady=6
        )
        ttk.Label(
            connection_frame,
            textvariable=self._live_heart_rate,
        ).grid(row=4, column=1, sticky="w", pady=6)

        self._start_button = ttk.Button(
            connection_frame,
            text="Start",
            command=self._start,
            state="disabled",
        )
        self._start_button.grid(
            row=5, column=0, columnspan=2, sticky="ew", pady=(18, 0), ipady=6
        )

        supervisor_frame = ttk.LabelFrame(
            self.frame,
            text="Set up - only for supervisor",
            padding=12,
        )
        supervisor_frame.grid(row=3, column=0, sticky="ew")
        supervisor_frame.columnconfigure(1, weight=1)
        self.w_stand = tk.StringVar(value=str(STANDING_WEIGHT))
        self.w_sit = tk.StringVar(value=str(SITTING_WEIGHT))
        self.w_target = tk.StringVar(value=str(MET_TARGET))
        self.burden_threshold = tk.StringVar(value=str(BURDEN_THRESHOLD))
        self.experiment_length = tk.StringVar(
            value=str(DEFAULT_EXPERIMENT_LENGTH_MINUTES)
        )
        self.resting_hr_source = tk.StringVar(value="entered")
        self.resting_hr_retrieval_minutes = tk.StringVar(
            value=str(DEFAULT_RESTING_HR_RETRIEVAL_MINUTES)
        )
        for row, (label, variable) in enumerate(
            (
                ("W Stand", self.w_stand),
                ("W Sit", self.w_sit),
                ("W Target", self.w_target),
                ("Threshold", self.burden_threshold),
                ("Experiment Length (minutes)", self.experiment_length),
                (
                    "Rest HR Retrieval (minutes)",
                    self.resting_hr_retrieval_minutes,
                ),
            )
        ):
            ttk.Label(supervisor_frame, text=label).grid(
                row=row, column=0, sticky="w", padx=(0, 14), pady=6
            )
            ttk.Entry(
                supervisor_frame,
                textvariable=variable,
                width=24,
            ).grid(row=row, column=1, sticky="ew", pady=6)

        ttk.Label(supervisor_frame, text="Resting HR source").grid(
            row=6, column=0, sticky="w", padx=(0, 14), pady=6
        )
        source_frame = ttk.Frame(supervisor_frame)
        source_frame.grid(row=6, column=1, sticky="w", pady=6)
        ttk.Radiobutton(
            source_frame,
            text="Use entered value (assumption)",
            variable=self.resting_hr_source,
            value="entered",
            command=self._update_resting_hr_input_state,
        ).pack(side="left", padx=(0, 12))
        ttk.Radiobutton(
            source_frame,
            text="Retrieve before experiment",
            variable=self.resting_hr_source,
            value="retrieve",
            command=self._update_resting_hr_input_state,
        ).pack(side="left")
        self._update_resting_hr_input_state()

        info_stream = import_module("02_CardioBanBLE_info_stream")
        self._unsubscribe_connection_status = (
            info_stream.subscribe_connection_status(
                self._queue_connection_status
            )
        )
        self._poll_after_id = self.root.after(
            50, self._process_connection_updates
        )
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._scrollable.fit_content_to_screen(minimum_width=600)
        self.root.resizable(True, True)
        self.root.state("zoomed")

    @property
    def resting_hr_retrieval_active(self) -> bool:
        return self._resting_hr_window is not None

    def _confirm_device_id(self) -> None:
        try:
            device_id = normalize_ble_address(self.target_device_id.get())
        except ValueError as error:
            messagebox.showerror("Invalid BLE Address", str(error))
            return
        if self._device_id_confirmed:
            return

        self.target_device_id.set(device_id)
        self._device_id_confirmed = True
        self._search_started = True
        self._search_error = None
        self._device_id_entry.configure(state="readonly")
        self._confirm_button.configure(state="disabled")
        self._connection_status.set(f"Searching for BLE device {device_id}...")
        self._connection_status_label.configure(foreground="#9a6700")
        self._on_device_id_confirmed(device_id)

    def set_search_error(self, message: str) -> None:
        self._search_error = message
        self._device_id_confirmed = False
        self._search_started = False
        self._device_id_entry.configure(state="normal")
        self._confirm_button.configure(state="normal")
        self._connection_status.set(message)
        self._connection_status_label.configure(foreground="#b71c1c")
        self._start_button.configure(state="disabled")

    def update_live_heart_rate(
        self,
        heart_rate: int | float | None,
        *,
        timestamp: float | None = None,
    ) -> None:
        self._live_heart_rate.set(_format_current_heart_rate(heart_rate))
        if self._resting_hr_window is not None:
            self._resting_hr_window.add_sample(
                heart_rate,
                timestamp=timestamp,
            )

    def _update_resting_hr_input_state(self) -> None:
        self._rest_heart_rate_entry.configure(
            state=(
                "disabled"
                if self.resting_hr_source.get() == "retrieve"
                else "normal"
            )
        )

    def _queue_connection_status(
        self,
        ready: bool,
        device_id: str | None,
    ) -> None:
        self._connection_updates.put((ready, device_id))

    def _process_connection_updates(self) -> None:
        while True:
            try:
                ready, device_id = self._connection_updates.get_nowait()
            except queue.Empty:
                break
            self._apply_connection_status(ready, device_id)

        if not self._disposed:
            self._poll_after_id = self.root.after(
                50, self._process_connection_updates
            )

    def _apply_connection_status(
        self,
        ready: bool,
        device_id: str | None,
    ) -> None:
        if ready and (device_id is None or not device_id.strip()):
            raise ValueError("A BLE address is required when CardioBAN is ready")

        self._connection_ready = ready
        self._connected_device_id = (
            normalize_ble_address(device_id) if device_id else None
        )
        if self._resting_hr_window is not None:
            self._resting_hr_window.update_connection_status(
                ready,
                self._connected_device_id,
            )
        matches = self.target_device_id.get() == self._connected_device_id

        if self._search_error and not ready:
            status_text = self._search_error
            status_color = "#b71c1c"
        elif not self._device_id_confirmed:
            status_text = "Enter the BLE address, then confirm to search."
            status_color = "#9a6700"
        elif not ready:
            status_text = (
                f"Searching for BLE device {self.target_device_id.get()}..."
                if self._search_started
                else "Not connected."
            )
            status_color = "#9a6700"
        elif matches:
            status_text = "Target BLE device found. You can start."
            status_color = "#2e7d32"
        else:
            status_text = "Connected BLE address does not match the target."
            status_color = "#b71c1c"

        self._connection_status.set(status_text)
        self._connection_status_label.configure(foreground=status_color)
        self._connected_device_value.set(
            f"Connected BLE address: {self._connected_device_id}"
            if self._connected_device_id
            else "Connected BLE address: —"
        )
        self._start_button.configure(
            state=(
                "normal"
                if self._device_id_confirmed and ready and matches
                else "disabled"
            )
        )

    def _start(self) -> None:
        if not self._device_id_confirmed:
            return

        participant_id = self.participant_id.get().strip()
        if not participant_id:
            messagebox.showerror(
                "Invalid Input",
                "Please enter a participant ID.",
            )
            return

        info_stream = import_module("02_CardioBanBLE_info_stream")
        self._apply_connection_status(*info_stream.get_connection_status())
        device_id = self._connected_device_id
        if (
            not self._connection_ready
            or device_id is None
            or self.target_device_id.get() != device_id
        ):
            return

        gender_code = self.gender.get()
        if gender_code not in GENDER_CODES.values():
            messagebox.showerror("Invalid Input", "Please select a gender.")
            return

        sex_at_birth = next(
            (
                label.lower()
                for label, code in GENDER_CODES.items()
                if code == gender_code
            ),
            None,
        )
        if sex_at_birth is None:
            messagebox.showerror(
                "Invalid Input",
                "Please select gender at birth for the HRmax estimate.",
            )
            return

        try:
            w_stand = float(self.w_stand.get())
            w_sit = float(self.w_sit.get())
            w_target = float(self.w_target.get())
            threshold = float(self.burden_threshold.get())
            if not all(
                math.isfinite(value) and value > 0
                for value in (w_stand, w_sit, w_target, threshold)
            ):
                raise ValueError
        except ValueError:
            messagebox.showerror(
                "Invalid Supervisor Settings",
                "W Stand, W Sit, W Target, and Threshold must be positive "
                "finite numbers.",
            )
            return

        try:
            experiment_length_minutes = parse_experiment_length_minutes(
                self.experiment_length.get()
            )
        except ValueError as error:
            messagebox.showerror(
                "Invalid Experiment Length",
                str(error),
            )
            return

        retrieve_resting_hr = self.resting_hr_source.get() == "retrieve"
        retrieval_minutes: int | None = None
        if retrieve_resting_hr:
            try:
                retrieval_minutes = parse_resting_hr_retrieval_minutes(
                    self.resting_hr_retrieval_minutes.get()
                )
            except ValueError as error:
                messagebox.showerror("Invalid Retrieval Duration", str(error))
                return

        try:
            age = int(self.age.get())
            if age <= 0:
                raise ValueError
            maximum_heart_rate = estimate_hrmax(age, sex_at_birth)
            if not math.isfinite(maximum_heart_rate) or maximum_heart_rate <= 0:
                raise ValueError
            if retrieve_resting_hr:
                resting_heart_rate = None
            else:
                resting_heart_rate = float(self.rest_heart_rate.get())
                if (
                    not math.isfinite(resting_heart_rate)
                    or resting_heart_rate <= 0
                    or resting_heart_rate >= maximum_heart_rate
                ):
                    raise ValueError
        except ValueError:
            messagebox.showerror(
                "Invalid Input",
                (
                    "Enter a positive age for the HRmax estimate."
                    if retrieve_resting_hr
                    else "Enter a positive age and resting heart rate below "
                    "estimated HRmax."
                ),
            )
            return

        profile = {
            "ParticipantID": participant_id,
            "Gender": gender_code,
            "SexAtBirth": sex_at_birth,
            "Age": age,
            "RestHeartRate": resting_heart_rate,
            "HRmaxEstimated": maximum_heart_rate,
            "BLEAddress": device_id,
            "WStand": w_stand,
            "WSit": w_sit,
            "WTarget": w_target,
            "Threshold": threshold,
            "ExperimentLengthMinutes": experiment_length_minutes,
            "RestHeartRateSource": (
                "ecg-measured"
                if retrieve_resting_hr
                else "participant-entered"
            ),
        }
        if retrieve_resting_hr:
            if retrieval_minutes is None:
                raise RuntimeError("Resting HR retrieval duration is missing.")
            profile["RestHeartRateRetrievalMinutes"] = retrieval_minutes
            self._pending_profile = profile
            self._pending_device_id = device_id
            self._resting_hr_window = RestingHeartRateWindow(
                self.root,
                duration_minutes=retrieval_minutes,
                maximum_heart_rate=maximum_heart_rate,
                connection_ready=self._connection_ready,
                device_id=self._connected_device_id,
                on_start=self._start_with_measured_resting_hr,
                on_close=self._cancel_resting_hr_retrieval,
            )
            if self._on_resting_hr_retrieval_state_changed is not None:
                self._on_resting_hr_retrieval_state_changed(True)
        else:
            self._on_start(profile, device_id)

    def _start_with_measured_resting_hr(
        self,
        result: RestingHeartRateResult,
    ) -> None:
        if self._pending_profile is None or self._pending_device_id is None:
            raise RuntimeError("Resting HR retrieval has no pending experiment.")
        info_stream = import_module("02_CardioBanBLE_info_stream")
        connection_ready, connected_device_id = (
            info_stream.get_connection_status()
        )
        if (
            not connection_ready
            or connected_device_id is None
            or normalize_ble_address(connected_device_id)
            != self._pending_device_id
        ):
            if self._resting_hr_window is not None:
                self._resting_hr_window.update_connection_status(False, None)
            return

        profile = dict(self._pending_profile)
        profile["RestHeartRate"] = result.heart_rate_bpm
        profile["RestHeartRateValidCoverage"] = result.valid_fraction
        self.rest_heart_rate.set(f"{result.heart_rate_bpm:g}")
        device_id = self._pending_device_id
        self._pending_profile = None
        self._pending_device_id = None
        self._resting_hr_window = None
        if self._on_resting_hr_retrieval_state_changed is not None:
            self._on_resting_hr_retrieval_state_changed(False)
        self._on_start(profile, device_id)

    def _cancel_resting_hr_retrieval(self) -> None:
        self._resting_hr_window = None
        self._pending_profile = None
        self._pending_device_id = None
        if self._on_resting_hr_retrieval_state_changed is not None:
            self._on_resting_hr_retrieval_state_changed(False)
        if not self._connection_ready:
            self.set_search_error(
                "The CardioBAN connection was lost. Confirm the BLE address "
                "to try connecting again."
            )

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True

        if self._poll_after_id is not None:
            self.root.after_cancel(self._poll_after_id)
            self._poll_after_id = None

        unsubscribe = self._unsubscribe_connection_status
        self._unsubscribe_connection_status = None
        if unsubscribe is not None:
            unsubscribe()

    def close(self) -> None:
        self.dispose()
        self.root.destroy()
