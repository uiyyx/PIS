"""Shared logo and header for the CardioBAN application windows."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from app_paths import bundled_resource_path


def create_application_header(
    root: tk.Tk,
    parent: ttk.Frame,
    title: str,
) -> tuple[ttk.Frame, tk.PhotoImage]:
    """Create the shared IISM logo header and set the application icon."""
    ttk.Style(root).configure(
        "TLabelframe.Label",
        font=("Segoe UI", 10, "bold"),
    )
    logo_path = bundled_resource_path("assets", "iism_logo.png")
    original_logo = tk.PhotoImage(master=root, file=str(logo_path)).subsample(
        6, 6
    )
    scaled_logo = original_logo.zoom(4, 4).subsample(5, 5)
    logo_width = round(original_logo.width() * 0.8)
    logo_height = round(original_logo.height() * 0.8)
    # Tk only scales by integer factors; crop the 4:5 approximation to 80%.
    logo = scaled_logo.copy(
        from_coords=(0, 0, logo_width, logo_height)
    )
    root.iconphoto(True, logo)

    header = ttk.Frame(parent)
    ttk.Label(header, image=logo).pack(side="left", padx=(0, 16))
    title_frame = ttk.Frame(header)
    title_frame.pack(side="left", fill="y")
    ttk.Label(
        title_frame,
        text=title,
        font=("Segoe UI", 20, "bold"),
    ).pack(anchor="w", pady=(12, 4))
    ttk.Label(
        title_frame,
        text="Institute for Information Systems (IISM) | KIT Karlsruhe",
        font=("Segoe UI", 10),
    ).pack(anchor="w")
    return header, logo
