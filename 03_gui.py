"""Tkinter GUI for live cardioBAN metrics and movement prompts."""

from __future__ import annotations

import math
import math
import queue
import time
import tkinter as tk
from collections.abc import Callable, Mapping
from datetime import datetime
from importlib import import_module
from tkinter import messagebox, ttk
from typing import Literal

from connection_recovery_dialog import ConnectionRecoveryDialog
from gui_branding import create_application_header
from experiment_settings import (
    DEFAULT_EXPERIMENT_LENGTH_MINUTES,
    parse_experiment_length_minutes,
)
from scrollable_frame import ScrollableFrame

Action = Literal["sit", "stand"]
MetricValue = object
GUIUpdate = (
    tuple[Literal["metrics"], dict[str, MetricValue]]
    | tuple[Literal["action"], Action]
    | tuple[Literal["connection"], tuple[bool, str | None]]
    | tuple[Literal["burden"], tuple[float, float, float]]
)
SECONDS_PER_MINUTE = 60.0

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
BURDEN_PROGRESS_RANGE_MULTIPLIER = 1.5
BURDEN_THRESHOLD_MARKER_FRACTION = 2 / 3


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


def _burden_progress_fraction(value: float, threshold: float) -> float:
    if not math.isfinite(threshold) or threshold <= 0:
        raise ValueError("Burden threshold must be a positive finite number.")
    if not math.isfinite(threshold * BURDEN_PROGRESS_RANGE_MULTIPLIER):
        raise ValueError("Burden threshold is too large for the progress scale.")
    if not math.isfinite(value):
        raise ValueError("Sedentary burden must be finite.")
    return min(
        1.0,
        max(
            0.0,
            value / threshold / BURDEN_PROGRESS_RANGE_MULTIPLIER,
        ),
    )


def _minutes_remaining(seconds: float) -> int:
    if not math.isfinite(seconds):
        raise ValueError("Remaining experiment time must be finite.")
    return max(0, math.ceil(max(0.0, seconds) / SECONDS_PER_MINUTE))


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
        experiment_length_minutes: int = DEFAULT_EXPERIMENT_LENGTH_MINUTES,
        connection_ready: bool = False,
        device_id: str | None = None,
        on_action_confirmed: Callable[[Action, float, str], None] | None = None,
        on_start_time: Callable[[str], None] | None = None,
        on_end_time: Callable[[str], None] | None = None,
        on_recording_stopped: Callable[[], None] | None = None,
        on_reconnection_confirmed: Callable[[], bool] | None = None,
        on_save_and_exit: Callable[[], None] | None = None,
        on_close: Callable[[], None] | None = None,
        poll_interval_ms: int = 50,
    ) -> None:
        self.root = root
        self.burden_threshold = float(burden_threshold)
        _burden_progress_fraction(0.0, self.burden_threshold)
        self._burden_progress_value = 0.0
        self.experiment_length_minutes = parse_experiment_length_minutes(
            experiment_length_minutes
        )
        self._on_start_time = on_start_time
        self._on_end_time = on_end_time
        self._on_recording_stopped = on_recording_stopped
        self._on_reconnection_confirmed = on_reconnection_confirmed
        self._on_save_and_exit = on_save_and_exit
        self._on_close = on_close
        self._on_action_confirmed = on_action_confirmed
        self._poll_interval_ms = poll_interval_ms
        self._updates_after_id: str | None = None
        self._time_remaining_after_id: str | None = None
        self._updates: queue.Queue[GUIUpdate] = queue.Queue()
        self._values: dict[str, tk.StringVar] = {}
        self._current_action: Action | None = None
        self._recording_ended = False
        self._connection_ready = connection_ready
        self._device_id = device_id
        self._awaiting_reconnect_confirmation = False
        self._connection_dialog_pending = False
        self._connection_dialog_after_id: str | None = None
        self._connection_dialog: ConnectionRecoveryDialog | None = None
        self._prompt_sound_after_id: str | None = None
        self._action_blink_after_id: str | None = None
        self._action_blink_visible = True
        self._start_timestamp = datetime.now().astimezone()
        self._start_time = self._start_timestamp.isoformat(
            sep=" ",
            timespec="seconds",
        )
        self._start_monotonic = time.monotonic()
        self._experiment_deadline = (
            self._start_monotonic
            + self.experiment_length_minutes * SECONDS_PER_MINUTE
        )

        self.root.title("Experiment | CardioBAN - IISM | KIT Karlsruhe")
        self._scrollable = ScrollableFrame(self.root, padding=12)
        self._scrollable.pack(fill="both", expand=True)
        self._container = self._scrollable.content
        self._header_frame, self._logo_image = create_application_header(
            self.root,
            self._container,
            "Experiment",
        )
        self._header_frame.pack(anchor="w", pady=(0, 8))
        self._build_widgets()
        self._append_log(f"Start time: {self._start_time}")
        if self._on_start_time is not None:
            self._on_start_time(self._start_time)

        self._apply_connection_status(connection_ready, device_id)
        if initial_values:
            self._apply_metrics(initial_values)
        self._process_updates()
        self._scrollable.fit_content_to_screen(minimum_width=700)
        self.root.protocol("WM_DELETE_WINDOW", self._confirm_exit)
        self.root.resizable(True, True)
        self.root.state("zoomed")
        self._update_time_remaining()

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
        self._destroy_connection_dialog(restore_parent_grab=False)
        self._cancel_prompt_sound()
        self._cancel_action_blink()
        self._cancel_experiment_timer()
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
                burden_row: ttk.Frame | None = None
                if name == "SedentaryBurden":
                    burden_row = ttk.Frame(values_frame)
                    burden_row.grid(
                        row=row,
                        column=1,
                        sticky="ew",
                        pady=5,
                    )
                    burden_row.columnconfigure(1, weight=1)
                entry = ttk.Entry(
                    (
                        burden_row
                        if burden_row is not None
                        else values_frame
                    ),
                    textvariable=value,
                    state="readonly",
                    font=("Segoe UI", 12),
                    width=12 if burden_row is not None else 24,
                )
                if burden_row is None:
                    entry.grid(row=row, column=1, sticky="ew", pady=5)
                else:
                    entry.grid(row=0, column=0, sticky="w")
                    self._burden_entry = entry
                    style = ttk.Style(self.root)
                    canvas_background = style.lookup(
                        "TFrame",
                        "background",
                    )
                    self._burden_progress_canvas = tk.Canvas(
                        burden_row,
                        height=36,
                        width=220,
                        background=canvas_background or "#f0f0f0",
                        highlightthickness=0,
                        borderwidth=0,
                        takefocus=False,
                    )
                    self._burden_progress_canvas.grid(
                        row=0,
                        column=1,
                        sticky="ew",
                        padx=(10, 0),
                    )
                    self._burden_progress_canvas.bind(
                        "<Configure>",
                        self._draw_burden_progress,
                    )
                    self._draw_burden_progress()

        self._action_frame = ttk.LabelFrame(
            parent,
            text="Activity Prompt",
            padding=12,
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
            text="Confirm Action",
            command=self._confirm_position_change,
            state="disabled",
        )
        self._confirm_position_button.pack(ipadx=18, ipady=8)

        log_frame = ttk.LabelFrame(
            parent,
            text="Experiment Log",
            padding=6,
        )
        log_frame.pack(fill="x", pady=(8, 0))
        self._experiment_log = tk.Listbox(
            log_frame,
            height=3,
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
        exit_controls = ttk.Frame(parent)
        exit_controls.pack(fill="x", pady=(8, 0))
        time_remaining_frame = ttk.Frame(exit_controls)
        time_remaining_frame.pack(side="right", padx=(12, 0))
        ttk.Label(
            time_remaining_frame,
            text="Time Left (min):",
        ).pack(side="left", padx=(0, 8))
        self._time_remaining_value = tk.StringVar(
            value=str(self.experiment_length_minutes)
        )
        ttk.Entry(
            time_remaining_frame,
            textvariable=self._time_remaining_value,
            state="readonly",
            width=6,
            justify="center",
        ).pack(side="left")
        self._exit_button = ttk.Button(
            exit_controls,
            text="Exit Recording",
            command=self._confirm_exit,
        )
        self._exit_button.pack(
            side="left",
            fill="x",
            expand=True,
            ipady=6,
        )

        self._supervisor_frame = ttk.LabelFrame(
            parent,
            text="Supervisor Only",
            padding=10,
        )
        self._supervisor_text_label = ttk.Label(
            self._supervisor_frame,
            text="The experiment has finished. Only the supervisor should save and exit this session.",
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

        was_ready = self._connection_ready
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
            if was_ready:
                self._awaiting_reconnect_confirmation = True
                self._schedule_connection_dialog()
            if self._connection_dialog is not None:
                self._connection_dialog.update_connection_status(
                    False,
                    self._device_id,
                )
            return

        if (
            self._awaiting_reconnect_confirmation
            and self._connection_dialog is not None
        ):
            self._connection_dialog.update_connection_status(
                True,
                self._device_id,
            )

    def _schedule_connection_dialog(self) -> None:
        if (
            self._connection_dialog_pending
            or self._connection_dialog is not None
            or self._recording_ended
        ):
            return
        self._connection_dialog_pending = True
        self._connection_dialog_after_id = self.root.after_idle(
            self._show_connection_dialog
        )

    def _show_connection_dialog(self) -> None:
        self._connection_dialog_pending = False
        self._connection_dialog_after_id = None
        if (
            self._recording_ended
            or not self._awaiting_reconnect_confirmation
            or self._connection_dialog is not None
        ):
            return
        self._connection_dialog = ConnectionRecoveryDialog(
            self.root,
            device_id=self._device_id,
            on_confirm=self._confirm_reconnection,
            on_cancel=self._stop_recording_from_connection_dialog,
            cancel_text="Stop Recording",
        )
        self._connection_dialog.update_connection_status(
            self._connection_ready,
            self._device_id,
        )

    def _confirm_reconnection(self) -> None:
        if (
            self._recording_ended
            or not self._connection_ready
            or not self._awaiting_reconnect_confirmation
        ):
            return
        if (
            self._on_reconnection_confirmed is not None
            and not self._on_reconnection_confirmed()
        ):
            self._connection_ready = False
            self._connection_status_label.configure(
                text="Disconnected",
                foreground="#b71c1c",
            )
            if self._connection_dialog is not None:
                self._connection_dialog.update_connection_status(
                    False,
                    self._device_id,
                )
            return

        self._awaiting_reconnect_confirmation = False
        self._destroy_connection_dialog(restore_parent_grab=True)

    def _stop_recording_from_connection_dialog(self) -> None:
        self._destroy_connection_dialog(restore_parent_grab=True)
        self._end_recording()

    def _destroy_connection_dialog(self, *, restore_parent_grab: bool) -> None:
        after_id = self._connection_dialog_after_id
        self._connection_dialog_after_id = None
        self._connection_dialog_pending = False
        if after_id is not None:
            self.root.after_cancel(after_id)
        dialog = self._connection_dialog
        self._connection_dialog = None
        if dialog is not None:
            dialog.destroy(restore_parent_grab=restore_parent_grab)

    def _apply_metrics(self, values: Mapping[str, MetricValue]) -> None:
        for name, value in values.items():
            self._values[name].set(_format_metric_value(name, value))

        if "SedentaryBurden" in values:
            raw_burden = values["SedentaryBurden"]
            above_threshold = False
            if raw_burden is not None:
                try:
                    burden = float(raw_burden)
                except (TypeError, ValueError) as error:
                    raise ValueError(
                        "Sedentary burden must be numeric."
                    ) from error
                _burden_progress_fraction(burden, self.burden_threshold)
                self._burden_progress_value = burden
                self._draw_burden_progress()
                above_threshold = burden >= self.burden_threshold
            self._burden_entry.configure(
                foreground=(
                    "#c62828"
                    if above_threshold
                    else "#202020"
                )
            )

    def _draw_burden_progress(self, _event: tk.Event | None = None) -> None:
        canvas = self._burden_progress_canvas
        canvas.delete("all")
        width = canvas.winfo_width()
        if width <= 20:
            return

        left = 5
        right = width - 5
        track_top = 3
        track_bottom = 16
        track_width = right - left
        threshold_x = (
            left + track_width * BURDEN_THRESHOLD_MARKER_FRACTION
        )
        fill_x = left + track_width * _burden_progress_fraction(
            self._burden_progress_value,
            self.burden_threshold,
        )
        canvas.create_rectangle(
            left,
            track_top,
            right,
            track_bottom,
            fill="#e1e5eb",
            outline="",
            tags=("track",),
        )
        if fill_x > left:
            canvas.create_rectangle(
                left,
                track_top,
                fill_x,
                track_bottom,
                fill=(
                    "#c62828"
                    if self._burden_progress_value >= self.burden_threshold
                    else "#388e3c"
                ),
                outline="",
                tags=("progress",),
            )
        canvas.create_line(
            threshold_x,
            track_top - 2,
            threshold_x,
            track_bottom + 2,
            fill="#202020",
            width=2,
            tags=("threshold-marker",),
        )
        canvas.create_text(
            left,
            28,
            text="0",
            anchor="w",
            font=("Segoe UI", 8),
            fill="#404040",
        )
        canvas.create_text(
            threshold_x,
            28,
            text=f"Threshold {self.burden_threshold:g}",
            anchor="center",
            font=("Segoe UI", 8),
            fill="#202020",
            tags=("threshold-label",),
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

    def _update_time_remaining(self) -> None:
        self._time_remaining_after_id = None
        if self._recording_ended:
            return

        remaining_seconds = self._experiment_deadline - time.monotonic()
        minutes_remaining = _minutes_remaining(remaining_seconds)
        self._time_remaining_value.set(str(minutes_remaining))
        if remaining_seconds <= 0:
            self._end_recording()
            return

        seconds_until_next_minute = (
            remaining_seconds - (minutes_remaining - 1) * SECONDS_PER_MINUTE
        )
        delay_ms = max(1, math.ceil(seconds_until_next_minute * 1000))
        self._time_remaining_after_id = self.root.after(
            delay_ms,
            self._update_time_remaining,
        )

    def _cancel_experiment_timer(self) -> None:
        after_id = self._time_remaining_after_id
        self._time_remaining_after_id = None
        if after_id is not None:
            self.root.after_cancel(after_id)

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

        self._awaiting_reconnect_confirmation = False
        self._destroy_connection_dialog(restore_parent_grab=False)
        self._time_remaining_value.set(
            str(
                _minutes_remaining(
                    self._experiment_deadline - time.monotonic()
                )
            )
        )
        self._cancel_experiment_timer()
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
            "End of experiment. Contact the Supervisor",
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