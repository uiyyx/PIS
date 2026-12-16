# PIS repository context

Snapshot written 2026-12-16. This file is a handoff for another coding agent.
It describes the current working tree and observed behavior; verify relevant
details against source before making changes.

## Project purpose

PIS is a Windows x64 Python/Tkinter biofeedback prototype. Its current hardware
path is a CardioBAN BLE ECG sensor, a PLUX Windows SDK C++ bridge, Lab Streaming
Layer (LSL), and a Python reader. Python derives one-second BPM estimates from
the raw ECG and forwards them to the application. The repository also contains
participant-entry and live feedback GUIs, but the live MET logic remains a
placeholder.

The root `README.md` contains only the project title. The more useful hardware
instructions and current measurements are in
`CardioBan_connector_cpp/stream_bridge/README.md`. That folder also contains
`HANDOFF.md`; use this file for the broader current-state overview, but check
the implementation because some calculation details in the handoff are
proposals rather than working code.

## Current data path

1. `CardioBanStreamBridge.exe` scans for the CardioBAN BLE using the PLUX SDK,
   connects to the selected device, selects its characterized ECG channel, and
   publishes the signal as an LSL `Biosignal` stream. The bridge is a separate
   process and is not launched by the Python application.
2. `01_master_thread_handler.py` opens the starter GUI, starts the LSL reader
   thread after device-name confirmation, routes reader events, and creates the
   live controller/GUI after the user starts.
3. `02_CardioBanBLE_info_stream.py` resolves LSL streams of type `Biosignal`,
   requires a unique stream and exactly one channel, reads timestamped samples,
   and feeds them to `ECGToBPMConverter`. It reports a device-found event after
   opening the inlet and sends only non-`None` BPM values as `SensorSample`
   events. A dummy heart-rate reader remains in this module as a fallback, but
   the master currently selects the LSL reader.
4. `ecg_to_bpm.py` performs rolling ECG analysis and produces a result for each
   completed second. The `04_data_processing_and_change_trigger.py` controller
   queues these BPM values and updates the GUI's `LiveHeartRate` metric.
5. `03_gui.py` displays participant values, connection status, live heart rate,
   MET, sit/stand prompts, and an experiment log. It saves the experiment
   record as JSON through the controller.

### Launch sequence

From the repository root in PowerShell, start the bridge and leave its console
open while it acquires:

```powershell
& '.\CardioBan_connector_cpp\stream_bridge\out\x64\Release\CardioBanStreamBridge.exe'
```

In another PowerShell window, start the Python app:

```powershell
& '.\.venv\Scripts\python.exe' '.\01_master_thread_handler.py'
```

The optional `--list-only` bridge argument scans and lists devices without
connecting. The actual device seen during validation was named `PLUX20177A`.
Enter a matching device name in the starter UI. The bridge selects a single
discovered device automatically; with multiple devices it prompts for a
selection. Press Enter in the bridge console to stop acquisition.

`CardioBan_connector_cpp/stream_bridge/inspect_lsl_stream.py` is a standalone
probe for checking stream metadata, samples, and observed rate without opening
the GUI.

## ECG-to-BPM implementation

`ECGToBPMConverter` accepts equally sized, finite, one-dimensional sample and
timestamp sequences. Timestamps must be strictly increasing within and across
chunks. A gap larger than 0.5 seconds resets its rolling state. It uses:

- A second-order Butterworth bandpass from 5 to 20 Hz.
- A six-second rolling analysis window and 0.2-second lookahead.
- Adaptive peak detection from the absolute filtered signal and a robust
  median-absolute-deviation noise estimate.
- A minimum SNR ratio of 6 and rejection when more than 1% of the window's
  samples are within 0.5% of its observed maximum absolute amplitude.
- RR intervals restricted to 30-220 BPM, at least three stable intervals,
  relative median absolute deviation no greater than 0.2, and coefficient of
  variation no greater than 0.25.
- For each output second, the arithmetic mean of BPM values derived from RR
  intervals whose ending beat falls in that second. If there is no new valid
  interval, the prior valid BPM may be held for up to two seconds; otherwise
  the converter returns `None`.

The LSL reader currently drops `None` outputs instead of forwarding an
explicit invalid/missing reading. Consequently the GUI may continue showing
the last value if the signal becomes noisy while LSL samples continue arriving.
The reader only reports a stream-stall error when no samples arrive for more
than five seconds.

The thresholds are prototype signal-quality heuristics, not a medical
validation. Synthetic tests pass, but the detector has not been shown to
produce reliable heart rates from this device under controlled electrode
placement.

## Hardware and runtime facts

Observed on this Windows x64 machine:

- Python virtual environment: `.venv`, Python 3.15.3.
- Installed packages: NumPy 2.5.5, SciPy 1.18.1, and pylsl 1.20.1.
- `requirements.txt` declares Python 3.10+ plus `pylsl>=1.20.1,<2` and
  `scipy>=1.18.1,<2`. Use ordinary pip; this project does not require `uv`.
- The bridge has been built for x64 Release using MSVC v145 and a Windows SDK.
  Its output is under
  `CardioBan_connector_cpp/stream_bridge/out/x64/Release/`.
- The local SDK package is ignored by Git and is present under
  `CardioBan_connector_cpp/stream_bridge/plux-win-sdk-distribution-2026.10.16/`.
  The x64 package directory is
  `plux-win-sdk-2026.10.16-windows-x64-msvc-md/`.
- The current `.vcxproj` default `PluxSdkRoot` points to a distribution
  directory one level above `stream_bridge`, while the package currently on
  disk is inside `stream_bridge`. Before rebuilding, explicitly set
  `/p:PluxSdkRoot=...` to the actual x64 package path, or deliberately correct
  the project default. Do not assume a build from README defaults will find
  this local SDK.
- The scanner and bridge connected to `PLUX20177A` and exposed one
  `ECG (mV)` channel at 1000 Hz. A Python LSL capture resolved a one-channel
  1000 Hz `Biosignal` stream and received 15,018 samples in 15 seconds. In a
  separate capture the bridge reported 30,548 data frames and zero LSL
  publication failures.
- During the live capture the converter emitted 9 valid BPM windows out of 14,
  ranging approximately from 79.8 to 150.1 BPM. Signal/contact quality and
  physiological accuracy were not established. Confirm electrode placement
  and compare against an independent heart-rate reference before relying on
  the estimates. This is not a clinically validated system.

The bridge's LSL stream is the actual source for the Python reader. A CardioBAN
being discoverable or the inlet opening only proves connection/stream
availability; it does not prove that BPM values are accurate.

## Application state and unfinished behavior

### Starter UI

`05_starter_gui.py` asks for participant ID, gender (Male/Female/Diverse),
age, resting heart rate, and device name. It validates non-empty participant
ID, a selected gender, and positive age/resting-heart-rate values. Connection
readiness and device-name comparison are case-insensitive. There is no separate
sex-at-birth field for an HRmax equation.

### MET and activity feedback

`04_data_processing_and_change_trigger.py` currently does **not** calculate
MET from heart rate. Its placeholder increases MET by 5 each second while the
activity state is `sit`, decreases it by 5 while `stand`, and triggers prompts
using a default threshold of 20. The controller starts these updates after
the first received BPM event. These values are not a physiological MET
estimate.

`HANDOFF.md` records possible/project-agreed formulas and alternative values,
including HRmax formulas, a target MET, standing weight, and a threshold of 15.
Those are not wired into the current controller and should not be treated as
implemented requirements without confirming them with the user. The current
GUI gender choices also do not capture all information needed by the noted
sex-specific HRmax formulas.

The current JSON save path is `ExpData/ExpData_<participant>_<date>.json`
(with a numeric suffix if needed). The saved structure includes participant
profile, device name, start/end timestamps, confirmed actions, positions, and
the placeholder `met_value`. It does not currently store the raw ECG or a
per-second HR/MET time series.

The app also expects the C++ bridge to be started manually. There is no
supervisor process to launch/stop the bridge automatically.

## Tests and verification

The focused test file is `tests/test_ecg_to_bpm.py`. It covers:

- Synthetic 72 BPM with noise.
- Inverted ECG polarity.
- Per-second averaging of alternating RR rates (expected mean 110 BPM in the
  tested second).
- Silence and noise not generating a BPM estimate.
- Rejection of non-monotonic timestamps.

Run it from the repository root:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests -v
```

At this snapshot all six tests pass. Pylance reported no diagnostics for the
converter or its tests, and both files passed syntax checks. The C++ bridge
build and hardware checks have been performed previously; no automated
end-to-end GUI test is present.

## Repository and Git state at snapshot

The latest commit observed was `3c20bab Add CardioBAN BLE stream bridge`.
The following work is uncommitted:

- Modified: `.gitignore`, `01_master_thread_handler.py`,
  `02_CardioBanBLE_info_stream.py`,
  `CardioBan_connector_cpp/stream_bridge/HANDOFF.md`,
  `CardioBan_connector_cpp/stream_bridge/README.md`,
  `04_data_processing_and_change_trigger.py`, and `requirements.txt`.
- Untracked: `.vscode/`, the LSL probe, `ecg_to_bpm.py`, and `tests/`.
- Python bytecode under `__pycache__/` is also currently shown as untracked.
- `.venv/`, the SDK distribution, and bridge `obj/`/`out/` are local/generated
  assets; the SDK and build outputs are covered by `.gitignore`. Do not add the
  SDK, participant data, or generated binaries to source control by accident.

Review `git status --short` before staging or committing. In particular,
inspect `.vscode/settings.json` and decide whether it belongs in the
repository, and consider adding Python bytecode patterns to `.gitignore` if
appropriate.

## Suggested next steps

1. Validate electrode contact and repeat a live capture while comparing the
   output to an independent heart-rate reference. Do not tune the detector to
   one unverified live reading.
2. Resolve the SDK path mismatch before expecting a clean rebuild on another
   machine. Keep the SDK itself out of Git unless the user explicitly decides
   otherwise.
3. Confirm the MET/activity requirements with the user, including which HRmax
   method and inputs to use, target/threshold values, and whether missing BPM
   must clear the GUI value. Implement this separately from ECG detection.
4. Decide whether to retain per-second heart-rate/MET records in the JSON file
   and whether the app should manage the bridge process or keep manual startup.
5. Re-run focused tests and an end-to-end hardware check after any changes;
   simulated ECG tests alone do not validate device accuracy.
