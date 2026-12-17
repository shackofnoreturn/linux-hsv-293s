"""Tests for gui_feed.ActivityFeed: stamped newest-first lines, the line limit, colour tags and the status line."""

from __future__ import annotations

import time
import tkinter as tk
import unittest

from mbox_streamdeck.gui.feed import FEED_LIMIT, ActivityFeed
from mbox_streamdeck.gui.theme import palette

# 14:03:22 in local time, so the expected stamp is the same on every machine.
MOMENT = time.mktime((2026, 12, 17, 14, 3, 22, 0, 0, -1))
STAMP = "14:03:22"


def make_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display: {error}") from error
    root.withdraw()
    return root


class FeedTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_root()
        self.addCleanup(self.root.destroy)
        self.now = MOMENT
        self.feed = ActivityFeed(self.root, palette=palette(True), clock=lambda: self.now)

    def shown(self) -> str:
        return self.feed._text.get("1.0", "end-1c")

    def tagged(self, tag: str) -> list[str]:
        ranges = self.feed._text.tag_ranges(tag)
        return [self.feed._text.get(start, end) for start, end in zip(ranges[::2], ranges[1::2])]


class AddTests(FeedTestCase):
    def test_a_line_is_stamped_with_the_clock_time(self) -> None:
        self.feed.add("Ready to go")
        self.assertEqual(self.feed.lines(), [f"{STAMP}  Ready to go"])
        self.assertEqual(self.shown(), f"{STAMP}  Ready to go\n")

    def test_newest_line_comes_first_in_the_list_and_on_screen(self) -> None:
        self.feed.add("first")
        self.feed.add("second")
        self.assertEqual(self.feed.lines(), [f"{STAMP}  second", f"{STAMP}  first"])
        self.assertEqual(self.shown(), f"{STAMP}  second\n{STAMP}  first\n")

    def test_whitespace_runs_are_collapsed_to_single_spaces(self) -> None:
        self.feed.add("  Saved\tthe   profile\n now ")
        self.assertEqual(self.feed.lines(), [f"{STAMP}  Saved the profile now"])

    def test_non_text_messages_are_converted_to_text(self) -> None:
        self.feed.add(42)
        self.assertEqual(self.feed.lines(), [f"{STAMP}  42"])

    def test_each_line_keeps_the_time_it_was_added(self) -> None:
        self.feed.add("early")
        self.now = MOMENT + 61
        self.feed.add("late")
        self.assertEqual(self.feed.lines(), ["14:04:23  late", f"{STAMP}  early"])

    def test_only_the_newest_feed_limit_lines_are_kept(self) -> None:
        self.assertEqual(FEED_LIMIT, 100)
        for number in range(FEED_LIMIT + 5):
            self.feed.add(f"m{number}")
        lines = self.feed.lines()
        self.assertEqual(len(lines), FEED_LIMIT)
        self.assertEqual(lines[0], f"{STAMP}  m{FEED_LIMIT + 4}")
        self.assertEqual(lines[-1], f"{STAMP}  m5")
        self.assertEqual(self.shown().count("\n"), FEED_LIMIT)


class LevelTests(FeedTestCase):
    def test_error_ok_and_warn_lines_get_their_colour_tags(self) -> None:
        self.feed.add("Boom", level="error")
        self.feed.add("Done", level="ok")
        self.feed.add("Careful", level="warn")
        self.assertEqual(self.tagged("error"), ["Boom\n"])
        self.assertEqual(self.tagged("ok"), ["Done\n"])
        self.assertEqual(self.tagged("warn"), ["Careful\n"])

    def test_info_lines_have_no_colour_tag(self) -> None:
        self.feed.add("Plain")
        self.feed.add("Explicit", level="info")
        for tag in ("error", "ok", "warn"):
            with self.subTest(tag=tag):
                self.assertEqual(self.tagged(tag), [])

    def test_every_timestamp_is_muted(self) -> None:
        self.feed.add("a")
        self.feed.add("b", level="error")
        self.assertEqual(self.tagged("time"), [f"{STAMP}  ", f"{STAMP}  "])

    def test_unknown_levels_are_shown_without_a_colour(self) -> None:
        self.feed.add("odd", level="fatal")
        self.assertEqual(self.shown(), f"{STAMP}  odd\n")
        for tag in ("error", "ok", "warn"):
            with self.subTest(tag=tag):
                self.assertEqual(self.tagged(tag), [])

    def test_colour_tags_follow_the_palette(self) -> None:
        colors = palette(True)
        expected = {"time": "muted", "error": "error", "ok": "ok", "warn": "warn"}
        for tag, key in expected.items():
            with self.subTest(tag=tag):
                self.assertEqual(str(self.feed._text.tag_cget(tag, "foreground")), colors[key])


class StatusTests(FeedTestCase):
    def test_status_starts_as_ready(self) -> None:
        self.assertEqual(self.feed._status.get(), "Ready")

    def test_status_text_is_replaced(self) -> None:
        self.feed.status(f"Saved {STAMP}")
        self.assertEqual(self.feed._status.get(), f"Saved {STAMP}")

    def test_status_does_not_add_a_feed_line(self) -> None:
        self.feed.status("Saved")
        self.assertEqual(self.feed.lines(), [])
        self.assertEqual(self.shown(), "")


class ClearTests(FeedTestCase):
    def test_clear_empties_the_list_and_the_screen(self) -> None:
        self.feed.add("one")
        self.feed.add("two", level="warn")
        self.feed.clear()
        self.assertEqual(self.feed.lines(), [])
        self.assertEqual(self.shown(), "")
        self.assertEqual(self.tagged("warn"), [])

    def test_the_feed_takes_new_lines_after_clear(self) -> None:
        self.feed.add("old")
        self.feed.clear()
        self.feed.add("new")
        self.assertEqual(self.feed.lines(), [f"{STAMP}  new"])
        self.assertEqual(self.shown(), f"{STAMP}  new\n")


class DisplayTests(FeedTestCase):
    def test_text_area_is_read_only_after_every_render(self) -> None:
        self.feed.add("x")
        self.assertEqual(str(self.feed._text.cget("state")), "disabled")
        self.feed.clear()
        self.assertEqual(str(self.feed._text.cget("state")), "disabled")

    def test_text_area_uses_the_palette_colours(self) -> None:
        colors = palette(True)
        self.assertEqual(str(self.feed._text.cget("background")), colors["feed"])
        self.assertEqual(str(self.feed._text.cget("foreground")), colors["text"])

    def test_light_palette_colours_are_used_when_given(self) -> None:
        light = ActivityFeed(self.root, palette=palette(False), clock=lambda: self.now)
        self.assertEqual(str(light._text.cget("background")), palette(False)["feed"])
        self.assertNotEqual(palette(False)["feed"], palette(True)["feed"])


if __name__ == "__main__":
    unittest.main()
