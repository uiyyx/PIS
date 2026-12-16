"""Shared logo and header for the CardioBAN application windows."""

from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import ttk


def create_application_header(
    root: tk.Tk,
    parent: ttk.Frame,
    title: str,
) -> tuple[ttk.Frame, tk.PhotoImage]:
    """Create the shared IISM logo header and set the application icon."""
    logo_path = Path(__file__).resolve().parent / "assets" / "iism_logo.png"
    logo = tk.PhotoImage(master=root, file=str(logo_path)).subsample(6, 6)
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
