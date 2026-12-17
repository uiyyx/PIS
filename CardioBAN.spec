# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building the portable Windows x64 CardioBAN.exe."""

from __future__ import annotations

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).resolve()
BRIDGE_REL = Path("CardioBan_connector_cpp") / "stream_bridge" / "out" / "x64" / "Release"
BRIDGE_DIR = ROOT / BRIDGE_REL

bridge_exe = BRIDGE_DIR / "CardioBanStreamBridge.exe"
if not bridge_exe.is_file():
    raise FileNotFoundError(
        f"Bridge executable not found: {bridge_exe}. Build the x64 Release bridge first."
    )

pylsl_datas, pylsl_binaries, pylsl_hiddenimports = collect_all("pylsl")

datas = [
    (str(ROOT / "assets" / "iism_logo.png"), "assets"),
    *pylsl_datas,
]

binaries = list(pylsl_binaries)
for path in sorted(BRIDGE_DIR.iterdir()):
    if path.is_file() and path.suffix.lower() in {".exe", ".dll"}:
        binaries.append((str(path), str(BRIDGE_REL)))

# Bundle MSVC runtime DLLs needed by CardioBanStreamBridge.exe and plux-win-sdk.dll
# so the portable executable runs on clean Windows 10/11 machines without the VC++ redist.
system32 = Path("C:/Windows/System32")
for runtime_dll in (
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "msvcp140.dll",
    "msvcp140_atomic_wait.dll",
):
    candidate = system32 / runtime_dll
    if candidate.is_file():
        binaries.append((str(candidate), str(BRIDGE_REL)))

hiddenimports = [
    "app_paths",
    "02_CardioBanBLE_info_stream",
    "03_gui",
    "04_data_processing_and_change_trigger",
    "05_starter_gui",
    "winsound",
    *pylsl_hiddenimports,
]

icon_path = ROOT / "build" / "iism_logo.ico"

a = Analysis(
    [str(ROOT / "01_master_thread_handler.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["IPython"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="CardioBAN",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon_path) if icon_path.is_file() else None,
)
