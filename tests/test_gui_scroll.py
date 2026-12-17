"""Tests for gui_scroll.ScrollArea: canvas setup, scroll region, reveal on keyboard moves, and mouse-wheel routing."""

from __future__ import annotations

import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch

from mbox_streamdeck.gui.scroll import ScrollArea

VIEW_HEIGHT = 200
CONTENT_HEIGHT = 600
ROW_HEIGHT = 100
WHEEL_STEP = 10 / CONTENT_HEIGHT  # the wheel tests set the canvas yscrollincrement to 10 px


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


def make_area(root: tk.Tk) -> ScrollArea:
    """A 300 x 200 view over 600 px of content. place() fixes the size, because a withdrawn root does not size its children."""
    area = ScrollArea(root, background="#202020")
    area.place(x=0, y=0, width=300, height=VIEW_HEIGHT)
    area.inner.configure(width=280, height=CONTENT_HEIGHT)
    root.update()
    return area


def canvas_of(area: ScrollArea) -> tk.Canvas:
    return next(child for child in area.winfo_children() if isinstance(child, tk.Canvas))


def add_rows(area: ScrollArea, count: int) -> list[ttk.Frame]:
    """Rows of ROW_HEIGHT px stacked from the top of .inner, so row n starts at n * ROW_HEIGHT."""
    rows = []
    for _ in range(count):
        row = ttk.Frame(area.inner, height=ROW_HEIGHT)
        row.pack(fill="x")
        rows.append(row)
    area.update_idletasks()
    return rows


def wheel(area: ScrollArea, widget: tk.Misc, *, delta: int = 0, num: object = "??") -> None:
    """Deliver a wheel event to the area's handler with widget under the pointer.

    The pointer lookup is faked: a withdrawn root has no mapped widgets, so winfo_containing() answers None.
    """
    event = SimpleNamespace(x_root=0, y_root=0, delta=delta, num=num)
    with patch.object(area, "winfo_containing", return_value=widget):
        area._wheel(event)


class ScrollAreaLayoutTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.addCleanup(destroy_root, self.root)

    def test_canvas_takes_the_given_background_and_has_no_border(self):
        area = ScrollArea(self.root, background="#202020")
        canvas = canvas_of(area)
        self.assertEqual(canvas.cget("background"), "#202020")
        self.assertEqual(str(canvas.cget("borderwidth")), "0")
        self.assertEqual(str(canvas.cget("highlightthickness")), "0")

    def test_inner_frame_is_a_child_of_the_canvas_and_uses_the_panel_style(self):
        area = ScrollArea(self.root, background="#202020")
        self.assertIs(area.inner.master, canvas_of(area))
        self.assertEqual(area.cget("style"), "Panel.TFrame")
        self.assertEqual(area.inner.cget("style"), "Panel.TFrame")

    def test_a_custom_style_is_applied_to_the_area_and_its_inner_frame(self):
        area = ScrollArea(self.root, background="#202020", style="Panel.Muted.TFrame")
        self.assertEqual(area.cget("style"), "Panel.Muted.TFrame")
        self.assertEqual(area.inner.cget("style"), "Panel.Muted.TFrame")

    def test_scroll_region_is_as_tall_as_the_inner_frame(self):
        area = make_area(self.root)
        self.assertEqual(canvas_of(area).cget("scrollregion").split()[3], str(CONTENT_HEIGHT))

    def test_scroll_region_grows_when_the_inner_frame_grows(self):
        area = make_area(self.root)
        area.inner.configure(height=900)
        self.root.update()
        self.assertEqual(canvas_of(area).cget("scrollregion").split()[3], "900")

    def test_inner_window_width_is_fitted_to_the_canvas_width(self):
        area = make_area(self.root)
        canvas = canvas_of(area)
        (window,) = canvas.find_all()
        self.assertEqual(int(canvas.itemcget(window, "width")), canvas.winfo_width())


class ScrollAreaRevealTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.addCleanup(destroy_root, self.root)
        self.area = make_area(self.root)
        self.canvas = canvas_of(self.area)

    def test_scroll_to_top_returns_the_view_to_the_first_row(self):
        self.canvas.yview_moveto(0.5)
        self.area.scroll_to_top()
        self.assertEqual(self.canvas.yview()[0], 0.0)

    def test_show_puts_a_row_at_the_top_of_the_view(self):
        rows = add_rows(self.area, 6)
        self.area.show(rows[2])
        self.assertAlmostEqual(self.canvas.yview()[0], 200 / CONTENT_HEIGHT, places=6)

    def test_show_the_first_row_keeps_the_view_at_the_top(self):
        rows = add_rows(self.area, 6)
        self.canvas.yview_moveto(0.5)
        self.area.show(rows[0])
        self.assertEqual(self.canvas.yview()[0], 0.0)

    def test_show_near_the_end_stops_where_the_content_ends(self):
        rows = add_rows(self.area, 6)
        self.area.show(rows[5])
        # Row 5 starts at 500 px, but the last full view starts at 600 - 200 = 400 px.
        self.assertAlmostEqual(self.canvas.yview()[0], (CONTENT_HEIGHT - VIEW_HEIGHT) / CONTENT_HEIGHT, places=6)


class ScrollAreaWheelTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.addCleanup(destroy_root, self.root)
        self.area = make_area(self.root)
        self.canvas = canvas_of(self.area)
        self.canvas.configure(yscrollincrement=10)

    def test_wheel_down_over_the_area_scrolls_one_increment(self):
        wheel(self.area, self.area.inner, delta=-120)
        self.assertAlmostEqual(self.canvas.yview()[0], WHEEL_STEP, places=6)

    def test_wheel_up_scrolls_back_by_one_increment(self):
        self.canvas.yview_moveto(0.5)
        wheel(self.area, self.area.inner, delta=120)
        self.assertAlmostEqual(self.canvas.yview()[0], 0.5 - WHEEL_STEP, places=6)

    def test_wheel_up_at_the_top_stays_at_the_top(self):
        wheel(self.area, self.area.inner, delta=120)
        self.assertEqual(self.canvas.yview()[0], 0.0)

    def test_button_five_scrolls_down_and_button_four_scrolls_up(self):
        self.canvas.yview_moveto(0.5)
        wheel(self.area, self.area.inner, num=5)
        self.assertAlmostEqual(self.canvas.yview()[0], 0.5 + WHEEL_STEP, places=6)
        wheel(self.area, self.area.inner, num=4)
        self.assertAlmostEqual(self.canvas.yview()[0], 0.5, places=6)

    def test_wheel_over_a_widget_outside_the_area_is_ignored(self):
        self.canvas.yview_moveto(0.5)
        outside = ttk.Frame(self.root)
        wheel(self.area, outside, delta=-120)
        self.assertEqual(self.canvas.yview()[0], 0.5)

    def test_a_sibling_whose_name_only_starts_the_same_is_ignored(self):
        self.canvas.yview_moveto(0.5)
        sibling = ttk.Frame(self.root, name=f"{str(self.area)[1:]}2")
        self.assertEqual(str(sibling), f"{self.area}2")
        wheel(self.area, sibling, delta=-120)
        self.assertEqual(self.canvas.yview()[0], 0.5)

    def test_wheel_with_no_widget_under_the_pointer_is_ignored(self):
        self.canvas.yview_moveto(0.5)
        with patch.object(self.area, "winfo_containing", return_value=None):
            self.area._wheel(SimpleNamespace(x_root=0, y_root=0, delta=-120, num="??"))
        self.assertEqual(self.canvas.yview()[0], 0.5)


if __name__ == "__main__":
    unittest.main()
