"""Tests for gui_model.Document: reading the profile, key edits, and the diff helper."""

from __future__ import annotations

import unittest

from mbox_streamdeck import actions
from mbox_streamdeck.gui.layouts import built_in_picture, entry_for_action, layout_keys
from mbox_streamdeck.gui.model import Change, Document, diff
from mbox_streamdeck.gui.storage import blank_profile


def new_document() -> Document:
    return Document(clock=lambda: 1000.0)


def title(action_id: str) -> str:
    return actions.action_by_id(action_id).title


class DiffAndChangeTests(unittest.TestCase):
    def test_reports_each_part_that_changed(self):
        before = blank_profile()
        after = blank_profile()
        after["keys"] = {"1-1": {"label": "A"}, "2-2": {"label": "B"}}
        after["side_widgets"] = ["Off", "Clock", "Off"]
        after["brightness"] = 50
        after["font_size"] = "Big"
        change = diff(before, after)
        self.assertEqual(change.keys, frozenset({"1-1", "2-2"}))
        self.assertEqual(change.sides, frozenset({1}))
        self.assertTrue(change.brightness)
        self.assertTrue(change.font)
        self.assertFalse(change.empty)

    def test_removed_key_is_reported(self):
        before = blank_profile()
        before["keys"] = {"3-3": {"label": "Gone"}}
        self.assertEqual(diff(before, blank_profile()).keys, frozenset({"3-3"}))

    def test_identical_profiles_give_an_empty_change(self):
        self.assertTrue(diff(blank_profile(), blank_profile()).empty)
        self.assertTrue(Change().empty)


class NewDocumentTests(unittest.TestCase):
    def test_new_document_is_blank_and_clean(self):
        document = new_document()
        self.assertEqual(document.keys(), {})
        self.assertEqual(document.brightness, 100)
        self.assertEqual(document.font_size, "Medium")
        self.assertEqual(document.side_widgets, ["Off", "Off", "Off"])
        self.assertFalse(document.dirty)
        self.assertFalse(document.can_undo)
        self.assertFalse(document.can_redo)
        self.assertIsNone(document.undo_label)
        self.assertIsNone(document.redo_label)

    def test_profile_and_entry_return_copies(self):
        document = new_document()
        document.set_key("1-1", entry_for_action("media.play_pause"))
        copied = document.profile()
        copied["brightness"] = 1
        copied["keys"].clear()
        document.entry("1-1")["label"] = "Changed outside"
        self.assertEqual(document.brightness, 100)
        self.assertEqual(document.entry("1-1")["label"], title("media.play_pause"))

    def test_adopt_replaces_the_profile_and_clears_history(self):
        document = new_document()
        document.set_brightness(10)
        document.adopt(blank_profile())
        self.assertEqual(document.brightness, 100)
        self.assertFalse(document.dirty)
        self.assertFalse(document.can_undo)


class KeyEditTests(unittest.TestCase):
    def test_set_key_records_a_change_and_undo_restores_it(self):
        document = new_document()
        change = document.set_key("1-1", entry_for_action("media.play_pause"), label="Change key")
        self.assertEqual(change.keys, frozenset({"1-1"}))
        self.assertTrue(document.dirty)
        label, undone = document.undo()
        self.assertEqual(label, "Change key")
        self.assertEqual(undone.keys, frozenset({"1-1"}))
        self.assertIsNone(document.entry("1-1"))
        self.assertFalse(document.dirty)

    def test_clear_key_is_one_undo_step_and_clearing_an_empty_key_records_nothing(self):
        document = new_document()
        document.set_key("1-1", entry_for_action("media.play_pause"))
        document.clear_key("1-1")
        self.assertIsNone(document.entry("1-1"))
        self.assertEqual(document.undo_label, "Clear key")
        document.clear_key("2-2")
        self.assertEqual(document.undo_label, "Clear key")
        document.undo()
        self.assertEqual(document.entry("1-1")["label"], title("media.play_pause"))
        self.assertEqual(document.undo_label, "Change key")

    def test_invalid_position_is_rejected_and_nothing_changes(self):
        document = new_document()
        for position in ("0-1", "4-1", "1-6", "1-1x", "one-one"):
            with self.subTest(position=position), self.assertRaises(ValueError):
                document.set_key(position, entry_for_action("media.next"))
        self.assertEqual(document.keys(), {})
        self.assertFalse(document.can_undo)

    def test_assign_action_keeps_a_custom_picture_and_swaps_the_bundled_one(self):
        document = new_document()
        document.assign_action("1-1", "media.play_pause")
        document.set_image("1-1", "/pictures/mine.png")
        document.assign_action("1-1", "apps.browser")
        entry = document.entry("1-1")
        self.assertEqual(entry["image"], "/pictures/mine.png")
        self.assertEqual(entry["command"], actions.PRESET_COMMANDS["apps.browser"])
        self.assertEqual(document.undo_label, "Assign action")
        document.set_image("1-1", None)
        document.assign_action("1-1", "media.next")
        self.assertEqual(document.entry("1-1")["image"], built_in_picture("media.next"))
        self.assertEqual(document.entry("1-1")["label"], title("media.next"))

    def test_assign_action_passes_options_and_label_through(self):
        document = new_document()
        document.assign_action("2-2", "apps.open_website", {"url": "https://example.com"}, label="Example")
        entry = document.entry("2-2")
        self.assertEqual(entry["label"], "Example")
        self.assertTrue(entry["command"].startswith("xdg-open "))
        self.assertIn("https://example.com", entry["command"])

    def test_set_image_none_restores_the_bundled_icon(self):
        document = new_document()
        document.set_key("1-1", entry_for_action("apps.browser"))
        document.set_image("1-1", "/pictures/mine.png")
        self.assertEqual(document.entry("1-1")["image"], "/pictures/mine.png")
        document.set_image("1-1", None)
        self.assertEqual(document.entry("1-1")["image"], built_in_picture("apps.browser"))

    def test_set_image_none_on_a_custom_command_clears_the_picture(self):
        document = new_document()
        document.set_key("1-1", {"label": "", "image": "/pictures/mine.png", "command": "notify-send Deck"})
        document.set_image("1-1", None)
        self.assertIsNone(document.entry("1-1")["image"])

    def test_set_image_on_a_missing_key_is_rejected(self):
        document = new_document()
        with self.assertRaisesRegex(ValueError, "No key at 2-2"):
            document.set_image("2-2", "/pictures/mine.png")

    def test_swap_keys_exchanges_entries_including_an_empty_key(self):
        document = new_document()
        document.set_key("1-1", entry_for_action("media.next"))
        document.set_key("1-2", entry_for_action("media.stop"))
        document.swap_keys("1-1", "1-2")
        self.assertEqual(document.entry("1-1")["label"], title("media.stop"))
        self.assertEqual(document.entry("1-2")["label"], title("media.next"))
        document.swap_keys("1-2", "3-5")
        self.assertIsNone(document.entry("1-2"))
        self.assertEqual(document.entry("3-5")["label"], title("media.next"))
        self.assertEqual(document.undo_label, "Swap keys")

    def test_swapping_a_key_with_itself_changes_nothing(self):
        document = new_document()
        document.set_key("1-1", entry_for_action("media.next"))
        before = document.undo_label
        self.assertTrue(document.swap_keys("1-1", "1-1").empty)
        self.assertEqual(document.undo_label, before)

    def test_duplicate_key_copies_into_an_empty_target_independently(self):
        document = new_document()
        document.set_key("1-1", entry_for_action("media.next"))
        document.duplicate_key("1-1", "1-2")
        self.assertEqual(document.entry("1-2")["command"], actions.PRESET_COMMANDS["media.next"])
        self.assertEqual(document.undo_label, "Duplicate key")
        document.set_label("1-2", "Changed")
        self.assertEqual(document.entry("1-1")["label"], title("media.next"))

    def test_duplicate_key_rejects_a_missing_source_or_occupied_target(self):
        document = new_document()
        with self.assertRaisesRegex(ValueError, "No key at 1-1"):
            document.duplicate_key("1-1", "1-2")
        document.set_key("1-1", entry_for_action("media.next"))
        document.set_key("1-2", entry_for_action("media.stop"))
        with self.assertRaisesRegex(ValueError, "Key 1-2 is not empty"):
            document.duplicate_key("1-1", "1-2")
        self.assertEqual(document.entry("1-2")["label"], title("media.stop"))

    def test_next_empty_walks_reading_order_and_wraps(self):
        document = new_document()
        starter = {
            position: entry_for_action("media.next")
            for position in actions.POSITIONS if position not in ("1-3", "3-1")
        }
        document.apply_layout(starter)
        self.assertEqual(document.next_empty("1-1"), "1-3")
        self.assertEqual(document.next_empty("1-3"), "3-1")
        self.assertEqual(document.next_empty("3-1"), "1-3")
        self.assertEqual(document.next_empty(""), "1-3")
        document.set_key("1-3", entry_for_action("media.next"))
        document.set_key("3-1", entry_for_action("media.next"))
        self.assertIsNone(document.next_empty("2-2"))


if __name__ == "__main__":
    unittest.main()
