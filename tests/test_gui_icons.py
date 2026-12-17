"""Tests for gui_icons: rounded corners, placeholders, loading catalog icons from disk, and the Tk image cache."""

from __future__ import annotations

import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageTk

from mbox_streamdeck.gui import icons as gui_icons
from mbox_streamdeck.gui.icons import IconCache, load_icon, placeholder, rounded

PLACEHOLDER_BODY = (53, 58, 68, 255)  # DEFAULT_PLACEHOLDER, "#353a44"
PLACEHOLDER_DOT = (155, 163, 175, 255)


def make_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display available: {error}") from error
    root.withdraw()
    return root


def destroy_root(root: tk.Tk) -> None:
    """Run pending idle work while the interpreter is alive, so no stale callback fires in a later test."""
    root.update_idletasks()
    root.destroy()


def use_icon_folder(test: unittest.TestCase) -> Path:
    """Point the catalog at a fresh temp folder, so load_icon() reads only the files a test writes."""
    holder = tempfile.TemporaryDirectory()
    test.addCleanup(holder.cleanup)
    folder = Path(holder.name)
    patcher = patch.object(gui_icons.actions, "icon_path", side_effect=lambda name: folder / f"{name}.png")
    patcher.start()
    test.addCleanup(patcher.stop)
    return folder


def write_picture(folder: Path, name: str, size: tuple[int, int], colour: tuple[int, int, int]) -> None:
    Image.new("RGB", size, colour).save(folder / f"{name}.png", "PNG")


class RoundedTests(unittest.TestCase):
    def test_corners_are_transparent_and_the_centre_and_edges_are_opaque(self):
        result = rounded(Image.new("RGB", (20, 20), (255, 0, 0)), 6)
        self.assertEqual(result.mode, "RGBA")
        self.assertEqual(result.size, (20, 20))
        self.assertEqual(result.getpixel((0, 0)), (255, 0, 0, 0))
        self.assertEqual(result.getpixel((19, 19)), (255, 0, 0, 0))
        self.assertEqual(result.getpixel((10, 10)), (255, 0, 0, 255))
        self.assertEqual(result.getpixel((10, 0)), (255, 0, 0, 255))

    def test_the_source_picture_is_not_changed(self):
        source = Image.new("RGB", (20, 20), (255, 0, 0))
        rounded(source, 6)
        self.assertEqual(source.mode, "RGB")
        self.assertEqual(source.getpixel((0, 0)), (255, 0, 0))


class PlaceholderTests(unittest.TestCase):
    def test_is_a_square_rgba_picture_with_a_transparent_corner(self):
        image = placeholder(20)
        self.assertEqual(image.mode, "RGBA")
        self.assertEqual(image.size, (20, 20))
        self.assertEqual(image.getpixel((0, 0)), (0, 0, 0, 0))

    def test_body_uses_the_default_colour_and_the_centre_dot_is_lighter(self):
        image = placeholder(20)
        self.assertEqual(image.getpixel((3, 10)), PLACEHOLDER_BODY)
        self.assertEqual(image.getpixel((9, 9)), PLACEHOLDER_DOT)

    def test_a_given_colour_replaces_the_body_but_not_the_dot(self):
        image = placeholder(20, "#ff0000")
        self.assertEqual(image.getpixel((3, 10)), (255, 0, 0, 255))
        self.assertEqual(image.getpixel((9, 9)), PLACEHOLDER_DOT)

    def test_a_small_placeholder_still_has_a_dot_in_the_middle(self):
        image = placeholder(8)
        self.assertEqual(image.size, (8, 8))
        self.assertEqual(image.getpixel((4, 4)), PLACEHOLDER_DOT)
        self.assertEqual(image.getpixel((2, 4)), PLACEHOLDER_BODY)


class LoadIconTests(unittest.TestCase):
    def setUp(self):
        self.folder = use_icon_folder(self)

    def test_no_name_gives_the_placeholder(self):
        expected = placeholder(20).tobytes()
        self.assertEqual(load_icon(None, 20).tobytes(), expected)
        self.assertEqual(load_icon("", 20).tobytes(), expected)

    def test_known_icon_is_fitted_to_a_square_with_rounded_corners(self):
        write_picture(self.folder, "media", (40, 30), (200, 30, 30))
        icon = load_icon("media", 20)
        self.assertEqual(icon.mode, "RGBA")
        self.assertEqual(icon.size, (20, 20))
        self.assertEqual(icon.getpixel((0, 0))[3], 0)
        self.assertEqual(icon.getpixel((10, 10)), (200, 30, 30, 255))

    def test_an_icon_of_any_shape_becomes_the_requested_square(self):
        write_picture(self.folder, "wide", (40, 10), (0, 0, 255))
        self.assertEqual(load_icon("wide", 16).size, (16, 16))

    def test_an_unreadable_file_falls_back_to_the_placeholder(self):
        (self.folder / "broken.png").write_bytes(b"not an image")
        self.assertEqual(load_icon("broken", 20).tobytes(), placeholder(20).tobytes())

    def test_a_missing_file_falls_back_to_a_placeholder_of_the_same_size(self):
        fallback = load_icon("absent", 33)
        self.assertEqual(fallback.size, (33, 33))
        self.assertEqual(fallback.tobytes(), placeholder(33).tobytes())

    def test_the_fallback_uses_the_colour_it_is_given(self):
        self.assertEqual(load_icon("absent", 20, "#00ff00").getpixel((3, 10)), (0, 255, 0, 255))


class IconCacheTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.addCleanup(destroy_root, self.root)
        self.folder = use_icon_folder(self)
        write_picture(self.folder, "media", (40, 30), (200, 30, 30))
        patcher = patch.object(gui_icons.ImageTk, "PhotoImage", wraps=ImageTk.PhotoImage)
        self.photo_class = patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_same_name_and_size_returns_the_same_image(self):
        cache = IconCache(self.root)
        first = cache.get("media", 24)
        self.assertIs(cache.get("media", 24), first)
        self.assertEqual(self.photo_class.call_count, 1)

    def test_a_missing_name_and_an_empty_name_share_one_entry(self):
        cache = IconCache(self.root)
        self.assertIs(cache.get(None, 24), cache.get("", 24))
        self.assertEqual(self.photo_class.call_count, 1)

    def test_a_different_size_or_name_gets_its_own_image(self):
        cache = IconCache(self.root)
        small = cache.get("media", 24)
        large = cache.get("media", 32)
        other = cache.get("absent", 24)
        self.assertIsNot(small, large)
        self.assertIsNot(small, other)
        self.assertEqual((small.width(), large.width(), other.width()), (24, 32, 24))
        self.assertEqual(self.photo_class.call_count, 3)

    def test_the_default_size_is_24_pixels(self):
        photo = IconCache(self.root).get("media")
        self.assertEqual((photo.width(), photo.height()), (24, 24))

    def test_a_catalog_icon_is_built_at_the_requested_size_with_its_colour(self):
        IconCache(self.root).get("media", 24)
        picture = self.photo_class.call_args.args[0]
        self.assertEqual(picture.size, (24, 24))
        self.assertEqual(picture.getpixel((12, 12)), (200, 30, 30, 255))

    def test_the_placeholder_colour_given_to_the_cache_is_used_for_a_missing_icon(self):
        IconCache(self.root, placeholder_color="#ff0000").get(None, 20)
        picture = self.photo_class.call_args.args[0]
        self.assertEqual(picture.size, (20, 20))
        self.assertEqual(picture.getpixel((3, 10)), (255, 0, 0, 255))

    def test_clear_drops_the_images_so_the_next_get_builds_a_new_one(self):
        cache = IconCache(self.root)
        first = cache.get("media", 24)
        cache.clear()
        second = cache.get("media", 24)
        self.assertIsNot(first, second)
        self.assertEqual(self.photo_class.call_count, 2)


if __name__ == "__main__":
    unittest.main()
