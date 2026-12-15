"""Collect participant data and report the selected device to the master."""

from __future__ import annotations

import queue
import tkinter as tk
from collections.abc import Callable
from importlib import import_module
from tkinter import messagebox, ttk

GENDER_CODES = {
    "Male": 1,
    "Female": 2,
    "Diverse": 3,
}

ConnectionStatusUpdate = tuple[bool, str | None]


def _device_name_matches(target_name: str, connected_name: str | None) -> bool:
    return bool(
        target_name.strip()
        and connected_name
        and target_name.strip().casefold() == connected_name.strip().casefold()
    )


class StarterGUI:
    def __init__(
        self,
        root: tk.Tk,
        *,
        on_device_name_confirmed: Callable[[str], None],
        on_start: Callable[[dict[str, object], str], None],
    ) -> None:
        self.root = root
        self._on_device_name_confirmed = on_device_name_confirmed
        self._on_start = on_start
        self._connection_updates: queue.Queue[ConnectionStatusUpdate] = (
            queue.Queue()
        )
        self._connection_ready = False
        self._connected_device_name: str | None = None
        self._device_name_confirmed = False
        self._search_started = False
        self._search_error: str | None = None
        self._disposed = False
        self._poll_after_id: str | None = None
        self._unsubscribe_connection_status: Callable[[], None] | None = None

        root.title("CardioBAN - Start")
        root.minsize(520, 500)
        root.rowconfigure(0, weight=1)
        root.columnconfigure(0, weight=1)
        self.frame = ttk.Frame(root, padding=24)
        self.frame.grid(row=0, column=0, sticky="nsew")

        ttk.Label(
            self.frame,
            text="Participant Information",
            font=("Segoe UI", 16, "bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 16))

        self.gender = tk.IntVar(value=0)
        self.age = tk.StringVar()
        self.rest_heart_rate = tk.StringVar()
        ttk.Label(self.frame, text="Gender").grid(
            row=1, column=0, sticky="w", padx=(0, 14), pady=6
        )
        gender_frame = ttk.Frame(self.frame)
        gender_frame.grid(row=1, column=1, sticky="w", pady=6)
        for label, code in GENDER_CODES.items():
            ttk.Radiobutton(
                gender_frame,
                text=label,
                variable=self.gender,
                value=code,
            ).pack(side="left", padx=(0, 8))

        self.participant_id = tk.StringVar()
        ttk.Label(self.frame, text="Participant ID").grid(
            row=2, column=0, sticky="w", padx=(0, 14), pady=6
        )
        ttk.Entry(self.frame, textvariable=self.participant_id).grid(
            row=2, column=1, sticky="ew", pady=6
        )

        for row, (label, variable) in enumerate(
            (("Age", self.age), ("RestHeartRate", self.rest_heart_rate)),
            start=3,
        ):
            ttk.Label(self.frame, text=label).grid(
                row=row, column=0, sticky="w", padx=(0, 14), pady=6
            )
            ttk.Entry(self.frame, textvariable=variable).grid(
                row=row, column=1, sticky="ew", pady=6
            )

        ttk.Label(self.frame, text="Device Name").grid(
            row=5, column=0, sticky="w", padx=(0, 14), pady=6
        )
        self.target_device_name = tk.StringVar()
        self._device_name_entry = ttk.Entry(
            self.frame,
            textvariable=self.target_device_name,
        )
        self._device_name_entry.grid(row=5, column=1, sticky="ew", pady=6)
        self._confirm_button = ttk.Button(
            self.frame,
            text="Confirm Device Name and Search",
            command=self._confirm_device_name,
        )
        self._confirm_button.grid(
            row=6, column=0, columnspan=2, sticky="ew", pady=(8, 6)
        )

        ttk.Label(self.frame, text="Connection:").grid(
            row=7, column=0, sticky="w", padx=(0, 14), pady=6
        )
        self._connection_status = tk.StringVar(
            value="Enter a device name, then confirm to search."
        )
        self._connection_status_label = ttk.Label(
            self.frame,
            textvariable=self._connection_status,
            foreground="#9a6700",
        )
        self._connection_status_label.grid(
            row=7, column=1, sticky="w", pady=6
        )
        self._connected_device_value = tk.StringVar(
            value="Connected device: —"
        )
        ttk.Label(
            self.frame,
            textvariable=self._connected_device_value,
        ).grid(row=8, column=1, sticky="w", pady=6)

        self._live_heart_rate = tk.StringVar(value="— bpm")
        ttk.Label(self.frame, text="Current Heart Rate:").grid(
            row=9, column=0, sticky="w", padx=(0, 14), pady=6
        )
        ttk.Label(
            self.frame,
            textvariable=self._live_heart_rate,
        ).grid(row=9, column=1, sticky="w", pady=6)

        self._start_button = ttk.Button(
            self.frame,
            text="Start",
            command=self._start,
            state="disabled",
        )
        self._start_button.grid(
            row=10, column=0, columnspan=2, sticky="ew", pady=(18, 0), ipady=6
        )
        self.frame.columnconfigure(1, weight=1)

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

    def _confirm_device_name(self) -> None:
        device_name = self.target_device_name.get().strip()
        if not device_name:
            messagebox.showerror("Invalid Input", "Please enter a device name.")
            return
        if self._device_name_confirmed:
            return

        self._device_name_confirmed = True
        self._search_started = True
        self._search_error = None
        self._device_name_entry.configure(state="readonly")
        self._confirm_button.configure(state="disabled")
        self._connection_status.set(f"Searching for {device_name}...")
        self._connection_status_label.configure(foreground="#9a6700")
        self._on_device_name_confirmed(device_name)

    def set_search_error(self, message: str) -> None:
        self._search_error = message
        self._connection_status.set(message)
        self._connection_status_label.configure(foreground="#b71c1c")
        self._start_button.configure(state="disabled")

    def update_live_heart_rate(self, heart_rate: int | float) -> None:
        self._live_heart_rate.set(f"{heart_rate:g} bpm")

    def _queue_connection_status(
        self,
        ready: bool,
        device_name: str | None,
    ) -> None:
        self._connection_updates.put((ready, device_name))

    def _process_connection_updates(self) -> None:
        while True:
            try:
                ready, device_name = self._connection_updates.get_nowait()
            except queue.Empty:
                break
            self._apply_connection_status(ready, device_name)

        if not self._disposed:
            self._poll_after_id = self.root.after(
                50, self._process_connection_updates
            )

    def _apply_connection_status(
        self,
        ready: bool,
        device_name: str | None,
    ) -> None:
        if ready and (device_name is None or not device_name.strip()):
            raise ValueError("A device name is required when cardioBAN is ready")

        self._connection_ready = ready
        self._connected_device_name = device_name
        matches = _device_name_matches(
            self.target_device_name.get(),
            device_name,
        )

        if self._search_error and not ready:
            status_text = self._search_error
            status_color = "#b71c1c"
        elif not self._device_name_confirmed:
            status_text = "Enter a device name, then confirm to search."
            status_color = "#9a6700"
        elif not ready:
            status_text = (
                f"Searching for {self.target_device_name.get().strip()}..."
                if self._search_started
                else "Not connected."
            )
            status_color = "#9a6700"
        elif matches:
            status_text = "Target device found. You can start."
            status_color = "#2e7d32"
        else:
            status_text = "Found device name does not match the target."
            status_color = "#b71c1c"

        self._connection_status.set(status_text)
        self._connection_status_label.configure(foreground=status_color)
        self._connected_device_value.set(
            f"Connected device: {device_name}"
            if device_name
            else "Connected device: —"
        )
        self._start_button.configure(
            state=(
                "normal"
                if self._device_name_confirmed and ready and matches
                else "disabled"
            )
        )

    def _start(self) -> None:
        if not self._device_name_confirmed:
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
        device_name = self._connected_device_name
        if (
            not self._connection_ready
            or device_name is None
            or not _device_name_matches(
                self.target_device_name.get(),
                device_name,
            )
        ):
            return

        gender_code = self.gender.get()
        if gender_code not in GENDER_CODES.values():
            messagebox.showerror("Invalid Input", "Please select a gender.")
            return

        try:
            age = int(self.age.get())
            resting_heart_rate = float(self.rest_heart_rate.get())
            if age <= 0 or resting_heart_rate <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(
                "Invalid Input",
                "Age and RestHeartRate must be positive numbers.",
            )
            return

        profile = {
            "ParticipantID": participant_id,
            "Gender": gender_code,
            "Age": age,
            "RestHeartRate": resting_heart_rate,
        }
        self._on_start(profile, device_name)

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
