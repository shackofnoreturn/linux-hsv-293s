"""Tests for gui_deck's layout maths and grid helpers. No Tk is involved, so these run on any machine.

They pin the default 600 x 520 canvas to exact rectangles, check the height and width clamps and the boundary where
the tile shrinks, and cover keyboard neighbour moves across the key grid and the side row, plus the tag and label
names the canvas uses. The Tk drawing and input tests live in test_gui_deck_view.py and test_gui_deck_input.py.
"""

from __future__ import annotations

import unittest

from mbox_streamdeck.gui import deck as gd
from mbox_streamdeck.gui.deck import Rect


class LayoutMathTests(unittest.TestCase):
    def test_positions_are_row_major_across_three_rows_of_five(self) -> None:
        self.assertEqual(
            gd.POSITIONS,
            ("1-1", "1-2", "1-3", "1-4", "1-5", "2-1", "2-2", "2-3", "2-4", "2-5", "3-1", "3-2", "3-3", "3-4", "3-5"),
        )

    def test_side_size_follows_the_tile_between_its_limits(self) -> None:
        self.assertEqual(gd.side_size(40), 56)
        self.assertEqual(gd.side_size(70), 70)
        self.assertEqual(gd.side_size(200), 96)

    def test_default_canvas_layout_is_pinned_to_exact_rectangles(self) -> None:
        layout = gd.compute_layout(600, 520)
        self.assertEqual(layout.tile, 103)
        self.assertEqual(layout.side, 96)
        self.assertEqual(layout.chassis, Rect(0, 7, 599, 512))
        self.assertEqual(list(layout.keys), list(gd.POSITIONS))
        self.assertEqual(layout.keys["1-1"], Rect(22, 161, 125, 264))
        self.assertEqual(layout.keys["1-5"], Rect(474, 161, 577, 264))
        self.assertEqual(layout.keys["3-5"], Rect(474, 387, 577, 490))
        self.assertEqual(
            layout.sides,
            [Rect(143, 29, 239, 125), Rect(251, 29, 347, 125), Rect(359, 29, 455, 125)],
        )

    def test_side_row_is_centred_with_the_odd_pixel_on_the_right(self) -> None:
        layout = gd.compute_layout(600, 520)
        left_margin = layout.sides[0].x0 - layout.chassis.x0
        right_margin = layout.chassis.x1 - layout.sides[-1].x1
        self.assertEqual((left_margin, right_margin), (143, 144))

    def test_wide_canvas_caps_the_tile_at_its_maximum(self) -> None:
        layout = gd.compute_layout(1500, 900)
        self.assertEqual((layout.tile, layout.side), (gd.TILE_MAX, 96))
        self.assertEqual(layout.chassis, Rect(398, 166, 1102, 734))
        self.assertEqual(layout.keys["1-1"], Rect(420, 320, 544, 444))

    def test_tile_shrinks_exactly_at_the_height_boundary(self) -> None:
        # Height needed is 100 + side + 3 * tile while the tile is below 96, so 400 px fits 75 but 399 px only fits 74.
        at_400 = gd.compute_layout(600, 400)
        self.assertEqual(at_400.tile, 75)
        self.assertEqual(at_400.chassis, Rect(70, 0, 529, 400))
        at_399 = gd.compute_layout(600, 399)
        self.assertEqual(at_399.tile, 74)
        self.assertEqual(at_399.chassis, Rect(73, 1, 527, 397))

    def test_small_canvas_fits_a_tile_of_71(self) -> None:
        layout = gd.compute_layout(440, 410)
        self.assertEqual((layout.tile, layout.side), (71, 71))
        self.assertEqual(layout.chassis, Rect(0, 13, 439, 397))
        self.assertLessEqual(layout.chassis.y1, 410)

    def test_tile_never_drops_below_the_minimum_even_when_it_overflows(self) -> None:
        too_short = gd.compute_layout(600, 300)
        self.assertEqual(too_short.tile, gd.TILE_MIN)
        self.assertEqual(too_short.chassis, Rect(118, 0, 482, 324))
        too_narrow = gd.compute_layout(300, 520)
        self.assertEqual(too_narrow.tile, gd.TILE_MIN)
        self.assertEqual(too_narrow.chassis, Rect(0, 98, 364, 422))


class RectTests(unittest.TestCase):
    def test_size_centre_and_moves_use_exact_integer_arithmetic(self) -> None:
        rect = Rect(10, 20, 31, 45)
        self.assertEqual(rect.size, 21)
        self.assertEqual(rect.centre, (20, 32))
        self.assertEqual(rect.moved(-3), Rect(10, 17, 31, 42))
        self.assertEqual(rect.grown(7), Rect(3, 13, 38, 52))

    def test_contains_includes_the_top_left_and_excludes_the_bottom_right(self) -> None:
        rect = Rect(10, 20, 30, 40)
        self.assertTrue(rect.contains(10, 20))
        self.assertTrue(rect.contains(29, 39))
        self.assertFalse(rect.contains(30, 39))
        self.assertFalse(rect.contains(29, 40))
        self.assertFalse(rect.contains(9, 20))


class LayoutLookupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.layout = gd.compute_layout(600, 520)

    def test_tile_at_finds_keys_and_sides_and_none_in_the_gaps(self) -> None:
        self.assertEqual(self.layout.tile_at(*self.layout.keys["2-2"].centre), ("key", "2-2"))
        self.assertEqual(self.layout.tile_at(*self.layout.sides[1].centre), ("side", 1))
        self.assertIsNone(self.layout.tile_at(2, 2))
        self.assertIsNone(self.layout.tile_at(130, 200))

    def test_rect_returns_keys_and_sides_and_none_for_unknown_tiles(self) -> None:
        self.assertEqual(self.layout.rect(("key", "2-2")), self.layout.keys["2-2"])
        self.assertEqual(self.layout.rect(("side", 1)), self.layout.sides[1])
        self.assertIsNone(self.layout.rect(("side", 3)))
        self.assertIsNone(self.layout.rect(("key", "4-1")))


class NeighbourTests(unittest.TestCase):
    def assert_moves(self, cases: list[tuple[tuple[str, object], str, tuple[str, object]]]) -> None:
        for tile, direction, expected in cases:
            with self.subTest(tile=tile, direction=direction):
                self.assertEqual(gd.neighbour(tile, direction), expected)

    def test_keys_step_one_cell_in_each_direction(self) -> None:
        self.assert_moves([
            (("key", "2-3"), "Right", ("key", "2-4")),
            (("key", "2-3"), "Left", ("key", "2-2")),
            (("key", "2-3"), "Down", ("key", "3-3")),
            (("key", "2-3"), "Up", ("key", "1-3")),
        ])

    def test_keys_stop_at_the_edges_of_the_grid(self) -> None:
        self.assert_moves([
            (("key", "1-5"), "Right", ("key", "1-5")),
            (("key", "2-1"), "Left", ("key", "2-1")),
            (("key", "3-3"), "Down", ("key", "3-3")),
        ])

    def test_up_from_the_top_row_goes_to_the_side_above_the_column(self) -> None:
        self.assert_moves([
            (("key", "1-1"), "Up", ("side", 0)),
            (("key", "1-2"), "Up", ("side", 1)),
            (("key", "1-3"), "Up", ("side", 2)),
            (("key", "1-5"), "Up", ("side", 2)),
        ])

    def test_side_displays_move_along_the_row_and_drop_onto_the_keys(self) -> None:
        self.assert_moves([
            (("side", 0), "Right", ("side", 1)),
            (("side", 2), "Left", ("side", 1)),
            (("side", 0), "Left", ("side", 0)),
            (("side", 2), "Right", ("side", 2)),
            (("side", 0), "Down", ("key", "1-1")),
            (("side", 1), "Down", ("key", "1-2")),
            (("side", 2), "Down", ("key", "1-3")),
            (("side", 1), "Up", ("side", 1)),
        ])

    def test_unknown_directions_leave_the_tile_where_it_is(self) -> None:
        self.assert_moves([
            (("key", "2-3"), "Sideways", ("key", "2-3")),
            (("side", 1), "Sideways", ("side", 1)),
        ])


class NamingTests(unittest.TestCase):
    def test_tags_and_labels_name_keys_and_sides(self) -> None:
        self.assertEqual(gd.tag_for(("key", "2-4")), "tile-key-2-4")
        self.assertEqual(gd.tag_for(("side", 1)), "tile-side-1")
        self.assertEqual(gd.label_for(("key", "2-4")), "Key 2-4")
        self.assertEqual(gd.label_for(("side", 0)), "Side 1")
        self.assertEqual(gd.label_for(("side", 2)), "Side 3")

    def test_all_tiles_lists_the_keys_in_grid_order_then_the_sides(self) -> None:
        expected = [("key", position) for position in gd.POSITIONS] + [("side", 0), ("side", 1), ("side", 2)]
        self.assertEqual(gd.all_tiles(), expected)


if __name__ == "__main__":
    unittest.main()
