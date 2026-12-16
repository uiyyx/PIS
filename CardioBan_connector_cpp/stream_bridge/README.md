# CardioBAN BLE stream bridge

This x64 C++ console program is the first hardware-facing stage of the data
pipeline:

1. Discover CardioBAN BLE devices with the PLUX Windows SDK.
2. Select a discovered device and connect with its scanner-provided BLE address.
3. Find a characterized ECG sensor/channel and start acquisition.
4. Enable the SDK's built-in Lab Streaming Layer (LSL) output.
5. Keep acquisition running until Enter is pressed, then stop and disconnect.

The bridge publishes the SDK's numeric biosignal stream. The Python application
starts the bridge only after the user enters a BLE address, passes that exact
address as the bridge selector, and accepts only the LSL stream that advertises
the same address. Python derives one-second BPM estimates from raw ECG and
updates live MET and sedentary burden.

## Build on x64 Windows

Install Visual Studio 2026 or Build Tools with the **Desktop development with
C++** workload, MSVC toolset **v145**, and a Windows SDK. Open a Developer
PowerShell for Visual Studio in the repository root and build:

```powershell
msbuild .\CardioBan_connector_cpp\stream_bridge\CardioBanStreamBridge.vcxproj /m /p:Configuration=Release /p:Platform=x64
```

By default, the project uses the ignored local x64 Release package in this
directory. To use another compatible package:

```powershell
msbuild .\CardioBan_connector_cpp\stream_bridge\CardioBanStreamBridge.vcxproj /m /p:Configuration=Release /p:Platform=x64 "/p:PluxSdkRoot=C:\path\to\plux-win-sdk-2026.10.16-windows-x64-msvc-md"
```

The build copies the SDK runtime DLLs, including `lsl.dll`, beside the
executable.

## Run

Power on the CardioBAN BLE, enable Bluetooth, and start the application from the
repository root:

```powershell
& '.\.venv\Scripts\python.exe' '.\01_master_thread_handler.py'
```

The address field is pre-filled with `00:80:E1:26:9B:7A` for testing purposes.
It remains editable: replace it with the six colon-separated hexadecimal byte
pairs printed on the target device before confirming if you are testing a
different unit. Confirming starts a targeted scan. The application starts the
bridge with that exact address; it does not select an arbitrary nearby
CardioBAN or ask users to enumerate all devices. The Start button remains
disabled until the matching LSL stream is open and ECG samples are arriving.
Use Exit Recording in the application to stop the reader and bridge.

The bridge can still be run manually with `--list-only` for diagnostics, or
with `--selector VALUE` to connect to a specific scanner-reported address.

To inspect the LSL stream independently of the GUI, run this from a second
PowerShell window while the bridge is acquiring:

```powershell
& '.\.venv\Scripts\python.exe' '.\CardioBan_connector_cpp\stream_bridge\inspect_lsl_stream.py' --seconds 20
```

The probe resolves the `Biosignal` stream, reports its metadata, prints the
first five samples, and estimates the observed sample rate from LSL
timestamps. Install its Python dependency with
`python -m pip install -r requirements.txt`.

The printed BLE address is used as the user-facing device identifier. The
bridge compares it with the address returned by the SDK scanner; the Python
reader also requires that address in the selected LSL stream metadata. Other
visible `Biosignal` streams are ignored, and missing or duplicate matches are
reported as errors. The user reports that this address is printed on every
device's original sticker and should be treated as fixed. Confirm the printed
value matches the scanner result when enrolling a physical device.

## Sedentary-burden calculation

The app updates the HR-derived MET display each second and applies the
sedentary-burden recurrence every 0.5 minutes:

```text
B(t) = max(0, B(t - Δt) + (MET_target - W(t) * MET(t)) * Δt)
B(0) = 0
Δt = 0.5 minutes
W(t) = 1 when sitting; W_stand when standing
```

The position for each interval is selected from the previous burden: stand
when `B(t - Δt) >= θ`, sit when it equals zero, otherwise retain the previous
position. Each interval uses the mean of its valid one-second MET estimates;
if none are valid, burden is held unchanged. Position transitions follow the
formula automatically, while the GUI prompts the participant to follow the
instruction and acknowledge it. The live GUI also shows a seconds countdown
until the next half-minute burden update; it resets when that update occurs.
The GUI separates participant input parameters from live metrics and shows
the current posture weight `W`; displayed heart rate is rounded to a whole BPM.

Developers can tune all model parameters in the `Developer-tunable sedentary
burden model parameters` block at the top of `biofeedback_metrics.py`. Current
defaults are `MET_TARGET = 1.5`, `SITTING_WEIGHT = 1.0`,
`STANDING_WEIGHT = 1.2`, `BURDEN_THRESHOLD = 15.0`, and
`BURDEN_INTERVAL_MINUTES = 0.5`. These are code settings, not participant
inputs; the threshold and standing weight remain pilot values.

## Hardware validation status

Verified on x64 Windows with the CardioBAN BLE named `PLUX20177A`: the SDK
scanner found and connected to it, and exposed one `ECG (mV)` channel at
1000 Hz. The Python LSL inlet resolved the one-channel `Biosignal` stream and
received 15,018 samples over 15 seconds; the bridge reported 30,548 data
frames and zero LSL publication failures during a separate capture.

A pre-electrode app-driven test selected `00:80:E1:26:9B:7A`, opened the
matching stream, and received one-second converter results, but all results
were `None` because the ECG quality filters rejected them. Another earlier
capture produced valid estimates from about 80 to 150 BPM, with substantial
variation. Human-use measurements still need careful comparison against an
independent heart-rate reference; this prototype is not clinically validated.
