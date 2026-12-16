"""Tkinter GUI for live cardioBAN metrics and movement prompts."""

from __future__ import annotations

import queue
import time
import tkinter as tk
from collections.abc import Callable, Mapping
from datetime import datetime
from importlib import import_module
from tkinter import messagebox, ttk
from typing import Literal

from gui_branding import create_application_header

Action = Literal["sit", "stand"]
MetricValue = object
GUIUpdate = (
    tuple[Literal["metrics"], dict[str, MetricValue]]
    | tuple[Literal["action"], Action]
    | tuple[Literal["connection"], tuple[bool, str | None]]
    | tuple[Literal["burden"], tuple[float, float, float]]
)

PARTICIPANT_METRIC_NAMES = (
    "Gender",
    "Age",
    "RestHeartRate",
)
LIVE_METRIC_NAMES = (
    "LiveHeartRate",
    "MET",
    "W",
    "SedentaryBurden",
    "BurdenCountdownSeconds",
)
METRIC_NAMES = PARTICIPANT_METRIC_NAMES + LIVE_METRIC_NAMES

METRIC_LABELS = {
    "Gender": "Gender (at birth)",
    "Age": "Age",
    "RestHeartRate": "Resting Heart Rate (bpm)",
    "LiveHeartRate": "Heart Rate (bpm)",
    "MET": "MET",
    "W": "W (current posture)",
    "SedentaryBurden": "Sedentary Burden (MET-min)",
    "BurdenCountdownSeconds": "Next Burden Update (s)",
}
GENDER_LABELS = {
    1: "Male",
    2: "Female",
    3: "Diverse",
}

ACTION_TEXT: dict[Action, str] = {
    "sit": "Please sit down.",
    "stand": "Please stand up.",
}
PROMPT_SOUND_INTERVAL_MS = 1_000
ACTION_BLINK_INTERVAL_MS = 250
IDLE_ACTION_TEXT = "Stay as your are ;)"


def _format_metric_value(name: str, value: MetricValue) -> str:
    if value is None:
        return "—"
    if name == "Gender" and isinstance(value, int):
        return GENDER_LABELS.get(value, str(value))
    if name == "LiveHeartRate":
        return f"{float(value):.0f}"
    if name in ("RestHeartRate", "W"):
        return f"{float(value):g}"
    return str(value)


class BiofeedbackGUI:
    """Display changing metrics and confirmable sit/stand actions.

    Public update methods may be called from worker threads. All Tkinter
    operations are performed by the GUI thread through its event loop.
    """

    def __init__(
        self,
        root: tk.Tk,
        initial_values: Mapping[str, MetricValue] | None = None,
        *,
        burden_threshold: float = 15.0,
        connection_ready: bool = False,
        device_id: str | None = None,
        on_action_confirmed: Callable[[Action, float, str], None] | None = None,
        on_start_time: Callable[[str], None] | None = None,
        on_end_time: Callable[[str], None] | None = None,
        on_recording_stopped: Callable[[], None] | None = None,
        on_save_and_exit: Callable[[], None] | None = None,
        on_close: Callable[[], None] | None = None,
        poll_interval_ms: int = 50,
    ) -> None:
        self.root = root
        self.burden_threshold = float(burden_threshold)
        self._on_start_time = on_start_time
        self._on_end_time = on_end_time
        self._on_recording_stopped = on_recording_stopped
        self._on_save_and_exit = on_save_and_exit
        self._on_close = on_close
        self._on_action_confirmed = on_action_confirmed
        self._poll_interval_ms = poll_interval_ms
        self._updates_after_id: str | None = None
        self._updates: queue.Queue[GUIUpdate] = queue.Queue()
        self._values: dict[str, tk.StringVar] = {}
        self._current_action: Action | None = None
        self._recording_ended = False
        self._prompt_sound_after_id: str | None = None
        self._action_blink_after_id: str | None = None
        self._action_blink_visible = True
        self._start_timestamp = datetime.now().astimezone()
        self._start_time = self._start_timestamp.isoformat(
            sep=" ",
            timespec="seconds",
        )
        self._start_monotonic = time.monotonic()

        self.root.title("Experiment | CardioBAN - IISM | KIT Karlsruhe")
        self.root.minsize(700, 900)
        self._container = ttk.Frame(self.root, padding=16)
        self._container.pack(fill="both", expand=True)
        self._header_frame, self._logo_image = create_application_header(
            self.root,
            self._container,
            "Experiment",
        )
        self._header_frame.pack(anchor="w", pady=(0, 12))
        self._build_widgets()
        self._append_log(f"Start time: {self._start_time}")
        if self._on_start_time is not None:
            self._on_start_time(self._start_time)

        self._apply_connection_status(connection_ready, device_id)
        if initial_values:
            self._apply_metrics(initial_values)
        self._process_updates()
        self.root.protocol("WM_DELETE_WINDOW", self._confirm_exit)

    def update_metrics(self, **values: MetricValue) -> None:
        """Queue one or more named metric changes from any thread."""
        unknown = set(values) - set(METRIC_NAMES)
        if unknown:
            names = ", ".join(sorted(unknown))
            raise ValueError(f"Unknown metric name(s): {names}")
        if values:
            self._updates.put(("metrics", dict(values)))

    def show_action(self, action: Action) -> None:
        """Show a prominent sit/stand action from any thread."""
        if action not in ACTION_TEXT:
            raise ValueError(f"Unsupported action: {action!r}")
        self._updates.put(("action", action))

    def log_burden_update(self, old_value: float, new_value: float) -> None:
        """Queue a burden update for the experiment log from any thread."""
        elapsed = time.monotonic() - self._start_monotonic
        self._updates.put(("burden", (elapsed, old_value, new_value)))

    def update_connection_status(
        self,
        ready: bool,
        device_id: str | None = None,
    ) -> None:
        """Queue a connection change from any thread."""
        if device_id is not None:
            device_id = device_id.strip() or None
        if ready and device_id is None:
            raise ValueError("A BLE address is required when CardioBAN is ready")
        self._updates.put(("connection", (ready, device_id)))

    def close(self) -> None:
        """Stop the GUI timer and close the window."""
        self._cancel_prompt_sound()
        self._cancel_action_blink()
        updates_after_id = self._updates_after_id
        self._updates_after_id = None
        if updates_after_id is not None:
            self.root.after_cancel(updates_after_id)
        if self._on_close is not None:
            self._on_close()
        self.root.destroy()

    def _build_widgets(self) -> None:
        parent = self._container
        connection_frame = ttk.LabelFrame(
            parent,
            text="Bio-Signal Connection",
            padding=10,
        )
        connection_frame.pack(fill="x", pady=(0, 12))
        ttk.Label(connection_frame, text="Connection:").grid(
            row=0, column=0, sticky="w", padx=(0, 10), pady=2
        )
        self._connection_status_label = ttk.Label(connection_frame)
        self._connection_status_label.grid(row=0, column=1, sticky="w", pady=2)
        self._device_id_label = ttk.Label(connection_frame)
        self._device_id_label.grid(
            row=1, column=0, columnspan=2, sticky="w", pady=2
        )

        metric_groups = (
            (
                "Participant Input Parameters",
                PARTICIPANT_METRIC_NAMES,
            ),
            ("Live Metrics", LIVE_METRIC_NAMES),
        )
        for title, metric_names in metric_groups:
            values_frame = ttk.LabelFrame(parent, text=title, padding=10)
            values_frame.pack(fill="x", pady=(0, 12))
            values_frame.columnconfigure(1, weight=1)

            for row, name in enumerate(metric_names):
                ttk.Label(
                    values_frame,
                    text=f"{METRIC_LABELS[name]}:",
                    font=("Segoe UI", 12),
                ).grid(row=row, column=0, sticky="w", padx=(0, 16), pady=5)

                value = tk.StringVar(value="—")
                self._values[name] = value
                entry = ttk.Entry(
                    values_frame,
                    textvariable=value,
                    state="readonly",
                    font=("Segoe UI", 12),
                    width=24,
                )
                entry.grid(row=row, column=1, sticky="ew", pady=5)
                if name == "SedentaryBurden":
                    self._burden_entry = entry

        self._action_frame = ttk.LabelFrame(
            parent,
            text="Activity Prompt",
            padding=18,
        )
        self._action_frame.pack(fill="both", expand=True)
        self._action_label = ttk.Label(
            self._action_frame,
            text=IDLE_ACTION_TEXT,
            anchor="center",
            justify="center",
            font=("Segoe UI", 22, "bold"),
            wraplength=560,
        )
        self._action_label.pack(fill="both", expand=True, pady=(8, 16))
        self._confirm_position_button = ttk.Button(
            self._action_frame,
            text="Acknowledge Action",
            command=self._confirm_position_change,
            state="disabled",
        )
        self._confirm_position_button.pack(ipadx=18, ipady=8)

        log_frame = ttk.LabelFrame(
            parent,
            text="Experiment Log",
            padding=8,
        )
        log_frame.pack(fill="x", pady=(12, 0))
        self._experiment_log = tk.Listbox(
            log_frame,
            height=4,
            exportselection=False,
            font=("Segoe UI", 9),
        )
        scrollbar = ttk.Scrollbar(
            log_frame,
            orient="vertical",
            command=self._experiment_log.yview,
        )
        self._experiment_log.configure(yscrollcommand=scrollbar.set)
        self._experiment_log.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self._exit_button = ttk.Button(
            parent,
            text="Exit Recording",
            command=self._confirm_exit,
        )
        self._exit_button.pack(fill="x", pady=(12, 0), ipady=6)

        self._supervisor_frame = ttk.LabelFrame(
            parent,
            text="Supervisor Only",
            padding=10,
        )
        self._supervisor_text_label = ttk.Label(
            self._supervisor_frame,
            text="Only the supervisor should save and exit this session.",
            wraplength=560,
        )
        self._supervisor_text_label.pack(anchor="w", pady=(0, 8))
        self._save_exit_button = tk.Button(
            self._supervisor_frame,
            text="Save and Exit",
            command=self._save_and_exit,
        )
        self._save_exit_button.pack(fill="x", ipady=6)
        self._supervisor_frame.pack_forget()

    def _process_updates(self) -> None:
        self._updates_after_id = None
        while True:
            try:
                update = self._updates.get_nowait()
            except queue.Empty:
                break

            if update[0] == "metrics":
                self._apply_metrics(update[1])
            elif update[0] == "action":
                self._apply_action(update[1])
            elif update[0] == "burden":
                self._append_burden_update(*update[1])
            else:
                self._apply_connection_status(*update[1])

        self._updates_after_id = self.root.after(
            self._poll_interval_ms,
            self._process_updates,
        )

    def _apply_connection_status(
        self,
        ready: bool,
        device_id: str | None,
    ) -> None:
        if ready and (device_id is None or not device_id.strip()):
            raise ValueError("A BLE address is required when CardioBAN is ready")

        self._connection_status_label.configure(
            text="Connected" if ready else "Disconnected",
            foreground="#2e7d32" if ready else "#b71c1c",
        )
        self._device_id_label.configure(
            text=f"BLE address: {device_id}" if device_id else "BLE address: —"
        )

    def _apply_metrics(self, values: Mapping[str, MetricValue]) -> None:
        for name, value in values.items():
            self._values[name].set(_format_metric_value(name, value))

        if "SedentaryBurden" in values:
            try:
                burden = values["SedentaryBurden"]
                above_threshold = (
                    burden is not None
                    and float(burden) >= self.burden_threshold
                )
            except (TypeError, ValueError):
                above_threshold = False
            self._burden_entry.configure(
                foreground="#c62828" if above_threshold else "#202020"
            )

    def _apply_action(self, action: Action) -> None:
        if self._recording_ended:
            return
        if self._current_action is None:
            self._play_prompt_sound()
            self._schedule_prompt_sound()
            self._action_blink_visible = True
            self._schedule_action_blink()
        self._current_action = action
        self._action_label.configure(
            text=ACTION_TEXT[self._current_action],
            foreground="#b71c1c" if self._action_blink_visible else "#202020",
        )
        self._confirm_position_button.configure(state="normal")

    def _confirm_position_change(self) -> None:
        action = self._current_action
        if action is None or self._recording_ended:
            return

        self._cancel_prompt_sound()
        self._cancel_action_blink()
        elapsed_seconds = time.monotonic() - self._start_monotonic
        confirmed_at = datetime.now().astimezone().isoformat(
            sep=" ",
            timespec="seconds",
        )
        self._append_log(
            f"{action} at {elapsed_seconds:.1f} Seconds from Start"
        )

        self._current_action = None
        self._action_label.configure(
            text=IDLE_ACTION_TEXT,
            foreground="#202020",
        )
        self._confirm_position_button.configure(state="disabled")
        if self._on_action_confirmed is not None:
            self._on_action_confirmed(
                action,
                elapsed_seconds,
                confirmed_at,
            )

    def _append_log(self, entry: str) -> None:
        self._experiment_log.insert(tk.END, entry)
        self._experiment_log.see(tk.END)

    def _append_burden_update(
        self,
        elapsed_seconds: float,
        old_value: float,
        new_value: float,
    ) -> None:
        delta = new_value - old_value
        self._append_log(
            f"Sedentary Burden at {elapsed_seconds:.1f}s: "
            f"{old_value:.2f} -> {new_value:.2f} MET-min "
            f"(delta {delta:+.2f})"
        )

    def _confirm_exit(self) -> None:
        if not messagebox.askyesno(
            "Exit Recording",
            "Are you sure you want to stop the recording?",
            parent=self.root,
        ):
            return
        self._end_recording()

    def _play_prompt_sound(self) -> None:
        try:
            winsound = import_module("winsound")
        except ImportError:
            self.root.bell()
        else:
            winsound.MessageBeep(winsound.MB_ICONASTERISK)

    def _schedule_prompt_sound(self) -> None:
        self._prompt_sound_after_id = self.root.after(
            PROMPT_SOUND_INTERVAL_MS,
            self._repeat_prompt_sound,
        )

    def _repeat_prompt_sound(self) -> None:
        self._prompt_sound_after_id = None
        if self._current_action is None or self._recording_ended:
            return
        self._play_prompt_sound()
        self._schedule_prompt_sound()

    def _cancel_prompt_sound(self) -> None:
        after_id = self._prompt_sound_after_id
        self._prompt_sound_after_id = None
        if after_id is not None:
            self.root.after_cancel(after_id)

    def _schedule_action_blink(self) -> None:
        self._action_blink_after_id = self.root.after(
            ACTION_BLINK_INTERVAL_MS,
            self._blink_action_text,
        )

    def _blink_action_text(self) -> None:
        self._action_blink_after_id = None
        if self._current_action is None or self._recording_ended:
            return
        self._action_blink_visible = not self._action_blink_visible
        self._action_label.configure(
            foreground="#b71c1c" if self._action_blink_visible else "#202020"
        )
        self._schedule_action_blink()

    def _cancel_action_blink(self) -> None:
        after_id = self._action_blink_after_id
        self._action_blink_after_id = None
        if after_id is not None:
            self.root.after_cancel(after_id)
        self._action_blink_visible = True

    def _end_recording(self) -> None:
        if self._recording_ended:
            return

        self._cancel_prompt_sound()
        self._cancel_action_blink()
        end_time = datetime.now().astimezone().isoformat(
            sep=" ",
            timespec="seconds",
        )
        self._append_log(f"End time: {end_time}")
        if self._on_end_time is not None:
            self._on_end_time(end_time)

        self._recording_ended = True
        self._current_action = None
        self._action_label.configure(
            text=IDLE_ACTION_TEXT,
            foreground="#202020",
        )
        self._confirm_position_button.configure(state="disabled")
        self._exit_button.configure(
            text="Recording Stopped",
            state="disabled",
        )
        self._supervisor_text_label.configure(foreground="#8B0000")
        self._save_exit_button.configure(
            background="#8B0000",
            foreground="#FFFFFF",
            activebackground="#6B0000",
            activeforeground="#FFFFFF",
        )
        self._supervisor_frame.pack(fill="x", pady=(12, 0))
        self.root.protocol("WM_DELETE_WINDOW", self._prevent_close_before_save)
        if self._on_recording_stopped is not None:
            self._on_recording_stopped()
        messagebox.showinfo(
            "Contact the Supervisor",
            "Please reach out to the supervisor. Only the supervisor should save and exit this session.",
            parent=self.root,
        )

    def _prevent_close_before_save(self) -> None:
        messagebox.showinfo(
            "Supervisor Only",
            "Please use the supervisor-only Save and Exit option to finish.",
            parent=self.root,
        )

    def _save_and_exit(self) -> None:
        if self._on_save_and_exit is None:
            messagebox.showerror(
                "Save Failed",
                "No experiment-data save handler is configured.",
                parent=self.root,
            )
            return
        try:
            self._on_save_and_exit()
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            messagebox.showerror(
                "Save Failed",
                f"Could not save experiment data:\n{error}",
                parent=self.root,
            )
            return
        self.close()