from __future__ import annotations

import unittest

import numpy as np

from ecg_to_bpm import ECGToBPMConverter


class ECGToBPMConverterTests(unittest.TestCase):
    def _make_ecg(
        self,
        bpm: float,
        *,
        duration_seconds: float = 15.0,
        inverted: bool = False,
        secondary_wave: bool = False,
    ) -> tuple[np.ndarray, np.ndarray]:
        sample_rate_hz = 1000.0
        timestamps = (
            np.arange(int(sample_rate_hz * duration_seconds)) / sample_rate_hz
            + 100.0
        )
        random = np.random.default_rng(42)
        samples = 0.02 * random.normal(size=timestamps.size)
        samples += 0.03 * np.sin(2 * np.pi * 0.3 * timestamps)
        polarity = -1.0 if inverted else 1.0
        for beat_time in np.arange(
            timestamps[0] + 0.5,
            timestamps[-1],
            60.0 / bpm,
        ):
            samples += polarity * np.exp(
                -0.5 * ((timestamps - beat_time) / 0.012) ** 2
            )
            samples -= polarity * 0.25 * np.exp(
                -0.5 * ((timestamps - (beat_time - 0.025)) / 0.008) ** 2
            )
            if secondary_wave:
                samples += 0.17 * np.exp(
                    -0.5 * ((timestamps - (beat_time + 0.28)) / 0.025) ** 2
                )
        return samples, timestamps

    def _convert_in_chunks(
        self,
        samples: np.ndarray,
        timestamps: np.ndarray,
    ) -> list[float | None]:
        converter = ECGToBPMConverter(sample_rate_hz=1000.0)
        estimates: list[float | None] = []
        for start in range(0, len(samples), 100):
            end = start + 100
            estimates.extend(
                converter.add_samples(samples[start:end], timestamps[start:end])
            )
        return estimates

    def test_detects_steady_72_bpm_with_noise(self) -> None:
        samples, timestamps = self._make_ecg(72.0)

        estimates = self._convert_in_chunks(samples, timestamps)
        valid_estimates = [estimate for estimate in estimates if estimate is not None]

        self.assertGreaterEqual(len(valid_estimates), 8)
        self.assertAlmostEqual(float(np.median(valid_estimates)), 72.0, delta=2.0)

    def test_detects_inverted_ecg_polarity(self) -> None:
        samples, timestamps = self._make_ecg(90.0, inverted=True)

        estimates = self._convert_in_chunks(samples, timestamps)
        valid_estimates = [estimate for estimate in estimates if estimate is not None]

        self.assertGreaterEqual(len(valid_estimates), 8)
        self.assertAlmostEqual(float(np.median(valid_estimates)), 90.0, delta=2.0)

    def test_ignores_weaker_broader_secondary_wave(self) -> None:
        samples, timestamps = self._make_ecg(67.0, secondary_wave=True)

        estimates = self._convert_in_chunks(samples, timestamps)
        valid_estimates = [estimate for estimate in estimates if estimate is not None]

        self.assertGreaterEqual(len(valid_estimates), 8)
        self.assertAlmostEqual(float(np.median(valid_estimates)), 67.0, delta=2.0)

    def test_preserves_genuine_high_rate_qrs_peaks(self) -> None:
        samples, timestamps = self._make_ecg(180.0)

        estimates = self._convert_in_chunks(samples, timestamps)
        valid_estimates = [estimate for estimate in estimates if estimate is not None]

        self.assertGreaterEqual(len(valid_estimates), 8)
        self.assertAlmostEqual(float(np.median(valid_estimates)), 180.0, delta=2.0)

    def test_averages_multiple_beat_rates_within_one_second(self) -> None:
        sample_rate_hz = 1000.0
        timestamps = (
            100.0
            + np.arange(int(sample_rate_hz * 15.0)) / sample_rate_hz
        )
        random = np.random.default_rng(42)
        samples = 0.01 * random.normal(size=timestamps.size)
        beat_times = [100.2]
        while beat_times[-1] < timestamps[-1] - 0.5:
            interval = 0.6 if len(beat_times) % 2 else 0.5
            beat_times.append(beat_times[-1] + interval)
        for beat_time in beat_times:
            samples += np.exp(
                -0.5 * ((timestamps - beat_time) / 0.012) ** 2
            )
            samples -= 0.25 * np.exp(
                -0.5 * ((timestamps - (beat_time - 0.025)) / 0.008) ** 2
            )

        estimates = self._convert_in_chunks(samples, timestamps)

        self.assertAlmostEqual(estimates[1], 110.0, delta=2.0)

    def test_silence_does_not_create_zero_bpm_estimates(self) -> None:
        sample_rate_hz = 1000.0
        timestamps = 100.0 + np.arange(5000) / sample_rate_hz

        estimates = self._convert_in_chunks(np.zeros(5000), timestamps)

        self.assertTrue(estimates)
        self.assertTrue(all(estimate is None for estimate in estimates))

    def test_noise_does_not_produce_heart_rate(self) -> None:
        sample_rate_hz = 1000.0
        timestamps = 100.0 + np.arange(15000) / sample_rate_hz
        samples = np.random.default_rng(42).normal(
            0.0,
            0.08,
            size=timestamps.size,
        )

        estimates = self._convert_in_chunks(samples, timestamps)

        self.assertTrue(estimates)
        self.assertTrue(all(estimate is None for estimate in estimates))

    def test_rejects_non_monotonic_timestamps(self) -> None:
        converter = ECGToBPMConverter(sample_rate_hz=1000.0)

        with self.assertRaises(ValueError):
            converter.add_samples([0.0, 0.1], [1.0, 0.5])


if __name__ == "__main__":
    unittest.main()
