# CardioBAN BLE stream bridge

This x64 C++ console program is the first hardware-facing stage of the data
pipeline:

1. Discover CardioBAN BLE devices with the PLUX Windows SDK.
2. Select a discovered device and connect with its scanner-provided BLE address.
3. Find a characterized ECG sensor/channel and start acquisition.
4. Enable the SDK's built-in Lab Streaming Layer (LSL) output.
5. Keep acquisition running until Enter is pressed, then stop and disconnect.

The bridge publishes the SDK's numeric biosignal stream. It does not calculate
BPM, MET, or sedentary burden; Python will consume the raw LSL signal and do
that in a later integration step.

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
found. Start an LSL inlet in the Python application while the bridge is
running; press Enter in the bridge console to stop it.

An exact `--selector VALUE` can match the advertised name, address, BLE serial,
or BLE label shown as hex. The human-written sticker number is not guaranteed
to be present in BLE advertisement metadata. If it is not, use the displayed
device list for the initial hardware test; add a persistent sticker-to-device
mapping only after confirming which SDK identifier is stable on the actual
hardware.

## Hardware validation still required

- Confirm this exact CardioBAN BLE is classified as `kCardioBan` over BLE by
  the SDK scanner.
- Confirm the SDK exposes a characterized ECG sensor and the selected channel
  is the intended raw ECG signal, with the expected unit and sample rate.
- Confirm that the SDK-generated LSL stream resolves from the Python process
  and that incoming sample values and timestamps are usable.
- The project has not yet been compiled or run against hardware.
