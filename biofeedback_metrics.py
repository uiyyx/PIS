"""Heart-rate MET and sedentary-burden calculations."""

from __future__ import annotations

import math
from typing import Literal

Activity = Literal["sit", "stand"]

# Developer-tunable sedentary-burden model parameters; not participant inputs.
MET_TARGET = 1.5
SITTING_WEIGHT = 1.0
STANDING_WEIGHT = 1.2
BURDEN_THRESHOLD = 15.0
BURDEN_INTERVAL_MINUTES = 0.5
MIN_MET = 1.0
MAX_MET = 12.0
SECONDS_PER_MINUTE = 60.0


def estimate_hrmax(age: int, sex_at_birth: str) -> float:
    """Estimate HRmax using the selected sex-specific equation."""
    if age <= 0:
        raise ValueError("Age must be a positive integer.")
    if sex_at_birth == "female":
        return 206.0 - 0.88 * age
    if sex_at_birth == "male":
        return 208.0 - 0.7 * age
    raise ValueError("Sex at birth must be 'female' or 'male'.")


def estimate_met(
    heart_rate_bpm: float,
    resting_heart_rate_bpm: float,
    maximum_heart_rate_bpm: float,
) -> float:
    """Estimate and clamp MET from heart rate, HRrest, and estimated HRmax."""
    values = (
        heart_rate_bpm,
        resting_heart_rate_bpm,
        maximum_heart_rate_bpm,
    )
    if not all(math.isfinite(value) for value in values):
        raise ValueError("Heart-rate values must be finite.")
    if heart_rate_bpm <= 0 or resting_heart_rate_bpm <= 0:
        raise ValueError("Heart rates must be positive.")
    if maximum_heart_rate_bpm <= resting_heart_rate_bpm:
        raise ValueError("Estimated HRmax must exceed resting heart rate.")

    estimate = 1.0 + 9.0 * (
        heart_rate_bpm - resting_heart_rate_bpm
    ) / (maximum_heart_rate_bpm - resting_heart_rate_bpm)
    return min(MAX_MET, max(MIN_MET, estimate))


class SedentaryBurdenTracker:
    """Apply the sedentary-burden recurrence at fixed MET intervals."""

    def __init__(
        self,
        *,
        target_met: float = MET_TARGET,
        sitting_weight: float = SITTING_WEIGHT,
        standing_weight: float = STANDING_WEIGHT,
        threshold: float = BURDEN_THRESHOLD,
        interval_minutes: float = BURDEN_INTERVAL_MINUTES,
    ) -> None:
        if not all(
            math.isfinite(value)
            for value in (
                target_met,
                sitting_weight,
                standing_weight,
                threshold,
                interval_minutes,
            )
        ):
            raise ValueError("Burden settings must be finite.")
        if (
            target_met <= 0
            or sitting_weight <= 0
            or standing_weight <= 0
            or threshold <= 0
            or interval_minutes <= 0
        ):
            raise ValueError("Burden settings must be positive.")
        interval_seconds = float(interval_minutes * SECONDS_PER_MINUTE)
        if not interval_seconds.is_integer():
            raise ValueError(
                "Burden interval must be a whole number of seconds."
            )
        self.target_met = target_met
        self.sitting_weight = sitting_weight
        self.standing_weight = standing_weight
        self.threshold = threshold
        self.interval_minutes = interval_minutes
        self._samples_per_interval = int(interval_seconds)
        self.value = 0.0
        self.position: Activity = "sit"
        self._pending_position: Activity | None = None
        self._interval_samples = 0
        self._interval_mets: list[float] = []
        self._last_update_recalculated = False

    @property
    def seconds_until_update(self) -> int:
        """Return the one-second samples remaining until the next calculation."""
        return self._samples_per_interval - self._interval_samples

    @property
    def last_update_recalculated(self) -> bool:
        """Return whether the latest sample recalculated burden from valid MET."""
        return self._last_update_recalculated

    @property
    def current_weight(self) -> float:
        """Return the posture weight used by the burden recurrence."""
        return (
            self.sitting_weight
            if self.position == "sit"
            else self.standing_weight
        )

    def confirm_position(self, position: Activity) -> None:
        """Apply a recommended position only after participant confirmation."""
        if position != self._pending_position:
            raise ValueError("Position does not match the pending action.")
        self.position = position
        self._pending_position = None

    def update(self, met: float | None) -> Activity | None:
        """Accept one 1-second MET sample and update after a full interval."""
        self._last_update_recalculated = False
        if met is not None:
            if not math.isfinite(met):
                raise ValueError("MET must be finite.")
            self._interval_mets.append(met)
        self._interval_samples += 1
        if self._interval_samples < self._samples_per_interval:
            return None

        interval_met = (
            sum(self._interval_mets) / len(self._interval_mets)
            if self._interval_mets
            else None
        )
        self._interval_samples = 0
        self._interval_mets.clear()

        if interval_met is not None:
            self._last_update_recalculated = True
            change = (
                self.target_met - self.current_weight * interval_met
            ) * self.interval_minutes
            self.value = max(0.0, self.value + change)

        if self.value >= self.threshold:
            next_position: Activity = "stand"
        elif self.value == 0:
            next_position = "sit"
        else:
            next_position = self.position

        action = next_position if next_position != self.position else None
        if action is not None:
            self._pending_position = action
        return action
