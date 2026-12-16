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

## Implemented

- `main.cpp`: console bridge for CardioBAN BLE discovery, exact matching
  against SDK-advertised identifiers, BLE connection, characterized ECG
  channel selection, acquisition, SDK LSL publishing, and orderly
  stop/disconnect. Supports `--selector` for a specific address.
- `CardioBanStreamBridge.vcxproj`: Release|x64 Visual Studio project using
  C++20, MSVC toolset v145, the local SDK package, and runtime DLL copying.
- `inspect_lsl_stream.py`: standalone LSL stream probe for hardware
  validation.
- `ecg_to_bpm.py`: bandpass filtering, QRS peak detection, quality checks,
  and one-second mean BPM output from timestamped ECG samples.
- `cardioban_device.py`: BLE-address validation/normalization and exact LSL
  metadata matching.
- `02_CardioBanBLE_info_stream.py`: starts the bridge with the requested
  address, resolves only the matching one-channel LSL stream, emits
  second-resolution BPM or missing-value events, and stops the bridge when
  the reader exits. A simulated reader remains available for tests.
- `biofeedback_metrics.py`: HRmax/MET formulas and the PPTX-defined
  half-minute sedentary-burden recurrence with automatic position transitions.
- `04_data_processing_and_change_trigger.py`: updates live metrics, handles
  movement acknowledgements, and records a 30-second metric time series.
- `03_gui.py` and `05_starter_gui.py`: show the BLE address, request the
  participant data needed for HRmax, and separate participant inputs from
  live metrics. Live display includes rounded BPM, MET, current `W`, sedentary
  burden, and a countdown to the next half-minute burden update.
- `01_master_thread_handler.py`: wires the address search, reader events, and
  live controller.
- `README.md`: build/run instructions and current hardware-validation status.

The project expects the ignored SDK package inside this directory:
`plux-win-sdk-distribution-2026.10.16/plux-win-sdk-2026.10.16-windows-x64-msvc-md`.
The SDK distribution is not tracked by Git; do not accidentally commit the
vendor package or generated build output.

The scanner found `PLUX20177A` at `00:80:E1:26:9B:7A`; the user confirms each
device carries its BLE code on its original sticker and instructs us to treat
that address as stable. The address selector connected to this device, exposed
one `ECG (mV)` channel at 1000 Hz, and published LSL data without reported
publication failures. A pre-electrode app-driven test selected the exact LSL
address and received ECG, but all converter windows were rejected by
signal-quality filters. An earlier capture yielded variable BPM values
(~80-150 BPM). Human-use measurements still need careful validation against an
independent reference.

## Existing Python structure

- `01_master_thread_handler.py`: coordinates starter GUI, reader events, and
  live controller.
- `02_CardioBanBLE_info_stream.py`: launches the bridge only after the user
  submits an address, passes it as `--selector`, then requires the exact same
  address in the LSL metadata and ignores unrelated streams.
- `03_gui.py`: live Tkinter metrics, position prompts, experiment log, and
  save/exit UI.
- `04_data_processing_and_change_trigger.py`: controller, worker queue, action
-  state, HR-derived MET, sedentary burden, and JSON experiment output.
- `05_starter_gui.py`: participant and device input UI. It asks for the
  sticker BLE address, participant ID, gender, sex at birth (for the HRmax
  equation), age, and resting heart rate.
- `biofeedback_metrics.py`: pure metric functions and burden tracker, tested
  independently of Tkinter.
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
- Apply the PPTX recurrence every `Δt = 0.5 min`:
  `B(t) = max(0, B(t - Δt) + (MET_target - W(t) * MET(t)) * Δt)`,
  `B(0) = 0`, `W(t) = 1` while sitting, and `W(t) = W_stand` while standing.
- For each interval, `MET(t)` is the mean of valid one-second MET estimates. If
  none are valid, leave burden unchanged for that interval.
- Derive the next model position from the previous burden: stand when
  `B(t - Δt) >= θ`, sit when `B(t - Δt) == 0`, and otherwise retain the prior
  position. Position changes are automatic; the GUI prompts the participant to
  follow and acknowledge the action.
- Developer-adjustable defaults are grouped at the top of
  `biofeedback_metrics.py`: `MET_TARGET = 1.5`, `SITTING_WEIGHT = 1.0`,
  `STANDING_WEIGHT = 1.2`, `BURDEN_THRESHOLD = 15.0`, and
  `BURDEN_INTERVAL_MINUTES = 0.5`. The standing weight and threshold are pilot
  values and are not participant-facing settings.
- Process the stream continuously, but record participant metrics at 30-second
  intervals. The JSON includes `HRmax_estimated`, `HRrest_estimated`, and a
  `time_series` containing `time_sec`, `hr_bpm`, `MET_estimated`,
  `sedentary_burden`, and model position. A missing BPM clears live HR and MET;
  if an entire 30-second interval has no valid MET, its burden is unchanged.

The notebook plots burden from existing `MET_estimated` data; it is not the MET
estimator. The MET formula above was provided by the user.

## Run and remaining validation

1. Build the bridge if its ignored `out/` executable is absent, then launch
   `01_master_thread_handler.py`. No manual bridge process is needed.
2. Enter the sticker BLE address. Verify the SDK-reported address shown by the
   bridge matches that sticker on each new hardware model/enrollment.
3. Confirm electrode placement/contact and compare live BPM against an
   independent reference. Recent captures have been rejected as poor quality
   or produced variable heart rates; MET and burden are only meaningful when
   BPM input is valid.
4. Perform an end-to-end GUI test with two simultaneously discoverable
   CardioBANs: the entered address must connect and consume only its own stream.
5. Test the GUI manually for the burden countdown, automatic sit/stand prompt
   timing, half-minute burden updates, 30-second JSON records, and stopping/
   cleaning up the bridge.

## Transfer state

The bridge, ECG/BPM, device-selection, metric, GUI, and documentation changes
are local working-tree changes. Review `git status` before committing: the SDK
distribution, participant experiment data, and generated binaries are not
intended for source control.
