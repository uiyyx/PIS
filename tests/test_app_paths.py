"""Tests for frozen and source resource-path resolution."""

from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path
from unittest import mock

from app_paths import bundled_resource_path


class AppPathsTests(unittest.TestCase):
    def test_uses_repo_root_when_not_frozen(self) -> None:
        expected = Path(__file__).resolve().parent.parent / "assets" / "iism_logo.png"
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertEqual(
                bundled_resource_path("assets", "iism_logo.png"),
                expected,
            )

    def test_uses_meipass_when_frozen(self) -> None:
        fake_root = Path("C:/temp/fake_meipass")
        with (
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch.object(sys, "_MEIPASS", str(fake_root), create=True),
        ):
            self.assertEqual(
                bundled_resource_path("assets", "iism_logo.png"),
                fake_root / "assets" / "iism_logo.png",
            )
            info_stream = importlib.import_module("02_CardioBanBLE_info_stream")
            bridge = info_stream.CardioBanBridgeProcess("00:80:E1:26:9B:7A")
            self.assertEqual(
                bridge.executable,
                fake_root
                / "CardioBan_connector_cpp"
                / "stream_bridge"
                / "out"
                / "x64"
                / "Release"
                / "CardioBanStreamBridge.exe",
            )


if __name__ == "__main__":
    unittest.main()
