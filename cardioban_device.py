"""Helpers for selecting the CardioBAN identified by its printed BLE address."""

from __future__ import annotations

import re
from collections.abc import Iterable

BLE_ADDRESS_PATTERN = re.compile(r"(?i)(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}")
BLE_ADDRESS_INPUT_SEPARATORS = re.compile(r"[:.\-\s]")


def normalize_ble_address(value: str) -> str:
    """Validate a 48-bit BLE address and return uppercase colon notation."""
    compact = BLE_ADDRESS_INPUT_SEPARATORS.sub("", value)
    if not re.fullmatch(r"(?i)[0-9a-f]{12}", compact):
        raise ValueError(
            "Enter the BLE address as six hexadecimal byte pairs, "
            "for example 00:80:E1:26:9B:7A."
        )
    return ":".join(
        compact[index : index + 2].upper()
        for index in range(0, 12, 2)
    )


def addresses_in_metadata(values: Iterable[str]) -> set[str]:
    """Extract normalized BLE addresses from LSL name/source metadata."""
    return {
        normalize_ble_address(match.group(0))
        for value in values
        for match in BLE_ADDRESS_PATTERN.finditer(value)
    }


def stream_matches_ble_address(stream: object, address: str) -> bool:
    """Check whether an LSL stream advertises the exact BLE address."""
    expected = normalize_ble_address(address)
    name = getattr(stream, "name")()
    source_id = getattr(stream, "source_id")()
    return expected in addresses_in_metadata((name, source_id))
