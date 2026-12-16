from __future__ import annotations

import unittest

from cardioban_device import (
    addresses_in_metadata,
    normalize_ble_address,
    stream_matches_ble_address,
)


class _StreamInfo:
    def __init__(self, name: str, source_id: str = "") -> None:
        self._name = name
        self._source_id = source_id

    def name(self) -> str:
        return self._name

    def source_id(self) -> str:
        return self._source_id


class CardioBanDeviceTests(unittest.TestCase):
    def test_normalizes_sticker_address(self) -> None:
        self.assertEqual(
            normalize_ble_address("00:80:e1:26:9b:7a"),
            "00:80:E1:26:9B:7A",
        )
        self.assertEqual(
            normalize_ble_address("0080.E126.9B7A"),
            "00:80:E1:26:9B:7A",
        )

    def test_rejects_malformed_ble_addresses(self) -> None:
        with self.assertRaises(ValueError):
            normalize_ble_address("PLUX20177A")

    def test_extracts_only_complete_ble_addresses(self) -> None:
        self.assertEqual(
            addresses_in_metadata(
                ["PLUX:legacy:00:80:E1:26:9B:7A:Biosignal"]
            ),
            {"00:80:E1:26:9B:7A"},
        )

    def test_matches_exact_address_from_lsl_metadata(self) -> None:
        stream = _StreamInfo(
            "PLUX:legacy:00:80:E1:26:9B:7A:Biosignal"
        )

        self.assertTrue(
            stream_matches_ble_address(stream, "00:80:E1:26:9B:7A")
        )
        self.assertFalse(
            stream_matches_ble_address(stream, "00:80:E1:26:9B:7B")
        )


if __name__ == "__main__":
    unittest.main()
