"""Tests for gui_storage: the default config path, profile names, validated reads and saves, and key picture copies."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from mbox_streamdeck.gui.storage import (
    REPLACE_ATTEMPTS,
    blank_profile,
    clean_new_name,
    default_profile_path,
    is_valid_name,
    normalize_profile,
    read_profile,
    save_profile,
)


def make_png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 4), (200, 30, 30)).save(path, "PNG")
    return path


class DefaultPathTests(unittest.TestCase):
    def test_uses_an_absolute_xdg_config_home(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp}):
            self.assertEqual(default_profile_path(), Path(tmp) / "mbox-streamdeck" / "config.json")

    def test_ignores_a_relative_xdg_config_home(self):
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative/dir"}):
            self.assertEqual(default_profile_path(), Path.home() / ".config" / "mbox-streamdeck" / "config.json")

    def test_falls_back_to_home_config_when_unset(self):
        with patch.dict(os.environ):
            os.environ.pop("XDG_CONFIG_HOME", None)
            self.assertEqual(default_profile_path(), Path.home() / ".config" / "mbox-streamdeck" / "config.json")


class NameTests(unittest.TestCase):
    def test_accepts_letters_digits_spaces_hyphens_and_underscores(self):
        for name in ("Work", "Focus desk", "deck-2_b", "Cafe 2"):
            with self.subTest(name=name):
                self.assertTrue(is_valid_name(name))

    def test_rejects_empty_long_and_punctuated_names(self):
        for name in ("", "x" * 65, "a/b", "a.b", "bad;name"):
            with self.subTest(name=name):
                self.assertFalse(is_valid_name(name))

    def test_clean_new_name_trims_and_checks_uniqueness(self):
        self.assertEqual(clean_new_name("  Work  ", []), "Work")
        with self.assertRaisesRegex(ValueError, "Choose a unique profile name"):
            clean_new_name("Work", ["Work"])
        with self.assertRaisesRegex(ValueError, "Choose a unique profile name"):
            clean_new_name("Default", [])

    def test_clean_new_name_rejects_blank_and_too_long_names(self):
        for name in ("   ", "x" * 65):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Use 1 to 64 letters"):
                clean_new_name(name, [])


class NormalizeTests(unittest.TestCase):
    def test_blank_profile_has_the_documented_defaults(self):
        self.assertEqual(blank_profile(), {
            "version": 1, "brightness": 100, "keys": {}, "side_widgets": ["Off"] * 3, "font_size": "Medium",
        })

    def test_missing_settings_take_defaults_and_unknown_fields_are_dropped(self):
        self.assertEqual(normalize_profile({"version": 1, "extra": "ignored"}), blank_profile())

    def test_rejects_wrong_version_and_shape(self):
        object_message = "profile must be a JSON object with version 1"
        brightness_message = "profile brightness must be an integer from 0 to 100"
        widgets_message = "side_widgets must contain three valid widget selections"
        cases = {
            "not an object": ([], object_message),
            "version 2": ({"version": 2}, object_message),
            "bool brightness": ({"version": 1, "brightness": True}, brightness_message),
            "float brightness": ({"version": 1, "brightness": 50.5}, brightness_message),
            "brightness 101": ({"version": 1, "brightness": 101}, brightness_message),
            "keys list": ({"version": 1, "keys": []}, "profile keys must be an object"),
            "two sides": ({"version": 1, "side_widgets": ["Off", "Off"]}, widgets_message),
            "unknown widget": ({"version": 1, "side_widgets": ["Off", "Off", "Weather"]}, widgets_message),
            "font size": ({"version": 1, "font_size": "Huge"}, "font_size must be Small, Medium or Big"),
        }
        for name, (data, message) in cases.items():
            with self.subTest(name), self.assertRaisesRegex(ValueError, re.escape(message)):
                normalize_profile(data)

    def test_keys_are_normalized_through_the_action_catalog(self):
        data = {"version": 1, "keys": {"1-1": {"label": "Play", "command": "playerctl play-pause"}}}
        entry = normalize_profile(data)["keys"]["1-1"]
        self.assertEqual(entry["label"], "Play")
        self.assertEqual(entry["command"], "playerctl play-pause")

    def test_bad_key_position_or_command_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "invalid key position"):
            normalize_profile({"version": 1, "keys": {"9-9": {"command": "true"}}})
        with self.assertRaisesRegex(ValueError, "invalid command for 1-1"):
            normalize_profile({"version": 1, "keys": {"1-1": {"command": "echo 'open"}}})

    def test_read_profile_reports_missing_and_unreadable_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "Could not read profile"):
                read_profile(Path(tmp) / "absent.json")
            broken = Path(tmp) / "broken.json"
            broken.write_text("{not json", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Could not read profile"):
                read_profile(broken)


class SaveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "config.json"

    def test_save_writes_normalized_json_and_refreshes_the_profile(self):
        profile = blank_profile()
        profile["brightness"] = 40
        profile["side_widgets"] = ["Clock", "Off", "Off"]
        save_profile(self.config, profile)
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(saved, {**blank_profile(), "brightness": 40, "side_widgets": ["Clock", "Off", "Off"]})
        self.assertEqual(profile["brightness"], 40)

    def test_save_creates_the_config_directory(self):
        nested = self.root / "new" / "deck" / "config.json"
        save_profile(nested, blank_profile())
        self.assertTrue(nested.is_file())

    def test_save_copies_key_pictures_into_icons_with_a_digest_name(self):
        source = make_png(self.root / "art" / "art.png")
        profile = blank_profile()
        profile["keys"] = {"2-2": {"label": "Art", "image": str(source), "command": "notify-send Deck"}}
        save_profile(self.config, profile)
        stored = profile["keys"]["2-2"]["image"]
        self.assertRegex(stored, r"^icons/key-2-2-[0-9a-f]{16}\.png$")
        self.assertTrue((self.config.parent / stored).is_file())
        self.assertEqual(read_profile(self.config)["keys"]["2-2"]["image"], stored)

    def test_saving_again_keeps_one_copy_of_the_picture(self):
        source = make_png(self.root / "art.png")
        profile = blank_profile()
        profile["keys"] = {"1-1": {"label": "Art", "image": str(source), "command": "notify-send Deck"}}
        save_profile(self.config, profile)
        save_profile(self.config, profile)
        self.assertEqual(len(list((self.config.parent / "icons").iterdir())), 1)

    def test_relative_picture_paths_resolve_beside_the_profile(self):
        make_png(self.config.parent / "pics" / "a.png")
        profile = blank_profile()
        profile["keys"] = {"3-1": {"label": "A", "image": "pics/a.png", "command": "notify-send Deck"}}
        save_profile(self.config, profile)
        self.assertTrue(profile["keys"]["3-1"]["image"].startswith("icons/key-3-1-"))

    def test_missing_picture_is_rejected_and_nothing_is_written(self):
        profile = blank_profile()
        missing = self.root / "missing.png"
        profile["keys"] = {"1-1": {"label": "Gone", "image": str(missing), "command": "notify-send Deck"}}
        with self.assertRaisesRegex(ValueError, "Image for key 1-1 not found"):
            save_profile(self.config, profile)
        self.assertFalse(self.config.exists())

    def test_invalid_command_is_rejected_before_anything_is_written(self):
        profile = blank_profile()
        profile["keys"] = {"1-1": {"label": "Bad", "command": "echo 'open"}}
        with self.assertRaisesRegex(ValueError, "invalid command for 1-1"):
            save_profile(self.config, profile)
        self.assertFalse(self.config.exists())


class ReplaceRetryTests(unittest.TestCase):
    """Windows can refuse os.replace for a moment while another process holds a file. Saves retry briefly."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "config.json"

    def test_a_briefly_locked_target_is_retried(self):
        real_replace = os.replace
        attempts = []

        def flaky_replace(source, target):
            attempts.append(target)
            if len(attempts) < 3:
                raise PermissionError(13, "Access is denied")
            real_replace(source, target)

        with patch("mbox_streamdeck.gui.storage.os.replace", side_effect=flaky_replace), patch("mbox_streamdeck.gui.storage.time.sleep"):
            save_profile(self.config, blank_profile())
        self.assertEqual(len(attempts), 3)
        self.assertEqual(read_profile(self.config), blank_profile())

    def test_a_target_that_stays_locked_raises_and_leaves_no_temporary_file(self):
        denied = PermissionError(13, "Access is denied")
        with patch("mbox_streamdeck.gui.storage.os.replace", side_effect=denied), patch("mbox_streamdeck.gui.storage.time.sleep") as sleep:
            with self.assertRaises(PermissionError):
                save_profile(self.config, blank_profile())
        self.assertEqual(sleep.call_count, REPLACE_ATTEMPTS - 1)
        self.assertEqual(list(self.config.parent.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
