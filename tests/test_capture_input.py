import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from mbox_streamdeck.device import capture_input
from mbox_streamdeck.device import driver

if os.name == "posix":
    import fcntl


class CaptureInputTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix", "capture tool requires Linux")
    def test_capture_save_creates_output_directory(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "captures" / "custom.json"
            capture_input._save_report(path, {"events": []})
            self.assertTrue(path.is_file())
            self.assertIn('"events"', path.read_text(encoding="utf-8"))

    def test_driver_decodes_all_confirmed_key_ids_and_states(self):
        expected_positions = {
            0x0D: (1, 1), 0x0A: (1, 2), 0x07: (1, 3), 0x04: (1, 4), 0x01: (1, 5),
            0x0E: (2, 1), 0x0B: (2, 2), 0x08: (2, 3), 0x05: (2, 4), 0x02: (2, 5),
            0x0F: (3, 1), 0x0C: (3, 2), 0x09: (3, 3), 0x06: (3, 4), 0x03: (3, 5),
        }
        for key_id, position in expected_positions.items():
            report = b"ACK\x00\x00OK\x00\x00" + bytes((key_id, 0x01)) + bytes(501)
            events = driver.parse_input_report(report)
            self.assertEqual(len(events), 1)
            self.assertEqual((events[0].row, events[0].column), position)
            self.assertTrue(events[0].pressed)

    def test_driver_parses_press_release_and_ignores_invalid_state(self):
        prefix = b"ACK\x00\x00OK\x00\x00"
        report = prefix + b"\x0d\x01" + prefix + b"\x0d\x00" + prefix + b"\x0d\x02"

        events = driver.parse_input_report(report)

        self.assertEqual(len(events), 2)
        self.assertEqual([event.pressed for event in events], [True, False])
        self.assertEqual([(event.row, event.column) for event in events], [(1, 1), (1, 1)])

    def test_driver_initialization_writes_exact_four_zero_padded_reports(self):
        with tempfile.TemporaryFile() as device:
            commands = driver.initialize_deck(device.fileno())
            device.seek(0)
            raw = device.read()

        reports = [raw[index:index + 1025] for index in range(0, len(raw), 1025)]
        self.assertEqual(commands, ["DIS", "LIG 100", "CLE all", "STP"])
        self.assertEqual([report[:13] for report in reports], [
            b"\x00CRT\x00\x00DIS\x00\x00\x00\x00",
            b"\x00CRT\x00\x00LIG\x00\x00\x64\x00",
            b"\x00CRT\x00\x00CLE\x00\x00\x00\xff",
            b"\x00CRT\x00\x00STP\x00\x00\x00\x00",
        ])

    @unittest.skipUnless(os.name == "posix", "non-blocking pipes use fcntl")
    def test_capture_window_keeps_reports_queued_before_window_start(self):
        read_fd, write_fd = os.pipe()
        fcntl.fcntl(read_fd, fcntl.F_SETFL, os.O_NONBLOCK)
        os.write(write_fd, b"\x41\x43\x4b\x00\x00\x4f\x4b\x00\x00\x01\x01")
        started_at = time.monotonic()

        try:
            events = capture_input.capture_window(
                {read_fd: {"name": "hidraw0", "interface": "00"}},
                duration=0.05,
                started_at=started_at,
            )
        finally:
            os.close(read_fd)
            os.close(write_fd)

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["hex"], "41434b00004f4b00000101")

    def test_key_mode_activation_writes_one_zero_padded_hidraw_report(self):
        read_fd, write_fd = os.pipe()
        try:
            written = capture_input._send_key_mode_activation(write_fd)
            report = os.read(read_fd, 2048)
        finally:
            os.close(read_fd)
            os.close(write_fd)

        self.assertEqual(written, 1025)
        self.assertEqual(len(report), 1025)
        self.assertEqual(report[:12], b"\x00CRT\x00\x00MOD\x00\x00\x31")
        self.assertEqual(report[12:], bytes(1025 - 12))

    def test_hsv293s_wake_writes_dis_without_clearing_panel(self):
        read_fd, write_fd = os.pipe()
        try:
            written = capture_input._send_hsv293s_screen_wake(write_fd)
            report = os.read(read_fd, 2048)
        finally:
            os.close(read_fd)
            os.close(write_fd)

        self.assertEqual(written, 1025)
        self.assertEqual(len(report), 1025)
        self.assertEqual(report[:9], b"\x00CRT\x00\x00DIS")
        self.assertEqual(report[9:], bytes(1025 - 9))

    def test_hsv293s_clear_all_frame_targets_all_screens(self):
        read_fd, write_fd = os.pipe()
        try:
            written = capture_input._send_output_command(
                write_fd, capture_input.HSV293S_CLEAR_ALL_COMMAND
            )
            report = os.read(read_fd, 2048)
        finally:
            os.close(read_fd)
            os.close(write_fd)

        self.assertEqual(written, 1025)
        self.assertEqual(report[:13], b"\x00CRT\x00\x00CLE\x00\x00\x00\xff")
        self.assertEqual(report[13:], bytes(1025 - 13))

    def test_mirabox_v3_init_matches_reference_startup_order(self):
        commands = capture_input.mirabox_v3_init_commands()

        self.assertEqual(
            [name for name, _ in commands],
            ["DIS", "LIG 100", "CLE all", "STP"],
        )
        self.assertEqual(
            [command for _, command in commands],
            [
                b"\x00CRT\x00\x00DIS",
                b"\x00CRT\x00\x00LIG\x00\x00\x64",
                b"\x00CRT\x00\x00CLE\x00\x00\x00\xff",
                b"\x00CRT\x00\x00STP",
            ],
        )

    @unittest.skipUnless(os.name == "posix", "non-blocking pipes use fcntl")
    def test_capture_window_records_read_only_input_bytes(self):
        read_fd, write_fd = os.pipe()
        fcntl.fcntl(read_fd, fcntl.F_SETFL, os.O_NONBLOCK)

        def send_sample():
            time.sleep(0.03)
            os.write(write_fd, b"\x02\xaa\x55")

        writer = threading.Thread(target=send_sample)
        writer.start()
        started_at = time.monotonic()
        try:
            events = capture_input.capture_window(
                {read_fd: {"name": "hidraw0", "interface": "00"}},
                duration=0.15,
                started_at=started_at,
            )
        finally:
            writer.join()
            os.close(read_fd)
            os.close(write_fd)

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["hex"], "02aa55")
        self.assertEqual(events[0]["length"], 3)
        self.assertEqual(events[0]["hidraw"], "hidraw0")
        self.assertEqual(events[0]["interface"], "00")
        self.assertIn("captured_at_utc", events[0])

    @unittest.skipUnless(os.name == "posix", "sysfs fixtures use colon-separated names")
    def test_discovers_matching_usb_hid_interface_and_hidraw_node(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            sysfs_root = root / "sys"
            dev_root = root / "dev"
            usb_root = sysfs_root / "bus/usb/devices"
            device_path = sysfs_root / "devices/usb1/1-5"
            interface_path = device_path / "1-5:1.0"
            hid_device_path = interface_path / "0003:6603:1014.0001"
            hid_device_path.mkdir(parents=True)
            dev_root.mkdir()

            (device_path / "idVendor").write_text("6603\n", encoding="utf-8")
            (device_path / "idProduct").write_text("1014\n", encoding="utf-8")
            (device_path / "bcdDevice").write_text("0002\n", encoding="utf-8")
            (device_path / "manufacturer").write_text("HOTSPOTEKUSB\n", encoding="utf-8")
            (device_path / "product").write_text("HOTSPOTEKUSB HID DEMO\n", encoding="utf-8")
            (device_path / "serial").write_text("4250D278113B\n", encoding="utf-8")
            (interface_path / "bInterfaceNumber").write_text("00\n", encoding="utf-8")
            (interface_path / "bInterfaceClass").write_text("03\n", encoding="utf-8")
            (hid_device_path / "report_descriptor").write_bytes(b"\x06\xa0\xff")

            usb_root.mkdir(parents=True)
            (usb_root / "1-5").symlink_to(device_path, target_is_directory=True)
            (usb_root / "1-5:1.0").symlink_to(interface_path, target_is_directory=True)

            hidraw_class = sysfs_root / "class/hidraw"
            hidraw_class.mkdir(parents=True)
            hidraw_device = hidraw_class / "hidraw0"
            hidraw_device.mkdir()
            (hidraw_device / "device").symlink_to(hid_device_path, target_is_directory=True)

            device = capture_input.discover_device(
                sysfs_root=sysfs_root, dev_root=dev_root
            )

        self.assertIsNotNone(device)
        self.assertEqual(device["manufacturer"], "HOTSPOTEKUSB")
        self.assertEqual(device["product"], "HOTSPOTEKUSB HID DEMO")
        self.assertEqual(device["serial"], "4250D278113B")
        self.assertEqual(device["interfaces"][0]["number"], "00")
        self.assertEqual(device["interfaces"][0]["report_descriptor"]["hex"], "06a0ff")
        self.assertEqual(
            device["interfaces"][0]["hidraw"][0]["path"], str(dev_root / "hidraw0")
        )


if __name__ == "__main__":
    unittest.main()

