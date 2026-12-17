"""Resting-heart-rate estimation from second-level ECG heart-rate samples."""

from __future__ import annotations

import math
import statistics
import time
from dataclasses import dataclass

from experiment_settings import parse_resting_hr_retrieval_minutes

RESTING_HR_SETTLING_SECONDS = 10 * 60
RESTING_HR_MEASUREMENT_SECONDS = 5 * 60
RESTING_HR_MINIMUM_VALID_FRACTION = 0.7


@dataclass(frozen=True)
class RestingHeartRateResult:
    heart_rate_bpm: float
    valid_samples: int
    expected_samples: int
    valid_fraction: float


class InsufficientRestingHeartRateData(ValueError):
    def __init__(self, valid_samples: int, expected_samples: int) -> None:
        self.valid_samples = valid_samples
        self.expected_samples = expected_samples
        self.valid_fraction = valid_samples / expected_samples
        super().__init__(
            "Only "
            f"{self.valid_fraction:.0%} of the resting heart-rate "
            "measurement window had valid readings; at least "
            f"{RESTING_HR_MINIMUM_VALID_FRACTION:.0%} is required."
        )


class RestingHeartRateEstimator:
    """Estimate HR from the median of valid samples in the final five minutes."""

    def __init__(
        self,
        duration_minutes: object,
        *,
        started_at: float | None = None,
    ) -> None:
        self.duration_minutes = parse_resting_hr_retrieval_minutes(
            duration_minutes
        )
        self.duration_seconds = self.duration_minutes * 60
        self.started_at = (
            time.monotonic() if started_at is None else started_at
        )
        self._samples: list[tuple[float, float | None]] = []
        self._last_timestamp: float | None = None
        self._paused_at: float | None = None
        self._paused_duration = 0.0
        self._last_resume_at: float | None = None

    def elapsed_seconds(self, *, timestamp: float | None = None) -> float:
        now = time.monotonic() if timestamp is None else timestamp
        if not math.isfinite(now) or now < self.started_at:
            return 0.0

        paused_duration = self._paused_duration
        if self._paused_at is not None:
            paused_duration += max(0.0, now - self._paused_at)
        return max(0.0, now - self.started_at - paused_duration)

    def pause(self, *, timestamp: float | None = None) -> None:
        now = time.monotonic() if timestamp is None else timestamp
        if (
            self._paused_at is None
            and math.isfinite(now)
            and now >= self.started_at
        ):
            self._paused_at = now

    def resume(self, *, timestamp: float | None = None) -> None:
        if self._paused_at is None:
            return
        now = time.monotonic() if timestamp is None else timestamp
        if not math.isfinite(now):
            return
        self._paused_duration += max(0.0, now - self._paused_at)
        self._paused_at = None
        self._last_resume_at = now

    def add_sample(
        self,
        heart_rate: float | None,
        *,
        timestamp: float | None = None,
    ) -> None:
        sample_time = time.monotonic() if timestamp is None else timestamp
        if not math.isfinite(sample_time):
            return
        if sample_time < self.started_at or (
            self._last_timestamp is not None
            and sample_time <= self._last_timestamp
        ):
            return
        if (
            self._last_resume_at is not None
            and sample_time <= self._last_resume_at
        ):
            return
        if self._paused_at is not None and sample_time >= self._paused_at:
            return

        elapsed = self.elapsed_seconds(timestamp=sample_time)
        if elapsed > self.duration_seconds:
            return

        valid_heart_rate: float | None = None
        if heart_rate is not None:
            try:
                candidate = float(heart_rate)
            except (TypeError, ValueError, OverflowError):
                candidate = math.nan
            if math.isfinite(candidate) and candidate > 0:
                valid_heart_rate = candidate

        self._samples.append((elapsed, valid_heart_rate))
        self._last_timestamp = sample_time

    def estimate(self) -> RestingHeartRateResult:
        measurement_start = max(
            RESTING_HR_SETTLING_SECONDS,
            self.duration_seconds - RESTING_HR_MEASUREMENT_SECONDS,
        )
        valid_samples = [
            heart_rate
            for elapsed, heart_rate in self._samples
            if elapsed >= measurement_start and heart_rate is not None
        ]
        expected_samples = RESTING_HR_MEASUREMENT_SECONDS
        valid_fraction = len(valid_samples) / expected_samples
        if valid_fraction < RESTING_HR_MINIMUM_VALID_FRACTION:
            raise InsufficientRestingHeartRateData(
                len(valid_samples),
                expected_samples,
            )

        return RestingHeartRateResult(
            heart_rate_bpm=statistics.median(valid_samples),
            valid_samples=len(valid_samples),
            expected_samples=expected_samples,
            valid_fraction=valid_fraction,
        )
