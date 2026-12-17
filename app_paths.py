"""Resolve bundled read-only resource paths for source and frozen builds."""

from __future__ import annotations

import sys
from pathlib import Path


def bundled_resource_path(*relative_parts: str) -> Path:
    """Return the path to a bundled read-only file or directory."""
    meipass = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and meipass:
        base_dir = Path(meipass)
    else:
        base_dir = Path(__file__).resolve().parent
    return base_dir.joinpath(*relative_parts)
