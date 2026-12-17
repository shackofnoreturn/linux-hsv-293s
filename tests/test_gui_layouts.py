"""Tests for gui_layouts: starter layouts, bundled picture lookup, catalog-built key entries and picture recognition."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mbox_streamdeck import actions
from mbox_streamdeck.gui.layouts import LAYOUT_NAMES, built_in_picture, entry_for_action, is_built_in_picture, layout_keys
from mbox_streamdeck.gui.storage import blank_profile, save_profile


def digest_of(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


class LayoutNameTests(unittest.TestCase):
    def test_layout_names_are_the_four_starter_layouts_in_menu_order(self):
        self.assertEqual(LAYOUT_NAMES, ("Starter", "Blank", "Focus desk", "Media console"))

    def test_unknown_layout_names_are_rejected(self):
        for name in ("Nope", "starter", ""):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, f"unknown layout {name!r}"):
                layout_keys(name)


class LayoutKeyTests(unittest.TestCase):
    def test_every_layout_uses_only_deck_positions(self):
        for name in LAYOUT_NAMES:
            with self.subTest(name=name):
                self.assertLessEqual(set(layout_keys(name)), set(actions.POSITIONS))

    def test_starter_fills_all_fifteen_keys(self):
        keys = layout_keys("Starter")
        self.assertEqual(set(keys), set(actions.POSITIONS))
        self.assertEqual(len(keys), 15)

    def test_blank_has_no_keys(self):
        self.assertEqual(layout_keys("Blank"), {})

    def test_focus_desk_fills_all_fifteen_keys(self):
        self.assertEqual(set(layout_keys("Focus desk")), set(actions.POSITIONS))

    def test_media_console_leaves_the_bottom_right_two_keys_empty(self):
        self.assertEqual(set(layout_keys("Media console")), set(actions.POSITIONS) - {"3-4", "3-5"})

    def test_starter_entries_are_the_catalog_entries_for_their_actions(self):
        keys = layout_keys("Starter")
        self.assertEqual(keys["1-2"], {
            "label": "Play / pause", "image": built_in_picture("media.play_pause"), "command": "playerctl play-pause",
        })
        self.assertEqual(keys["3-4"], {
            "label": "Roll a die", "image": built_in_picture("fun.dice"), "command": None,
            "feature": "dice", "options": {"sides": "6"},
        })

    def test_layout_keys_returns_fresh_copies(self):
        keys = layout_keys("Starter")
        keys["1-1"]["label"] = "Changed"
        keys.pop("2-2")
        fresh = layout_keys("Starter")
        self.assertEqual(fresh["1-1"]["label"], "Previous track")
        self.assertIn("2-2", fresh)


class EntryNormalizationTests(unittest.TestCase):
    def test_every_layout_key_normalizes_through_normalize_key_unchanged(self):
        for name in LAYOUT_NAMES:
            for position, entry in layout_keys(name).items():
                with self.subTest(layout=name, position=position):
                    self.assertEqual(actions.normalize_key(position, entry), entry)

    def test_every_layout_key_uses_a_bundled_picture(self):
        for name in LAYOUT_NAMES:
            for position, entry in layout_keys(name).items():
                with self.subTest(layout=name, position=position):
                    self.assertIs(is_built_in_picture(entry["image"]), True)


class BuiltInPictureTests(unittest.TestCase):
    def test_every_catalog_action_resolves_to_its_bundled_icon_file(self):
        for spec in actions.ACTIONS:
            with self.subTest(action=spec.id):
                picture = Path(built_in_picture(spec.id))
                self.assertIs(picture.is_absolute(), True)
                self.assertEqual(picture.name, f"{spec.icon}.png")
                self.assertEqual(picture.parent.name, "icons")
                self.assertIs(picture.is_file(), True)

    def test_unknown_action_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown action 'nope.nope'"):
            built_in_picture("nope.nope")

    def test_a_missing_icon_file_gives_no_picture(self):
        with tempfile.TemporaryDirectory() as tmp, patch("mbox_streamdeck.actions.icon_path", return_value=Path(tmp) / "absent.png"):
            self.assertIsNone(built_in_picture("media.next"))


class EntryForActionTests(unittest.TestCase):
    def test_entry_is_the_catalog_entry_with_its_bundled_picture(self):
        self.assertEqual(entry_for_action("media.next"), {
            "label": "Next track", "image": built_in_picture("media.next"), "command": "playerctl next",
        })

    def test_label_and_explicit_picture_override_the_defaults(self):
        entry = entry_for_action("media.next", label="Skip", image="/pictures/mine.png")
        self.assertEqual((entry["label"], entry["image"]), ("Skip", "/pictures/mine.png"))
        self.assertEqual(entry_for_action("media.next", image=None)["image"], built_in_picture("media.next"))

    def test_options_reach_the_feature_entry(self):
        self.assertEqual(entry_for_action("focus.timer", {"minutes": 10}), {
            "label": "Countdown timer", "image": built_in_picture("focus.timer"), "command": None,
            "feature": "timer", "options": {"name": "Timer", "minutes": 10},
        })

    def test_template_action_fills_its_command_from_the_options(self):
        self.assertEqual(entry_for_action("apps.open_website", {"url": "https://example.com"})["command"],
                         "xdg-open https://example.com")

    def test_invalid_or_unknown_options_and_actions_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Minutes must be at least 1"):
            entry_for_action("focus.timer", {"minutes": 0})
        with self.assertRaisesRegex(ValueError, "unknown option 'bogus' for Countdown timer"):
            entry_for_action("focus.timer", {"bogus": 1})
        with self.assertRaisesRegex(ValueError, "unknown action 'nope.nope'"):
            entry_for_action("nope.nope")


class BuiltInPictureCheckTests(unittest.TestCase):
    def test_missing_or_empty_picture_is_not_built_in(self):
        self.assertIs(is_built_in_picture(None), False)
        self.assertIs(is_built_in_picture(""), False)

    def test_every_bundled_icon_path_is_built_in(self):
        for spec in actions.ACTIONS:
            with self.subTest(action=spec.id):
                self.assertIs(is_built_in_picture(built_in_picture(spec.id)), True)

    def test_unused_icons_and_user_pictures_are_not_built_in(self):
        self.assertIs(is_built_in_picture(str(actions.icon_path("grid"))), False)
        self.assertIs(is_built_in_picture("/pictures/next.png"), False)

    def test_copies_are_recognised_by_their_digest_suffix(self):
        source = built_in_picture("media.next")
        self.assertIs(is_built_in_picture(f"/profile/icons/key-1-1-{digest_of(source)}.png"), True)
        self.assertIs(is_built_in_picture("/profile/icons/key-1-1-0123456789abcdef.png"), False)

    def test_a_copy_of_a_user_picture_is_not_built_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp) / "mine.png"
            custom.write_bytes(b"custom picture bytes")
            self.assertIs(is_built_in_picture(f"/profile/icons/key-2-2-{digest_of(custom)}.png"), False)

    def test_a_profile_copy_of_a_bundled_icon_is_still_recognised(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.json"
            profile = blank_profile()
            profile["keys"] = {"1-1": entry_for_action("media.next")}
            save_profile(config, profile)
            stored = profile["keys"]["1-1"]["image"]
            self.assertRegex(stored, r"^icons/key-1-1-[0-9a-f]{16}\.png$")
            self.assertIs(is_built_in_picture(str(Path(tmp) / stored)), True)


if __name__ == "__main__":
    unittest.main()
