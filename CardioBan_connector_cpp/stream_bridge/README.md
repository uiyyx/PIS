# CardioBAN BLE stream bridge

This x64 C++ console program is the first hardware-facing stage of the data
pipeline:

1. Discover CardioBAN BLE devices with the PLUX Windows SDK.
2. Select a discovered device and connect with its scanner-provided BLE address.
3. Find a characterized ECG sensor/channel and start acquisition.
4. Enable the SDK's built-in Lab Streaming Layer (LSL) output.
5. Keep acquisition running until Enter is pressed, then stop and disconnect.

The bridge publishes the SDK's numeric biosignal stream. The Python LSL reader
consumes the one-channel raw ECG and `ecg_to_bpm.py` derives one-second mean
BPM estimates. MET and sedentary-burden calculations remain separate work.

## Build on x64 Windows

Install Visual Studio 2026 or Build Tools with the **Desktop development with
C++** workload, MSVC toolset **v145**, and a Windows SDK. Open a Developer
PowerShell for Visual Studio in the repository root and build:

```powershell
msbuild .\CardioBan_connector_cpp\stream_bridge\CardioBanStreamBridge.vcxproj /m /p:Configuration=Release /p:Platform=x64
```

By default, the project uses the x64 Release package included beside this
directory. To use another compatible package:

```powershell
msbuild .\CardioBan_connector_cpp\stream_bridge\CardioBanStreamBridge.vcxproj /m /p:Configuration=Release /p:Platform=x64 "/p:PluxSdkRoot=C:\path\to\plux-win-sdk-2026.10.16-windows-x64-msvc-md"
```

The build copies the SDK runtime DLLs, including `lsl.dll`, beside the
executable.

## Run

Power on the CardioBAN BLE, enable Bluetooth, and run:

```powershell
.\CardioBan_connector_cpp\stream_bridge\out\x64\Release\CardioBanStreamBridge.exe --list-only
.\CardioBan_connector_cpp\stream_bridge\out\x64\Release\CardioBanStreamBridge.exe
```

The second command scans, prints the detected identifiers, and connects to the
only result or prompts for a selection if multiple CardioBAN BLE devices are
found. Start the Python application or an LSL probe while the bridge is running;
press Enter in the bridge console to stop it.

To inspect the LSL stream independently of the GUI, run this from a second
PowerShell window while the bridge is acquiring:

```powershell
& '.\.venv\Scripts\python.exe' '.\CardioBan_connector_cpp\stream_bridge\inspect_lsl_stream.py' --seconds 20
```

The probe resolves the `Biosignal` stream, reports its metadata, prints the
first five samples, and estimates the observed sample rate from LSL
timestamps. Install its Python dependency with
`python -m pip install -r requirements.txt`.

An exact `--selector VALUE` can match the advertised name, address, BLE serial,
or BLE label shown as hex. The human-written sticker number is not guaranteed
to be present in BLE advertisement metadata. If it is not, use the displayed
device list for the initial hardware test; add a persistent sticker-to-device
mapping only after confirming which SDK identifier is stable on the actual
hardware.

## Hardware validation status

Verified on x64 Windows with the CardioBAN BLE named `PLUX20177A`: the SDK
scanner found and connected to it, and exposed one `ECG (mV)` channel at
1000 Hz. The Python LSL inlet resolved the one-channel `Biosignal` stream and
received 15,018 samples over 15 seconds; the bridge reported 30,548 data
frames and zero LSL publication failures during a separate capture.

The ECG-to-BPM converter produced estimates during the live capture, but they
varied from about 80 to 150 BPM. Signal/contact quality and physiological
accuracy are not yet established. Confirm electrode contact and compare
against an independent heart-rate reference before relying on these values.
This prototype is not clinically validated.
