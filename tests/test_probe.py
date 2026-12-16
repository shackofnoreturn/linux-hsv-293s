import contextlib
import io
import json
import sys
import types
import unittest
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
            {"vendor_id": 0x6603, "product_id": 0x1014, "product_string": "HOTSPOTEKUSB HID DEMO"},
            {"vendor_id": 0x1234, "product_id": 0x0001, "product_string": "Other"},
        ]
        fake_hid = types.SimpleNamespace(enumerate=lambda: devices)
        output = io.StringIO()

        with patch.dict(sys.modules, {"hid": fake_hid}), contextlib.redirect_stdout(output):
            result = probe.main(["--match", "hotspotek", "--json"])

        self.assertEqual(result, 0)
        self.assertEqual(json.loads(output.getvalue()), [devices[0]])


if __name__ == "__main__":
    unittest.main()

