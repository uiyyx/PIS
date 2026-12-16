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
from gui_branding import create_application_header

GENDER_CODES = {
    "Female": 2,
    "Male": 1,
}

# For testing purposes: pre-fill the editable BLE address field.
DEFAULT_BLE_ADDRESS_FOR_TESTING = "00:80:E1:26:9B:7A"

ConnectionStatusUpdate = tuple[bool, str | None]


class StarterGUI:
    def __init__(
        self,
        root: tk.Tk,
        *,
        on_device_id_confirmed: Callable[[str], None],
        on_start: Callable[[dict[str, object], str], None],
    ) -> None:
        self.root = root
        self._on_device_id_confirmed = on_device_id_confirmed
        self._on_start = on_start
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

        root.title("Experiment Set-up | CardioBAN - IISM | KIT Karlsruhe")
        root.minsize(600, 880)
        root.rowconfigure(0, weight=1)
        root.columnconfigure(0, weight=1)
        self.frame = ttk.Frame(root, padding=24)
        self.frame.grid(row=0, column=0, sticky="nsew")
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
            ttk.Entry(participant_frame, textvariable=variable).grid(
                row=row, column=1, sticky="ew", pady=6
            )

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
        for row, (label, variable) in enumerate(
            (
                ("W Stand", self.w_stand),
                ("W Sit", self.w_sit),
                ("W Target", self.w_target),
                ("Threshold", self.burden_threshold),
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

    def update_live_heart_rate(self, heart_rate: int | float | None) -> None:
        self._live_heart_rate.set(
            "— bpm" if heart_rate is None else f"{heart_rate:g} bpm"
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
            age = int(self.age.get())
            resting_heart_rate = float(self.rest_heart_rate.get())
            if age <= 0 or resting_heart_rate <= 0:
                raise ValueError
            maximum_heart_rate = estimate_hrmax(age, sex_at_birth)
            if resting_heart_rate >= maximum_heart_rate:
                raise ValueError
        except ValueError:
            messagebox.showerror(
                "Invalid Input",
                "Enter a positive age and resting heart rate below estimated "
                "HRmax.",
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
        }
        self._on_start(profile, device_id)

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
