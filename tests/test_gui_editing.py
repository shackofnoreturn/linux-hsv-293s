"""Tests for gui_editing: picture checks, edits from the deck, the actions panel, the inspector and the top bar.

A real ProfileStore, ProfileManager, Document and DeckBridge run over a temporary folder. The dialogs, the activity
feed, the selection and the effect executor are fakes, so no dialog opens, no effect runs and no Tk window is needed.
"""

from __future__ import annotations

import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mbox_streamdeck import actions
from mbox_streamdeck.runtime.deck_runtime import DeckRuntime
from mbox_streamdeck.runtime.deck_types import Effect
from mbox_streamdeck.gui.editing import Editing, picture_problem
from mbox_streamdeck.gui.layouts import built_in_picture
from mbox_streamdeck.gui.profiles import ProfileManager
from mbox_streamdeck.gui.runtime import BridgeError, DeckBridge
from mbox_streamdeck.gui.storage import MAX_IMAGE_BYTES, ProfileStore, blank_profile, read_profile

LAYOUT_TEXT = (
    "Replace all keys with the Starter layout? Side displays and brightness stay as they are. "
    "Undo (Ctrl+Z) brings the old keys back."
)
RUN_TEXT = "Run the action on key 1-2 now? Programs and commands run on this computer."
FULL_TEXT = "The deck has no empty key. Select a key to replace its action."


def fixed_clock() -> float:
    return 1000.0


def make_file(folder: Path, name: str) -> str:
    path = folder / name
    path.write_bytes(b"\0" * 4)
    return str(path)


class FakeFeed:
    def __init__(self) -> None:
        self.entries: list[tuple[str, str]] = []

    def add(self, message: str, *, level: str = "info") -> None:
        self.entries.append((level, message))

    def messages(self) -> list[str]:
        return [message for _, message in self.entries]


class FakeDialogs:
    def __init__(self, *, confirm: bool = True, path: str | None = None) -> None:
        self.confirm_answer = confirm
        self.path_answer = path
        self.confirms: list[tuple[str, str, str, str]] = []
        self.errors: list[tuple[str, str]] = []
        self.opened: list[tuple[str, list[tuple[str, str]]]] = []

    def confirm(self, title: str, message: str, ok: str = "OK", cancel: str = "Cancel") -> bool:
        self.confirms.append((title, message, ok, cancel))
        return self.confirm_answer

    def ask_text(self, title: str, prompt: str, initial: str = "") -> None:
        return None

    def error(self, title: str, message: str) -> None:
        self.errors.append((title, message))

    def open_file(self, title: str, filetypes: list[tuple[str, str]]) -> str | None:
        self.opened.append((title, filetypes))
        return self.path_answer

    def save_file(self, title: str, filetypes: list[tuple[str, str]], default_extension: str, initial: str) -> None:
        return None


class FakeExecutor:
    """Stands in for effects.execute: records each effect, then answers with a marker, None, or raises."""

    def __init__(self, *, answer: str | None = "started", error: Exception | None = None,
                 fail_first_only: bool = False) -> None:
        self.answer = answer
        self.error = error
        self.fail_first_only = fail_first_only
        self.calls: list[Effect] = []

    def __call__(self, effect: Effect) -> str | None:
        self.calls.append(effect)
        if self.error is not None and (not self.fail_first_only or len(self.calls) == 1):
            raise self.error
        return self.answer


class Harness:
    """The editing layer over real collaborators. Like gui_app, a change to the keys re-syncs the deck bridge."""

    def __init__(self, test: unittest.TestCase, *, confirm: bool = True, path: str | None = None,
                 executor: FakeExecutor | None = None, make_runtime=None) -> None:
        folder = tempfile.TemporaryDirectory()
        test.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.feed = FakeFeed()
        self.dialogs = FakeDialogs(confirm=confirm, path=path)
        self.executor = executor if executor is not None else FakeExecutor()
        self.bridge = DeckBridge(
            make_runtime=make_runtime or (lambda: DeckRuntime(None, clock=fixed_clock, rng=random.Random(0))),
            execute=self.executor,
        )
        self.store = ProfileStore(self.root / "config.json")
        self.changes: list = []
        self.selected = None
        self.selections: list = []
        self.profiles = ProfileManager(self.store, self.dialogs, feed=self.feed, on_change=self._profile_changed)
        self.profiles.start(blank_profile())
        self.bridge.set_keys(self.document.keys())
        self.editing = Editing(
            profiles=self.profiles, bridge=self.bridge, dialogs=self.dialogs, feed=self.feed,
            on_change=self._changed, selected=lambda: self.selected, select=self._select,
        )

    @property
    def document(self):
        return self.profiles.document

    def _changed(self, change) -> None:
        self.changes.append(change)
        self.bridge.set_keys(self.document.keys())

    def _profile_changed(self) -> None:
        self.bridge.set_keys(self.document.keys())

    def _select(self, tile) -> None:
        self.selections.append(tile)
        self.selected = tile


class PictureProblemTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_common_picture_types_are_accepted_whatever_the_case(self) -> None:
        for name in ("a.png", "b.JPG", "c.jpeg", "d.WebP", "e.bmp", "f.gif"):
            with self.subTest(name=name):
                self.assertIsNone(picture_problem(make_file(self.folder, name)))

    def test_other_file_types_are_refused_before_the_file_is_looked_at(self) -> None:
        message = "use a PNG, JPEG, WebP, BMP or GIF picture"
        for name in ("notes.txt", "vector.svg", "no-extension"):
            with self.subTest(name=name):
                self.assertEqual(picture_problem(str(self.folder / name)), message)

    def test_a_missing_picture_is_refused(self) -> None:
        self.assertEqual(picture_problem(str(self.folder / "absent.png")), "the file does not exist")

    def test_size_limit_accepts_exactly_ten_megabytes_and_refuses_one_byte_more(self) -> None:
        for name, size in (("limit.png", MAX_IMAGE_BYTES), ("over.png", MAX_IMAGE_BYTES + 1)):
            with (self.folder / name).open("wb") as stream:
                stream.truncate(size)
        self.assertIsNone(picture_problem(str(self.folder / "limit.png")))
        self.assertEqual(picture_problem(str(self.folder / "over.png")), "the picture is larger than 10 MB")


class DeckEditTests(unittest.TestCase):
    def test_cycling_a_side_display_visits_every_widget_and_wraps_to_off(self) -> None:
        h = Harness(self)
        seen = []
        for _ in range(6):
            h.editing.cycle_side(0)
            seen.append(h.document.side_widgets[0])
        self.assertEqual(seen, ["Clock", "Date", "Memory", "CPU", "Audio", "Off"])
        self.assertEqual({change.sides for change in h.changes}, {frozenset({0})})

    def test_swapping_keys_moves_the_entries_and_reports_both_positions(self) -> None:
        h = Harness(self)
        h.editing.apply_entry("1-1", "media.next", {}, None)
        h.editing.swap_keys("1-1", "2-2")
        self.assertIsNone(h.document.entry("1-1"))
        self.assertEqual(h.document.entry("2-2")["command"], "playerctl next")
        self.assertEqual(h.changes[-1].keys, frozenset({"1-1", "2-2"}))

    def test_swapping_side_displays_reports_only_the_slots_that_differ(self) -> None:
        h = Harness(self)
        h.editing.set_side(0, "Clock")
        h.editing.swap_sides(0, 2)
        self.assertEqual(h.document.side_widgets, ["Off", "Off", "Clock"])
        self.assertEqual(h.changes[-1].sides, frozenset({0, 2}))

    def test_clearing_a_key_removes_its_entry(self) -> None:
        h = Harness(self)
        h.editing.apply_entry("3-3", "media.stop", {}, None)
        h.editing.clear_key("3-3")
        self.assertIsNone(h.document.entry("3-3"))
        self.assertEqual(h.changes[-1].keys, frozenset({"3-3"}))
        self.assertEqual(h.document.undo_label, "Clear key")

    def test_brightness_and_text_size_report_their_own_parts(self) -> None:
        h = Harness(self)
        h.editing.set_brightness(40)
        self.assertEqual((h.document.brightness, h.changes[-1].brightness, h.changes[-1].font), (40, True, False))
        h.editing.set_font_size("Big")
        self.assertEqual((h.document.font_size, h.changes[-1].font), ("Big", True))

    def test_a_rejected_setting_is_reported_and_leaves_the_profile_alone(self) -> None:
        h = Harness(self)
        h.editing.set_font_size("Huge")
        self.assertEqual(h.feed.entries, [("error", "Text size: Font size must be Small, Medium or Big")])
        self.assertEqual(h.changes, [])
        self.assertFalse(h.document.dirty)

    def test_a_rejected_key_edit_names_the_edit_in_the_feed(self) -> None:
        h = Harness(self)
        h.editing.clear_key("9-9")
        self.assertEqual(h.feed.entries, [("error", "Clear key: invalid key position '9-9'; expected row-column 1-1..3-5")])
        self.assertEqual(h.changes, [])

    def test_an_edit_that_changes_nothing_reports_an_empty_change_and_stays_clean(self) -> None:
        h = Harness(self)
        h.editing.set_side(0, "Off")
        self.assertEqual(len(h.changes), 1)
        self.assertTrue(h.changes[0].empty)
        self.assertFalse(h.document.dirty)
        self.assertEqual(h.feed.entries, [])
