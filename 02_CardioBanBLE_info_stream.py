"""Connection-status event interface for the cardioBAN BLE reader.

The BLE reader should call report_connection_status when connection state
changes. UI consumers subscribe to receive the current state and later updates.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from queue import Queue

ConnectionStatusListener = Callable[[bool, str | None], None]

DUMMY_DEVICE_SEARCH_DELAY_SECONDS = 1.0
SAMPLE_INTERVAL_SECONDS = 1.0

_lock = threading.Lock()
_listeners: list[ConnectionStatusListener] = []
_current_status: tuple[bool, str | None] = (False, None)


@dataclass(frozen=True)
class DeviceFound:
    device_name: str


@dataclass(frozen=True)
class SensorSample:
    live_heart_rate: int


@dataclass(frozen=True)
class ReaderError:
    message: str


ReaderEvent = DeviceFound | SensorSample | ReaderError


class CardioBanBLEInfoStream:
    """Dummy reader that reports a found device and periodic sample values."""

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
                    live_heart_rate=self._dummy_heart_rate(sample_number),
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