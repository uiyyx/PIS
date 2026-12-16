"""Convert timestamped ECG samples into one-second mean BPM estimates."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence

import numpy as np
from scipy.signal import butter, find_peaks, peak_widths, sosfiltfilt


MIN_HEART_RATE_BPM = 30.0
MAX_HEART_RATE_BPM = 220.0
ECG_FILTER_LOW_HZ = 5.0
ECG_FILTER_HIGH_HZ = 20.0
REPORT_INTERVAL_SECONDS = 1.0
ANALYSIS_WINDOW_SECONDS = 6.0
FILTER_LOOKAHEAD_SECONDS = 0.2
HEART_RATE_HOLD_SECONDS = 2.0
TIMESTAMP_GAP_RESET_SECONDS = 0.5
MIN_STABLE_RR_INTERVALS = 3
MAX_RR_RELATIVE_MAD = 0.2
MAX_RR_COEFFICIENT_VARIATION = 0.25
MIN_SIGNAL_TO_NOISE_RATIO = 6.0
MAX_CLIPPED_SAMPLE_FRACTION = 0.01
MAX_SECONDARY_PEAK_INTERVAL_SECONDS = 0.4
SECONDARY_PEAK_MAX_PROMINENCE_RATIO = 0.5
SECONDARY_PEAK_MIN_WIDTH_RATIO = 1.3


class ECGToBPMConverter:
    """Detect ECG QRS peaks and emit a mean BPM estimate for each second.

    The BPM for a second is the mean of RR-derived BPM values whose ending
    heartbeat falls in that second. If a second contains no new interval, the
    most recent estimate is held for at most two seconds.
    """

    def __init__(self, sample_rate_hz: float) -> None:
        if sample_rate_hz <= 2 * ECG_FILTER_HIGH_HZ:
            raise ValueError("ECG sample rate must exceed 40 Hz")

        self._sample_rate_hz = float(sample_rate_hz)
        self._filter = butter(
            2,
            (ECG_FILTER_LOW_HZ, ECG_FILTER_HIGH_HZ),
            btype="bandpass",
            fs=self._sample_rate_hz,
            output="sos",
        )
        self._samples: deque[float] = deque()
        self._timestamps: deque[float] = deque()
        self._first_timestamp: float | None = None
        self._next_second_end: float | None = None
        self._last_input_timestamp: float | None = None
        self._last_bpm: float | None = None
        self._last_bpm_end: float | None = None

    def add_samples(
        self,
        samples: Sequence[float],
        timestamps: Sequence[float],
    ) -> list[float | None]:
        """Add one timestamped ECG chunk and return completed 1-second BPMs."""
        if len(samples) != len(timestamps):
            raise ValueError("ECG samples and timestamps must have equal lengths")
        if len(samples) == 0:
            return []

        values = np.asarray(samples, dtype=np.float64)
        sample_times = np.asarray(timestamps, dtype=np.float64)
        if values.ndim != 1 or sample_times.ndim != 1:
            raise ValueError("ECG samples and timestamps must be one-dimensional")
        if not np.all(np.isfinite(values)) or not np.all(np.isfinite(sample_times)):
            raise ValueError("ECG samples and timestamps must be finite")
        if np.any(np.diff(sample_times) <= 0):
            raise ValueError("ECG timestamps must be strictly increasing")
        if (
            self._last_input_timestamp is not None
            and sample_times[0] <= self._last_input_timestamp
        ):
            raise ValueError("ECG timestamps must increase across chunks")

        gaps = np.flatnonzero(
            np.diff(sample_times) > TIMESTAMP_GAP_RESET_SECONDS
        ) + 1
        outputs: list[float | None] = []
        segment_start = 0
        for segment_end in (*gaps, len(sample_times)):
            segment_times = sample_times[segment_start:segment_end]
            if (
                self._last_input_timestamp is not None
                and segment_times[0] - self._last_input_timestamp
                > TIMESTAMP_GAP_RESET_SECONDS
            ):
                self._reset()
            outputs.extend(
                self._add_contiguous_samples(
                    values[segment_start:segment_end],
                    segment_times,
                )
            )
            self._last_input_timestamp = float(segment_times[-1])
            if segment_end < len(sample_times):
                self._reset()
            segment_start = segment_end
        return outputs

    def _add_contiguous_samples(
        self,
        samples: np.ndarray,
        timestamps: np.ndarray,
    ) -> list[float | None]:
        if self._first_timestamp is None:
            self._first_timestamp = float(timestamps[0])
            self._next_second_end = (
                self._first_timestamp + REPORT_INTERVAL_SECONDS
            )

        self._samples.extend(float(sample) for sample in samples)
        self._timestamps.extend(float(timestamp) for timestamp in timestamps)

        outputs: list[float | None] = []
        latest_timestamp = self._timestamps[-1]
        while (
            self._next_second_end is not None
            and latest_timestamp
            >= self._next_second_end + FILTER_LOOKAHEAD_SECONDS
        ):
            second_end = self._next_second_end
            estimates = self._estimate_second(second_end)
            if estimates:
                bpm = float(np.mean(estimates))
                self._last_bpm = bpm
                self._last_bpm_end = second_end
            elif (
                self._last_bpm is not None
                and self._last_bpm_end is not None
                and second_end - self._last_bpm_end <= HEART_RATE_HOLD_SECONDS
            ):
                bpm = self._last_bpm
            else:
                bpm = None
            outputs.append(bpm)
            self._next_second_end += REPORT_INTERVAL_SECONDS

        self._discard_old_samples()
        return outputs

    def _estimate_second(self, second_end: float) -> list[float]:
        if self._first_timestamp is None:
            return []
        window_start = max(
            self._first_timestamp,
            second_end - ANALYSIS_WINDOW_SECONDS,
        )
        window_end = second_end + FILTER_LOOKAHEAD_SECONDS
        all_timestamps = np.fromiter(self._timestamps, dtype=np.float64)
        mask = (all_timestamps >= window_start) & (all_timestamps <= window_end)
        window_samples = np.fromiter(self._samples, dtype=np.float64)[mask]
        window_timestamps = all_timestamps[mask]
        if window_samples.size < max(3, int(self._sample_rate_hz)):
            return []

        full_scale = float(np.max(np.abs(window_samples)))
        if full_scale > 0 and float(
            np.mean(np.abs(window_samples) >= full_scale * 0.995)
        ) > MAX_CLIPPED_SAMPLE_FRACTION:
            return []

        filtered = sosfiltfilt(self._filter, window_samples)
        magnitude = np.abs(filtered - np.median(filtered))
        median_magnitude = np.median(magnitude)
        noise_estimate = 1.4826 * np.median(
            np.abs(magnitude - median_magnitude)
        )
        percentile_95 = float(np.percentile(magnitude, 95))
        if (
            noise_estimate <= np.finfo(np.float64).eps
            or percentile_95 / noise_estimate < MIN_SIGNAL_TO_NOISE_RATIO
        ):
            return []
        threshold = max(3.0 * noise_estimate, 0.12 * percentile_95)
        if threshold <= np.finfo(np.float64).eps:
            return []

        minimum_distance = max(
            1,
            int(self._sample_rate_hz * 60.0 / MAX_HEART_RATE_BPM),
        )
        peaks, properties = find_peaks(
            magnitude,
            height=threshold,
            distance=minimum_distance,
            prominence=threshold * 0.5,
        )
        if peaks.size > 1:
            widths = peak_widths(magnitude, peaks, rel_height=0.5)[0]
            prominences = properties["prominences"]
            keep = np.ones(peaks.size, dtype=bool)
            for index in range(peaks.size - 1):
                if not keep[index] or not keep[index + 1]:
                    continue
                if (
                    peaks[index + 1] - peaks[index]
                    > self._sample_rate_hz
                    * MAX_SECONDARY_PEAK_INTERVAL_SECONDS
                ):
                    continue

                first_is_secondary = (
                    prominences[index]
                    <= prominences[index + 1]
                    * SECONDARY_PEAK_MAX_PROMINENCE_RATIO
                    and widths[index]
                    >= widths[index + 1] * SECONDARY_PEAK_MIN_WIDTH_RATIO
                )
                second_is_secondary = (
                    prominences[index + 1]
                    <= prominences[index]
                    * SECONDARY_PEAK_MAX_PROMINENCE_RATIO
                    and widths[index + 1]
                    >= widths[index] * SECONDARY_PEAK_MIN_WIDTH_RATIO
                )
                if first_is_secondary:
                    keep[index] = False
                elif second_is_secondary:
                    keep[index + 1] = False
            peaks = peaks[keep]

        peak_times = window_timestamps[peaks]
        rr_intervals = np.diff(peak_times)
        valid_rr = (rr_intervals >= 60.0 / MAX_HEART_RATE_BPM) & (
            rr_intervals <= 60.0 / MIN_HEART_RATE_BPM
        )
        rr_intervals = rr_intervals[valid_rr]
        rr_end_times = peak_times[1:][valid_rr]
        if rr_intervals.size < MIN_STABLE_RR_INTERVALS:
            return []

        median_interval = float(np.median(rr_intervals))
        interval_mad = float(
            np.median(np.abs(rr_intervals - median_interval))
        )
        if interval_mad / median_interval > MAX_RR_RELATIVE_MAD:
            return []
        tolerance = max(
            median_interval * MAX_RR_RELATIVE_MAD,
            interval_mad * 3.0 * 1.4826,
        )
        stable_rr = np.abs(rr_intervals - median_interval) <= tolerance
        rr_intervals = rr_intervals[stable_rr]
        rr_end_times = rr_end_times[stable_rr]
        if (
            rr_intervals.size < MIN_STABLE_RR_INTERVALS
            or float(np.std(rr_intervals) / np.mean(rr_intervals))
            > MAX_RR_COEFFICIENT_VARIATION
        ):
            return []

        second_start = second_end - REPORT_INTERVAL_SECONDS
        estimates: list[float] = []
        for interval_seconds, current in zip(rr_intervals, rr_end_times):
            if not second_start <= current < second_end:
                continue
            estimates.append(60.0 / float(interval_seconds))
        return estimates

    def _discard_old_samples(self) -> None:
        if self._next_second_end is None:
            return
        earliest_needed = (
            self._next_second_end
            - ANALYSIS_WINDOW_SECONDS
            - FILTER_LOOKAHEAD_SECONDS
        )
        while self._timestamps and self._timestamps[0] < earliest_needed:
            self._timestamps.popleft()
            self._samples.popleft()

    def _reset(self) -> None:
        self._samples.clear()
        self._timestamps.clear()
        self._first_timestamp = None
        self._next_second_end = None
        self._last_bpm = None
        self._last_bpm_end = None

