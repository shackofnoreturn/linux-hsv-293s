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

from tools import probe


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

    @unittest.skipUnless(os.name == "posix", "sysfs fixtures use colon-separated names")
    def test_linux_usb_topology_path_includes_sysfs_and_report_descriptor(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            sysfs_root = Path(temporary_directory)
            usb_device_path = sysfs_root / "devices/1-5"
            interface_path = usb_device_path / "1-5:1.0"
            hid_device_path = interface_path / "0003:6603:1014.0001"
            hid_device_path.mkdir(parents=True)
            (interface_path / "bInterfaceNumber").write_text("00\n", encoding="utf-8")
            (usb_device_path / "idVendor").write_text("6603\n", encoding="utf-8")
            (usb_device_path / "idProduct").write_text("1014\n", encoding="utf-8")
            (usb_device_path / "serial").write_text("device-serial\n", encoding="utf-8")
            interface_link = sysfs_root / "bus/usb/devices/1-5:1.0"
            interface_link.parent.mkdir(parents=True)
            interface_link.symlink_to(interface_path, target_is_directory=True)
            (hid_device_path / "report_descriptor").write_bytes(
                b"\x05\x01\x09\x06"
            )
            (hid_device_path / "uevent").write_text(
                "HID_ID=0003:00006603:00001014\n", encoding="utf-8"
            )

            with patch("tools.probe.platform.system", return_value="Linux"):
                metadata = probe._linux_sysfs_metadata(
                    {"path": "1-5:1.0"}, sysfs_root=sysfs_root
                )

        self.assertIsNotNone(metadata)
        self.assertEqual(metadata["ancestors"][0]["attributes"]["bInterfaceNumber"], "00")
        usb_device = next(
            item for item in metadata["ancestors"] if "idVendor" in item["attributes"]
        )
        self.assertEqual(usb_device["attributes"]["idVendor"], "6603")
        self.assertEqual(usb_device["attributes"]["serial"], "device-serial")
        self.assertEqual(metadata["report_descriptor"]["hex"], "05010906")
        self.assertEqual(metadata["report_descriptor"]["length"], 4)
        self.assertIn("HID_ID", metadata["report_descriptor"]["hid_device_attributes"]["uevent"])


if __name__ == "__main__":
    unittest.main()

