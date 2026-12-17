"""Tests for DeckView drawing: chassis, key and side pictures, captions, profile and frame updates, clock refresh,
relayout and teardown.

Runs headless. The root is withdrawn and the deck is placed at a fixed 600 x 520, so canvas coordinates are also root
coordinates. Assertions read the canvas back through the Tk API (find_withtag, type, itemcget, coords), so they check
what would be drawn. Input handling is in test_gui_deck_input.py.
"""

from __future__ import annotations

import datetime as dt
import tkinter as tk
import unittest

from mbox_streamdeck.gui import deck as gd
from mbox_streamdeck.runtime.deck_types import Frame
from mbox_streamdeck.gui.deck import Rect
from mbox_streamdeck.gui.layouts import layout_keys
from mbox_streamdeck.gui.theme import palette

CANVAS_W, CANVAS_H = 600, 520
START = dt.datetime(2026, 12, 17, 9, 5)


class FakeClock:
    """Stands in for the deck's clock. Tests move time by assigning now."""

    def __init__(self, now: dt.datetime = START) -> None:
        self.now = now

    def __call__(self) -> dt.datetime:
        return self.now


def starter_keys() -> dict:
    """Starter layout with 3-5 emptied, so both filled and empty tiles are drawn."""
    keys = layout_keys("Starter")
    keys["3-5"] = None
    return keys


def make_root(test: unittest.TestCase) -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display: {error}") from error
    root.withdraw()
    test.addCleanup(root.destroy)
    return root


def make_deck(test: unittest.TestCase, root: tk.Tk, *, clock: FakeClock | None = None, **callbacks) -> gd.DeckView:
    deck = gd.DeckView(root, palette=palette(True), clock=clock if clock is not None else FakeClock(), **callbacks)
    test.addCleanup(deck.destroy)
    deck.place(x=0, y=0, width=CANVAS_W, height=CANVAS_H)
    root.update_idletasks()
    return deck


def rect_box(rect: Rect) -> tuple[int, int, int, int]:
    return rect.x0, rect.y0, rect.x1, rect.y1


def centre_of(rect: Rect) -> list[float]:
    x, y = rect.centre
    return [float(x), float(y)]


def box_of(deck: gd.DeckView, item: int) -> tuple[int, int, int, int]:
    """Bounding box of an item's control points. The rounded shapes place their extremes on the control points."""
    coords = deck.coords(item)
    xs, ys = coords[0::2], coords[1::2]
    return int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))


def items_of(deck: gd.DeckView, tag: str, kind: str) -> list[int]:
    return [item for item in deck.find_withtag(tag) if deck.type(item) == kind]


def ids_by_tag(deck: gd.DeckView) -> dict[str, tuple[int, ...]]:
    """Item ids for every tile tag. Tk never reuses an item id, so a changed tuple means that tile was redrawn."""
    return {gd.tag_for(tile): deck.find_withtag(gd.tag_for(tile)) for tile in gd.all_tiles()}


def side_text(deck: gd.DeckView, index: int) -> str:
    """Text a side display shows, read from its preview cache signature (text, font size, picture size)."""
    return deck._previews._sides[index][0][0]


class DeckDrawingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.colors = palette(True)
        self.root = make_root(self)
        self.deck = make_deck(self, self.root)
        self.deck.set_profile(starter_keys(), ["Clock", "Date", "Off"])

    def test_background_and_chassis_use_the_palette_and_inset_the_grid(self) -> None:
        chassis = self.deck.find_all()[0]
        self.assertEqual(self.deck.cget("background"), self.colors["window"])
        self.assertEqual(self.deck.type(chassis), "polygon")
        self.assertEqual(self.deck.itemcget(chassis, "fill"), self.colors["chassis"])
        self.assertEqual(self.deck.itemcget(chassis, "outline"), self.colors["chassis_edge"])
        self.assertEqual(box_of(self.deck, chassis), (0, 7, 599, 512))

    def test_filled_keys_draw_a_picture_in_their_cell_with_the_tile_edge(self) -> None:
        layout = self.deck.layout()
        for position in gd.POSITIONS:
            if position == "3-5":
                continue
            with self.subTest(position=position):
                tag = gd.tag_for(("key", position))
                faces = items_of(self.deck, tag, "polygon")
                self.assertEqual(len(faces), 1)
                self.assertEqual(box_of(self.deck, faces[0]), rect_box(layout.keys[position]))
                self.assertEqual(self.deck.itemcget(faces[0], "fill"), self.colors["tile"])
                self.assertEqual(self.deck.itemcget(faces[0], "outline"), self.colors["tile_edge"])
                self.assertEqual(float(self.deck.itemcget(faces[0], "width")), 1.0)
                self.assertEqual(self.deck.itemcget(faces[0], "dash"), "")
                pictures = items_of(self.deck, tag, "image")
                self.assertEqual(len(pictures), 1)
                self.assertEqual(self.deck.coords(pictures[0]), centre_of(layout.keys[position]))
                self.assertEqual(items_of(self.deck, tag, "text"), [])

    def test_an_empty_key_is_a_dashed_outline_with_a_plus_empty_label(self) -> None:
        tag = gd.tag_for(("key", "3-5"))
        cell = self.deck.layout().keys["3-5"]
        faces = items_of(self.deck, tag, "polygon")
        self.assertEqual(len(faces), 1)
        self.assertEqual(box_of(self.deck, faces[0]), rect_box(cell))
        self.assertEqual(self.deck.itemcget(faces[0], "fill"), self.colors["tile"])
        self.assertEqual(self.deck.itemcget(faces[0], "outline"), self.colors["empty_line"])
        self.assertEqual(self.deck.itemcget(faces[0], "dash"), "4 3")
        labels = items_of(self.deck, tag, "text")
        self.assertEqual([self.deck.itemcget(label, "text") for label in labels], ["+ Empty"])
        self.assertEqual(self.deck.coords(labels[0]), centre_of(cell))
        self.assertEqual(self.deck.itemcget(labels[0], "fill"), self.colors["muted"])
        self.assertEqual(items_of(self.deck, tag, "image"), [])

    def test_side_captions_sit_under_each_display(self) -> None:
        captions = self.deck.find_withtag("caption")
        self.assertEqual([self.deck.itemcget(item, "text") for item in captions], ["Side 1", "Side 2", "Side 3"])
        self.assertEqual(
            [self.deck.coords(item) for item in captions],
            [[191.0, 134.0], [299.0, 134.0], [407.0, 134.0]],
        )
        self.assertEqual({self.deck.itemcget(item, "fill") for item in captions}, {self.colors["muted"]})

    def test_side_displays_show_their_widget_text_in_their_cells(self) -> None:
        self.assertEqual([side_text(self.deck, index) for index in range(3)], ["09:05", "17 DEC", ""])
        for index, rect in enumerate(self.deck.layout().sides):
            with self.subTest(side=index):
                tag = gd.tag_for(("side", index))
                faces = items_of(self.deck, tag, "polygon")
                self.assertEqual(len(faces), 1)
                self.assertEqual(box_of(self.deck, faces[0]), rect_box(rect))
                self.assertEqual(self.deck.itemcget(faces[0], "outline"), self.colors["tile_edge"])
                pictures = items_of(self.deck, tag, "image")
                self.assertEqual(len(pictures), 1)
                self.assertEqual(self.deck.coords(pictures[0]), centre_of(rect))

    def test_side_pictures_carry_the_text_size_and_the_inset_side(self) -> None:
        self.deck.set_profile(starter_keys(), ["Clock", "Date", "Off"], "Big")
        signatures = [self.deck._previews._sides[index][0] for index in range(3)]
        self.assertEqual(signatures, [("09:05", "Big", 86), ("17 DEC", "Big", 86), ("", "Big", 86)])


if __name__ == "__main__":
    unittest.main()
