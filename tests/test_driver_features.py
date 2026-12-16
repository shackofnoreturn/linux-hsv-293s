import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import driver


class DriverFeatureTests(unittest.TestCase):
    def test_confirmed_positions_map_to_v3_image_ids(self):
        expected = {
            (1, 1): 11, (1, 2): 12, (1, 3): 13, (1, 4): 14, (1, 5): 15,
            (2, 1): 6, (2, 2): 7, (2, 3): 8, (2, 4): 9, (2, 5): 10,
            (3, 1): 1, (3, 2): 2, (3, 3): 3, (3, 4): 4, (3, 5): 5,
        }
        for position, image_id in expected.items():
            self.assertEqual(driver.image_id_for_position(*position), image_id)

    def test_bat_and_image_reports_use_report_id_and_1024_byte_chunks(self):
        image = b"\xff\xd8ab"
        reports = driver.build_image_reports(image, 11)

        self.assertEqual(len(reports), 3)
        self.assertEqual(len(reports[0]), 1025)
        self.assertEqual(reports[0][:14], b"\x00CRT\x00\x00BAT\x00\x00\x00\x04\x0b")
        self.assertEqual(len(reports[1]), 1025)
        self.assertEqual(reports[1][:5], b"\x00\xff\xd8ab")
        self.assertEqual(reports[1][5:], bytes(1020))
        self.assertEqual(reports[2][:9], b"\x00CRT\x00\x00STP")

    def test_image_chunks_split_at_report_payload_size(self):
        image = bytes(range(256)) * 4 + b"tail"
        reports = driver.build_image_reports(image, 15)

        self.assertEqual(len(reports), 4)
        self.assertEqual(len(reports[1]), 1025)
        self.assertEqual(reports[1][1:], image[:1024])
        self.assertEqual(reports[2][1:5], b"tail")
        self.assertEqual(reports[2][5:], bytes(1020))

    def test_set_image_targets_only_selected_key_without_global_clear(self):
        read_fd, write_fd = os.pipe()
        image = b"\xff\xd8sample"
        try:
            count = driver.set_key_image(write_fd, image, 11)
            raw = bytearray()
            while len(raw) < count * 1025:
                raw.extend(os.read(read_fd, count * 1025 - len(raw)))
        finally:
            os.close(read_fd)
            os.close(write_fd)

        reports = [bytes(raw[i:i + 1025]) for i in range(0, len(raw), 1025)]
        self.assertEqual(count, 5)
        self.assertEqual(reports[0][:9], b"\x00CRT\x00\x00DIS")
        self.assertEqual(reports[1][:12], b"\x00CRT\x00\x00LIG\x00\x00\x64")
        self.assertEqual(reports[2][:14], b"\x00CRT\x00\x00BAT\x00\x00\x00\x08\x0b")
        self.assertEqual(reports[3][1:1 + len(image)], image)
        self.assertEqual(reports[4][:9], b"\x00CRT\x00\x00STP")

    def test_profile_validation_checks_brightness_position_and_command(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            path.write_text(
                json.dumps({
                    "version": 1,
                    "brightness": 60,
                    "keys": {
                        "1-1": {
                            "label": "Mic",
                            "image": "icons/mic.png",
                            "command": "notify-send 'Mic toggle'",
                        }
                    },
                }),
                encoding="utf-8",
            )
            profile = driver.load_profile(path)

            self.assertEqual(profile["brightness"], 60)
            self.assertEqual(profile["keys"]["1-1"]["label"], "Mic")
            self.assertEqual(profile["keys"]["1-1"]["command"], "notify-send 'Mic toggle'")

            path.write_text(
                json.dumps({"version": 1, "brightness": 60, "keys": {"4-1": {}}}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                driver.load_profile(path)

            path.write_text(
                json.dumps({"version": 1, "keys": {"01-1": {}}}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                driver.load_profile(path)

    def test_run_dispatches_configured_key_action(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            path.write_text(json.dumps({
                "version": 1,
                "keys": {"1-1": {"label": "Mic", "command": "notify-send 'Mic on'"}},
            }), encoding="utf-8")
            device = {"product": "M Box", "vendor_id": "6603", "product_id": "1014", "serial": None}
            interface = {"hidraw": [{"path": "/dev/hidraw-test"}]}

            def receive_key(fd, heartbeat, on_press, key_labels):
                self.assertTrue(heartbeat)
                self.assertEqual(key_labels, {"1-1": "Mic"})
                on_press(driver.KeyEvent(0x0d, 1, 1, True))

            with patch.object(driver.platform, "system", return_value="Linux"), \
                 patch.object(driver, "discover_device", return_value=device), \
                 patch.object(driver, "_find_vendor_interface", return_value=interface), \
                 patch.object(driver.os, "open", return_value=42), \
                 patch.object(driver.os, "close"), \
                 patch.object(driver, "apply_profile", return_value=2), \
                 patch.object(driver, "listen", side_effect=receive_key), \
                 patch.object(driver.subprocess, "Popen") as launch:
                self.assertEqual(driver.main(["run", str(path)]), 0)
            launch.assert_called_once_with(["notify-send", "Mic on"], cwd=path.parent)

    def test_run_profile_sends_brightness_and_resolved_key_image_without_clear(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            profile_path = Path(temporary_directory) / "config.json"
            profile_path.write_text("{}", encoding="utf-8")
            profile = {"version": 1, "brightness": 35, "keys": {}}
            read_fd, write_fd = os.pipe()
            try:
                count = driver.apply_profile(write_fd, profile_path, profile, initialize=False)
                raw = os.read(read_fd, count * 1025)
            finally:
                os.close(read_fd)
                os.close(write_fd)

        self.assertEqual(count, 2)
        self.assertEqual(raw[:9], b"\x00CRT\x00\x00DIS")
        self.assertEqual(raw[1025:1037], b"\x00CRT\x00\x00LIG\x00\x00\x23")


if __name__ == "__main__":
    unittest.main()

