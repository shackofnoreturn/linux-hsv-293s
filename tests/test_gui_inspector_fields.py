"""Tk tests for the Inspector's option form, Browse button, key picture and side clock.

Built on InspectorTestCase from test_gui_inspector_editor. Nothing is drawn: roots are withdrawn, pixels and PPM bytes come
from Tk photo images, and pictures are tiny PNGs written to a temp directory. Known limitations are test_limited_* methods.
"""

from __future__ import annotations

import datetime as dt
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import ttk

from mbox_streamdeck import actions
from mbox_streamdeck.gui import inspector as gi
from mbox_streamdeck.device import key_render
from mbox_streamdeck.gui.layouts import built_in_picture, entry_for_action
from PIL import Image

from test_gui_inspector_editor import InspectorTestCase, enabled


def widgets_of(root: tk.Misc, cls: type) -> list[tk.Misc]:
    """Every descendant whose class is exactly cls, in creation order. ttk.Spinbox is not matched by ttk.Entry."""
    found: list[tk.Misc] = []
    for child in root.winfo_children():
        if type(child) is cls:
            found.append(child)
        found.extend(widgets_of(child, cls))
    return found


def only_widget(testcase: unittest.TestCase, root: tk.Misc, cls: type) -> tk.Misc:
    found = widgets_of(root, cls)
    testcase.assertEqual(len(found), 1, f"expected one {cls.__name__} in the option form")
    return found[0]


def replace_text(widget: tk.Misc, text: str) -> None:
    widget.delete(0, "end")
    widget.insert(0, text)


def pixel(insp: gi.Inspector, photo: object, x: int, y: int) -> tuple[int, ...]:
    return tuple(int(v) for v in insp.tk.call(str(photo), "get", x, y))


def ppm_bytes(insp: gi.Inspector, photo: object, path: Path) -> bytes:
    insp.tk.call(str(photo), "write", str(path), "-format", "ppm")
    with Image.open(path) as picture:
        return picture.convert("RGB").tobytes()


def clock_reference(text: str) -> bytes:
    """What the clock side display should draw for HH:MM: the Medium side render, resized to the picture size."""
    picture = key_render.render_side(text, "Medium").resize((198, 198), Image.Resampling.LANCZOS)
    return picture.convert("RGB").tobytes()


class OptionFormTests(InspectorTestCase):
    """focus.timer's form checks minutes and name, and the status line shows the first problem."""

    def setUp(self) -> None:
        super().setUp()
        self.show_key(self.focus_entry)
        self.minutes = only_widget(self, self.insp._form, ttk.Spinbox)
        self.name = only_widget(self, self.insp._form, ttk.Entry)

    def test_minutes_spinbox_runs_from_1_to_1440(self) -> None:
        self.assertEqual(float(self.minutes.cget("from")), 1.0)
        self.assertEqual(float(self.minutes.cget("to")), 1440.0)

    def test_zero_minutes_is_refused_and_blocks_apply(self) -> None:
        self.minutes.set("0")
        self.assertEqual(self.insp.status_text(), "Minutes must be at least 1")
        self.assertEqual(self.insp._form.errors(), {"minutes": "Minutes must be at least 1"})
        self.assertFalse(self.insp.apply_enabled())
        self.assertIs(self.insp.apply_draft(), False)
        self.assertEqual(self.deck.calls, [])

    def test_text_minutes_is_refused_as_not_a_whole_number(self) -> None:
        self.minutes.set("abc")
        self.assertEqual(self.insp.status_text(), "Minutes must be a whole number")

    def test_minutes_above_1440_is_refused(self) -> None:
        self.minutes.set("1441")
        self.assertEqual(self.insp.status_text(), "Minutes must be at most 1440")

    def test_1440_minutes_is_the_largest_valid_value_and_applies(self) -> None:
        self.minutes.set("1440")
        self.assertEqual(self.insp.status_text(), "")
        self.assertIs(self.insp.apply_draft(), True)
        self.assertEqual(
            self.deck.calls,
            [("apply", "1-1", "focus.timer", {"name": "Timer", "minutes": 1440}, "Timer")],
        )

    def test_empty_name_is_refused(self) -> None:
        replace_text(self.name, "")
        self.assertEqual(self.insp.status_text(), "Name must be 1 to 500 characters")
        self.assertEqual(self.insp._form.errors(), {"name": "Name must be 1 to 500 characters"})

    def test_name_of_501_characters_is_refused(self) -> None:
        replace_text(self.name, "x" * 501)
        self.assertEqual(self.insp.status_text(), "Name must be 1 to 500 characters")
        self.assertFalse(self.insp.apply_enabled())

    def test_name_of_500_characters_is_valid_and_applies(self) -> None:
        replace_text(self.name, "x" * 500)
        self.assertEqual(self.insp.status_text(), "")
        self.assertIs(self.insp.apply_draft(), True)
        self.assertEqual(self.deck.calls[0][3], {"name": "x" * 500, "minutes": 5})


class WorldClockTests(InspectorTestCase):
    """The world clock's zone is checked for shape only, so a well-formed name that is not a real zone is accepted."""

    def setUp(self) -> None:
        super().setUp()
        spec = actions.BY_ID["focus.world_clock"]
        self.show_key(entry_for_action(spec.id, actions.default_options(spec), label="Clock"))
        self.zone = only_widget(self, self.insp._form, ttk.Entry)

    def test_default_zone_is_valid(self) -> None:
        self.assertEqual(self.insp._form.errors(), {})

    def test_zone_with_a_space_is_refused(self) -> None:
        replace_text(self.zone, "Europe Brussels")
        self.assertEqual(self.insp.status_text(), "Time zone must be a time zone such as Europe/Brussels")
        self.assertFalse(self.insp.apply_enabled())
        self.assertIs(self.insp.apply_draft(), False)
        self.assertEqual(self.deck.calls, [])

    def test_limited_time_zone_check_accepts_a_name_that_is_not_a_zone(self) -> None:
        replace_text(self.zone, "Mars/Olympus")
        self.assertEqual(self.insp.status_text(), "")
        self.assertTrue(self.insp.apply_enabled())
        self.assertIs(self.insp.apply_draft(), True)
        self.assertEqual(
            self.deck.calls,
            [("apply", "1-1", "focus.world_clock", {"zone": "Mars/Olympus"}, "Clock")],
        )


class BrowseTests(InspectorTestCase):
    """The Browse button on a path field fills the path only when a file was chosen."""

    def setUp(self) -> None:
        super().setUp()
        self.show_key(entry_for_action("tools.sound", {"path": "C:/a.wav"}, label="Ding"))
        self.browse = only_widget(self, self.insp._form, ttk.Button)

    def test_browse_button_is_labelled_browse(self) -> None:
        self.assertEqual(str(self.browse.cget("text")), "Browse...")

    def test_browse_fills_in_the_chosen_file_and_applies_it(self) -> None:
        self.deck.path = "C:/sounds/new.wav"
        self.browse.invoke()
        self.assertEqual(self.insp.draft()["options"]["path"], "C:/sounds/new.wav")
        self.assertIs(self.insp.apply_draft(), True)
        self.assertEqual(
            self.deck.calls,
            [("apply", "1-1", "tools.sound", {"path": "C:/sounds/new.wav"}, "Ding")],
        )

    def test_cancelled_browse_keeps_the_old_path(self) -> None:
        self.deck.path = None
        self.browse.invoke()
        self.assertEqual(self.insp.draft()["options"]["path"], "C:/a.wav")
        self.assertFalse(self.insp.apply_enabled())
        self.assertEqual(self.deck.calls, [])

    def test_focus_timer_has_no_browse_button(self) -> None:
        spec = actions.BY_ID["focus.timer"]
        self.show_key(entry_for_action(spec.id, actions.default_options(spec), label="Timer"))
        self.assertEqual(widgets_of(self.insp._form, ttk.Button), [])


class KeyPictureTests(InspectorTestCase):
    """The key preview draws the key's own picture, or the plain key when the picture file is missing."""

    def setUp(self) -> None:
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.red = Path(self.tmp.name) / "red.png"
        Image.new("RGB", (8, 8), (255, 0, 0)).save(self.red)
        self.spec = actions.BY_ID["focus.timer"]
        self.defaults = actions.default_options(self.spec)

    def test_own_picture_is_drawn_at_picture_size_and_can_be_removed(self) -> None:
        self.show_key(entry_for_action("focus.timer", self.defaults, label="Timer", image=str(self.red)))
        photo = self.insp._key_photo
        self.assertEqual((photo.width(), photo.height()), (198, 198))
        self.assertEqual(pixel(self.insp, photo, 20, 20), (255, 0, 0))
        self.assertTrue(enabled(self.insp._remove_button))

    def test_missing_picture_falls_back_to_the_plain_key(self) -> None:
        missing = Path(self.tmp.name) / "missing.png"
        self.show_key(entry_for_action("focus.timer", self.defaults, label="Timer", image=str(missing)))
        self.assertEqual(pixel(self.insp, self.insp._key_photo, 20, 20), (22, 35, 43))
        self.assertTrue(enabled(self.insp._remove_button))

    def test_bundled_picture_is_the_built_in_icon(self) -> None:
        self.show_key(entry_for_action("focus.timer", self.defaults, label="Timer"))
        self.assertEqual(self.insp.draft()["image"], built_in_picture("focus.timer"))
        self.assertFalse(enabled(self.insp._remove_button))


class SideClockTests(InspectorTestCase):
    """The clock side display draws the time it shows, and redraws only when the minute changes."""

    def setUp(self) -> None:
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.insp.show(gi.Shown(tile=("side", 1), entry=None, frame=None, side_widget="Clock"))

    def tmp_path(self, name: str) -> Path:
        return Path(self.tmp.name) / name

    def test_clock_side_is_drawn_at_picture_size(self) -> None:
        photo = self.insp._side_photo
        self.assertEqual((photo.width(), photo.height()), (198, 198))

    def test_clock_side_draws_the_current_minute(self) -> None:
        photo = self.insp._side_photo
        self.assertEqual(ppm_bytes(self.insp, photo, self.tmp_path("side.ppm")), clock_reference("09:05"))

    def test_same_minute_keeps_the_same_photo(self) -> None:
        before = self.insp._side_photo
        self.now = dt.datetime(2026, 12, 17, 9, 5, 45)
        self.insp.tick()
        self.assertIs(self.insp._side_photo, before)

    def test_new_minute_draws_a_new_photo_for_the_new_time(self) -> None:
        before = self.insp._side_photo
        old = ppm_bytes(self.insp, before, self.tmp_path("old.ppm"))
        self.now = dt.datetime(2026, 12, 17, 9, 6)
        self.insp.tick()
        after = self.insp._side_photo
        self.assertIsNot(after, before)
        new = ppm_bytes(self.insp, after, self.tmp_path("new.ppm"))
        self.assertEqual(new, clock_reference("09:06"))
        self.assertNotEqual(new, old)


if __name__ == "__main__":
    unittest.main()
