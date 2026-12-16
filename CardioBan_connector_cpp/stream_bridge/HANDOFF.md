# Handoff: CardioBAN stream integration

## Goal

Build a Windows x64 data path from a CardioBAN BLE to the existing Python
biofeedback app:

1. A C++ process uses the PLUX Windows SDK to scan for and connect to a
   CardioBAN BLE.
2. The SDK publishes the selected ECG acquisition as an LSL numeric stream.
3. Python receives the raw ECG through an LSL inlet, derives BPM, computes
   MET and sedentary burden, updates the live GUI, and stores experiment data.

The user has a CardioBAN BLE and plans to continue on an Intel/AMD PC with
64-bit Windows. Do not target 32-bit Windows: the supplied PLUX package is
x64-only.

## Work prepared in this folder

- `main.cpp`: console prototype for CardioBAN BLE discovery, exact matching
  against SDK-advertised identifiers, interactive device selection, BLE
  connection, characterized ECG channel selection, acquisition, SDK LSL
  publishing, and orderly stop/disconnect.
- `CardioBanStreamBridge.vcxproj`: Release|x64 Visual Studio project using
  C++20, MSVC toolset v145, the local SDK package, and runtime DLL copying.
- `README.md`: build/run instructions and unverified hardware assumptions.

The prototype has **not** been compiled or run against hardware. The current
ARM64 computer has no `cl`, `msbuild`, or other C++ compiler. Build and verify
it on the x64 PC with Visual Studio 2026/Build Tools, the Desktop development
with C++ workload, MSVC v145, and a Windows SDK.

The project expects the SDK at the sibling path
`CardioBan_connector_cpp/plux-win-sdk-distribution-2026.10.16/plux-win-sdk-2026.10.16-windows-x64-msvc-md`.
The SDK distribution is currently untracked in Git; ensure it is available on
the x64 PC, but do not accidentally commit the large SDK ZIP or extracted
vendor files without deciding that explicitly.

## Existing Python structure

- `01_master_thread_handler.py`: coordinates starter GUI, reader events, and
  live controller.
- `02_CardioBanBLE_info_stream.py`: currently a dummy/test reader generating
  simulated heart-rate events. Keep it as a testing fallback for now.
- `03_gui.py`: live Tkinter metrics, position prompts, experiment log, and
  save/exit UI.
- `04_data_processing_and_change_trigger.py`: controller, worker queue, action
  state, and JSON experiment output. Its current MET increment/decrement is a
  placeholder and must be replaced with the real calculations and LSL inlet.
- `05_starter_gui.py`: participant and device input UI. It currently asks for
  `Gender`, age, resting heart rate, participant ID, and a device name. The
  HRmax calculation needs a separate male/female selection for sex at birth;
  the HRrest value is provided exogenously before the experiment.
- `requirements.txt`: currently no third-party packages. Add a compatible
  `pylsl` dependency when implementing the Python LSL inlet; its native
  dependency must match the selected Python interpreter architecture.

## Agreed calculation and recording behavior

- Derive BPM from raw ECG first; do not average raw ECG values as if they were
  BPM.
- Average BPM per second, then compute:
  `MET = clamp(1 + 9 * (HR - HRrest) / (HRmax - HRrest), 1, 12)`.
- `HRmax = 206 - 0.88 * age` for female at birth and
  `HRmax = 208 - 0.7 * age` for male at birth.
- The user supplies HRrest in the starter UI before recording.
- In the executable second notebook cell, defaults are `MET_TARGET = 1.5`,
  `STANDING_WEIGHT = 1.2`, and `THRESHOLD = 15`. The active formula has no
  `RECOVERY_GAIN`:
  - sitting: `(MET_TARGET - MET) * delta_minutes`
  - standing: `(MET_TARGET - MET * STANDING_WEIGHT) * delta_minutes`
  - accumulate burden and clamp it to a minimum of zero.
- For live one-second updates, use `delta_minutes = 1 / 60`. Trigger a stand
  prompt when burden exceeds 15; prompt to sit when burden returns to zero.
  Update the activity state after the user's position confirmation.
- Process the stream continuously, but record participant metrics at 30-second
  intervals. Relevant experiment data fields observed in the supplied
  `continuous_met_estimation.txt` include participant code, age, gender,
  `HRmax_estimated`, `HRrest_estimated`, `time_sec`, `hr_bpm`,
  `MET_estimated`, and `MET_estimated_hrmax_only`.

The notebook plots burden from existing `MET_estimated` data; it is not the MET
estimator. The MET formula above was provided by the user.

## Hardware checks for the x64 PC

1. Build the project and run `CardioBanStreamBridge.exe --list-only` with the
   CardioBAN powered on and Bluetooth enabled.
2. Check whether the SDK identifies it as `kCardioBan` over BLE and whether
   its advertised serial/label corresponds to the human-written sticker. If
   not, keep manual selection for testing and decide how to map sticker IDs.
3. Connect and confirm the SDK exposes a characterized ECG channel. Validate
   channel label, unit, sample rate, and acquisition values against the actual
   sensor before selecting an ECG-to-BPM detector.
4. Resolve the SDK LSL stream from Python, inspect channel count/timestamps and
   capture sample values. The SDK docs report the CardioBAN stream as a
   numeric `Biosignal` stream; they do not prove that this exact BLE model and
   this exact ECG channel work.
5. Implement/test QRS or peak detection from the actual raw ECG, followed by
   the one-second BPM mean, MET, burden, GUI prompts, and 30-second JSON data.
6. Integrate the C++ process and LSL inlet with `01_master_thread_handler.py`;
   retain `02_CardioBanBLE_info_stream.py` as the dummy testing path.

## Transfer state

The bridge source and notebook/data files are uncommitted local changes.
Transfer them to the x64 PC by committing/pushing the intended source files or
copying the working tree. Review `git status` first: the SDK distribution and
participant experiment data are also untracked and should not be included
accidentally.
