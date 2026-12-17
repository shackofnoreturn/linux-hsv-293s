import json
import errno
import os
import queue
import random
import subprocess
import tempfile
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import ANY, patch

try:
    from PIL import Image
except ImportError:
    Image = None

from mbox_streamdeck.device import driver
from mbox_streamdeck.device import key_render
from mbox_streamdeck.runtime.deck_runtime import DeckRuntime
from mbox_streamdeck.runtime.deck_types import Frame


class DriverFeatureTests(unittest.TestCase):
    def test_initial_profile_upload_renders_key_label_at_selected_size(self):
        profile = {"brightness": 75, "font_size": "Big", "keys": {"1-1": {"image": "icon.png", "label": "Play"}}}
        with patch.object(driver, "_write_all"), patch.object(driver, "key_image_jpeg", return_value=b"jpeg") as render, patch.object(driver, "set_key_image", return_value=3) as upload:
            driver.apply_profile(42, Path("/profile/config.json"), profile, initialize=False, runtime=DeckRuntime(None))
        render.assert_called_once_with(Path("/profile/config.json"), profile["keys"]["1-1"], "Big", None)
        upload.assert_called_once_with(42, b"jpeg", driver.image_id_for_position(1, 1), wake=False)

    def test_font_size_defaults_and_rejects_invalid_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            path.write_text(json.dumps({"version": 1}), encoding="utf-8")
            self.assertEqual(driver.load_profile(path)["font_size"], "Medium")
            for value in ("Small", "Medium", "Big"):
                path.write_text(json.dumps({"version": 1, "font_size": value}), encoding="utf-8")
                self.assertEqual(driver.load_profile(path)["font_size"], value)
            path.write_text(json.dumps({"version": 1, "font_size": "Huge"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                driver.load_profile(path)

    def test_font_size_and_label_edits_redraw_only_affected_keys(self):
        old = {"brightness": 100, "font_size": "Small", "keys": {"1-1": {"image": "icon.png", "label": "Play"}}}
        new = {"brightness": 100, "font_size": "Big", "keys": {"1-1": {"image": "icon.png", "label": "Play"}}}
        with patch.object(driver, "key_image_jpeg", return_value=b"jpeg") as render, patch.object(driver, "set_key_image") as upload:
            driver.update_profile(42, Path("/profile/config.json"), old, new, DeckRuntime(None))
        render.assert_called_once_with(Path("/profile/config.json"), new["keys"]["1-1"], "Big", None)
        upload.assert_called_once_with(42, b"jpeg", driver.image_id_for_position(1, 1), wake=False)

    def test_side_widget_font_change_refreshes_enabled_sections(self):
        now = datetime(2026, 12, 16, 12, 34)
        with patch.object(driver, "render_side_widget", return_value=b"jpeg") as render, patch.object(driver, "set_key_image") as upload:
            driver.update_side_widgets(42, ["Clock", "Off", "Off"], ["Clock", "Off", "Off"], now, refresh=True, font_size="Big")
        render.assert_called_once_with("Clock", now, "Big")
        upload.assert_called_once_with(42, b"jpeg", 16, wake=False)

    @unittest.skipIf(Image is None, "Pillow is required")
    def test_label_only_and_long_text_render_within_key(self):
        for size in ("Small", "Medium", "Big"):
            for label in ("Mute microphone", "A very long device label that needs to fit"):
                with Image.open(BytesIO(key_render.encode_key_image(None, label, size))) as image:
                    self.assertEqual(image.size, (112, 112))
                    self.assertEqual(image.format, "JPEG")

    @unittest.skipIf(Image is None, "Pillow is required")
    def test_device_text_sizes_grow_and_key_label_is_visible(self):
        from PIL import ImageDraw
        canvas = Image.new("RGB", (112, 112))
        draw = ImageDraw.Draw(canvas)
        sizes = [key_render.fitted_font(draw, "12:34", size, 106, 60).size for size in (16, 24, 32)]
        self.assertEqual(sizes, [16, 24, 32])
        with Image.open(BytesIO(key_render.encode_key_image(None, "Play", "Big"))) as image:
            self.assertGreater(sum(1 for pixel in image.convert("RGB").getdata() if min(pixel) > 180), 10)

    def test_run_dispatches_feature_from_key_press(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            path.write_text(json.dumps({"version": 1, "keys": {"1-1": {"feature": "dice"}}}), encoding="utf-8")
            device = {"product": "M Box", "vendor_id": "6603", "product_id": "1014", "serial": None}
            interface = {"hidraw": [{"path": "/dev/hidraw-test"}]}

            state_file = Path(temporary_directory) / "deck-state.json"

            def receive_key(fd, heartbeat, on_key, key_labels, on_tick):
                on_key(driver.KeyEvent(0x0d, 1, 1, True))
                on_key(driver.KeyEvent(0x0d, 1, 1, False))

            with patch.object(driver.platform, "system", return_value="Linux"), \
                 patch.object(driver, "discover_device", return_value=device), \
                 patch.object(driver, "_find_vendor_interface", return_value=interface), \
                 patch.object(driver.os, "open", return_value=42), \
                 patch.object(driver.os, "close"), \
                 patch.object(driver.os, "O_NONBLOCK", 0, create=True), \
                 patch.object(driver, "default_state_file", return_value=state_file), \
                 patch.object(driver, "apply_profile", return_value=2), \
                 patch.object(driver, "listen", side_effect=receive_key), \
                 patch.object(driver, "set_key_image") as upload:
                self.assertEqual(driver.main(["run", str(path)]), 0)
            upload.assert_called_once_with(42, ANY, driver.image_id_for_position(1, 1), wake=False)

    def test_feature_actions_validate_and_restore_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            path.write_text(json.dumps({"version": 1, "keys": {"1-1": {"feature": "dice"}}}), encoding="utf-8")
            profile = driver.load_profile(path)
            self.assertEqual(profile["keys"]["1-1"]["feature"], "dice")
            path.write_text(json.dumps({"version": 1, "keys": {"1-1": {"feature": "coin", "command": "echo hi"}}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                driver.load_profile(path)
            with patch.object(driver, "_write_all") as write:
                driver.update_profile(42, path, profile, {"brightness": 100, "keys": {}}, DeckRuntime(None))
            self.assertEqual(write.call_args_list[0].args[1], driver.build_clear_report(driver.image_id_for_position(1, 1)))

    @unittest.skipIf(Image is None, "Pillow is required")
    def test_feature_result_is_a_key_sized_jpeg(self):
        entry = {"feature": "coin", "options": {}}
        frame = Frame(caption="COIN", value="HEADS")
        with Image.open(BytesIO(driver.key_image_jpeg(Path("/profile/config.json"), entry, "Medium", frame))) as image:
            self.assertEqual(image.size, (112, 112))
            self.assertEqual(image.format, "JPEG")

    def test_feature_action_uploads_result_to_selected_key(self):
        runtime = DeckRuntime(None, clock=lambda: 0.0, rng=random.Random(1))
        entry = {"feature": "coin", "options": {}}
        runtime.set_keys({"2-2": entry})
        runtime.press("2-2")
        outcome = runtime.release("2-2")
        with patch.object(driver, "set_key_image", return_value=2) as upload:
            driver.draw_key(42, Path("/profile/config.json"), "2-2", entry, "Medium", outcome.frame)
        upload.assert_called_once_with(42, ANY, driver.image_id_for_position(2, 2), wake=False)

    def test_input_parser_decodes_known_keys_and_ignores_malformed_states(self):
        report = b"noise" + driver.ACK_PREFIX + bytes([0x0D, 0x01]) + driver.ACK_PREFIX + bytes([0xFF, 0x02])

        self.assertEqual(
            driver.parse_input_report(report),
            [driver.KeyEvent(0x0D, 1, 1, True)],
        )

    @unittest.skipIf(Image is None, "Pillow is required")
    def test_encode_key_image_normalizes_geometry_and_format(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "wide.png"
            Image.new("RGBA", (240, 120), (255, 0, 0, 128)).save(path)

            encoded = driver.key_image_jpeg(Path(temporary_directory) / "config.json", {"image": str(path)}, "Medium")

        with Image.open(BytesIO(encoded)) as image:
            self.assertEqual(image.size, (key_render.KEY_SIZE, key_render.KEY_SIZE))
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.mode, "RGB")

    def test_packet_builders_reject_invalid_image_ids_and_empty_data(self):
        with self.assertRaises(ValueError):
            driver.build_bat_report(b"jpeg", 0)
        with self.assertRaises(ValueError):
            driver.build_bat_report(b"", 1)
        with self.assertRaises(ValueError):
            driver.build_clear_report(19)

    def test_memory_widget_reports_usage_and_missing_data(self):
        with patch.object(Path, "read_text", return_value="MemTotal: 1000 kB\nMemAvailable: 350 kB\n"):
            self.assertEqual(driver.memory_usage(), "RAM 65%")
        with patch.object(Path, "read_text", side_effect=OSError("unavailable")):
            self.assertEqual(driver.memory_usage(), "RAM --")

    def test_cpu_and_audio_widgets_report_mocked_status(self):
        with patch.object(driver.os, "getloadavg", create=True, return_value=(1.25, 0.5, 0.25)):
            self.assertEqual(driver.cpu_status(), "CPU 1.25")
        with patch.object(driver.subprocess, "run", side_effect=[
            type("Result", (), {"stdout": "Volume: 0.50 [MUTED]"})(),
            type("Result", (), {"stdout": "Playing\n"})(),
        ]):
            self.assertEqual(driver.audio_status(), "M P")

    def test_profile_switch_target_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            for entry in ({"switch_profile": "../other"}, {"switch_profile": "Work", "command": "echo hi"}):
                path.write_text(json.dumps({"version": 1, "keys": {"1-1": entry}}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    driver.load_profile(path)

    def test_action_sequence_validation_and_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            path.write_text(json.dumps({"version": 1, "keys": {"1-1": {"actions": ["notify-send one", "notify-send 'two words'"]}}}), encoding="utf-8")
            profile = driver.load_profile(path)
            runtime = DeckRuntime(None)
            runtime.set_keys(profile["keys"])
            outcome = runtime.press("1-1")
            with patch.object(driver.subprocess, "Popen") as launch:
                driver.perform_effects(outcome, path, queue.Queue())
            self.assertEqual([call.args[0] for call in launch.call_args_list], [["notify-send", "one"], ["notify-send", "two words"]])
            path.write_text(json.dumps({"version": 1, "keys": {"1-1": {"actions": ["'unterminated"]}}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                driver.load_profile(path)

    def test_listener_reports_device_removal(self):
        with patch.object(driver.select, "select", return_value=([42], [], [])), patch.object(driver.os, "read", side_effect=OSError(errno.EIO, "I/O error")):
            with self.assertRaisesRegex(OSError, "Device disconnected"):
                driver.listen(42)

    def test_side_widgets_are_opt_in_and_use_documented_ids(self):
        now = datetime(2026, 12, 16, 12, 34)
        with patch.object(driver, "render_side_widget", return_value=b"jpeg"), patch.object(driver, "set_key_image") as upload, patch.object(driver, "_write_all") as write:
            driver.update_side_widgets(42, ["Off"] * 3, ["Off"] * 3, now)
            upload.assert_not_called()
            write.assert_not_called()
            driver.update_side_widgets(42, ["Off"] * 3, ["Clock", "Off", "Date"], now)
            self.assertEqual([call.args[2] for call in upload.call_args_list], [16, 18])
            driver.update_side_widgets(42, ["Clock", "Off", "Date"], ["Off", "Off", "Date"], now)
            self.assertEqual(write.call_args_list[0].args[1], driver.build_clear_report(16))

    def test_invalid_side_widgets_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            path.write_text(json.dumps({"version": 1, "side_widgets": ["Clock"]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                driver.load_profile(path)

    def test_confirmed_positions_map_to_v3_image_ids(self):
        expected = {(2, 2): 11, (3, 4): 6, (3, 2): 12}
        for position, image_id in expected.items():
            self.assertEqual(driver.image_id_for_position(*position), image_id)

    def test_profile_update_only_writes_changed_brightness_and_images(self):
        previous = {"brightness": 30, "keys": {"1-1": {"image": "old.png"}, "2-2": {"image": "remove.png"}}}
        current = {"brightness": 70, "keys": {"1-1": {"image": "new.png"}}}
        with patch.object(driver, "_write_all") as write, patch.object(driver, "key_image_jpeg", return_value=b"jpeg"), patch.object(driver, "set_key_image") as upload:
            driver.update_profile(42, Path("/profile/config.json"), previous, current, DeckRuntime(None))
        upload.assert_called_once_with(42, b"jpeg", driver.image_id_for_position(1, 1), wake=False)
        reports = [call.args[1] for call in write.call_args_list]
        self.assertIn(driver._output_report(b"LIG", brightness=70), reports)
        self.assertIn(driver.build_clear_report(driver.image_id_for_position(2, 2)), reports)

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
        image = b"\xff\xd8sample"
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "reports.bin"
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0))
            try:
                count = driver.set_key_image(fd, image, 11)
            finally:
                os.close(fd)
            raw = path.read_bytes()

        self.assertEqual(len(raw), count * 1025)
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

            def receive_key(fd, heartbeat, on_key, key_labels, on_tick):
                self.assertTrue(heartbeat)
                self.assertEqual(key_labels, {"1-1": "Mic"})
                on_key(driver.KeyEvent(0x0d, 1, 1, True))

            with patch.object(driver.platform, "system", return_value="Linux"), \
                 patch.object(driver, "discover_device", return_value=device), \
                 patch.object(driver, "_find_vendor_interface", return_value=interface), \
                 patch.object(driver.os, "open", return_value=42), \
                 patch.object(driver.os, "close"), \
                 patch.object(driver.os, "O_NONBLOCK", 0, create=True), \
                 patch.object(driver, "default_state_file", return_value=Path(temporary_directory) / "deck-state.json"), \
                 patch.object(driver, "apply_profile", return_value=2), \
                 patch.object(driver, "listen", side_effect=receive_key), \
                 patch.object(driver.subprocess, "Popen") as launch:
                self.assertEqual(driver.main(["run", str(path)]), 0)
            launch.assert_called_once_with(["notify-send", "Mic on"], cwd=path.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)

    def test_profile_apply_sends_display_off_then_brightness(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            profile_path = Path(temporary_directory) / "config.json"
            profile_path.write_text("{}", encoding="utf-8")
            profile = {"version": 1, "brightness": 35, "keys": {}}
            report_path = Path(temporary_directory) / "reports.bin"
            fd = os.open(report_path, os.O_WRONLY | os.O_CREAT | getattr(os, "O_BINARY", 0))
            try:
                count = driver.apply_profile(fd, profile_path, profile, initialize=False, runtime=DeckRuntime(None))
            finally:
                os.close(fd)
            raw = report_path.read_bytes()

        self.assertEqual(count, 2)
        self.assertEqual(raw[:9], b"\x00CRT\x00\x00DIS")
        self.assertEqual(raw[1025:1037], b"\x00CRT\x00\x00LIG\x00\x00\x23")

    @unittest.skipIf(Image is None, "Pillow is required")
    def test_key_image_resolves_profile_relative_paths(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            profile_path = Path(temporary_directory) / "config.json"
            (Path(temporary_directory) / "icons").mkdir()
            Image.new("RGB", (64, 64), (255, 0, 0)).save(Path(temporary_directory) / "icons" / "red.png")
            encoded = driver.key_image_jpeg(profile_path, {"label": "", "image": "icons/red.png"}, "Medium")

        with Image.open(BytesIO(encoded)) as image:
            red, green, blue = image.convert("RGB").getpixel((10, 10))
        self.assertTrue(red > 200 and green < 80 and blue < 80)

    def test_command_only_catalog_key_draws_its_icon(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            path.write_text(json.dumps({"version": 1, "keys": {"1-1": {"command": "playerctl play-pause"}}}), encoding="utf-8")
            profile = driver.load_profile(path)
            with patch.object(driver, "_write_all"), patch.object(driver, "set_key_image", return_value=2) as upload:
                driver.apply_profile(42, path, profile, initialize=False, runtime=DeckRuntime(None))
        upload.assert_called_once_with(42, ANY, driver.image_id_for_position(1, 1), wake=False)

    def test_changing_a_catalog_command_redraws_the_key(self):
        previous = {"brightness": 100, "keys": {"1-1": {"label": "", "image": "", "command": "playerctl play-pause"}}}
        current = {"brightness": 100, "keys": {"1-1": {"label": "", "image": "", "command": "playerctl next"}}}
        with patch.object(driver, "_write_all"), patch.object(driver, "set_key_image", return_value=2) as upload:
            driver.update_profile(42, Path("/profile/config.json"), previous, current, DeckRuntime(None))
        upload.assert_called_once_with(42, ANY, driver.image_id_for_position(1, 1), wake=False)


if __name__ == "__main__":
    unittest.main()

