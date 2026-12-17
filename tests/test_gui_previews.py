"""Tests for gui_previews: side-display text, entry picture resolution, key and side pictures, and the Tk photo cache."""

from __future__ import annotations

import datetime as dt
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from mbox_streamdeck.device import key_render
from mbox_streamdeck.gui.previews import PreviewCache, key_picture, resolve_entry, side_picture, side_value

MORNING = dt.datetime(2026, 12, 7, 9, 5, 10)
BASE_ENTRY = {"label": "Play", "image": None, "command": "playerctl play-pause"}


def make_png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 4), (200, 30, 30)).save(path, "PNG")
    return path


def make_frame(caption: str, value: str, footer: str = "", color: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(caption=caption, value=value, footer=footer, color=color)


def new_root(testcase: unittest.TestCase) -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display available: {error}") from error
    testcase.addCleanup(root.destroy)
    root.withdraw()
    return root


class SideValueTests(unittest.TestCase):
    def test_clock_and_date_show_the_given_time(self):
        self.assertEqual(side_value("Clock", MORNING), "09:05")
        self.assertEqual(side_value("Date", MORNING), "07 DEC")

    def test_midnight_and_late_evening_clock_use_two_digit_hours(self):
        self.assertEqual(side_value("Clock", dt.datetime(2026, 12, 17, 0, 0)), "00:00")
        self.assertEqual(side_value("Clock", dt.datetime(2026, 12, 17, 23, 59)), "23:59")

    def test_off_is_blank_and_device_widgets_show_their_upper_case_name(self):
        self.assertEqual(side_value("Off", MORNING), "")
        for widget, expected in (("Memory", "MEMORY"), ("CPU", "CPU"), ("Audio", "AUDIO")):
            with self.subTest(widget=widget):
                self.assertEqual(side_value(widget, MORNING), expected)


class ResolveEntryTests(unittest.TestCase):
    def test_relative_picture_is_joined_to_the_profile_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            entry = {"label": "A", "image": "icons/key-1-1-abc.png", "command": "notify-send Deck"}
            self.assertEqual(resolve_entry(entry, base)["image"], str(base / "icons" / "key-1-1-abc.png"))

    def test_absolute_missing_and_empty_pictures_are_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            absolute = str(Path(tmp) / "mine.png")
            for image in (absolute, None, ""):
                with self.subTest(image=image):
                    self.assertEqual(resolve_entry({"image": image}, Path(tmp))["image"], image)
            self.assertEqual(resolve_entry({"image": "icons/a.png"}, None)["image"], "icons/a.png")

    def test_home_relative_picture_expands_to_the_home_directory(self):
        resolved = resolve_entry({"image": "~/pics/a.png"}, Path("C:/profile"))
        self.assertEqual(resolved["image"], str(Path.home() / "pics" / "a.png"))

    def test_returns_a_copy_and_leaves_the_original_entry_alone(self):
        entry = {"label": "A", "image": "icons/a.png", "command": "notify-send Deck"}
        resolved = resolve_entry(entry, Path("C:/profile"))
        self.assertIsNot(resolved, entry)
        self.assertEqual(entry["image"], "icons/a.png")
        self.assertEqual(resolved["command"], "notify-send Deck")


class KeyPictureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def test_empty_key_without_a_frame_has_no_picture(self):
        self.assertIsNone(key_picture(None, None, "Medium", 112))

    def test_picture_is_square_rgb_at_the_requested_size(self):
        make_png(self.base / "icons" / "a.png")
        entry = {"label": "", "image": "icons/a.png", "command": "notify-send Deck"}
        for size in (112, 64):
            with self.subTest(size=size):
                picture = key_picture(entry, None, "Medium", size, self.base)
                self.assertEqual((picture.size, picture.mode), ((size, size), "RGB"))

    def test_relative_picture_is_read_from_the_profile_directory(self):
        make_png(self.base / "icons" / "a.png")
        entry = {"label": "", "image": "icons/a.png", "command": "notify-send Deck"}
        picture = key_picture(entry, None, "Medium", 112, self.base)
        expected = key_render.render_key(str(self.base / "icons" / "a.png"), "", "Medium")
        self.assertEqual(picture.tobytes(), expected.tobytes())

    def test_a_missing_picture_falls_back_to_a_plain_key_with_the_label(self):
        entry = {"label": "Plain", "image": "icons/absent.png", "command": None}
        picture = key_picture(entry, None, "Medium", 112, self.base)
        self.assertEqual(picture.size, (112, 112))
        self.assertEqual(picture.tobytes(), key_render.render_key(None, "Plain", "Medium").tobytes())

    def test_a_frame_is_drawn_as_a_panel_in_its_color(self):
        picture = key_picture(None, make_frame("Timer", "04:59", "", "#ff6b6b"), "Medium", 112)
        expected = key_render.render_panel("Timer", "04:59", "", "Medium", background="#ff6b6b")
        self.assertEqual(picture.size, (112, 112))
        self.assertEqual(picture.tobytes(), expected.tobytes())

    def test_a_frame_without_a_color_uses_the_default_background_and_ignores_the_entry(self):
        picture = key_picture({"label": "Ignored", "command": None}, make_frame("Timer", "04:59"), "Big", 112)
        expected = key_render.render_panel("Timer", "04:59", "", "Big", background=key_render.BACKGROUND)
        self.assertEqual(picture.tobytes(), expected.tobytes())


class SidePictureTests(unittest.TestCase):
    def test_side_picture_is_square_rgb_and_shows_the_side_value(self):
        picture = side_picture("Clock", "Medium", 80, MORNING)
        self.assertEqual((picture.size, picture.mode), ((80, 80), "RGB"))
        self.assertEqual(picture.tobytes(), key_render.render_side("09:05", "Medium").tobytes())

    def test_side_picture_is_resized_to_the_requested_size(self):
        picture = side_picture("Date", "Small", 40, MORNING)
        self.assertEqual((picture.size, picture.mode), ((40, 40), "RGB"))

    def test_an_off_side_display_is_drawn_with_no_text(self):
        picture = side_picture("Off", "Medium", 80, MORNING)
        self.assertEqual(picture.tobytes(), key_render.render_side("", "Medium").tobytes())


class PreviewCacheTests(unittest.TestCase):
    def setUp(self):
        self.root = new_root(self)
        self.cache = PreviewCache(self.root)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)

    def test_an_empty_tile_has_no_photo(self):
        self.assertIsNone(self.cache.key("1-1", None, None, "Medium", 112))

    def test_key_and_side_photos_have_the_requested_pixel_size(self):
        key = self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112)
        side = self.cache.side(0, "Clock", "Medium", 80, MORNING)
        self.assertEqual((key.width(), key.height()), (112, 112))
        self.assertEqual((side.width(), side.height()), (80, 80))

    def test_identical_inputs_reuse_the_photo_even_from_an_equal_copy(self):
        first = self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112)
        self.assertIs(self.cache.key("1-1", dict(BASE_ENTRY), None, "Medium", 112), first)

    def test_a_changed_label_text_size_or_tile_size_redraws_the_key(self):
        first = self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112)
        relabelled = {**BASE_ENTRY, "label": "Pause"}
        second = self.cache.key("1-1", relabelled, None, "Medium", 112)
        self.assertIsNot(second, first)
        bigger = self.cache.key("1-1", relabelled, None, "Big", 112)
        self.assertIsNot(bigger, second)
        smaller = self.cache.key("1-1", relabelled, None, "Big", 64)
        self.assertEqual((smaller.width(), smaller.height()), (64, 64))

    def test_a_new_frame_redraws_the_key_and_an_equal_frame_does_not(self):
        first = self.cache.key("1-1", None, make_frame("Timer", "05:00"), "Medium", 112)
        self.assertIs(self.cache.key("1-1", None, make_frame("Timer", "05:00"), "Medium", 112), first)
        self.assertIsNot(self.cache.key("1-1", None, make_frame("Timer", "04:59"), "Medium", 112), first)

    def test_each_position_keeps_its_own_photo(self):
        one = self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112)
        two = self.cache.key("1-2", BASE_ENTRY, None, "Medium", 112)
        self.assertIsNot(two, one)
        self.assertIs(self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112), one)

    def test_removing_a_key_clears_its_tile_and_adding_it_back_draws_again(self):
        first = self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112)
        self.assertIsNone(self.cache.key("1-1", None, None, "Medium", 112))
        self.assertIsNot(self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112), first)

    def test_side_photos_redraw_only_when_the_shown_text_changes(self):
        first = self.cache.side(0, "Clock", "Medium", 80, dt.datetime(2026, 12, 7, 9, 5, 10))
        self.assertIs(self.cache.side(0, "Clock", "Medium", 80, dt.datetime(2026, 12, 7, 9, 5, 50)), first)
        self.assertIsNot(self.cache.side(0, "Clock", "Medium", 80, dt.datetime(2026, 12, 7, 9, 6, 0)), first)

    def test_side_slots_and_font_sizes_are_cached_separately(self):
        slot0 = self.cache.side(0, "Clock", "Medium", 80, MORNING)
        slot1 = self.cache.side(1, "Clock", "Medium", 80, MORNING)
        self.assertIsNot(slot1, slot0)
        self.assertIsNot(self.cache.side(0, "Clock", "Big", 80, MORNING), slot0)

    def test_a_new_base_directory_and_clear_both_redraw_everything(self):
        key_first = self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112)
        side_first = self.cache.side(0, "Clock", "Medium", 80, MORNING)
        self.cache.set_base_dir(self.base)
        key_second = self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112)
        self.assertIsNot(key_second, key_first)
        self.assertIsNot(self.cache.side(0, "Clock", "Medium", 80, MORNING), side_first)
        self.cache.set_base_dir(self.base)
        self.assertIs(self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112), key_second)
        self.cache.clear()
        self.assertIsNot(self.cache.key("1-1", BASE_ENTRY, None, "Medium", 112), key_second)

    def test_relative_pictures_are_resolved_against_the_cache_base_directory(self):
        make_png(self.base / "icons" / "a.png")
        cache = PreviewCache(self.root, base_dir=self.base)
        entry = {"label": "", "image": "icons/a.png", "command": "notify-send Deck"}
        with patch.object(key_render, "render_entry", wraps=key_render.render_entry) as spy:
            photo = cache.key("2-2", entry, None, "Medium", 112)
        self.assertEqual((photo.width(), photo.height()), (112, 112))
        self.assertEqual(spy.call_args.args[0]["image"], str(self.base / "icons" / "a.png"))


if __name__ == "__main__":
    unittest.main()
