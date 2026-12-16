import json
import os
import subprocess
import tempfile
import unittest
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

    def test_application_starts_driver_automatically(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "profile.json"
            with patch.object(gui.tk, "Tk") as root_factory, patch.object(gui, "ProfileEditor") as editor_factory:
                self.assertEqual(gui.main(["--config", str(path)]), 0)
            root_factory.return_value.after.assert_called_once_with(100, editor_factory.return_value.start)
            root_factory.return_value.mainloop.assert_called_once()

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
            self.assertEqual(saved["keys"]["2-2"]["image"], "icons/key-2-2.png")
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
            editor.command.set("notify-send hello")
            editor.select_key("1-1")
            self.assertEqual(editor.label.get(), "First key")
            self.assertEqual(editor.image.get(), str(image))
            self.assertEqual(len(editor.buttons), 15)
            self.assertTrue(editor.save())
            self.assertEqual(driver.load_profile(path)["keys"]["2-2"]["command"], "notify-send hello")

    def test_cancel_close_keeps_unsaved_editor_open(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"No graphical session: {error}")
        root.withdraw()
        self.addCleanup(root.destroy)
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            editor = gui.ProfileEditor(root, path, gui._default_profile())
            editor.label.set("Unsaved")
            with patch.object(gui.messagebox, "askyesnocancel", return_value=None) as prompt:
                editor.close()
            prompt.assert_called_once()
            self.assertTrue(root.winfo_exists())
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()

