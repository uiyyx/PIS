# PIS repository context

Snapshot written 2026-12-16. This file is a handoff for another coding agent.
It describes the current working tree and observed behavior; verify relevant
details against source before making changes.

## Project purpose

PIS is a Windows x64 Python/Tkinter biofeedback prototype. Its current hardware
path is a CardioBAN BLE ECG sensor, a PLUX Windows SDK C++ bridge, Lab Streaming
Layer (LSL), and a Python reader. Python derives one-second BPM estimates from
the raw ECG, calculates HR-based MET and sedentary burden, and updates the live
GUI. The app starts the bridge only after the user enters the requested
device's printed BLE address.

The root `README.md` contains only the project title. The more useful hardware
instructions and current measurements are in
`CardioBan_connector_cpp/stream_bridge/README.md`. That folder also contains
`HANDOFF.md`; both documents are updated to describe the current integration,
but source remains authoritative.

## Current data path

1. `01_master_thread_handler.py` opens the starter GUI. After the user enters
   the BLE address and confirms, it starts the reader worker; after the user
   presses Start, it replaces the starter GUI with the live controller/GUI.
2. `02_CardioBanBLE_info_stream.py` starts the bridge with `--selector` set to
   the requested address. It matches LSL streams by the same exact address in
   stream name/source metadata, ignores other `Biosignal` streams, requires one
   matching stream and one channel, and opens an inlet.
3. The bridge scans/connects only to the selector's device, chooses its
   characterized ECG channel, and publishes it as an LSL `Biosignal` stream.
   The reader reports ready after it receives samples from that stream.
4. `ecg_to_bpm.py` produces a one-second BPM result or `None` when the ECG
   quality checks fail. Every completed second, including invalid results, is
   forwarded as a sensor event.
5. `04_data_processing_and_change_trigger.py` calculates MET for valid BPM,
   updates sedentary burden at 30-second intervals, and records a 30-second
   metric time series. `03_gui.py` groups participant inputs separately from
   live heart rate, MET, current W, burden, and a seconds-to-next-update
   countdown; it also displays prompts and experiment status.

### Launch sequence

From the repository root in PowerShell, start the Python app:

```powershell
& '.\.venv\Scripts\python.exe' '.\01_master_thread_handler.py'
```

The starter GUI pre-fills `00:80:E1:26:9B:7A` for testing purposes; the field
remains editable. Replace it with the BLE address printed on another target
device as six hexadecimal byte pairs. The user confirms each original device
sticker has this code and asks us to treat it as fixed. The app normalizes
input to uppercase colon notation, starts the bridge with the exact address
selector, and requires the same address in the LSL stream metadata. No other
devices need to be pre-enumerated. The `--list-only` bridge argument remains
available for diagnostics. Exit Recording in the app stops the reader and
bridge.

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

The LSL reader forwards `None` for each output second without a valid BPM.
The controller clears the displayed heart rate and MET for that second and
holds the current burden unchanged; it does not accumulate burden from invalid
data. The reader reports a stream-stall error when no ECG samples arrive for
more than five seconds.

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
- The `.vcxproj` default `PluxSdkRoot` now points to the local ignored package
  inside `stream_bridge`; the documented build command can use that default.
- The x64 Release bridge was rebuilt successfully with the installed Visual
  Studio Build Tools MSBuild and the default SDK path.
- The scanner and bridge connected to `PLUX20177A`, reported BLE address
  `00:80:E1:26:9B:7A` (matching the user's sticker-code example after
  correcting the separator), and exposed one `ECG (mV)` channel at 1000 Hz.
  A Python LSL capture resolved a one-channel
  1000 Hz `Biosignal` stream and received 15,018 samples in 15 seconds. In a
  separate capture the bridge reported 30,548 data frames and zero LSL
  publication failures.
- During the live capture the converter emitted 9 valid BPM windows out of 14,
  ranging approximately from 79.8 to 150.1 BPM. Signal/contact quality and
  physiological accuracy were not established. Confirm electrode placement
  and compare against an independent heart-rate reference before relying on
  the estimates. This is not a clinically validated system.
- A pre-electrode app-driven integration test launched the bridge with the
  requested address, matched the exact LSL stream, received samples, and shut
  down the bridge cleanly. The converter emitted 20 invalid (`None`) windows
  because no usable ECG was present without electrode contact.

The bridge's LSL stream is the actual source for the Python reader. A CardioBAN
being discoverable or the inlet opening only proves connection/stream
availability; it does not prove that BPM values are accurate. Use the fixed
sticker BLE address as the device-selection key under the current user
assumption: match it exactly against the SDK scan result and the selected
stream rather than selecting whichever `Biosignal` stream happens to be
available.

## Application state and unfinished behavior

### Starter UI

`05_starter_gui.py` groups participant ID, gender at birth (Female/Male), and
age under `Participant Info`; the selected gender at birth also determines the
HRmax equation. The supervisor selects whether HRrest is entered by the
participant or measured before the experiment. Connection controls and
experiment start are grouped under `Connection and Experiment Start`. At the
bottom,
`Set up - only for supervisor` exposes W Stand, W Sit, W Target, Threshold,
Experiment Length (minutes), and Rest HR Retrieval (minutes), initially
prefilled from the model defaults, 60 minutes, and 15 minutes respectively.
Edited values apply only to the current session and are saved with the
experiment; the module-level burden defaults stay unchanged.
Threshold is the burden level that triggers a stand-up request.
The header reads `Experiment Set-up`; the window title
identifies the app and the supplied IISM logo at `assets/iism_logo.png` is also
used as its icon. The BLE address field is
pre-filled with `00:80:E1:26:9B:7A` for testing purposes and remains editable.

### MET and activity feedback

`biofeedback_metrics.py` implements:

- `HRmax = 206 - 0.88 * age` for female at birth and
  `HRmax = 208 - 0.7 * age` for male at birth.
- `MET = clamp(1 + 9 * (HR - HRrest) / (HRmax - HRrest), 1, 12)`.
- Every 0.5 minutes, use the mean of valid one-second MET values to apply
  `B(t) = max(0, B(t-Δt) + (MET_target - W(t) * MET(t)) * Δt)`, with
  `B(0) = 0` and `Δt = 0.5 min`. If the interval has no valid MET values, the
  burden is unchanged.
- The position recommendation follows the slide's recurrence using the
  newly calculated burden: stand when `B(t) >= θ`, sit when `B(t) == 0`,
  otherwise keep the prior position. The model proposes the matching action
  during that same 30-second update and changes the current position and W
  only after the participant confirms it.
- Developer-only defaults are grouped at the top of `biofeedback_metrics.py`:
  `MET_TARGET = 1.5`, `SITTING_WEIGHT = 1.0`, `STANDING_WEIGHT = 1.2`,
  `BURDEN_THRESHOLD = 15.0`, and `BURDEN_INTERVAL_MINUTES = 0.5`. The starter
  GUI exposes per-session overrides for W Stand, W Sit, W Target, and Threshold
  in the supervisor-only section; these do not modify the source defaults.

In measured mode, the resting phase instructs the participant to sit back
comfortably, relax, stay quiet, and move as little as possible. It lasts at
least 15 minutes: the estimator excludes the first 10 minutes, then takes the
median of valid one-second BPM readings in the final five minutes. At least
70% of that measurement window must contain valid readings; otherwise the
phase must be repeated and experiment start remains disabled. The measured
HRrest, source, retrieval duration, and valid-sample coverage are saved with
the participant data. The 10-minute rest requirement follows
MedlinePlus guidance (https://medlineplus.gov/ency/article/003399.htm); the
five-minute median window and 70% coverage gate are implementation choices,
not clinically validated measurements. The ECG-to-BPM converter may hold the
last valid estimate for up to two seconds and does not expose a flag
distinguishing held values from newly detected BPM values.
The resting-HR window opens maximized with standard window controls, so it
can be restored, resized, or minimized during the phase. It displays the
CardioBAN connection state and keeps the selected BLE address visible while
disconnected. A persistent full-screen dialog shows that reconnection to this
address is being attempted and keeps `Confirm and Continue` disabled until
connection is restored. The status text turns green when the device reconnects.
The participant confirms in that dialog before the timer and recording resume;
paused time and samples received before confirmation are excluded. The dialog
also allows canceling the resting phase.

`05_starter_gui.py` validates entered or measured HRrest as below the
calculated HRmax. `03_gui.py` groups gender at birth, age, and resting heart
rate under `Participant Input Parameters`. Its live block shows rounded
integer BPM, MET, current posture weight `W`, sedentary burden, and a countdown
that resets after each half-minute burden calculation. A `None` BPM clears HR
and MET without changing the current burden for an interval with no valid MET
values. The heart-rate-to-MET estimate and sedentary-burden parameters are not
clinically validated.
Both application windows use the same IISM logo/header styling and scroll
vertically when their contents exceed the available screen space. GUI 03's
header reads `Experiment`; it groups connection status and BLE address under
`Bio-Signal Connection`. Its experiment log records each 30-second burden
calculation with valid MET data, including the previous value, new value, and
signed delta. The live burden value also has a progress indicator scaled to
1.5 times the configured threshold, with the threshold marker at two-thirds
of the bar. GUI 03 displays the minutes remaining beside Exit Recording and
automatically stops when the configured duration elapses. If the BioSignal
connection is lost during the experiment, GUI 03 shows the same full-screen
recovery dialog and reconnects to the selected BLE address. Sensor samples are
held until the participant confirms reconnection; the success status turns
green, and the dialog also offers Stop Recording. After stopping, only the
supervisor-only Save and Exit button can close the window.

The JSON save path is `ExpData/ExpData_<participant>_<date>.json` (with a
numeric suffix if needed). In addition to profile, device BLE address,
HRmax/HRrest, start/end times, and acknowledged prompts, the JSON includes a
30-second `time_series` with elapsed time, latest BPM, MET, burden, and model
position. The top-level `latest_position` records the most recently confirmed
posture. Raw ECG is not saved. The app launches and stops the bridge process
for the selected address.

## Tests and verification

Tests are in `tests/`:

- `test_ecg_to_bpm.py`: synthetic BPM, inverted polarity, one-second averaging,
  noise/silence rejection, and invalid timestamps.
- `test_cardioban_device.py`: BLE address normalization and exact LSL metadata
  matching.
- `test_biofeedback_metrics.py`: HRmax/MET formulas, half-minute integration,
  automatic position transitions, and invalid intervals.
- `test_biofeedback_controller.py`: live metric updates, valid 30-second
  burden-log transitions, experiment duration, and time-series recording.
- `test_gui_metric_formatting.py`: whole-number live BPM, compact W display,
  threshold-relative burden progress, and minute-resolution countdown.
- `test_experiment_settings.py`: positive whole-minute duration validation.
- `test_resting_heart_rate.py`: final-window median estimation, invalid-sample
  handling, minimum valid-signal coverage, and pause/resume behavior.
- `test_master_thread_handler.py`: reconnect retry selection and reader
  lifecycle during resting-HR retrieval and live experiments, including
  withholding samples until reconnection is confirmed.

Run it from the repository root:

```powershell
& '.\.venv\Scripts\python.exe' -m unittest discover -s tests -v
```

The latest complete test run passed all 51 tests, including resting-HR
estimation, reconnect scheduling, and metadata persistence. Tk smoke checks
exercise entered and measured HRrest flows, including enabling experiment
start only after a valid estimate and pausing/resuming on a simulated
disconnect. Additional Tk smoke checks verified both reconnect dialogs are
maximized, show the selected address, change the confirmation status to green,
and resume only after confirmation; GUI 03 also withholds samples until then.
Earlier hidden Tk smoke checks verified branding, burden progress, automatic
scrollbar visibility, resizing, mouse-wheel scrolling, and duration-triggered
stop behavior. The bridge x64 Release build also succeeded. No automated
Tkinter end-to-end UI test is present.

## Repository and Git state at snapshot

The latest commit observed was `a93badf v1, seperate gui and information
system`. The implementation and documentation changes listed below are
uncommitted:

- Modified: `01_master_thread_handler.py`, `02_CardioBanBLE_info_stream.py`,
  `03_gui.py`, `04_data_processing_and_change_trigger.py`, `05_starter_gui.py`,
  `CardioBan_connector_cpp/stream_bridge/CardioBanStreamBridge.vcxproj`,
  `CardioBan_connector_cpp/stream_bridge/HANDOFF.md`,
  `CardioBan_connector_cpp/stream_bridge/README.md`, and `REPO_CONTEXT.md`.
- Untracked: `biofeedback_metrics.py`, `cardioban_device.py`,
  `connection_recovery_dialog.py`,
  `tests/test_biofeedback_controller.py`, `tests/test_biofeedback_metrics.py`,
  `tests/test_cardioban_device.py`, `tests/test_master_thread_handler.py`,
  and `tests/test_resting_heart_rate.py`. `ecg_to_bpm.py` and
  `tests/test_ecg_to_bpm.py` are existing tracked project files.
- The `.venv/`, ignored SDK distribution, and bridge `obj/`/`out/` are local or
  generated assets. Do not add the SDK, participant data, or generated binaries
  to source control by accident.

Review `git status --short` before staging or committing.

## Suggested next steps

1. Verify the complete Tkinter workflow manually with the device sticker
   address, including wrong-address retry, exact stream selection, Start,
   missing-quality display, half-minute burden updates, automatic position
   prompts, 30-second JSON record, and clean bridge shutdown.
2. Repeat a live capture after improving electrode contact and compare BPM
   against an independent heart-rate reference. Do not rely on the current
   rejected/variable live estimates.
3. Test with multiple simultaneously available CardioBAN LSL streams to ensure
   the selected BLE address is the only one consumed.
