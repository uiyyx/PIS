"""A vertically scrollable Tk frame that adapts to the available screen."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class ScrollableFrame(ttk.Frame):
    def __init__(
        self,
        master: tk.Misc,
        *,
        padding: int | tuple[int, ...] = 0,
    ) -> None:
        super().__init__(master)
        self._root = self.winfo_toplevel()
        self._refresh_after_id: str | None = None
        self._fit_after_id: str | None = None
        self._mousewheel_remainder = 0
        self._maximum_viewport_height: int | None = None

        style = ttk.Style(self._root)
        self.canvas = tk.Canvas(
            self,
            background=style.lookup("TFrame", "background") or "#f0f0f0",
            borderwidth=0,
            highlightthickness=0,
            yscrollcommand=self._set_scrollbar,
        )
        self.scrollbar = ttk.Scrollbar(
            self,
            orient="vertical",
            command=self.canvas.yview,
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.scrollbar.grid_remove()
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        self.content = ttk.Frame(self.canvas, padding=padding)
        self._content_window = self.canvas.create_window(
            0,
            0,
            anchor="nw",
            window=self.content,
        )
        self.content.bind("<Configure>", self._schedule_refresh, add="+")
        self.canvas.bind("<Configure>", self._on_canvas_configure, add="+")
        self._mousewheel_bind_id = self._root.bind(
            "<MouseWheel>",
            self._on_mousewheel,
            add="+",
        )

    def fit_content_to_screen(self, *, minimum_width: int) -> None:
        """Set a screen-fitting initial viewport while allowing later resizing."""
        screen_width = self._root.winfo_screenwidth()
        screen_height = self._root.winfo_screenheight()
        maximum_width = max(320, screen_width - 40)
        maximum_height = max(200, screen_height - 80)
        self._root.maxsize(maximum_width, maximum_height)
        self._root.minsize(
            min(minimum_width, maximum_width),
            min(400, maximum_height),
        )
        self._maximum_viewport_height = max(120, screen_height - 80)
        if self._fit_after_id is None:
            self._fit_after_id = self.after_idle(self._fit_initial_viewport)

    def destroy(self) -> None:
        if self._refresh_after_id is not None:
            self.after_cancel(self._refresh_after_id)
            self._refresh_after_id = None
        if self._fit_after_id is not None:
            self.after_cancel(self._fit_after_id)
            self._fit_after_id = None
        if self._mousewheel_bind_id is not None:
            self._root.unbind("<MouseWheel>", self._mousewheel_bind_id)
            self._mousewheel_bind_id = None
        super().destroy()

    def _fit_initial_viewport(self) -> None:
        self._fit_after_id = None
        self.update_idletasks()
        content_height = self.content.winfo_reqheight()
        maximum_viewport_height = self._maximum_viewport_height
        if maximum_viewport_height is None:
            return
        self.canvas.configure(
            height=min(content_height, maximum_viewport_height)
        )
        self._schedule_refresh()

    def _on_canvas_configure(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._content_window, width=event.width)
        self._schedule_refresh()

    def _schedule_refresh(self, _event: tk.Event | None = None) -> None:
        if self._refresh_after_id is None:
            self._refresh_after_id = self.after_idle(self._refresh_scroll_region)

    def _refresh_scroll_region(self) -> None:
        self._refresh_after_id = None
        bounds = self.canvas.bbox(self._content_window)
        if bounds is None:
            return
        self.canvas.configure(scrollregion=bounds)
        viewport_height = self.canvas.winfo_height()
        content_height = max(
            self.content.winfo_height(),
            self.content.winfo_reqheight(),
        )
        if viewport_height <= 1:
            return

        if content_height > viewport_height:
            if not self.scrollbar.winfo_manager():
                self.scrollbar.grid()
        elif self.scrollbar.winfo_manager():
            self.scrollbar.grid_remove()
            self.canvas.yview_moveto(0)

    def _set_scrollbar(
        self,
        first: str,
        last: str,
    ) -> None:
        self.scrollbar.set(first, last)

    def _on_mousewheel(self, event: tk.Event) -> str | None:
        widget = self._root.winfo_containing(event.x_root, event.y_root)
        while widget is not None and widget is not self.content:
            widget = widget.master
        if widget is None or not self.scrollbar.winfo_manager():
            return None

        self._mousewheel_remainder += event.delta
        units = int(self._mousewheel_remainder / 120)
        if units:
            self._mousewheel_remainder -= units * 120
            self.canvas.yview_scroll(-units, "units")
        return "break"
