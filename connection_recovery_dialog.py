from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk


class ConnectionRecoveryDialog:
    def __init__(
        self,
        parent: tk.Tk,
        *,
        device_id: str | None,
        on_confirm: Callable[[], None],
        on_cancel: Callable[[], None],
        cancel_text: str,
    ) -> None:
        self._device_id = device_id
        self._on_confirm = on_confirm
        self._window = tk.Toplevel(parent)
        self._window.title("BioSignal Connection Lost")
        self._window.resizable(True, True)
        self._window.protocol("WM_DELETE_WINDOW", on_cancel)
        self._window.rowconfigure(0, weight=1)
        self._window.columnconfigure(0, weight=1)
        self._window.maxsize(
            self._window.winfo_screenwidth(),
            self._window.winfo_screenheight(),
        )

        content = ttk.Frame(self._window, padding=48)
        content.grid(row=0, column=0)
        content.columnconfigure(0, weight=1)
        ttk.Label(
            content,
            text=(
                "Check BioSignal device and ensure its connectivity. "
                "The app is attempting to reconnect to the selected BLE "
                "address."
            ),
            wraplength=760,
            justify="left",
            font=("Segoe UI", 16),
        ).grid(row=0, column=0, sticky="w", pady=(0, 20))

        self._status = tk.StringVar()
        self._status_label = ttk.Label(
            content,
            textvariable=self._status,
            wraplength=760,
            justify="left",
            font=("Segoe UI", 14, "bold"),
        )
        self._status_label.grid(row=1, column=0, sticky="w", pady=(0, 28))

        buttons = ttk.Frame(content)
        buttons.grid(row=2, column=0, sticky="ew")
        buttons.columnconfigure(0, weight=1)
        buttons.columnconfigure(1, weight=1)
        self._confirm_button = ttk.Button(
            buttons,
            text="Confirm and Continue",
            command=on_confirm,
            state="disabled",
        )
        self._confirm_button.grid(
            row=0, column=0, sticky="ew", padx=(0, 8), ipady=8
        )
        ttk.Button(
            buttons,
            text=cancel_text,
            command=on_cancel,
        ).grid(row=0, column=1, sticky="ew", padx=(8, 0), ipady=8)

        self.update_connection_status(False, device_id)
        self._window.state("zoomed")
        self._window.grab_set()
        self._window.focus_set()

    def update_connection_status(
        self,
        ready: bool,
        device_id: str | None = None,
    ) -> None:
        if device_id is not None:
            self._device_id = device_id
        address = self._device_id or "unknown"
        if ready:
            self._status.set(
                f"Reconnected to BLE address {address}. Confirm to resume."
            )
            self._status_label.configure(foreground="#2e7d32")
            self._confirm_button.configure(state="normal")
        else:
            self._status.set(f"Reconnecting to BLE address {address}...")
            self._status_label.configure(foreground="#9a6700")
            self._confirm_button.configure(state="disabled")

    def destroy(self, *, restore_parent_grab: bool) -> None:
        if self._window.winfo_exists():
            if self._window.grab_current() is not None:
                self._window.grab_release()
            self._window.destroy()
        if restore_parent_grab:
            parent = self._window.master
            if parent.winfo_exists():
                parent.grab_set()
