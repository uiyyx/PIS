"""Connection-status event interface for the cardioBAN BLE reader.

The BLE reader should call report_connection_status when connection state
changes. UI consumers subscribe to receive the current state and later updates.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from queue import Queue

from pylsl import StreamInlet, resolve_streams

from ecg_to_bpm import ECGToBPMConverter

ConnectionStatusListener = Callable[[bool, str | None], None]

DUMMY_DEVICE_SEARCH_DELAY_SECONDS = 1.0
SAMPLE_INTERVAL_SECONDS = 1.0
LSL_STREAM_TYPE = "Biosignal"
LSL_DISCOVERY_TIMEOUT_SECONDS = 15.0
LSL_RESOLVE_INTERVAL_SECONDS = 0.5
LSL_SAMPLE_TIMEOUT_SECONDS = 0.2
LSL_SAMPLE_STALL_TIMEOUT_SECONDS = 5.0
MAX_HEART_RATE_SAMPLES = 250

_lock = threading.Lock()
_listeners: list[ConnectionStatusListener] = []
_current_status: tuple[bool, str | None] = (False, None)


@dataclass(frozen=True)
class DeviceFound:
    device_name: str


@dataclass(frozen=True)
class SensorSample:
    live_heart_rate: float


@dataclass(frozen=True)
class ReaderError:
    message: str


ReaderEvent = DeviceFound | SensorSample | ReaderError


class DummyCardioBanBLEInfoStream:
    """Test reader that reports simulated heart-rate samples."""

    def run(
        self,
        requested_device_name: str,
        events: Queue[ReaderEvent],
        stop_event: threading.Event,
    ) -> None:
        """Search for a dummy device, then publish samples until stopped."""
        if stop_event.wait(DUMMY_DEVICE_SEARCH_DELAY_SECONDS):
            return

        events.put(DeviceFound(device_name=requested_device_name))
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


class LSLCardioBanBLEInfoStream:
    """Read the unique CardioBAN ECG LSL stream and emit 1-second BPM values."""

    def run(
        self,
        requested_device_name: str,
        events: Queue[ReaderEvent],
        stop_event: threading.Event,
    ) -> None:
        deadline = time.monotonic() + LSL_DISCOVERY_TIMEOUT_SECONDS
        stream_info = None
        try:
            while not stop_event.is_set() and time.monotonic() < deadline:
                streams = [
                    stream
                    for stream in resolve_streams(
                        wait_time=LSL_RESOLVE_INTERVAL_SECONDS
                    )
                    if stream.type() == LSL_STREAM_TYPE
                ]
                if len(streams) > 1:
                    names = ", ".join(sorted(stream.name() for stream in streams))
                    events.put(
                        ReaderError(
                            "Multiple LSL Biosignal streams were found: "
                            f"{names}. Stop the other stream before searching."
                        )
                    )
                    return
                if streams:
                    stream_info = streams[0]
                    break

            if stop_event.is_set():
                return
            if stream_info is None:
                events.put(
                    ReaderError(
                        "No CardioBAN LSL Biosignal stream was found. "
                        "Start the CardioBAN stream bridge first."
                    )
                )
                return
            if stream_info.channel_count() != 1:
                events.put(
                    ReaderError(
                        "Expected one ECG channel, but the LSL stream has "
                        f"{stream_info.channel_count()}."
                    )
                )
                return

            sample_rate_hz = stream_info.nominal_srate()
            converter = ECGToBPMConverter(sample_rate_hz)
            inlet = StreamInlet(stream_info)
            try:
                inlet.open_stream(timeout=LSL_DISCOVERY_TIMEOUT_SECONDS)
                events.put(DeviceFound(device_name=requested_device_name))
                last_sample_time = time.monotonic()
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
                            events.put(
                                ReaderError(
                                    "The CardioBAN LSL stream stopped sending "
                                    "ECG samples."
                                )
                            )
                            return
                        continue

                    last_sample_time = time.monotonic()
                    ecg_values = [sample[0] for sample in samples]
                    bpm_values = converter.add_samples(ecg_values, timestamps)
                    for bpm in bpm_values:
                        if bpm is not None:
                            events.put(SensorSample(live_heart_rate=bpm))
            finally:
                inlet.close_stream()
        except (RuntimeError, ValueError, OSError) as error:
            if not stop_event.is_set():
                events.put(ReaderError(f"CardioBAN LSL reader failed: {error}"))


def get_connection_status() -> tuple[bool, str | None]:
    """Return the latest published readiness and device name."""
    with _lock:
        return _current_status


def report_connection_status(
    ready: bool,
    device_name: str | None = None,
) -> None:
    """Publish readiness and device name from the BLE reader."""
    global _current_status

    if device_name is not None:
        device_name = device_name.strip() or None
    if ready and device_name is None:
        raise ValueError("A device name is required when cardioBAN is ready")

    with _lock:
        _current_status = (ready, device_name)
        listeners = tuple(_listeners)

    for listener in listeners:
        listener(ready, device_name)


def subscribe_connection_status(
    listener: ConnectionStatusListener,
) -> Callable[[], None]:
    """Subscribe to connection updates and immediately receive current state."""
    with _lock:
        _listeners.append(listener)
        ready, device_name = _current_status

    listener(ready, device_name)

    def unsubscribe() -> None:
        with _lock:
            if listener in _listeners:
                _listeners.remove(listener)

    return unsubscribe