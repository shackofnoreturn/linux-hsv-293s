"""Tests for gui_actions_panel: fit() truncation, action rows, and the searchable actions panel with its click, drag and keyboard handling."""

from __future__ import annotations

import tkinter as tk
import unittest
from tkinter import ttk
from typing import Any

from mbox_streamdeck import actions
from mbox_streamdeck.gui.actions_panel import ELLIPSIS, FALLBACK_WIDTH, ICON_SIZE, ROW_CHROME, ActionRow, ActionsPanel, fit
from mbox_streamdeck.gui.catalog import search
from mbox_streamdeck.gui.dnd import THRESHOLD
from mbox_streamdeck.gui.icons import IconCache
from mbox_streamdeck.gui.layouts import LAYOUT_NAMES
from mbox_streamdeck.gui.theme import apply_theme, make_fonts, palette


def make_root() -> tk.Tk:
    """Not withdrawn: layout checks need real sizes and keyboard checks need a mapped, focusable window."""
    try:
        return tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display: {error}") from error


def focus_or_skip(root: tk.Tk, widget: tk.Misc) -> None:
    """Give the widget keyboard focus, or skip the test when this session will not give it any."""
    root.update()
    widget.focus_force()
    root.update()
    if str(root.focus_get()) != str(widget):
        raise unittest.SkipTest("the window could not take keyboard focus in this session")


def press_key(root: tk.Tk, widget: tk.Misc, key: str) -> None:
    """Keys reach only the focused widget of a mapped window, so focus the widget first, then send one key."""
    focus_or_skip(root, widget)
    widget.event_generate(key)
    root.update()


def find_widgets(widget: tk.Misc, cls: type) -> list[Any]:
    found: list[Any] = []
    for child in widget.winfo_children():
        if isinstance(child, cls):
            found.append(child)
        found.extend(find_widgets(child, cls))
    return found


def label_texts(widget: tk.Misc) -> list[str]:
    return [str(label.cget("text")) for label in find_widgets(widget, ttk.Label)]


class PanelTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_root()
        self.addCleanup(self.root.destroy)
        self.fonts = make_fonts(self.root)
        self.icons = IconCache(self.root)
        self.hovers: list[str | None] = []
        self.drops: list[tuple[str, str]] = []
        self.activated: list[str] = []
        self.layouts: list[str] = []
        self.presses: list[tuple[str, tk.Event]] = []
        self.doubles: list[str] = []
        self.target_box = (100, 100, 200, 200)  # the one fake key the drag tests can land on, in root coordinates

    def key_at(self, x_root: int, y_root: int) -> str | None:
        left, top, right, bottom = self.target_box
        return "2-2" if left <= x_root < right and top <= y_root < bottom else None

    def make_panel(self, *, dark: bool = True) -> ActionsPanel:
        colors = apply_theme(self.root, dark, self.fonts)
        panel = ActionsPanel(
            self.root,
            palette=colors,
            icons=self.icons,
            key_at=self.key_at,
            on_hover=self.hovers.append,
            on_drop=lambda action_id, position: self.drops.append((action_id, position)),
            on_activate=self.activated.append,
            on_layout=self.layouts.append,
            fonts=self.fonts,
        )
        panel.pack(fill="both", expand=True)
        self.addCleanup(panel.destroy)
        return panel

    def make_row(self, action_id: str, *, dark: bool = True) -> ActionRow:
        colors = apply_theme(self.root, dark, self.fonts)
        spec = actions.BY_ID[action_id]
        row = ActionRow(
            self.root,
            spec=spec,
            icon=self.icons.get(spec.icon, ICON_SIZE),
            palette=colors,
            title_font=self.fonts["bold"],
            detail_font=self.fonts["small"],
            on_press=lambda aid, event: self.presses.append((aid, event)),
            on_double=self.doubles.append,
        )
        row.pack()
        self.addCleanup(row.destroy)
        return row


class FitTests(PanelTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.font = self.fonts["small"]

    def test_text_that_already_fits_is_returned_unchanged(self) -> None:
        text = "Skip to the next track."
        self.assertEqual(fit(text, self.font, self.font.measure(text)), text)
        self.assertEqual(fit(text, self.font, self.font.measure(text) + 50), text)

    def test_empty_text_stays_empty(self) -> None:
        self.assertEqual(fit("", self.font, 1), "")

    def test_text_that_is_too_wide_is_cut_with_an_ellipsis_that_fits(self) -> None:
        text = "Count down a set time and show it on the key."
        width = self.font.measure(text) // 2
        result = fit(text, self.font, width)
        self.assertTrue(result.endswith(ELLIPSIS))
        self.assertLessEqual(self.font.measure(result), width)
        self.assertTrue(text.startswith(result[:-1]))
        self.assertLess(len(result), len(text))

    def test_one_pixel_too_narrow_still_gets_cut(self) -> None:
        text = "Open your default web browser."
        result = fit(text, self.font, self.font.measure(text) - 1)
        self.assertNotEqual(result, text)
        self.assertTrue(result.endswith(ELLIPSIS))

    def test_cut_is_as_long_as_the_width_allows(self) -> None:
        text = "abcdefghijklmnopqrstuvwxyz0123456789"  # no spaces, so every prefix is a possible cut
        width = self.font.measure(text) // 2
        kept = fit(text, self.font, width)[:-1]
        self.assertLessEqual(self.font.measure(kept + ELLIPSIS), width)
        self.assertGreater(self.font.measure(text[:len(kept) + 1] + ELLIPSIS), width)

    def test_every_narrower_width_is_cut_with_no_space_before_the_ellipsis(self) -> None:
        text = "Lower the default output volume by 5%."
        for width in range(40, self.font.measure(text), 7):
            with self.subTest(width=width):
                result = fit(text, self.font, width)
                self.assertTrue(result.endswith(ELLIPSIS))
                self.assertFalse(result[:-1].endswith(" "))
                self.assertLessEqual(self.font.measure(result), width)

    def test_a_space_before_the_cut_is_dropped_so_the_ellipsis_follows_the_word(self) -> None:
        text = "Open your default web browser."
        width = self.font.measure("Open your default" + ELLIPSIS)
        self.assertEqual(fit(text, self.font, width), "Open your default" + ELLIPSIS)

    def test_only_the_ellipsis_is_returned_when_no_prefix_fits(self) -> None:
        text = "Open your default web browser."
        self.assertEqual(fit(text, self.font, self.font.measure(ELLIPSIS)), ELLIPSIS)

    def test_non_positive_width_returns_the_text_unchanged(self) -> None:
        text = "Open your default web browser."
        self.assertEqual(fit(text, self.font, 0), text)
        self.assertEqual(fit(text, self.font, -10), text)


class ActionRowTests(PanelTestCase):
    def test_row_shows_the_entry_title_description_and_icon(self) -> None:
        row = self.make_row("media.next")
        spec = actions.BY_ID["media.next"]
        self.assertEqual(row.action_id, "media.next")
        self.assertEqual(row.title.cget("text"), spec.title)
        self.assertEqual(row.detail.cget("text"), spec.description)
        self.assertEqual(str(row.icon.cget("image")), str(self.icons.get(spec.icon, ICON_SIZE)))

    def test_row_colours_come_from_the_palette_of_each_theme(self) -> None:
        for dark in (True, False):
            with self.subTest(dark=dark):
                colors = palette(dark)
                row = self.make_row("audio.mute", dark=dark)
                self.assertEqual(str(row.cget("background")), colors["panel"])
                self.assertEqual(str(row.title.cget("foreground")), colors["text"])
                self.assertEqual(str(row.detail.cget("foreground")), colors["muted"])
                self.assertEqual(str(row.bar.cget("background")), colors["panel"])

    def test_selected_row_paints_a_card_and_an_accent_bar(self) -> None:
        colors = palette(True)
        row = self.make_row("audio.mute")
        row.set_selected(True)
        self.assertTrue(row.selected)
        self.assertEqual(str(row.cget("background")), colors["card"])
        self.assertEqual(str(row.bar.cget("background")), colors["accent"])
        row.set_selected(False)
        self.assertFalse(row.selected)
        self.assertEqual(str(row.cget("background")), colors["panel"])
        self.assertEqual(str(row.bar.cget("background")), colors["panel"])

    def test_pointer_enter_and_leave_paint_the_hover_colour(self) -> None:
        colors = palette(True)
        row = self.make_row("audio.mute")
        self.root.update()  # Tk delivers pointer events only to mapped widgets
        row.event_generate("<Enter>")
        self.assertEqual(str(row.cget("background")), colors["hover"])
        row.event_generate("<Leave>", rootx=-5000, rooty=-5000)
        self.assertEqual(str(row.cget("background")), colors["panel"])

    def test_moving_onto_a_child_widget_keeps_the_hover_colour(self) -> None:
        colors = palette(True)
        row = self.make_row("audio.mute")
        self.root.update()
        row.event_generate("<Enter>")
        # Tk sends Leave to the row when the pointer enters a child; a point still inside the row must not clear the hover.
        row.event_generate("<Leave>", rootx=row.title.winfo_rootx() + 1, rooty=row.title.winfo_rooty() + 1)
        self.assertEqual(str(row.cget("background")), colors["hover"])

    def test_press_on_any_part_of_the_row_reaches_the_press_callback(self) -> None:
        row = self.make_row("apps.browser")
        self.root.update()
        parts = (row, row.bar, row.icon, row.text, row.title, row.detail)
        for part in parts:
            part.event_generate("<Button-1>", rootx=10, rooty=10)
        self.assertEqual([aid for aid, _ in self.presses], ["apps.browser"] * len(parts))
        self.assertEqual(self.presses[0][1].x_root, 10)

    def test_double_click_on_any_part_reaches_the_double_callback(self) -> None:
        row = self.make_row("apps.browser")
        self.root.update()
        for part in (row, row.title, row.detail):
            # Tk cannot generate a Double event directly; a second press in quick succession is delivered as one.
            part.event_generate("<ButtonPress-1>", rootx=10, rooty=10)
            part.event_generate("<ButtonPress-1>", rootx=10, rooty=10)
        self.assertEqual(self.doubles, ["apps.browser"] * 3)


class PanelListTests(PanelTestCase):
    def test_lists_every_catalogue_action_once_in_category_order(self) -> None:
        panel = self.make_panel()
        expected = [item.id for _, group in search() for item in group]
        self.assertEqual(panel.shown_ids(), expected)
        self.assertEqual(sorted(expected), sorted(actions.BY_ID))
        for action_id in expected:
            self.assertEqual(panel.row(action_id).title.cget("text"), actions.BY_ID[action_id].title)

    def test_each_category_heading_is_shown_once_and_no_empty_message_is_shown(self) -> None:
        panel = self.make_panel()
        texts = label_texts(panel)
        for category in actions.CATEGORIES:
            with self.subTest(category=category):
                self.assertEqual(texts.count(category), 1)
        self.assertNotIn("No matching actions.", texts)

    def test_details_are_fitted_to_the_fallback_width_before_any_layout(self) -> None:
        panel = self.make_panel()
        for action_id in panel.shown_ids():
            with self.subTest(action_id=action_id):
                expected = fit(actions.BY_ID[action_id].description, self.fonts["small"], FALLBACK_WIDTH)
                self.assertEqual(panel.row(action_id).detail.cget("text"), expected)

    def test_a_query_filters_the_list_and_clearing_it_restores_every_action(self) -> None:
        panel = self.make_panel()
        panel.set_query("media pause")
        self.assertEqual(panel.query(), "media pause")
        self.assertEqual(panel.shown_ids(), ["media.play_pause", "media.pause"])
        panel.set_query("")
        self.assertEqual(panel.shown_ids(), [item.id for _, group in search() for item in group])

    def test_the_list_matches_the_catalogue_search_for_the_same_query(self) -> None:
        panel = self.make_panel()
        panel.set_query("NEXT track")
        expected = [item.id for _, group in search("NEXT track") for item in group]
        self.assertEqual(panel.shown_ids(), expected)
        self.assertIn("media.next", expected)

    def test_a_query_with_no_match_shows_the_message_and_no_rows(self) -> None:
        panel = self.make_panel()
        panel.set_query("zzqx")
        self.assertEqual(panel.shown_ids(), [])
        self.assertIn("No matching actions.", label_texts(panel))
        self.assertEqual(find_widgets(panel, ActionRow), [])

    def test_a_selected_row_that_is_filtered_out_loses_the_selection(self) -> None:
        panel = self.make_panel()
        panel.select("media.next")
        panel.set_query("lock screen")
        self.assertIsNone(panel.selected())
        self.assertEqual([row.action_id for row in find_widgets(panel, ActionRow)], ["system.lock"])


class PanelSelectionTests(PanelTestCase):
    def test_select_marks_only_that_row(self) -> None:
        panel = self.make_panel()
        panel.select("audio.mute")
        self.assertEqual(panel.selected(), "audio.mute")
        self.assertTrue(panel.row("audio.mute").selected)
        self.assertFalse(panel.row("media.next").selected)

    def test_selecting_an_unknown_id_clears_the_selection(self) -> None:
        panel = self.make_panel()
        panel.select("audio.mute")
        panel.select("no.such.action")
        self.assertIsNone(panel.selected())
        self.assertFalse(panel.row("audio.mute").selected)

    def test_activate_reports_the_selected_action_and_nothing_when_none_is_selected(self) -> None:
        panel = self.make_panel()
        panel.activate()
        self.assertEqual(self.activated, [])
        panel.select("audio.mute")
        panel.activate()
        self.assertEqual(self.activated, ["audio.mute"])

    def test_enter_in_the_search_box_activates_the_selection(self) -> None:
        panel = self.make_panel()
        entry = find_widgets(panel, ttk.Entry)[0]
        panel.select("audio.mute")
        press_key(self.root, entry, "<Return>")
        self.assertEqual(self.activated, ["audio.mute"])

    def test_down_and_up_step_through_the_visible_rows_and_stop_at_the_ends(self) -> None:
        panel = self.make_panel()
        entry = find_widgets(panel, ttk.Entry)[0]
        panel.set_query("media")
        visible = panel.shown_ids()
        self.assertGreaterEqual(len(visible), 2)
        press_key(self.root, entry, "<Down>")
        self.assertEqual(panel.selected(), visible[0])
        press_key(self.root, entry, "<Down>")
        self.assertEqual(panel.selected(), visible[1])
        for _ in range(3):
            press_key(self.root, entry, "<Up>")
        self.assertEqual(panel.selected(), visible[0])
        for _ in visible:
            press_key(self.root, entry, "<Down>")
        self.assertEqual(panel.selected(), visible[-1])

    def test_escape_in_the_search_box_clears_the_query(self) -> None:
        panel = self.make_panel()
        entry = find_widgets(panel, ttk.Entry)[0]
        panel.set_query("lock")
        press_key(self.root, entry, "<Escape>")
        self.assertEqual(panel.query(), "")
        self.assertEqual(panel.shown_ids(), [item.id for _, group in search() for item in group])

    def test_a_click_on_a_row_selects_it_without_activating_it(self) -> None:
        panel = self.make_panel()
        self.root.update()
        row = panel.row("audio.mute")
        row.event_generate("<Button-1>", rootx=50, rooty=50)
        row.event_generate("<ButtonRelease-1>", rootx=50, rooty=50)
        self.assertEqual(panel.selected(), "audio.mute")
        self.assertEqual(self.activated, [])

    def test_a_double_click_on_a_row_selects_and_activates_it(self) -> None:
        panel = self.make_panel()
        self.root.update()
        row = panel.row("apps.browser")
        row.event_generate("<ButtonPress-1>", rootx=10, rooty=10)
        row.event_generate("<ButtonPress-1>", rootx=10, rooty=10)
        self.assertEqual(panel.selected(), "apps.browser")
        self.assertEqual(self.activated, ["apps.browser"])


class PanelDragTests(PanelTestCase):
    def test_a_drag_onto_a_key_drops_the_action_on_it_and_is_not_a_click(self) -> None:
        panel = self.make_panel()
        self.root.update()
        row = panel.row("audio.mute")
        row.event_generate("<Button-1>", rootx=50, rooty=50)
        self.root.event_generate("<B1-Motion>", rootx=150, rooty=150)
        self.assertIn("2-2", self.hovers)
        row.event_generate("<ButtonRelease-1>", rootx=150, rooty=150)
        self.assertEqual(self.drops, [("audio.mute", "2-2")])
        self.assertIsNone(self.hovers[-1])
        self.assertIsNone(panel.selected())
        self.assertEqual(self.activated, [])

    def test_a_drag_released_off_every_key_drops_nothing(self) -> None:
        panel = self.make_panel()
        self.root.update()
        row = panel.row("audio.mute")
        row.event_generate("<Button-1>", rootx=50, rooty=50)
        self.root.event_generate("<B1-Motion>", rootx=20, rooty=20)
        row.event_generate("<ButtonRelease-1>", rootx=20, rooty=20)
        self.assertEqual(self.drops, [])
        self.assertIsNone(panel.selected())

    def test_a_movement_under_the_threshold_is_a_click_that_selects_the_row(self) -> None:
        panel = self.make_panel()
        self.root.update()
        row = panel.row("audio.mute")
        row.event_generate("<Button-1>", rootx=50, rooty=50)
        self.root.event_generate("<B1-Motion>", rootx=50 + THRESHOLD - 1, rooty=50)
        row.event_generate("<ButtonRelease-1>", rootx=50 + THRESHOLD - 1, rooty=50)
        self.assertEqual(panel.selected(), "audio.mute")
        self.assertEqual(self.drops, [])


class PanelLayoutTests(PanelTestCase):
    def test_starter_layouts_menu_lists_every_layout_and_calls_on_layout_with_its_name(self) -> None:
        panel = self.make_panel()
        menu = panel.layouts_menu
        labels = [str(menu.entrycget(index, "label")) for index in range(int(menu.index("end")) + 1)]
        self.assertEqual(labels, list(LAYOUT_NAMES))
        for index in range(len(LAYOUT_NAMES)):
            menu.invoke(index)
        self.assertEqual(self.layouts, list(LAYOUT_NAMES))

    def test_rows_fill_the_list_width_and_details_are_fitted_to_it_after_layout(self) -> None:
        panel = self.make_panel()
        self.root.geometry("340x640")  # real sizes need geometry and an update; the window is not withdrawn
        self.root.update()
        inner = panel._area.inner
        width = panel._text_width()
        self.assertEqual(width, inner.winfo_width() - ROW_CHROME)
        for action_id in panel.shown_ids():
            row = panel.row(action_id)
            with self.subTest(action_id=action_id):
                self.assertEqual(row.winfo_width(), inner.winfo_width() - 12)
                self.assertLessEqual(self.fonts["small"].measure(row.detail.cget("text")), width)

    def test_details_are_cut_shorter_in_a_narrower_panel_and_restored_when_widened(self) -> None:
        panel = self.make_panel()
        longest = max(actions.ACTIONS, key=lambda item: len(item.description))
        self.root.geometry("340x640")
        self.root.update()
        narrow = panel.row(longest.id).detail.cget("text")
        self.root.geometry("900x640")
        self.root.update()
        wide = panel.row(longest.id).detail.cget("text")
        self.assertLess(len(narrow), len(longest.description))
        self.assertEqual(wide, longest.description)


class PanelPaletteTests(PanelTestCase):
    def test_both_palettes_build_and_paint_the_panel_and_its_rows(self) -> None:
        for dark in (True, False):
            with self.subTest(dark=dark):
                colors = palette(dark)
                panel = self.make_panel(dark=dark)
                self.assertEqual(ttk.Style(self.root).lookup("Panel.TFrame", "background"), colors["panel"])
                row = panel.row("audio.mute")
                self.assertEqual(str(row.cget("background")), colors["panel"])
                self.assertEqual(str(row.title.cget("foreground")), colors["text"])
                self.assertEqual(str(row.detail.cget("foreground")), colors["muted"])
                panel.select("audio.mute")
                self.assertEqual(str(row.bar.cget("background")), colors["accent"])
                self.root.update()
                row.event_generate("<Button-1>", rootx=50, rooty=50)
                self.root.event_generate("<B1-Motion>", rootx=150, rooty=150)
                label = panel._drag._label  # the drag label takes its accent and on-accent colours from the palette
                self.assertEqual(str(label.cget("background")), colors["accent"])
                self.assertEqual(str(label.cget("foreground")), colors["on_accent"])
                row.event_generate("<ButtonRelease-1>", rootx=150, rooty=150)


class PanelKeyboardTests(PanelTestCase):
    def test_focus_search_moves_the_keyboard_into_the_search_box(self) -> None:
        panel = self.make_panel()
        entry = find_widgets(panel, ttk.Entry)[0]
        focus_or_skip(self.root, panel.row("audio.mute"))
        panel.focus_search()
        self.root.update()
        self.assertEqual(str(self.root.focus_get()), str(entry))

    def test_slash_outside_a_text_box_moves_focus_into_the_search_box(self) -> None:
        """The search label reads "Search (Ctrl+F or /)". Nothing in the repo binds the slash key, so this fails until something does."""
        panel = self.make_panel()
        entry = find_widgets(panel, ttk.Entry)[0]
        press_key(self.root, panel.row("audio.mute"), "<slash>")
        self.assertEqual(str(self.root.focus_get()), str(entry))

    def test_control_a_slash_binding_on_the_window_reaches_a_focused_row(self) -> None:
        panel = self.make_panel()
        entry = find_widgets(panel, ttk.Entry)[0]

        def slash(_event: tk.Event) -> str:
            panel.focus_search()
            return "break"

        self.root.bind("<KeyPress-slash>", slash)
        press_key(self.root, panel.row("audio.mute"), "<slash>")
        self.assertEqual(str(self.root.focus_get()), str(entry))


if __name__ == "__main__":
    unittest.main()
