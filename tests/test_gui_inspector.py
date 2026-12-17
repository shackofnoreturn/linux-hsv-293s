"""Headless tests for gui_inspector: catalog mapping, picture and label helpers, summaries and defaults. No Tk.

The Tk editor tests live in test_gui_inspector_editor.py. Known limitations of the catalog mapping are pinned as
test_limited_* methods, so they keep describing today's behaviour until someone changes it on purpose.
"""

from __future__ import annotations

import dataclasses
import hashlib
import unittest
from pathlib import Path
from types import SimpleNamespace

from mbox_streamdeck import actions
from mbox_streamdeck.gui import inspector as gi
from mbox_streamdeck.gui.layouts import built_in_picture, entry_for_action
from mbox_streamdeck.gui.runtime import PressResult, RunResult

PRESET_IDS = (
    "media.play_pause", "media.next", "media.previous", "media.play", "media.pause", "media.stop",
    "audio.volume_up", "audio.volume_down", "audio.mute", "audio.mute_mic",
    "apps.browser", "apps.files", "apps.terminal", "system.lock",
)
TEMPLATE_IDS = ["apps.open_website", "apps.open_app"]
FEATURE_IDS = [
    "focus.timer", "focus.pomodoro", "focus.stopwatch", "focus.world_clock", "focus.habit",
    "fun.dice", "fun.coin", "fun.picker", "fun.quote", "fun.bingo", "fun.score", "fun.palette",
    "tools.snippet", "tools.bookmark", "tools.sound", "tools.network",
]
LIMITED_ACTIONS = ("apps.open_website", "apps.open_app")


def bundled_digest(action_id: str) -> str:
    """Digest suffix a saved copy of a bundled icon carries, computed the same way gui_layouts computes it."""
    return hashlib.sha256(Path(built_in_picture(action_id)).read_bytes()).hexdigest()[:16]


def bundled_key(label: str = "Timer") -> dict:
    """A focus timer key that uses its bundled icon, as a newly added key does."""
    spec = actions.BY_ID["focus.timer"]
    return entry_for_action(spec.id, actions.default_options(spec), label=label)


class CatalogRoundTripTests(unittest.TestCase):
    def test_strict_catalog_actions_reload_as_themselves(self) -> None:
        for spec in actions.ACTIONS:
            if spec.id.startswith("other.") or spec.id in LIMITED_ACTIONS:
                continue
            with self.subTest(action=spec.id):
                defaults = actions.default_options(spec)
                got, options = gi.mapped_action(entry_for_action(spec.id, defaults))
                self.assertEqual(got.id, spec.id)
                self.assertEqual(
                    actions.normalize_options(got, options),
                    actions.normalize_options(spec, defaults),
                )

    def test_command_presets_are_exactly_the_preset_ids(self) -> None:
        self.assertEqual(tuple(spec.id for spec in actions.ACTIONS if spec.kind == "command"), PRESET_IDS)

    def test_preset_entries_carry_the_catalog_command(self) -> None:
        for action_id in PRESET_IDS:
            with self.subTest(action=action_id):
                entry = entry_for_action(action_id)
                self.assertEqual(entry["command"], actions.PRESET_COMMANDS[action_id])
                got, options = gi.mapped_action(entry)
                self.assertEqual((got.id, options), (action_id, {}))

    def test_other_actions_reload_with_their_options(self) -> None:
        cases = {
            "other.switch_profile": {"profile": "Work"},
            "other.sequence": {"commands": ["notify-send Deck 'Sequence ran'", "playerctl next"]},
            "other.custom": {"command": "echo hi"},
        }
        for action_id, raw in cases.items():
            with self.subTest(action=action_id):
                got, options = gi.mapped_action(entry_for_action(action_id, raw, label="L"))
                self.assertEqual(got.id, action_id)
                self.assertEqual(options, raw)

    def test_templates_and_features_are_exactly_the_expected_ids(self) -> None:
        self.assertEqual([spec.id for spec in actions.ACTIONS if spec.template], TEMPLATE_IDS)
        self.assertEqual([spec.id for spec in actions.ACTIONS if spec.feature], FEATURE_IDS)


class LimitedReloadTests(unittest.TestCase):
    """Known limitations, one method each. They pin how a saved key maps back today."""

    def test_limited_open_website_default_url_reloads_as_browser(self) -> None:
        spec = actions.BY_ID["apps.open_website"]
        entry = entry_for_action(spec.id, actions.default_options(spec))
        self.assertEqual(entry["command"], "xdg-open https://www.google.com")
        got, options = gi.mapped_action(entry)
        self.assertEqual(got.id, "apps.browser")
        self.assertEqual(options, {})
        self.assertEqual(entry["command"], entry_for_action("apps.browser")["command"])

    def test_limited_open_app_default_options_raise_path_required(self) -> None:
        spec = actions.BY_ID["apps.open_app"]
        with self.assertRaises(ValueError) as caught:
            entry_for_action(spec.id, actions.default_options(spec))
        self.assertEqual(str(caught.exception), "path is required")

    def test_limited_open_app_with_a_path_reloads_as_custom_command(self) -> None:
        entry = entry_for_action("apps.open_app", {"path": "C:/Windows/notepad.exe"})
        self.assertEqual(entry["command"], "C:/Windows/notepad.exe")
        got, options = gi.mapped_action(entry)
        self.assertEqual(got.id, "other.custom")
        self.assertEqual(options, {"command": "C:/Windows/notepad.exe"})


class MappedActionTests(unittest.TestCase):
    def test_feature_entry_keeps_its_stored_options(self) -> None:
        entry = entry_for_action("focus.timer", {"name": "Work", "minutes": 25}, label="Work")
        got, options = gi.mapped_action(entry)
        self.assertEqual(got.id, "focus.timer")
        self.assertEqual(options, {"name": "Work", "minutes": 25})

    def test_mapped_options_are_a_copy_of_the_entry_options(self) -> None:
        entry = entry_for_action("focus.timer", {"name": "Work", "minutes": 25}, label="Work")
        _got, options = gi.mapped_action(entry)
        options["minutes"] = 99
        self.assertEqual(entry["options"]["minutes"], 25)

    def test_feature_without_stored_options_maps_to_an_empty_dict(self) -> None:
        got, options = gi.mapped_action({"feature": "coin", "label": "Coin"})
        self.assertEqual(got.id, "fun.coin")
        self.assertEqual(options, {})

    def test_template_command_maps_back_to_its_action_with_the_parsed_url(self) -> None:
        entry = entry_for_action("apps.open_website", {"url": "https://example.com/?q=a&b"})
        self.assertEqual(entry["command"], "xdg-open 'https://example.com/?q=a&b'")
        got, options = gi.mapped_action(entry)
        self.assertEqual(got.id, "apps.open_website")
        self.assertEqual(options, {"url": "https://example.com/?q=a&b"})

    def test_switch_sequence_and_custom_entries_map_to_other_actions(self) -> None:
        cases = (
            ({"switch_profile": "Work"}, "other.switch_profile", {"profile": "Work"}),
            ({"actions": ["x", "y"]}, "other.sequence", {"commands": ["x", "y"]}),
            ({"command": "echo hi"}, "other.custom", {"command": "echo hi"}),
        )
        for entry, action_id, options in cases:
            with self.subTest(action=action_id):
                got, values = gi.mapped_action(entry)
                self.assertEqual(got.id, action_id)
                self.assertEqual(values, options)

    def test_entry_without_a_command_maps_to_an_empty_custom_command(self) -> None:
        for entry in ({}, {"command": None}, {"command": ""}):
            with self.subTest(entry=entry):
                got, options = gi.mapped_action(entry)
                self.assertEqual(got.id, "other.custom")
                self.assertEqual(options, {"command": ""})


class PictureAndLabelHelperTests(unittest.TestCase):
    def test_custom_picture_is_none_for_bundled_copied_or_missing_pictures(self) -> None:
        built = bundled_key()
        digest = bundled_digest("focus.timer")
        cases = (
            ("bundled path", built, None),
            ("digest-suffixed copy", dict(built, image=f"icons/key-1-1-{digest}.png"), None),
            ("no image", dict(built, image=None), None),
            ("no entry", None, None),
            ("own picture", dict(built, image="C:/pics/mine.png"), "C:/pics/mine.png"),
        )
        for name, entry, expected in cases:
            with self.subTest(case=name):
                self.assertEqual(gi.custom_picture(entry), expected)

    def test_comparable_replaces_a_bundled_picture_with_the_marker(self) -> None:
        built = bundled_key()
        self.assertEqual(gi.comparable(built)["image"], gi.BUNDLED)
        self.assertEqual(gi.comparable(built)["label"], "Timer")
        digest = bundled_digest("focus.timer")
        copy = dict(built, image=f"icons/key-1-1-{digest}.png")
        self.assertEqual(gi.comparable(copy), gi.comparable(built))

    def test_comparable_keeps_an_own_picture_and_copies_the_entry(self) -> None:
        built = bundled_key()
        own = dict(built, image="C:/pics/mine.png")
        self.assertEqual(gi.comparable(own)["image"], "C:/pics/mine.png")
        self.assertIsNone(gi.comparable(None))
        compared = gi.comparable(own)
        compared["label"] = "Changed"
        self.assertEqual(own["label"], "Timer")

    def test_label_text_strips_and_empties_to_none(self) -> None:
        cases = {"  ": None, "": None, " Hi ": "Hi", "Two  words": "Two  words"}
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(gi.label_text(raw), expected)

    def test_screen_text_joins_the_non_empty_parts_in_order(self) -> None:
        cases = (
            (SimpleNamespace(caption="DICE", value="6", footer=""), "DICE 6"),
            (SimpleNamespace(caption="", value="", footer="Tap"), "Tap"),
            (SimpleNamespace(caption="A", value="B", footer="C"), "A B C"),
            (SimpleNamespace(caption="", value="", footer=""), ""),
            (None, ""),
        )
        for frame, expected in cases:
            with self.subTest(frame=frame):
                self.assertEqual(gi.screen_text(frame), expected)


class SummaryTextTests(unittest.TestCase):
    def test_press_summary_lists_each_line_then_the_screen(self) -> None:
        frame = SimpleNamespace(caption="DICE", value="6", footer="")
        result = PressResult("1-1", frame, ("Would run: Play", "Would run: Pause"))
        self.assertEqual(gi.press_summary(result), "Would run: Play\nWould run: Pause\nScreen: DICE 6")

    def test_press_summary_without_lines_or_screen_says_nothing_would_run(self) -> None:
        self.assertEqual(gi.press_summary(PressResult("1-1")), "Nothing would run.")

    def test_press_summary_with_only_a_screen_shows_just_the_screen(self) -> None:
        frame = SimpleNamespace(caption="", value="", footer="Ready")
        self.assertEqual(gi.press_summary(PressResult("1-1", frame)), "Screen: Ready")

    def test_run_summary_lists_started_skipped_errors_then_the_screen(self) -> None:
        frame = SimpleNamespace(caption="TIMER", value="4:59", footer="")
        result = RunResult("1-1", frame, ("Play", "Pause"), ("Wait",), ("Open: no tool",))
        self.assertEqual(
            gi.run_summary(result),
            "Started: Play; Pause\nSkipped: Wait\nErrors: Open: no tool\nScreen: TIMER 4:59",
        )

    def test_run_summary_with_nothing_to_report_says_nothing_to_run(self) -> None:
        self.assertEqual(gi.run_summary(RunResult("1-1")), "Nothing to run.")

    def test_run_summary_omits_sections_that_are_empty(self) -> None:
        self.assertEqual(gi.run_summary(RunResult("1-1", None, ("Play",))), "Started: Play")
        self.assertEqual(gi.run_summary(RunResult("1-1", None, (), ("Wait",))), "Skipped: Wait")
        self.assertEqual(gi.run_summary(RunResult("1-1", None, (), (), ("E",))), "Errors: E")


class DataclassDefaultTests(unittest.TestCase):
    def test_shown_defaults(self) -> None:
        shown = gi.Shown()
        self.assertIsNone(shown.tile)
        self.assertIsNone(shown.entry)
        self.assertIsNone(shown.frame)
        self.assertEqual(shown.side_widget, "Off")
        self.assertEqual(shown.font_size, "Medium")
        self.assertIsNone(shown.base_dir)

    def test_shown_is_frozen(self) -> None:
        shown = gi.Shown(tile=("key", "1-1"))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            shown.tile = ("key", "2-2")  # type: ignore[misc]

    def test_inspector_actions_defaults_do_nothing(self) -> None:
        cb = gi.InspectorActions()
        self.assertIsNone(cb.apply("1-1", "focus.timer", {}, None))
        self.assertIsNone(cb.clear("1-1"))
        self.assertIsNone(cb.duplicate("1-1", "2-1"))
        self.assertIsNone(cb.next_empty("1-1"))
        self.assertIsNone(cb.pick_picture())
        self.assertIsNone(cb.set_picture("1-1", None))
        self.assertIsNone(cb.side_widget(1, "Clock"))
        self.assertEqual(cb.test_press("1-1"), PressResult("1-1"))
        self.assertIsNone(cb.run_now("1-1"))
        self.assertEqual(cb.profile_names(), [])
        self.assertIsNone(cb.pick_path())


class ConstantTests(unittest.TestCase):
    def test_preview_geometry(self) -> None:
        self.assertEqual(gi.PREVIEW_SIZE, 224)
        self.assertEqual(gi.PICTURE_INSET, 5)
        self.assertEqual(gi.PICTURE_SIZE, 198)

    def test_user_facing_text_is_exact(self) -> None:
        self.assertEqual(gi.BUNDLED, "<bundled picture>")
        self.assertEqual(gi.CHOOSE_ACTION, "Choose an action for this key.")
        self.assertEqual(gi.TOO_LONG, "Label must be 24 characters or fewer.")
        self.assertEqual(gi.EMPTY_TEXT, "+ Empty")
        self.assertEqual(gi.EMPTY_TITLE, "Empty key")
        self.assertEqual(gi.SIDE_TITLE, "Side display")
        self.assertEqual(gi.HINT_TEXT, "Select a key or side display on the deck to edit it.")


if __name__ == "__main__":
    unittest.main()
