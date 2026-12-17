"""Shared experiment and resting-HR duration defaults and validation."""

from __future__ import annotations

import math

DEFAULT_EXPERIMENT_LENGTH_MINUTES = 60
DEFAULT_RESTING_HR_RETRIEVAL_MINUTES = 15
MIN_RESTING_HR_RETRIEVAL_MINUTES = 15


def parse_experiment_length_minutes(value: object) -> int:
    if isinstance(value, bool):
        raise ValueError(
            "Experiment length must be a positive whole number of minutes."
        )
    try:
        minutes = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(
            "Experiment length must be a positive whole number of minutes."
        ) from error
    if (
        not math.isfinite(minutes)
        or minutes <= 0
        or not minutes.is_integer()
        or not math.isfinite(minutes * 60.0)
    ):
        raise ValueError(
            "Experiment length must be a positive whole number of minutes."
        )
    return int(minutes)


def parse_resting_hr_retrieval_minutes(value: object) -> int:
    try:
        minutes = parse_experiment_length_minutes(value)
    except ValueError as error:
        raise ValueError(
            "Resting heart-rate retrieval must be a positive whole number "
            "of minutes."
        ) from error
    if minutes < MIN_RESTING_HR_RETRIEVAL_MINUTES:
        raise ValueError(
            "Resting heart-rate retrieval must be at least 15 minutes: "
            "10 minutes of quiet rest followed by 5 minutes of measurement."
        )
    return minutes
