import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

try:
    import tkinter as tk
    from PIL import Image
    import gui
except ImportError:
    tk = None

import driver


@unittest.skipIf(tk is None, "Tk and Pillow are required")
class GraphicalEditorTests(unittest.TestCase):
    def test_device_font_size_is_saved_and_exported(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            editor = gui.ProfileEditor(root, path, gui._default_profile())
            self.assertEqual(editor.font_size.get(), "Medium")
            editor.font_size.set("Big")
            self.assertTrue(editor.save())
            self.assertEqual(driver.load_profile(path)["font_size"], "Big")
            archive = path.parent / "profile.zip"
            gui.export_profile(archive, path)
            imported = gui.import_profile(archive, path.parent / "imported" / "config.json")
            self.assertEqual(imported["font_size"], "Big")

    def test_new_install_uses_starter_but_existing_blank_profile_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            with patch.object(gui.tk, "Tk"), patch.object(gui, "ProfileEditor") as editor:
                self.assertEqual(gui.main(["--config", str(path)]), 0)
            profile = editor.call_args.args[2]
            self.assertEqual(set(profile["keys"]), {f"{row}-{column}" for row in range(1, 4) for column in range(1, 6)})
            self.assertEqual(profile["keys"]["1-2"]["command"], gui.PRESET_ACTIONS["Play / pause"])
            self.assertEqual(profile["keys"]["2-2"]["command"], gui.PRESET_ACTIONS["Mute audio"])
            self.assertEqual(profile["keys"]["2-4"]["command"], gui.PRESET_ACTIONS["Open terminal"])
            self.assertEqual(profile["keys"]["2-5"]["command"], gui.PRESET_ACTIONS["Lock screen"])
            self.assertEqual(profile["keys"]["3-4"]["feature"], "dice")
            self.assertEqual(profile["keys"]["3-5"]["feature"], "coin")
            for entry in profile["keys"].values():
                self.assertTrue(Path(entry["image"]).is_file())
            path.write_text(json.dumps({"version": 1, "brightness": 40, "keys": {}}), encoding="utf-8")
            with patch.object(gui.tk, "Tk"), patch.object(gui, "ProfileEditor") as editor:
                self.assertEqual(gui.main(["--config", str(path)]), 0)
            self.assertEqual(editor.call_args.args[2]["keys"], {})
            self.assertEqual(editor.call_args.args[2]["brightness"], 40)

    def test_starter_layout_requires_confirmation_and_preserves_settings(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            editor = gui.ProfileEditor(root, path, gui._default_profile())
            editor.label.set("Existing key")
            editor.brightness.set(35)
            editor.side_widgets[0].set("Clock")
            with patch.object(gui.messagebox, "askyesno", return_value=False):
                editor.load_starter_layout()
            self.assertEqual(editor.label.get(), "Existing key")
            with patch.object(gui.messagebox, "askyesno", return_value=True):
                editor.load_starter_layout()
            saved = driver.load_profile(path)
            self.assertEqual(saved["keys"]["1-2"]["command"], gui.PRESET_ACTIONS["Play / pause"])
            self.assertEqual(len(saved["keys"]), 15)
            self.assertEqual(saved["keys"]["3-4"]["feature"], "dice")
            self.assertEqual(saved["keys"]["3-5"]["feature"], "coin")
            self.assertEqual(saved["brightness"], 35)
            self.assertEqual(saved["side_widgets"][0], "Clock")

    def test_builtin_picker_cancel_preserves_selection(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.update()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            editor = gui.ProfileEditor(root, Path(temporary_directory) / "config.json", gui._default_profile())
            editor.image.set("existing.png")
            editor.choose_builtin()
            root.update()
            dialog = next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel) and child.title() == "Choose an icon")
            footer = next(child for child in dialog.winfo_children() if isinstance(child, gui.ttk.Frame))
            cancel = next(child for child in footer.winfo_children() if isinstance(child, gui.ttk.Button) and child.cget("text") == "Cancel")
            cancel.invoke()
            self.assertFalse(dialog.winfo_exists())
            self.assertEqual(editor.image.get(), "existing.png")
            editor.choose_builtin()
            root.update()
            dialog = next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel) and child.title() == "Choose an icon")
            dialog.focus_force()
            root.update()
            dialog.event_generate("<Escape>")
            root.update()
            self.assertFalse(dialog.winfo_exists())
            self.assertEqual(editor.image.get(), "existing.png")

    def test_delete_profile_retains_file_if_switch_fails(self):
        from unittest.mock import Mock
        editor = gui.ProfileEditor.__new__(gui.ProfileEditor)
        editor.current_profile_name = "Work"
        editor.profile_name = Mock()
        editor.root = Mock()
        editor.switch_profile = Mock(return_value=False)
        editor.profile_file = Mock()
        with patch.object(gui.messagebox, "askyesno", return_value=True):
            editor.delete_profile()
        editor.profile_file.assert_not_called()

    def test_delete_profile_switches_to_default_and_preserves_images(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            image = path.parent / "picture.png"
            Image.new("RGB", (12, 12), "red").save(image)
            editor = gui.ProfileEditor(root, path, gui._default_profile())
            self.assertEqual(str(editor.delete_profile_button.cget("state")), "disabled")
            editor.label.set("Default key")
            with patch.object(gui.simpledialog, "askstring", return_value="Work"):
                editor.new_profile()
            editor.image.set(str(image))
            self.assertTrue(editor.save())
            saved_image = path.parent / driver.load_profile(path)["keys"]["1-1"]["image"]
            profile_path = editor.profile_file("Work")
            with patch.object(gui.messagebox, "askyesno", return_value=False):
                editor.delete_profile()
            self.assertTrue(profile_path.exists())
            self.assertEqual(editor.current_profile_name, "Work")
            with patch.object(gui.messagebox, "askyesno", return_value=True):
                editor.delete_profile()
            self.assertFalse(profile_path.exists())
            self.assertTrue(saved_image.exists())
            self.assertEqual(editor.current_profile_name, "Default")
            self.assertEqual(driver.load_profile(path)["keys"]["1-1"]["label"], "Default key")
            self.assertEqual((path.parent / "active-profile").read_text().strip(), "Default")
            self.assertNotIn("Work", editor.profile_menu.cget("values"))
            self.assertEqual(str(editor.delete_profile_button.cget("state")), "disabled")
            with patch.object(gui.messagebox, "askyesno") as confirm:
                editor.delete_profile()
            confirm.assert_not_called()

    def test_theme_styles_tabs_and_dropdowns_in_both_modes(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        for dark in (True, False):
            colors = gui.apply_theme(root, dark)
            style = gui.ttk.Style(root)
            self.assertEqual(root.cget("background"), colors["background"])
            self.assertEqual(style.lookup("TNotebook.Tab", "foreground"), colors["foreground"])
            self.assertEqual(style.lookup("TCombobox", "fieldbackground", ("readonly",)), colors["surface"])

    def test_action_gallery_tiles_and_default_icons(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.update()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            editor = gui.ProfileEditor(root, Path(temporary_directory) / "config.json", gui._default_profile())
            editor.open_action_dialog()
            root.update()
            names = [name for actions in gui.ACTION_CATEGORIES.values() for name in actions]
            self.assertEqual(set(editor.action_tiles), set(names))
            self.assertEqual(set(gui.ACTION_DETAILS), set(names))
            self.assertGreaterEqual(editor.action_dialog.winfo_width(), 620)
            self.assertEqual(editor.action_tabs.index("end"), len(gui.ACTION_CATEGORIES))
            for name in names:
                description, icon = gui.ACTION_DETAILS[name]
                self.assertTrue(description)
                self.assertTrue((Path(gui.__file__).parent / "icons" / f"{icon}.png").is_file())
                self.assertTrue(editor.action_tiles[name].cget("image"))
            editor.choose_action("Roll a die")
            self.assertEqual(Path(editor.image.get()).name, "play.png")
            editor.image.set("/custom/image.png")
            editor.choose_action("Flip a coin")
            self.assertEqual(editor.image.get(), "/custom/image.png")

    def test_fun_action_can_be_configured_and_reloaded(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.update()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            editor = gui.ProfileEditor(root, path, gui._default_profile())
            editor.open_action_dialog()
            root.update()
            self.assertEqual(editor.action_dialog.state(), "normal")
            editor.action_category.set("Fun")
            editor.category_selected()
            self.assertEqual(editor.action.get(), "Roll a die")
            self.assertTrue(editor.save())
            self.assertEqual(driver.load_profile(path)["keys"]["1-1"]["feature"], "dice")
            editor.select_key("1-2")
            editor.select_key("1-1")
            self.assertEqual(editor.action.get(), "Roll a die")

    def test_fun_action_survives_profile_export(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "source.json"
            profile = {"version": 1, "brightness": 100, "keys": {"1-1": {"label": "Coin", "feature": "coin"}}}
            gui.save_profile(source, profile)
            archive = root / "profile.zip"
            gui.export_profile(archive, source)
            imported = gui.import_profile(archive, root / "imported" / "profile.json")
            self.assertEqual(imported["keys"]["1-1"]["feature"], "coin")

    def test_deck_key_switches_to_named_profile(self):
        patcher = patch.object(gui.messagebox, "showerror", side_effect=lambda title, message, **kwargs: self.fail(f"{title}: {message}"))
        patcher.start()
        self.addCleanup(patcher.stop)
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            editor = gui.ProfileEditor(root, path, gui._default_profile())
            editor.label.set("Default key")
            with patch.object(gui.simpledialog, "askstring", return_value="Work"):
                editor.new_profile()
            editor.label.set("Work key")
            self.assertTrue(editor.save())
            editor.profile_name.set("Default")
            editor.switch_profile()
            editor.action.set("Switch profile...")
            with patch.object(gui.simpledialog, "askstring", return_value="Work"):
                editor.action_selected()
            self.assertTrue(editor.save())
            entry = driver.load_profile(path)["keys"]["1-1"]
            self.assertEqual(entry["switch_profile"], "Work")
            driver._launch_profile_action(path, "1-1", entry)
            editor.check_profile_switch_request()
            self.assertEqual(editor.current_profile_name, "Work")
            self.assertEqual(editor.label.get(), "Work key")
            self.assertEqual(driver.load_profile(editor.profile_file("Default"))["keys"]["1-1"]["label"], "Default key")

    def test_diagnostics_do_not_export_serial_or_commands(self):
        device = {"serial": "private-serial", "interfaces": []}
        with patch.object(gui, "discover_device", return_value=device), patch.object(gui, "_find_vendor_interface", return_value=None):
            result = gui.diagnostics()
        self.assertTrue(result["device_detected"])
        self.assertNotIn("private-serial", json.dumps(result))
        self.assertNotIn("command", json.dumps(result))

    def test_diagnostics_can_opt_in_to_input_capture(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            capture = Path(temporary_directory) / "capture.json"
            capture.write_text(json.dumps({"device": {"serial": "opt-in"}, "sessions": []}), encoding="utf-8")
            with patch.object(gui, "discover_device", return_value=None):
                result = gui.diagnostics(capture)
        self.assertEqual(result["input_capture"]["device"]["serial"], "opt-in")

    def test_profile_archive_round_trip_and_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            image = root / "source.png"
            Image.new("RGB", (20, 20), "red").save(image)
            source = root / "source.json"
            profile = {"version": 1, "brightness": 45, "keys": {"1-1": {"label": "Mic", "image": str(image), "command": "playerctl next"}}, "side_widgets": ["Clock", "Off", "Date"]}
            gui.save_profile(source, profile)
            archive = root / "profile.zip"
            gui.export_profile(archive, source)
            destination = root / "imported" / "config.json"
            imported = gui.import_profile(archive, destination)
            self.assertEqual(imported["keys"]["1-1"]["command"], "playerctl next")
            self.assertEqual(imported["side_widgets"], ["Clock", "Off", "Date"])
            self.assertTrue((destination.parent / imported["keys"]["1-1"]["image"]).is_file())
            with zipfile.ZipFile(archive, "w") as malicious:
                malicious.writestr("profile.json", json.dumps({"version": 1, "keys": {"1-1": {"image": "images/1-1/../../outside.png"}}}))
                malicious.writestr("images/1-1/../../outside.png", b"bad")
            with self.assertRaises(ValueError):
                gui.import_profile(archive, root / "other.json")
            self.assertFalse((root / "outside.png").exists())

    def test_desktop_color_scheme_is_respected(self):
        with patch.object(gui.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout="(<uint32 1>,)")):
            self.assertTrue(gui.dark_mode())
        with patch.object(gui.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout="(<uint32 2>,)")):
            self.assertFalse(gui.dark_mode())
        with patch.object(gui.subprocess, "run", side_effect=FileNotFoundError), patch.dict(os.environ, {}, clear=True):
            self.assertTrue(gui.dark_mode())

    def test_default_profile_uses_user_configuration_directory(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": temporary_directory}):
                self.assertEqual(gui.default_profile_path(), Path(temporary_directory) / "mbox-streamdeck" / "config.json")

    def test_side_widgets_are_saved(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            profile = {"version": 1, "brightness": 50, "keys": {}, "side_widgets": ["Clock", "Date", "Off"]}
            gui.save_profile(path, profile)
            self.assertEqual(driver.load_profile(path)["side_widgets"], ["Clock", "Date", "Off"])

    def test_website_action_requires_valid_url(self):
        from unittest.mock import Mock
        editor = gui.ProfileEditor.__new__(gui.ProfileEditor)
        editor.action = Mock()
        editor.action.get.return_value = "Open website..."
        editor.command = Mock()
        editor.command_entry = Mock()
        editor.root = Mock()
        with patch.object(gui.simpledialog, "askstring", return_value="https://example.com/a?b=1"):
            editor.action_selected()
        self.assertEqual(editor.command.set.call_args.args[0], "xdg-open 'https://example.com/a?b=1'")

    def test_side_widget_render_is_80_pixels(self):
        from datetime import datetime
        with Image.open(BytesIO(driver.render_side_widget("Clock", datetime(2026, 1, 1, 12, 30)))) as image:
            self.assertEqual(image.size, (80, 80))

    def test_key_grid_stays_fixed_and_brightness_steps_by_five(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            editor = gui.ProfileEditor(root, Path(temporary_directory) / "config.json", gui._default_profile())
            root.geometry("900x600")
            root.update()
            key = editor.buttons["1-1"]
            original = (key.winfo_width(), key.winfo_height())
            root.geometry("1600x900")
            root.update()
            self.assertEqual((key.winfo_width(), key.winfo_height()), original)
            def scales(widget):
                result = [widget] if isinstance(widget, tk.Scale) else []
                for child in widget.winfo_children():
                    result.extend(scales(child))
                return result
            slider = scales(root)[0]
            self.assertEqual(float(slider.cget("resolution")), 5.0)
            slider.set(63)
            self.assertEqual(editor.brightness.get(), 65)

    def test_application_starts_driver_automatically(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "profile.json"
            with patch.object(gui.tk, "Tk") as root_factory, patch.object(gui, "ProfileEditor") as editor_factory:
                self.assertEqual(gui.main(["--config", str(path)]), 0)
            root_factory.return_value.after.assert_called_once_with(100, editor_factory.return_value.start)
            root_factory.return_value.mainloop.assert_called_once()

    def test_intentional_stop_does_not_show_error(self):
        from unittest.mock import Mock
        editor = gui.ProfileEditor.__new__(gui.ProfileEditor)
        editor.process = Mock()
        editor.process.poll.return_value = -15
        editor.error_log = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
        editor.start_button = Mock()
        editor.stop_button = Mock()
        editor.status = Mock()
        editor.stopping = True
        with patch.object(gui.messagebox, "showerror") as error:
            editor.check_process()
        error.assert_not_called()

    def test_disconnect_schedules_reconnect_and_stop_cancels_it(self):
        from unittest.mock import Mock
        editor = gui.ProfileEditor.__new__(gui.ProfileEditor)
        editor.root = Mock()
        editor.root.after.return_value = "retry"
        editor.process = Mock()
        editor.process.poll.return_value = 1
        editor.error_log = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
        editor.error_log.write("USB device was not found.")
        editor.start_button = Mock()
        editor.stop_button = Mock()
        editor.status = Mock()
        editor.stopping = False
        editor.reconnect_timer = None
        with patch.object(gui.messagebox, "showerror") as error:
            editor.check_process()
        error.assert_not_called()
        self.assertEqual(editor.reconnect_timer, "retry")
        editor.stop()
        editor.root.after_cancel.assert_called_once_with("retry")
        self.assertIsNone(editor.reconnect_timer)

    def test_stop_after_disconnect_does_not_schedule_retry(self):
        from unittest.mock import Mock
        editor = gui.ProfileEditor.__new__(gui.ProfileEditor)
        editor.root = Mock()
        editor.process = Mock()
        editor.process.poll.return_value = 1
        editor.error_log = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
        editor.error_log.write("Device disconnected")
        editor.start_button = Mock()
        editor.stop_button = Mock()
        editor.status = Mock()
        editor.stopping = False
        editor.reconnect_timer = None
        editor.stop()
        with patch.object(gui.messagebox, "showerror") as error:
            editor.check_process()
        error.assert_not_called()
        editor.root.after.assert_not_called()

    def test_application_picker_quotes_executable_path(self):
        from unittest.mock import Mock
        editor = gui.ProfileEditor.__new__(gui.ProfileEditor)
        editor.action = Mock()
        editor.action.get.return_value = "Open application..."
        editor.command = Mock()
        editor.command_entry = Mock()
        editor.root = Mock()
        with tempfile.TemporaryDirectory() as temporary_directory:
            executable = Path(temporary_directory) / "my program"
            executable.write_text("test", encoding="utf-8")
            with patch.object(gui.filedialog, "askopenfilename", return_value=str(executable)), patch.object(gui.os, "access", return_value=True):
                editor.action_selected()
            self.assertEqual(gui.shlex.split(editor.command.set.call_args.args[0]), [str(executable)])

    def test_builtin_picker_centers_on_parent(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            root.geometry("900x600+100+100")
            editor = gui.ProfileEditor(root, Path(temporary_directory) / "config.json", gui._default_profile())
            root.update()
            editor.choose_builtin()
            root.update()
            dialog = next(child for child in root.winfo_children() if isinstance(child, tk.Toplevel) and child.title() == "Choose an icon")
            self.assertLessEqual(abs((dialog.winfo_x() + dialog.winfo_width() / 2) - (root.winfo_rootx() + root.winfo_width() / 2)), 5)
            self.assertLessEqual(abs((dialog.winfo_y() + dialog.winfo_height() / 2) - (root.winfo_rooty() + root.winfo_height() / 2)), 5)

    def test_image_is_rotated_counterclockwise_before_upload(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "corners.png"
            source = Image.new("RGB", (112, 112), "black")
            for x in range(56):
                for y in range(56):
                    source.putpixel((x, y), (255, 0, 0))
            source.save(path)
            with Image.open(BytesIO(driver.encode_key_image(path))) as result:
                self.assertGreater(result.getpixel((20, 90))[0], 200)
                self.assertLess(result.getpixel((20, 20))[0], 40)

    def test_save_copies_image_and_preserves_profile(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            source = directory / "source.png"
            Image.new("RGB", (20, 20), "red").save(source)
            path = directory / "profile" / "config.json"
            profile = {"version": 1, "brightness": 45, "keys": {
                "2-2": {"label": "Mic", "image": str(source), "command": "notify-send 'Mic on'"}
            }}
            gui.save_profile(path, profile)
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertTrue(saved["keys"]["2-2"]["image"].startswith("icons/key-2-2-"))
            self.assertTrue((path.parent / saved["keys"]["2-2"]["image"]).is_file())
            self.assertEqual(driver.load_profile(path), profile)

    def test_save_rejects_invalid_command_before_copying_image(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            image = directory / "source.png"
            image.write_bytes(b"image")
            path = directory / "profile" / "config.json"
            profile = {"version": 1, "brightness": 100, "keys": {
                "1-1": {"label": "", "image": str(image), "command": "'unterminated"}
            }}
            with self.assertRaises(ValueError):
                gui.save_profile(path, profile)
            self.assertFalse(path.exists())

    def test_selecting_keys_preserves_fields_and_uses_file_picker(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            image = path.parent / "image.png"
            Image.new("RGB", (20, 20), "blue").save(image)
            editor = gui.ProfileEditor(root, path, gui._default_profile())
            editor.label.set("First key")
            with patch.object(gui.filedialog, "askopenfilename", return_value=str(image)):
                editor.choose_image()
            editor.select_key("2-2")
            self.assertEqual(editor.label.get(), "")
            editor.command.set("notify-send hello")
            editor.select_key("1-1")
            self.assertEqual(editor.label.get(), "First key")
            self.assertEqual(editor.image.get(), str(image))
            self.assertEqual(len(editor.buttons), 15)
            self.assertTrue(editor.save())
            self.assertEqual(driver.load_profile(path)["keys"]["2-2"]["command"], "notify-send hello")

    def test_named_profiles_preserve_independent_edits(self):
        patcher = patch.object(gui.messagebox, "showerror", side_effect=AssertionError("Unexpected profile error"))
        patcher.start()
        self.addCleanup(patcher.stop)
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            editor = gui.ProfileEditor(root, path, gui._default_profile())
            editor.label.set("Default key")
            with patch.object(gui.simpledialog, "askstring", return_value="Work"):
                editor.new_profile()
            self.assertEqual(driver.load_profile(editor.profile_file("Default"))["keys"]["1-1"]["label"], "Default key")
            self.assertEqual(editor.label.get(), "")
            editor.label.set("Work key")
            editor.profile_name.set("Default")
            editor.switch_profile()
            self.assertEqual(editor.label.get(), "Default key")
            editor.profile_name.set("Work")
            editor.switch_profile()
            self.assertEqual(editor.label.get(), "Work key")
            self.assertEqual((path.parent / "active-profile").read_text().strip(), "Work")

    def test_close_saves_pending_edits(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.withdraw()
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            editor = gui.ProfileEditor(root, path, gui._default_profile())
            editor.label.set("Unsaved")
            editor.close()
            self.assertEqual(driver.load_profile(path)["keys"]["1-1"]["label"], "Unsaved")


if __name__ == "__main__":
    unittest.main()

