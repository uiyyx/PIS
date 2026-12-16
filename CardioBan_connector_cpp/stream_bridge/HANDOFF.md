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

## Implemented and verified

- `main.cpp`: console bridge for CardioBAN BLE discovery, exact matching
  against SDK-advertised identifiers, interactive device selection, BLE
  connection, characterized ECG channel selection, acquisition, SDK LSL
  publishing, and orderly stop/disconnect. Built and run on x64 Windows.
- `CardioBanStreamBridge.vcxproj`: Release|x64 Visual Studio project using
  C++20, MSVC toolset v145, the local SDK package, and runtime DLL copying.
- `inspect_lsl_stream.py`: standalone LSL stream probe for hardware
  validation.
- `ecg_to_bpm.py`: bandpass filtering, QRS peak detection, quality checks,
  and one-second mean BPM output from timestamped ECG samples.
- `02_CardioBanBLE_info_stream.py`: LSL ECG reader integrated with the
  converter; the simulated reader remains available as a test fallback.
- `README.md`: build/run instructions and current hardware-validation status.

The project expects the SDK at the sibling path
`CardioBan_connector_cpp/plux-win-sdk-distribution-2026.10.16/plux-win-sdk-2026.10.16-windows-x64-msvc-md`.
The SDK distribution is currently untracked in Git; ensure it is available on
the x64 PC, but do not accidentally commit the large SDK ZIP or extracted
vendor files without deciding that explicitly.

The bridge was verified with the device `PLUX20177A`; it exposed one
`ECG (mV)` channel at 1000 Hz and published LSL data without reported
publication failures. The live BPM estimates varied substantially (about
80-150 BPM), so electrode contact and heart-rate accuracy still require
validation against an independent reference.

## Existing Python structure

- `01_master_thread_handler.py`: coordinates starter GUI, reader events, and
  live controller.
- `02_CardioBanBLE_info_stream.py`: reads raw ECG from the LSL bridge and
  emits one-second BPM events; the dummy reader remains available for tests.
- `03_gui.py`: live Tkinter metrics, position prompts, experiment log, and
  save/exit UI.
- `04_data_processing_and_change_trigger.py`: controller, worker queue, action
  state, and JSON experiment output. Its MET increment/decrement remains a
  placeholder; the ECG-to-BPM integration does not implement MET calculations.
- `05_starter_gui.py`: participant and device input UI. It currently asks for
  `Gender`, age, resting heart rate, participant ID, and a device name. The
  HRmax calculation needs a separate male/female selection for sex at birth;
  the HRrest value is provided exogenously before the experiment.
- `requirements.txt`: declares the Python LSL and ECG-processing dependencies;
  verified in the Windows x64 virtual environment.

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

1. Start the bridge and Python application; the app currently expects the
   bridge to be started separately.
2. Confirm electrode placement/contact and compare live BPM against an
   independent reference. The current detector emits estimates, but the
   observed live range (about 80-150 BPM) is too variable to treat as
   validated.
3. Keep the existing MET/burden, GUI prompt, and 30-second JSON behavior
   separate from the ECG-to-BPM implementation until their requirements and
   calculations are confirmed.

## Transfer state

The bridge, ECG-to-BPM implementation, notebook/data files, and related
integration changes are uncommitted local changes. Review `git status` before
committing: the SDK distribution and participant experiment data are not
intended for source control.
