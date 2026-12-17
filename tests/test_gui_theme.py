"""Tests for gui_theme palettes, WCAG contrast of the text colours, ttk styling and named fonts."""

from __future__ import annotations

import re
import tkinter as tk
import unittest
from tkinter import font as tkfont
from tkinter import ttk
from unittest.mock import patch

from mbox_streamdeck.gui.theme import PALETTES, apply_theme, make_fonts, palette

REQUIRED_KEYS = {
    "window", "panel", "card", "field", "border", "text", "muted", "accent", "on_accent", "hover",
    "chassis", "chassis_edge", "tile", "tile_edge", "empty_line", "ok", "error", "warn", "feed", "pill",
}
HEX_COLOUR = re.compile(r"#[0-9a-f]{6}")


def luminance(color: str) -> float:
    """WCAG relative luminance of a #rrggbb colour."""
    channels = []
    for start in (1, 3, 5):
        value = int(color[start:start + 2], 16) / 255
        channels.append(value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4)
    red, green, blue = channels
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def make_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display: {error}") from error
    root.withdraw()
    return root


class PaletteTests(unittest.TestCase):
    def test_both_palettes_define_exactly_the_required_keys(self) -> None:
        for dark in (True, False):
            with self.subTest(dark=dark):
                self.assertEqual(set(PALETTES[dark]), REQUIRED_KEYS)

    def test_every_colour_is_a_six_digit_hex_value(self) -> None:
        for dark, colors in PALETTES.items():
            for key, value in colors.items():
                with self.subTest(dark=dark, key=key):
                    self.assertIsNotNone(HEX_COLOUR.fullmatch(value), value)

    def test_palette_returns_an_independent_copy(self) -> None:
        colors = palette(True)
        colors["window"] = "#000000"
        self.assertEqual(palette(True)["window"], PALETTES[True]["window"])
        self.assertNotEqual(palette(True)["window"], "#000000")

    def test_dark_window_is_dark_and_light_window_is_light(self) -> None:
        self.assertLess(luminance(PALETTES[True]["window"]), 0.05)
        self.assertGreater(luminance(PALETTES[False]["window"]), 0.7)

    def test_body_text_meets_wcag_aa_on_window_and_panel(self) -> None:
        for dark, colors in PALETTES.items():
            for background in ("window", "panel", "feed"):
                with self.subTest(dark=dark, background=background):
                    self.assertGreaterEqual(contrast(colors["text"], colors[background]), 4.5)

    def test_muted_text_meets_wcag_aa_on_window_and_panel(self) -> None:
        for dark, colors in PALETTES.items():
            for background in ("window", "panel"):
                with self.subTest(dark=dark, background=background):
                    self.assertGreaterEqual(contrast(colors["muted"], colors[background]), 4.5)

    def test_status_colours_meet_wcag_aa_on_the_window(self) -> None:
        for dark, colors in PALETTES.items():
            for key in ("ok", "error", "warn"):
                with self.subTest(dark=dark, key=key):
                    self.assertGreaterEqual(contrast(colors[key], colors["window"]), 4.5)

    def test_accent_button_text_is_readable(self) -> None:
        for dark, colors in PALETTES.items():
            with self.subTest(dark=dark):
                self.assertGreaterEqual(contrast(colors["on_accent"], colors["accent"]), 4.5)


class StyleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_root()
        self.addCleanup(self.root.destroy)

    def test_apply_theme_styles_the_window_and_returns_the_palette(self) -> None:
        colors = apply_theme(self.root, True)
        self.assertEqual(colors, palette(True))
        self.assertEqual(str(self.root.cget("background")), palette(True)["window"])
        self.assertEqual(ttk.Style(self.root).theme_use(), "clam")

    def test_ttk_styles_follow_the_chosen_theme(self) -> None:
        style = ttk.Style(self.root)
        apply_theme(self.root, False)
        self.assertEqual(style.lookup("TButton", "background"), palette(False)["card"])
        self.assertEqual(style.lookup("TLabel", "foreground"), palette(False)["text"])
        apply_theme(self.root, True)
        self.assertEqual(style.lookup("TButton", "background"), palette(True)["card"])
        self.assertEqual(style.lookup("TLabel", "foreground"), palette(True)["text"])

    def test_accent_button_uses_the_accent_colours(self) -> None:
        apply_theme(self.root, True)
        style = ttk.Style(self.root)
        self.assertEqual(style.lookup("Accent.TButton", "background"), palette(True)["accent"])
        self.assertEqual(style.lookup("Accent.TButton", "foreground"), palette(True)["on_accent"])

    def test_menu_pill_uses_the_pill_colour(self) -> None:
        apply_theme(self.root, False)
        style = ttk.Style(self.root)
        self.assertEqual(style.lookup("Pill.TMenubutton", "background"), palette(False)["pill"])

    def test_heading_font_comes_from_the_fonts_argument(self) -> None:
        fonts = make_fonts(self.root)
        apply_theme(self.root, True, fonts)
        self.assertEqual(ttk.Style(self.root).lookup("Heading.TLabel", "font"), str(fonts["heading"]))

    def test_without_fonts_the_default_font_is_used(self) -> None:
        apply_theme(self.root, True)
        self.assertEqual(ttk.Style(self.root).lookup("Title.TLabel", "font"), "TkDefaultFont")


class FontTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_root()
        self.addCleanup(self.root.destroy)

    def test_named_fonts_have_the_expected_sizes_and_weights(self) -> None:
        fonts = make_fonts(self.root)
        self.assertEqual(sorted(fonts), ["body", "bold", "heading", "mono", "small", "title"])
        expected = {"title": (15, "bold"), "heading": (11, "bold"), "body": (10, "normal"),
                    "bold": (10, "bold"), "small": (9, "normal"), "mono": (9, "normal")}
        for name, (size, weight) in expected.items():
            with self.subTest(name=name):
                self.assertEqual(fonts[name].cget("size"), size)
                self.assertEqual(fonts[name].cget("weight"), weight)
                self.assertIsInstance(fonts[name], tkfont.Font)

    def test_windows_uses_segoe_ui_and_consolas(self) -> None:
        with patch("mbox_streamdeck.gui.theme.platform.system", return_value="Windows"):
            fonts = make_fonts(self.root)
        self.assertEqual(fonts["body"].cget("family"), "Segoe UI")
        self.assertEqual(fonts["mono"].cget("family"), "Consolas")

    def test_other_systems_use_the_tk_default_family(self) -> None:
        default_family = tkfont.nametofont("TkDefaultFont", root=self.root).actual("family")
        with patch("mbox_streamdeck.gui.theme.platform.system", return_value="Linux"):
            fonts = make_fonts(self.root)
        self.assertEqual(fonts["body"].cget("family"), default_family)
        self.assertEqual(fonts["mono"].cget("family"), "TkFixedFont")


if __name__ == "__main__":
    unittest.main()
