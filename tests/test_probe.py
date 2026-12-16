import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import probe


class ProbeTests(unittest.TestCase):
    def test_match_is_case_insensitive_across_device_names(self):
        device = {
            "manufacturer_string": "Hotspotek",
            "product_string": "HOTSPOTEKUSB HID DEMO",
        }

        self.assertTrue(probe._matches(device, "hotspotekusb hid demo"))
        self.assertFalse(probe._matches(device, "M Box"))

    def test_json_output_filters_and_sorts_devices(self):
        devices = [
            {
                "vendor_id": 0x6603,
                "product_id": 0x1014,
                "product_string": b"HOTSPOTEKUSB HID DEMO",
                "serial_number": b"device-serial",
            },
            {"vendor_id": 0x1234, "product_id": 0x0001, "product_string": "Other"},
        ]
        fake_hid = types.SimpleNamespace(enumerate=lambda: devices)
        output = io.StringIO()

        with tempfile.TemporaryDirectory() as temporary_directory:
            previous_directory = os.getcwd()
            os.chdir(temporary_directory)
            try:
                with patch.dict(sys.modules, {"hid": fake_hid}), contextlib.redirect_stdout(output):
                    result = probe.main(["--match", "hotspotek", "--json"])

                self.assertEqual(result, 0)
                report_path = Path("probe-results.json")
                self.assertTrue(report_path.is_file())
                saved_report = json.loads(report_path.read_text(encoding="utf-8"))
            finally:
                os.chdir(previous_directory)

        console_report = json.loads(output.getvalue())
        expected_device = {
            "vendor_id": 0x6603,
            "product_id": 0x1014,
            "product_string": "HOTSPOTEKUSB HID DEMO",
            "serial_number": "device-serial",
        }
        self.assertEqual(saved_report["devices"][0]["hidapi"], expected_device)
        self.assertEqual(console_report, saved_report)
        self.assertIn("captured_at_utc", saved_report)

    def test_linux_sysfs_metadata_includes_serial_and_report_descriptor(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            device_path = Path(temporary_directory) / "hid-device"
            device_path.mkdir()
            (device_path / "report_descriptor").write_bytes(b"\x05\x01\x09\x06")
            (device_path / "serial").write_text("device-serial\n", encoding="utf-8")

            with patch("probe.platform.system", return_value="Linux"), patch.object(
                Path, "resolve", return_value=device_path
            ):
                metadata = probe._linux_sysfs_metadata({"path": "/dev/hidraw0"})

        self.assertIsNotNone(metadata)
        self.assertEqual(metadata["ancestors"][0]["attributes"]["serial"], "device-serial")
        self.assertEqual(metadata["report_descriptor"]["hex"], "05010906")
        self.assertEqual(metadata["report_descriptor"]["length"], 4)


if __name__ == "__main__":
    unittest.main()

