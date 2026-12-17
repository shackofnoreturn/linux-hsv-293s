"""Tests for the editor entry point: the starter profile, opening config.json and main()."""

from __future__ import annotations

import ast
import contextlib
import io
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from mbox_streamdeck.device import driver
from mbox_streamdeck.gui import main as gui_main
from mbox_streamdeck.gui.layouts import layout_keys
from mbox_streamdeck.gui.storage import blank_profile, save_profile

GRID = {f"{row}-{column}" for row in range(1, 4) for column in range(1, 6)}


class StarterProfileTests(unittest.TestCase):
    def test_starter_fills_all_fifteen_key_positions(self) -> None:
        self.assertEqual(set(gui_main.starter_profile()["keys"]), GRID)

    def test_starter_keys_are_the_starter_layout(self) -> None:
        self.assertEqual(gui_main.starter_profile()["keys"], layout_keys("Starter"))

    def test_settings_are_the_blank_defaults(self) -> None:
        profile = gui_main.starter_profile()
        for name in ("version", "brightness", "side_widgets", "font_size"):
            with self.subTest(name=name):
                self.assertEqual(profile[name], blank_profile()[name])

    def test_each_call_returns_its_own_profile(self) -> None:
        first = gui_main.starter_profile()
        first["keys"]["1-1"]["label"] = "changed"
        self.assertNotEqual(gui_main.starter_profile()["keys"]["1-1"]["label"], "changed")

    def test_starter_keys_include_the_dice_and_coin_features(self) -> None:
        keys = gui_main.starter_profile()["keys"]
        self.assertEqual(keys["3-4"]["feature"], "dice")
        self.assertEqual(keys["3-5"]["feature"], "coin")

    def test_saved_starter_is_accepted_by_the_driver(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            save_profile(path, gui_main.starter_profile())
            loaded = driver.load_profile(path)
        self.assertEqual(set(loaded["keys"]), GRID)


class InitialProfileTests(unittest.TestCase):
    def test_missing_config_opens_the_starter(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            profile = gui_main.initial_profile(Path(temporary_directory) / "config.json")
        self.assertEqual(profile["keys"], gui_main.starter_profile()["keys"])

    def test_existing_blank_config_is_kept_as_it_is(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            path.write_text(json.dumps({"version": 1, "brightness": 40, "keys": {}}), encoding="utf-8")
            profile = gui_main.initial_profile(path)
        self.assertEqual(profile["keys"], {})
        self.assertEqual(profile["brightness"], 40)

    def test_unreadable_json_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                gui_main.initial_profile(path)

    def test_a_profile_that_is_not_version_one_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            path.write_text(json.dumps({"version": 2, "keys": {}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                gui_main.initial_profile(path)


class MainTests(unittest.TestCase):
    def run_main(self, argv: list[str]) -> tuple[int, Mock, Mock]:
        """Run gui_main.main with Tk and the editor replaced. Returns the exit code, the fake root and the editor class."""
        root = Mock(name="root")
        with patch.object(gui_main.tk, "Tk", return_value=root), patch.object(gui_main, "EditorApp") as editor_class:
            code = gui_main.main(argv)
        return code, root, editor_class

    def test_main_opens_the_config_and_starts_the_editor_once_the_window_exists(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            code, root, editor_class = self.run_main(["--config", str(path)])
        self.assertEqual(code, 0)
        window, config, profile = editor_class.call_args.args
        self.assertIs(window, root)
        self.assertEqual(Path(config), path.resolve())
        self.assertEqual(profile["keys"], gui_main.starter_profile()["keys"])
        root.after.assert_called_once_with(100, editor_class.return_value.start)
        root.mainloop.assert_called_once_with()

    def test_without_an_argument_the_default_config_is_used(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            default = Path(temporary_directory) / "mbox-streamdeck" / "config.json"
            with patch.object(gui_main, "default_profile_path", return_value=default):
                code, _root, editor_class = self.run_main([])
        self.assertEqual(code, 0)
        self.assertEqual(Path(editor_class.call_args.args[1]), default.resolve())

    def test_a_config_that_cannot_be_read_is_reported_and_no_window_opens(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "config.json"
            path.write_text("{not json", encoding="utf-8")
            stderr = io.StringIO()
            with patch.object(gui_main.tk, "Tk") as tk_factory, patch.object(gui_main, "EditorApp") as editor_class, \
                    contextlib.redirect_stderr(stderr):
                code = gui_main.main(["--config", str(path)])
        self.assertEqual(code, 1)
        self.assertIn("Could not open graphical editor", stderr.getvalue())
        tk_factory.assert_not_called()
        editor_class.assert_not_called()

    def test_no_display_is_reported_and_returns_one(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            stderr = io.StringIO()
            with patch.object(gui_main.tk, "Tk", side_effect=tk.TclError("no display")), \
                    patch.object(gui_main, "EditorApp") as editor_class, contextlib.redirect_stderr(stderr):
                code = gui_main.main(["--config", str(Path(temporary_directory) / "config.json")])
        self.assertEqual(code, 1)
        self.assertIn("no display", stderr.getvalue())
        editor_class.assert_not_called()

    def test_a_failed_editor_start_destroys_the_window(self) -> None:
        root = Mock(name="root")
        stderr = io.StringIO()
        with tempfile.TemporaryDirectory() as temporary_directory, \
                patch.object(gui_main.tk, "Tk", return_value=root), \
                patch.object(gui_main, "EditorApp", side_effect=ValueError("bad state")), \
                contextlib.redirect_stderr(stderr):
            code = gui_main.main(["--config", str(Path(temporary_directory) / "config.json")])
        self.assertEqual(code, 1)
        self.assertIn("bad state", stderr.getvalue())
        root.destroy.assert_called_once_with()
        root.mainloop.assert_not_called()


class ModuleTests(unittest.TestCase):
    def test_no_gui_module_imports_the_driver_at_import_time(self) -> None:
        """The editor must not load the driver on start-up. The device module imports it inside a function, for
        diagnostics only, so only top-level imports are checked here."""
        for path in sorted(Path(gui_main.__file__).parent.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            imported: set[str] = set()
            for node in tree.body:
                if isinstance(node, ast.Import):
                    imported.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module)
                    imported.update(f"{node.module}.{alias.name}" for alias in node.names)
            with self.subTest(module=path.name):
                self.assertNotIn("mbox_streamdeck.device.driver", imported)


if __name__ == "__main__":
    unittest.main()
