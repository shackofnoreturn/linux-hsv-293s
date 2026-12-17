"""Tk tests for the Inspector editor: key drafts, Apply, action changes, side displays, test and run, and key buttons.

Each test builds its own withdrawn root, so nothing is drawn and no event loop runs. Handlers that a withdrawn root never
receives from a real Return key or combobox event are called directly. Pure helpers are in test_gui_inspector.py, and the
option form, pictures and side clock are in test_gui_inspector_fields.py.
"""

from __future__ import annotations

import datetime as dt
import tkinter as tk
import unittest
from tkinter import ttk

from mbox_streamdeck import actions
from mbox_streamdeck.gui import inspector as gi
from mbox_streamdeck.gui.catalog import choice_label
from mbox_streamdeck.gui.icons import IconCache
from mbox_streamdeck.gui.layouts import entry_for_action
from mbox_streamdeck.gui.runtime import BridgeError, PressResult, RunResult
from mbox_streamdeck.gui.theme import apply_theme, make_fonts, palette

FIXED_NOW = dt.datetime(2026, 12, 17, 9, 5)


def make_root(testcase: unittest.TestCase) -> tk.Tk:
    """A withdrawn Tk root, destroyed after the test. Without a display the test is skipped, not failed."""
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display: {error}") from error
    root.withdraw()
    testcase.addCleanup(root.destroy)
    return root


def enabled(button: ttk.Button) -> bool:
    return bool(button.instate(["!disabled"]))


class FakeDeck:
    """Recording stand-in for the app's InspectorActions. Every callback appends one tuple to calls."""

    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.free_slot: str | None = "2-1"
        self.picture: str | None = "C:/pics/new.png"
        self.path: str | None = None
        self.press_error: str | None = None
        self.run_result: RunResult | None = None

    def callbacks(self) -> gi.InspectorActions:
        return gi.InspectorActions(
            apply=lambda position, action_id, options, label: self.calls.append(
                ("apply", position, action_id, dict(options), label)
            ),
            clear=lambda position: self.calls.append(("clear", position)),
            duplicate=lambda source, target: self.calls.append(("duplicate", source, target)),
            next_empty=lambda _position: self.free_slot,
            pick_picture=lambda: self.picture,
            set_picture=lambda position, path: self.calls.append(("picture", position, path)),
            side_widget=lambda index, name: self.calls.append(("side", index, name)),
            test_press=self._press,
            run_now=lambda _position: self.run_result,
            profile_names=lambda: ["Default"],
            pick_path=lambda: self.path,
        )

    def _press(self, position: str) -> PressResult:
        if self.press_error is not None:
            raise BridgeError(self.press_error)
        return PressResult(position, None, ("Would run: Play",))


class InspectorTestCase(unittest.TestCase):
    """An Inspector on a withdrawn root, wired to a FakeDeck, with nothing shown yet."""

    def setUp(self) -> None:
        self.root = make_root(self)
        self.now = FIXED_NOW
        fonts = make_fonts(self.root)
        apply_theme(self.root, True, fonts)
        colors = palette(True)
        self.deck = FakeDeck()
        self.insp = gi.Inspector(
            self.root,
            palette=colors,
            icons=IconCache(self.root, placeholder_color=colors["tile"]),
            callbacks=self.deck.callbacks(),
            fonts=fonts,
            clock=lambda: self.now,
        )
        self.insp.pack(fill="both", expand=True)
        self.focus = actions.BY_ID["focus.timer"]
        self.focus_entry = entry_for_action("focus.timer", actions.default_options(self.focus), label="Timer")

    def show_key(self, entry: dict | None, position: str = "1-1") -> None:
        self.insp.show(gi.Shown(tile=("key", position), entry=entry, frame=None))


class KeyDraftTests(InspectorTestCase):
    """A saved key shows its action and label, and Apply writes the draft back through the callback."""

    def setUp(self) -> None:
        super().setUp()
        self.show_key(self.focus_entry)

    def test_key_shows_its_action_in_the_action_box(self) -> None:
        self.assertEqual(self.insp._action_box.get(), choice_label(self.focus))
        self.assertEqual(self.insp.draft()["feature"], "timer")

    def test_label_loads_from_the_saved_key(self) -> None:
        self.assertEqual(self.insp._label_var.get(), "Timer")

    def test_unchanged_key_keeps_apply_disabled_and_refuses_to_apply(self) -> None:
        self.assertFalse(self.insp.apply_enabled())
        self.assertEqual(self.insp.status_text(), "")
        self.assertIs(self.insp.apply_draft(), False)
        self.assertEqual(self.deck.calls, [])

    def test_draft_equals_the_saved_entry(self) -> None:
        self.assertEqual(gi.comparable(self.insp.draft()), gi.comparable(self.focus_entry))

    def test_duplicate_is_enabled_when_a_slot_is_free(self) -> None:
        self.assertTrue(enabled(self.insp._duplicate_button))

    def test_duplicate_is_disabled_when_no_slot_is_free(self) -> None:
        self.deck.free_slot = None
        self.show_key(self.focus_entry)
        self.assertFalse(enabled(self.insp._duplicate_button))

    def test_test_and_run_are_enabled_for_a_key_with_an_entry(self) -> None:
        self.assertTrue(enabled(self.insp._test_button))
        self.assertTrue(enabled(self.insp._run_button))

    def test_typing_a_label_enables_apply(self) -> None:
        self.insp._label_var.set("Timer 2")
        self.assertTrue(self.insp.apply_enabled())

    def test_apply_draft_returns_true_for_a_changed_draft(self) -> None:
        self.insp._label_var.set("Timer 2")
        self.assertIs(self.insp.apply_draft(), True)

    def test_apply_calls_back_with_position_action_options_and_label(self) -> None:
        self.insp._label_var.set("Timer 2")
        self.insp.apply_draft()
        self.assertEqual(
            self.deck.calls,
            [("apply", "1-1", "focus.timer", {"name": "Timer", "minutes": 5}, "Timer 2")],
        )

    def test_label_of_exactly_24_characters_is_allowed(self) -> None:
        self.insp._label_var.set("x" * 24)
        self.assertTrue(self.insp.apply_enabled())
        self.assertEqual(self.insp._count.cget("text"), "24/24")

    def test_label_over_24_characters_blocks_apply(self) -> None:
        self.insp._label_var.set("x" * 25)
        self.assertFalse(self.insp.apply_enabled())
        self.assertEqual(self.insp.status_text(), "Label must be 24 characters or fewer.")
        self.assertEqual(self.insp._count.cget("text"), "25/24")

    def test_label_over_24_characters_makes_apply_draft_refuse(self) -> None:
        self.insp._label_var.set("x" * 25)
        self.assertIs(self.insp.apply_draft(), False)
        self.assertEqual(self.deck.calls, [])


class ActionChangeTests(InspectorTestCase):
    """Choosing an action refills the label only when the label was blank or still the old title."""

    def setUp(self) -> None:
        super().setUp()
        self.pomodoro = actions.BY_ID["focus.pomodoro"]
        self.show_key(self.focus_entry)

    def test_choosing_an_action_fills_a_label_that_still_has_the_old_title(self) -> None:
        self.insp._label_var.set(self.focus.title)
        self.insp._action_box.set(choice_label(self.pomodoro))
        self.insp._on_action_chosen()
        self.assertEqual(self.insp._label_var.get(), "Pomodoro")

    def test_custom_label_is_kept_when_the_action_changes(self) -> None:
        self.insp._label_var.set(self.focus.title)
        self.insp._action_box.set(choice_label(self.pomodoro))
        self.insp._on_action_chosen()
        self.insp._label_var.set("My label")
        self.insp._action_box.set(choice_label(self.focus))
        self.insp._on_action_chosen()
        self.assertEqual(self.insp._label_var.get(), "My label")

    def test_a_picture_only_change_keeps_the_draft(self) -> None:
        self.insp._label_var.set("Draft")
        self.show_key(dict(self.focus_entry, image="C:/pics/new.png"))
        self.assertEqual(self.insp._label_var.get(), "Draft")
        self.assertEqual(self.insp.draft()["image"], "C:/pics/new.png")

    def test_an_external_change_reloads_the_draft(self) -> None:
        self.insp._label_var.set("Draft")
        self.show_key(dict(self.focus_entry, label="Saved"))
        self.assertEqual(self.insp._label_var.get(), "Saved")


class EmptyKeyTests(InspectorTestCase):
    """An empty key has no action yet: nothing but Choose can be used until an action is picked."""

    def setUp(self) -> None:
        super().setUp()
        self.show_key(None, position="3-5")

    def test_empty_key_asks_for_an_action(self) -> None:
        self.assertIsNone(self.insp._spec)
        self.assertEqual(self.insp.status_text(), gi.CHOOSE_ACTION)

    def test_empty_key_disables_every_key_button(self) -> None:
        for name in ("_apply_button", "_duplicate_button", "_clear_button", "_test_button", "_run_button",
                     "_picture_button", "_remove_button"):
            with self.subTest(button=name):
                self.assertFalse(enabled(getattr(self.insp, name)))

    def test_choosing_an_action_gives_a_valid_draft(self) -> None:
        pick = actions.BY_ID["media.play_pause"]
        self.insp._action_box.set(choice_label(pick))
        self.insp._on_action_chosen()
        self.assertEqual(self.insp.status_text(), "")
        self.assertEqual(self.insp._label_var.get(), "Play / pause")
        self.assertTrue(self.insp.apply_enabled())

    def test_apply_writes_the_new_action_to_the_empty_key(self) -> None:
        pick = actions.BY_ID["media.play_pause"]
        self.insp._action_box.set(choice_label(pick))
        self.insp._on_action_chosen()
        self.assertIs(self.insp.apply_draft(), True)
        self.assertEqual(self.deck.calls, [("apply", "3-5", "media.play_pause", {}, "Play / pause")])


class SideDisplayTests(InspectorTestCase):
    """A side display shows its own choice; the key box is hidden while it is selected."""

    def setUp(self) -> None:
        super().setUp()
        self.insp.show(gi.Shown(tile=("side", 1), entry=None, frame=None, side_widget="Clock"))

    def test_side_display_shows_its_choice_and_its_box(self) -> None:
        self.assertEqual(self.insp._side_choice.get(), "Clock")
        self.assertEqual(self.insp._side_box.winfo_manager(), "pack")
        self.assertEqual(self.insp._key_box.winfo_manager(), "")

    def test_unknown_side_widget_falls_back_to_off(self) -> None:
        self.insp.show(gi.Shown(tile=("side", 1), entry=None, frame=None, side_widget="Bogus"))
        self.assertEqual(self.insp._side_choice.get(), "Off")

    def test_choosing_a_side_widget_calls_back_once(self) -> None:
        self.insp._side_choice.set("Memory")
        self.insp._on_side_chosen()
        self.assertEqual(self.deck.calls, [("side", 1, "Memory")])


class TestAndRunTests(InspectorTestCase):
    """Test press and Run now report what happened in the result line, and never write to the deck."""

    def setUp(self) -> None:
        super().setUp()
        self.show_key(self.focus_entry)

    def test_test_press_lists_what_would_run(self) -> None:
        self.insp._test_press()
        self.assertEqual(self.insp._result.cget("text"), "Would run: Play")
        self.assertEqual(self.deck.calls, [])

    def test_test_press_shows_a_bridge_error_text(self) -> None:
        self.deck.press_error = "no runtime"
        self.insp._test_press()
        self.assertEqual(self.insp._result.cget("text"), "no runtime")

    def test_run_now_with_nothing_run_says_so(self) -> None:
        self.insp._run_now()
        self.assertEqual(self.insp._result.cget("text"), "Nothing was run.")

    def test_run_now_summarises_started_skipped_and_errors(self) -> None:
        self.deck.run_result = RunResult("1-1", None, ("Play",), ("Wait",), ("Open: no tool",))
        self.insp._run_now()
        self.assertEqual(
            self.insp._result.cget("text"),
            "Started: Play\nSkipped: Wait\nErrors: Open: no tool",
        )


class KeyButtonTests(InspectorTestCase):
    """Duplicate, Clear, Picture and Remove act at once through the callbacks."""

    def setUp(self) -> None:
        super().setUp()
        self.show_key(self.focus_entry)

    def test_duplicate_copies_to_the_free_slot(self) -> None:
        self.insp._duplicate()
        self.assertEqual(self.deck.calls, [("duplicate", "1-1", "2-1")])

    def test_clear_empties_the_key(self) -> None:
        self.insp._clear()
        self.assertEqual(self.deck.calls, [("clear", "1-1")])

    def test_picture_button_sets_the_chosen_picture(self) -> None:
        self.insp._choose_picture()
        self.assertEqual(self.deck.calls, [("picture", "1-1", "C:/pics/new.png")])

    def test_cancelled_picture_choice_changes_nothing(self) -> None:
        self.deck.picture = None
        self.insp._choose_picture()
        self.assertEqual(self.deck.calls, [])

    def test_remove_is_enabled_for_an_own_picture_and_clears_it(self) -> None:
        self.show_key(dict(self.focus_entry, image="C:/pics/mine.png"))
        self.assertTrue(enabled(self.insp._remove_button))
        self.insp._remove_picture()
        self.assertEqual(self.deck.calls, [("picture", "1-1", None)])

    def test_remove_is_disabled_for_the_bundled_picture(self) -> None:
        self.assertFalse(enabled(self.insp._remove_button))


class NoSelectionTests(InspectorTestCase):
    """With nothing selected the hint shows, and there is no draft to apply."""

    def setUp(self) -> None:
        super().setUp()
        self.show_key(self.focus_entry)
        self.insp.show(gi.Shown())

    def test_nothing_selected_shows_the_hint_and_hides_the_key_box(self) -> None:
        self.assertEqual(self.insp._hint.winfo_manager(), "pack")
        self.assertEqual(self.insp._hint.cget("text"), gi.HINT_TEXT)
        self.assertEqual(self.insp._key_box.winfo_manager(), "")

    def test_nothing_selected_has_no_tile_draft_or_apply(self) -> None:
        self.assertIsNone(self.insp.selected_tile())
        self.assertIsNone(self.insp.draft())
        self.assertIs(self.insp.apply_draft(), False)
        self.assertEqual(self.deck.calls, [])


if __name__ == "__main__":
    unittest.main()
