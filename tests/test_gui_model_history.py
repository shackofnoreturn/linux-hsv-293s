"""Tests for gui_model.Document: label and setting edits, coalescing, undo and redo, and the dirty flag."""

from __future__ import annotations

import unittest

from mbox_streamdeck import actions
from mbox_streamdeck.gui.layouts import entry_for_action, layout_keys
from mbox_streamdeck.gui.model import COALESCE_SECONDS, HISTORY_LIMIT, MAX_LABEL_LENGTH, Document


class FakeClock:
    """Stands in for time.monotonic so the coalescing window can be stepped through."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def new_document() -> tuple[Document, FakeClock]:
    clock = FakeClock()
    return Document(clock=clock), clock


def title(action_id: str) -> str:
    return actions.action_by_id(action_id).title


class LabelEditTests(unittest.TestCase):
    def test_label_longer_than_the_limit_is_rejected(self):
        document, _ = new_document()
        document.set_key("1-1", entry_for_action("media.next"))
        document.set_label("1-1", "x" * MAX_LABEL_LENGTH)
        with self.assertRaisesRegex(ValueError, "Label must be 24 characters or fewer"):
            document.set_label("1-1", "x" * (MAX_LABEL_LENGTH + 1))
        self.assertEqual(document.entry("1-1")["label"], "x" * MAX_LABEL_LENGTH)

    def test_label_on_a_missing_key_is_rejected_and_records_nothing(self):
        document, _ = new_document()
        with self.assertRaisesRegex(ValueError, "No key at 2-2"):
            document.set_label("2-2", "Nope")
        self.assertFalse(document.can_undo)

    def test_typing_a_label_is_one_undo_step(self):
        document, clock = new_document()
        document.set_key("1-1", entry_for_action("media.play_pause"))
        original = document.entry("1-1")["label"]
        for text in ("P", "Pl", "Play"):
            document.set_label("1-1", text)
            clock.advance(0.3)
        self.assertEqual(document.entry("1-1")["label"], "Play")
        self.assertEqual(document.undo_label, "Rename key")
        document.undo()
        self.assertEqual(document.entry("1-1")["label"], original)
        self.assertEqual(document.undo_label, "Change key")

    def test_a_pause_longer_than_the_window_starts_a_new_step(self):
        document, clock = new_document()
        document.set_key("1-1", entry_for_action("media.play_pause"))
        document.set_label("1-1", "One")
        clock.advance(COALESCE_SECONDS + 0.5)
        document.set_label("1-1", "Two")
        document.undo()
        self.assertEqual(document.entry("1-1")["label"], "One")

    def test_labels_on_different_keys_are_separate_steps(self):
        document, _ = new_document()
        document.set_key("1-1", entry_for_action("media.play_pause"))
        document.set_key("1-2", entry_for_action("media.next"))
        document.set_label("1-1", "A")
        document.set_label("1-2", "B")
        document.undo()
        self.assertEqual(document.entry("1-2")["label"], title("media.next"))
        self.assertEqual(document.entry("1-1")["label"], "A")


class SettingEditTests(unittest.TestCase):
    def test_brightness_is_clamped_to_zero_and_one_hundred(self):
        document, _ = new_document()
        document.set_brightness(150)
        self.assertEqual(document.brightness, 100)
        document.set_brightness(-5)
        self.assertEqual(document.brightness, 0)
        document.set_brightness(42)
        self.assertEqual(document.brightness, 42)

    def test_brightness_rejects_bools_floats_and_text(self):
        document, _ = new_document()
        for value in (True, 40.0, "40"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Brightness must be a whole number"):
                document.set_brightness(value)
        self.assertEqual(document.brightness, 100)

    def test_brightness_drag_is_one_undo_step_and_other_edits_break_it(self):
        document, clock = new_document()
        document.set_brightness(90)
        clock.advance(0.2)
        document.set_brightness(80)
        clock.advance(0.2)
        document.set_font_size("Big")
        clock.advance(0.2)
        document.set_brightness(70)
        document.undo()
        self.assertEqual((document.brightness, document.font_size), (80, "Big"))
        document.undo()
        self.assertEqual((document.brightness, document.font_size), (80, "Medium"))
        document.undo()
        self.assertEqual(document.brightness, 100)

    def test_setting_the_same_brightness_records_nothing(self):
        document, _ = new_document()
        self.assertTrue(document.set_brightness(100).empty)
        self.assertFalse(document.can_undo)

    def test_font_size_must_be_known(self):
        document, _ = new_document()
        document.set_font_size("Big")
        self.assertEqual(document.font_size, "Big")
        self.assertEqual(document.undo_label, "Text size")
        with self.assertRaisesRegex(ValueError, "Font size must be Small, Medium or Big"):
            document.set_font_size("Huge")
        self.assertEqual(document.font_size, "Big")

    def test_side_widget_slots_and_names_are_checked(self):
        document, _ = new_document()
        document.set_side_widget(0, "Clock")
        self.assertEqual(document.side_widgets, ["Clock", "Off", "Off"])
        for index, value in ((3, "Clock"), (-1, "Clock"), (0, "Weather")):
            with self.subTest(index=index, value=value), \
                    self.assertRaisesRegex(ValueError, "Side display must be one of the three slots"):
                document.set_side_widget(index, value)
        self.assertEqual(document.side_widgets, ["Clock", "Off", "Off"])

    def test_swap_side_widgets_exchanges_slots(self):
        document, _ = new_document()
        document.set_side_widget(0, "Clock")
        document.set_side_widget(1, "Date")
        document.swap_side_widgets(0, 2)
        self.assertEqual(document.side_widgets, ["Off", "Date", "Clock"])
        self.assertTrue(document.swap_side_widgets(1, 1).empty)
        with self.assertRaisesRegex(ValueError, "Side display slots are 0, 1 and 2"):
            document.swap_side_widgets(0, 3)
        self.assertEqual(document.side_widgets, ["Off", "Date", "Clock"])

    def test_apply_layout_replaces_keys_and_leaves_settings_alone(self):
        document, _ = new_document()
        document.set_brightness(40)
        document.set_side_widget(0, "Clock")
        document.set_key("1-1", entry_for_action("media.next"))
        document.apply_layout(layout_keys("Starter"), label="Apply Starter layout")
        self.assertEqual(len(document.keys()), 15)
        self.assertEqual((document.brightness, document.side_widgets[0]), (40, "Clock"))
        self.assertEqual(document.undo_label, "Apply Starter layout")
        document.undo()
        self.assertEqual(set(document.keys()), {"1-1"})
        self.assertEqual(document.entry("1-1")["label"], title("media.next"))
        self.assertEqual(document.brightness, 40)


class HistoryTests(unittest.TestCase):
    def test_undo_and_redo_report_labels_and_redo_is_cleared_by_a_new_edit(self):
        document, _ = new_document()
        document.set_brightness(50)
        document.set_font_size("Big")
        label, change = document.undo()
        self.assertEqual(label, "Text size")
        self.assertTrue(change.font)
        self.assertEqual(document.font_size, "Medium")
        self.assertTrue(document.can_redo)
        self.assertEqual(document.redo_label, "Text size")
        document.set_side_widget(0, "Clock")
        self.assertFalse(document.can_redo)
        self.assertIsNone(document.redo())

    def test_redo_reapplies_the_undone_edit(self):
        document, _ = new_document()
        document.set_font_size("Big")
        document.undo()
        label, _change = document.redo()
        self.assertEqual(label, "Text size")
        self.assertEqual(document.font_size, "Big")
        self.assertFalse(document.can_redo)

    def test_undo_on_an_empty_history_returns_none(self):
        document, _ = new_document()
        self.assertIsNone(document.undo())

    def test_failed_edit_leaves_history_untouched(self):
        document, _ = new_document()
        document.set_brightness(60)
        with self.assertRaises(ValueError):
            document.set_font_size("Huge")
        self.assertEqual(document.undo_label, "Brightness")
        self.assertEqual(document.brightness, 60)

    def test_history_is_capped(self):
        document, _ = new_document()
        for step in range(HISTORY_LIMIT + 10):
            document.set_side_widget(0, "Clock" if step % 2 == 0 else "Date")
        steps = 0
        while document.undo() is not None:
            steps += 1
        self.assertEqual(steps, HISTORY_LIMIT)

    def test_dirty_follows_the_saved_state(self):
        document, clock = new_document()
        document.set_brightness(70)
        self.assertTrue(document.dirty)
        document.mark_saved()
        self.assertFalse(document.dirty)
        clock.advance(COALESCE_SECONDS + 1)
        document.set_brightness(71)
        self.assertTrue(document.dirty)
        document.undo()
        self.assertFalse(document.dirty)


if __name__ == "__main__":
    unittest.main()
