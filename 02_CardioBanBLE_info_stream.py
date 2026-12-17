"""Connection-status event interface for the cardioBAN BLE reader.

The BLE reader should call report_connection_status when connection state
changes. UI consumers subscribe to receive the current state and later updates.
"""

from __future__ import annotations

import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from queue import Queue
from threading import Thread

from pylsl import StreamInlet, resolve_streams

from app_paths import bundled_resource_path
from cardioban_device import normalize_ble_address, stream_matches_ble_address
from ecg_to_bpm import ECGToBPMConverter

ConnectionStatusListener = Callable[[bool, str | None], None]

DUMMY_DEVICE_SEARCH_DELAY_SECONDS = 1.0
SAMPLE_INTERVAL_SECONDS = 1.0
LSL_STREAM_TYPE = "Biosignal"
LSL_DISCOVERY_TIMEOUT_SECONDS = 65.0
LSL_RESOLVE_INTERVAL_SECONDS = 0.5
LSL_SAMPLE_TIMEOUT_SECONDS = 0.2
LSL_SAMPLE_STALL_TIMEOUT_SECONDS = 5.0
MAX_HEART_RATE_SAMPLES = 250
BRIDGE_STOP_TIMEOUT_SECONDS = 20.0

_lock = threading.Lock()
_listeners: list[ConnectionStatusListener] = []
_current_status: tuple[bool, str | None] = (False, None)


@dataclass(frozen=True)
class DeviceFound:
    device_id: str


@dataclass(frozen=True)
class SensorSample:
    live_heart_rate: float | None
    timestamp: float = field(default_factory=time.monotonic)


@dataclass(frozen=True)
class ReaderError:
    message: str


ReaderEvent = DeviceFound | SensorSample | ReaderError


class DummyCardioBanBLEInfoStream:
    """Test reader that reports simulated heart-rate samples."""

    def run(
        self,
        requested_device_id: str,
        events: Queue[ReaderEvent],
        stop_event: threading.Event,
    ) -> None:
        """Search for a dummy device, then publish samples until stopped."""
        if stop_event.wait(DUMMY_DEVICE_SEARCH_DELAY_SECONDS):
            return

        events.put(
            DeviceFound(device_id=normalize_ble_address(requested_device_id))
        )
        sample_number = 0
        while True:
            events.put(
                SensorSample(
                    live_heart_rate=float(
                        self._dummy_heart_rate(sample_number)
                    ),
                )
            )
            sample_number += 1
            if stop_event.wait(SAMPLE_INTERVAL_SECONDS):
                return

    @staticmethod
    def _dummy_heart_rate(sample_number: int) -> int:
        standing = (sample_number // 10) % 2 == 1
        baseline = 82 if standing else 72
        return baseline + sample_number % 5 - 2


class CardioBanBridgeProcess:
    """Own the selector-specific bridge process for one app session."""

    def __init__(self, device_id: str) -> None:
        self.device_id = normalize_ble_address(device_id)
        self.executable = bundled_resource_path(
            "CardioBan_connector_cpp",
            "stream_bridge",
            "out",
            "x64",
            "Release",
            "CardioBanStreamBridge.exe",
        )
        self._process: subprocess.Popen[str] | None = None
        self._output: deque[str] = deque(maxlen=50)
        self._output_thread: Thread | None = None

    def start(self) -> None:
        if not self.executable.is_file():
            raise FileNotFoundError(
                f"CardioBAN bridge executable was not found: {self.executable}"
            )

        self._process = subprocess.Popen(
            [str(self.executable), "--selector", self.device_id],
            cwd=self.executable.parent,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._output_thread = Thread(
            target=self._capture_output,
            name="cardioban-bridge-output",
            daemon=True,
        )
        self._output_thread.start()

    def poll(self) -> int | None:
        return self._process.poll() if self._process is not None else None

    def failure_message(self) -> str:
        if self._output_thread is not None:
            self._output_thread.join(timeout=1.0)
        details = "\n".join(self._output).strip()
        message = (
            f"The bridge could not connect to BLE device {self.device_id}."
        )
        return f"{message}\n{details}" if details else message

    def stop(self) -> None:
        process = self._process
        if process is None:
            return

        if process.poll() is None:
            if process.stdin is not None:
                try:
                    process.stdin.write("\n")
                    process.stdin.flush()
                except BrokenPipeError:
                    pass
            try:
                process.wait(timeout=BRIDGE_STOP_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5.0)
        if process.stdin is not None:
            process.stdin.close()
        if self._output_thread is not None:
            self._output_thread.join(timeout=1.0)
        self._process = None

    def _capture_output(self) -> None:
        process = self._process
        if process is None or process.stdout is None:
            return
        with process.stdout:
            for line in process.stdout:
                self._output.append(line.rstrip())


class LSLCardioBanInfoStream:
    """Connect to one requested BLE address and emit second-level BPM values."""

    def run(
        self,
        requested_device_id: str,
        events: Queue[ReaderEvent],
        stop_event: threading.Event,
    ) -> None:
        device_id = normalize_ble_address(requested_device_id)
        bridge = CardioBanBridgeProcess(device_id)
        inlet: StreamInlet | None = None
        try:
            bridge.start()
            deadline = time.monotonic() + LSL_DISCOVERY_TIMEOUT_SECONDS
            stream_info = None
            while not stop_event.is_set() and time.monotonic() < deadline:
                return_code = bridge.poll()
                if return_code is not None:
                    raise RuntimeError(bridge.failure_message())

                matching_streams = [
                    stream
                    for stream in resolve_streams(
                        wait_time=LSL_RESOLVE_INTERVAL_SECONDS
                    )
                    if stream.type() == LSL_STREAM_TYPE
                    and stream_matches_ble_address(stream, device_id)
                ]
                if len(matching_streams) > 1:
                    names = ", ".join(
                        sorted(stream.name() for stream in matching_streams)
                    )
                    raise RuntimeError(
                        "More than one LSL stream advertises the requested "
                        f"BLE address {device_id}: {names}"
                    )
                if matching_streams:
                    stream_info = matching_streams[0]
                    break

            if stop_event.is_set():
                return
            if stream_info is None:
                raise RuntimeError(
                    "No LSL Biosignal stream was published for BLE device "
                    f"{device_id} within {LSL_DISCOVERY_TIMEOUT_SECONDS:g} "
                    "seconds."
                )
            if stream_info.channel_count() != 1:
                raise RuntimeError(
                    "Expected one ECG channel for BLE device "
                    f"{device_id}, but its LSL stream has "
                    f"{stream_info.channel_count()}."
                )

            converter = ECGToBPMConverter(stream_info.nominal_srate())
            inlet = StreamInlet(stream_info)
            inlet.open_stream(timeout=LSL_DISCOVERY_TIMEOUT_SECONDS)
            last_sample_time = time.monotonic()
            device_reported = False
            while not stop_event.is_set():
                samples, timestamps = inlet.pull_chunk(
                    timeout=LSL_SAMPLE_TIMEOUT_SECONDS,
                    max_samples=MAX_HEART_RATE_SAMPLES,
                )
                if not samples:
                    if (
                        time.monotonic() - last_sample_time
                        > LSL_SAMPLE_STALL_TIMEOUT_SECONDS
                    ):
                        raise RuntimeError(
                            "The CardioBAN LSL stream stopped sending ECG "
                            f"samples for BLE device {device_id}."
                        )
                    continue

                last_sample_time = time.monotonic()
                if not device_reported:
                    events.put(DeviceFound(device_id=device_id))
                    device_reported = True

                ecg_values = [sample[0] for sample in samples]
                bpm_values = converter.add_samples(ecg_values, timestamps)
                for bpm in bpm_values:
                    events.put(SensorSample(live_heart_rate=bpm))
        except (RuntimeError, ValueError, OSError) as error:
            if not stop_event.is_set():
                events.put(ReaderError(f"CardioBAN reader failed: {error}"))
        finally:
            if inlet is not None:
                inlet.close_stream()
            bridge.stop()


def get_connection_status() -> tuple[bool, str | None]:
    """Return the latest published readiness and BLE address."""
    with _lock:
        return _current_status


def report_connection_status(
    ready: bool,
    device_id: str | None = None,
) -> None:
    """Publish readiness and BLE address from the LSL reader."""
    global _current_status

    if device_id is not None:
        device_id = normalize_ble_address(device_id)
    if ready and device_id is None:
        raise ValueError("A BLE address is required when CardioBAN is ready")

    with _lock:
        _current_status = (ready, device_id)
        listeners = tuple(_listeners)

    for listener in listeners:
        listener(ready, device_id)


def subscribe_connection_status(
    listener: ConnectionStatusListener,
) -> Callable[[], None]:
    """Subscribe to connection updates and immediately receive current state."""
    with _lock:
        _listeners.append(listener)
        ready, device_id = _current_status

    listener(ready, device_id)

    def unsubscribe() -> None:
        with _lock:
            if listener in _listeners:
                _listeners.remove(listener)

    return unsubscribe