"""Tests for gui_window.EditorWindow and WindowActions: construction, the three-column layout at the minimum and the
default size, the top bar staying inside the window, and the callback each widget fires.

Windows are real Tk windows and are never withdrawn, so sizes are read after root.update(). The deck's refresh and resize
timers are cancelled by destroying the deck during cleanup. Nothing here waits on real time.
"""

from __future__ import annotations

import tkinter as tk
import unittest
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

from mbox_streamdeck.gui.actions_panel import ActionsPanel
from mbox_streamdeck.gui.deck import DeckView
from mbox_streamdeck.gui.feed import ActivityFeed
from mbox_streamdeck.gui.icons import IconCache
from mbox_streamdeck.gui.inspector import Inspector, InspectorActions, Shown
from mbox_streamdeck.gui.layouts import LAYOUT_NAMES
from mbox_streamdeck.gui.theme import apply_theme, make_fonts
from mbox_streamdeck.gui.theme import palette as theme_palette
from mbox_streamdeck.gui.topbar import TopBar, TopBarActions
from mbox_streamdeck.gui.window import MIN_DECK_WIDTH, MIN_INSPECTOR_WIDTH, MIN_PANEL_WIDTH, EditorWindow, WindowActions

MIN_SIZE = (980, 640)  # the minimum window size gui_app.py sets
WINDOW_SIZE = (1180, 760)  # the size gui_app.py starts the window at
COMMAND = {"command": "playerctl next", "label": "Next"}  # a filled key entry for the deck and the inspector


def make_root() -> tk.Tk:
    try:
        return tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display: {error}") from error


def walk(widget: tk.Misc) -> Iterator[tk.Misc]:
    for child in widget.winfo_children():
        yield child
        yield from walk(child)


def panes(window: EditorWindow) -> dict[str, tk.Misc]:
    return {"panel": window.panel, "deck": window.deck, "inspector": window.inspector}


def point_of_key(window: EditorWindow, position: str) -> tuple[int, int]:
    """Centre of a key on the deck canvas, in canvas coordinates."""
    return window.deck.layout().keys[position].centre


def point_of_side(window: EditorWindow, index: int) -> tuple[int, int]:
    return window.deck.layout().sides[index].centre


def screen_point(window: EditorWindow, point: tuple[int, int]) -> tuple[int, int]:
    """Canvas coordinates to screen coordinates, the space the drag controller works in."""
    return window.deck.winfo_rootx() + point[0], window.deck.winfo_rooty() + point[1]


def press(window: EditorWindow, point: tuple[int, int]) -> None:
    """Press the mouse on the deck the way the canvas binding does."""
    x, y = point
    x_root, y_root = screen_point(window, point)
    window.deck._on_press(SimpleNamespace(x=x, y=y, x_root=x_root, y_root=y_root))


def release(window: EditorWindow, point: tuple[int, int]) -> None:
    window.deck._drag.release_at(*screen_point(window, point))


def drag_to(window: EditorWindow, point: tuple[int, int]) -> None:
    """Move the pointer across the deck to a point, then let go there."""
    window.deck._drag.motion_at(*screen_point(window, point))
    release(window, point)


class WindowTestCase(unittest.TestCase):
    def make_window(self, actions: WindowActions | None = None, *, dark: bool = False,
                    fonts: bool = True) -> EditorWindow:
        self.root = make_root()
        self.addCleanup(self.root.destroy)
        font_set = make_fonts(self.root) if fonts else None
        palette = apply_theme(self.root, dark, font_set)
        self.feed = ActivityFeed(self.root, palette=palette)
        window = EditorWindow(
            self.root,
            palette=palette,
            fonts=font_set,
            icons=IconCache(self.root),
            feed=self.feed,
            actions=actions if actions is not None else WindowActions(),
        )
        self.addCleanup(window.deck.destroy)  # cleanups run last-in first-out, so this stops the deck's timers first
        self.fit(*WINDOW_SIZE)
        return window

    def fit(self, width: int, height: int) -> None:
        """Set the minimum size and the size, then let Tk lay the window out. The window is never withdrawn."""
        self.root.minsize(*MIN_SIZE)
        self.root.geometry(f"{width}x{height}")
        self.root.update()

    def settle(self, window: EditorWindow) -> None:
        """Lay the deck out at its current canvas size now, instead of waiting for its resize timer."""
        self.root.update()
        deck = window.deck
        deck.relayout(deck.winfo_width(), deck.winfo_height())


class ConstructionTests(WindowTestCase):
    def test_builds_every_pane_with_the_dark_palette(self) -> None:
        window = self.make_window(dark=True)
        self.assertIsInstance(window.topbar, TopBar)
        self.assertIsInstance(window.deck, DeckView)
        self.assertIsInstance(window.panel, ActionsPanel)
        self.assertIsInstance(window.inspector, Inspector)

    def test_builds_every_pane_with_the_light_palette(self) -> None:
        window = self.make_window(dark=False)
        self.assertIsInstance(window.deck, DeckView)
        self.assertIsInstance(window.inspector, Inspector)

    def test_builds_without_fonts(self) -> None:
        window = self.make_window(fonts=False)
        self.assertIsInstance(window.deck, DeckView)
        self.assertIsInstance(window.panel, ActionsPanel)
        self.assertIsInstance(window.inspector, Inspector)

    def test_the_deck_takes_its_background_from_the_dark_palette(self) -> None:
        window = self.make_window(dark=True)
        self.assertEqual(str(window.deck.cget("background")), theme_palette(True)["window"])

    def test_the_deck_takes_its_background_from_the_light_palette(self) -> None:
        window = self.make_window(dark=False)
        self.assertEqual(str(window.deck.cget("background")), theme_palette(False)["window"])

    def test_keeps_the_feed_it_was_given(self) -> None:
        window = self.make_window()
        self.assertIs(window.feed, self.feed)


class LayoutTests(WindowTestCase):
    def test_every_pane_is_mapped_at_the_minimum_size(self) -> None:
        window = self.make_window()
        self.fit(*MIN_SIZE)
        for name, pane in {**panes(window), "top bar": window.topbar, "feed": window.feed}.items():
            with self.subTest(pane=name):
                self.assertTrue(pane.winfo_ismapped())

    def test_each_pane_keeps_its_minimum_width_at_the_minimum_size(self) -> None:
        window = self.make_window()
        self.fit(*MIN_SIZE)
        minimums = {"panel": MIN_PANEL_WIDTH, "deck": MIN_DECK_WIDTH, "inspector": MIN_INSPECTOR_WIDTH}
        for name, pane in panes(window).items():
            with self.subTest(pane=name):
                self.assertGreaterEqual(pane.winfo_width(), minimums[name])

    def test_panes_sit_side_by_side_without_overlap(self) -> None:
        window = self.make_window()
        self.fit(*MIN_SIZE)
        body = window.deck.master
        left, middle, right = window.panel, window.deck, window.inspector
        self.assertGreaterEqual(left.winfo_x(), 0)
        self.assertLessEqual(left.winfo_x() + left.winfo_width(), middle.winfo_x())
        self.assertLessEqual(middle.winfo_x() + middle.winfo_width(), right.winfo_x())
        self.assertLessEqual(right.winfo_x() + right.winfo_width(), body.winfo_width())

    def test_panes_fit_inside_the_window_width_at_the_minimum_size(self) -> None:
        window = self.make_window()
        self.fit(*MIN_SIZE)
        self.assertEqual(self.root.winfo_width(), MIN_SIZE[0])
        window_right = self.root.winfo_rootx() + self.root.winfo_width()
        for name, pane in panes(window).items():
            with self.subTest(pane=name):
                self.assertLessEqual(pane.winfo_rootx() + pane.winfo_width(), window_right)

    def test_feed_stays_visible_at_the_minimum_height(self) -> None:
        window = self.make_window()
        self.fit(*MIN_SIZE)
        feed_bottom = window.feed.winfo_rooty() + window.feed.winfo_height()
        self.assertLessEqual(feed_bottom, self.root.winfo_rooty() + self.root.winfo_height())
        self.assertGreater(window.deck.winfo_height(), 0)

    def test_panes_grow_when_the_window_is_larger(self) -> None:
        window = self.make_window()
        self.fit(*MIN_SIZE)
        small_deck = window.deck.winfo_width()
        self.fit(*WINDOW_SIZE)
        self.assertGreater(window.deck.winfo_width(), small_deck)

    def test_shrinking_from_the_default_size_to_the_minimum_keeps_every_minimum(self) -> None:
        window = self.make_window()
        self.fit(*WINDOW_SIZE)
        self.fit(*MIN_SIZE)
        self.assertEqual(self.root.winfo_width(), MIN_SIZE[0])
        self.assertGreaterEqual(window.panel.winfo_width(), MIN_PANEL_WIDTH)
        self.assertGreaterEqual(window.deck.winfo_width(), MIN_DECK_WIDTH)
        self.assertGreaterEqual(window.inspector.winfo_width(), MIN_INSPECTOR_WIDTH)

    def test_deck_keys_and_chassis_stay_inside_the_canvas_at_the_minimum_size(self) -> None:
        window = self.make_window()
        self.fit(*MIN_SIZE)
        deck = window.deck
        deck.relayout(deck.winfo_width(), deck.winfo_height())
        layout = deck.layout()
        rects = {"chassis": layout.chassis, **{f"key {position}": rect for position, rect in layout.keys.items()}}
        for name, rect in rects.items():
            with self.subTest(part=name):
                self.assertGreaterEqual(rect.x0, 0)
                self.assertGreaterEqual(rect.y0, 0)
                self.assertLessEqual(rect.x1, deck.winfo_width())
                self.assertLessEqual(rect.y1, deck.winfo_height())

    def test_top_bar_controls_fit_inside_the_window_at_the_minimum_size(self) -> None:
        window = self.make_window()
        self.fit(*MIN_SIZE)
        window_right = self.root.winfo_rootx() + self.root.winfo_width()
        clipped = []
        for widget in walk(window.topbar):
            right = widget.winfo_rootx() + widget.winfo_width()
            if widget.winfo_ismapped() and right > window_right:
                clipped.append(f"{widget.winfo_class()} ends {right - window_right}px past the window edge")
        self.assertEqual(clipped, [],
                         f"top bar requests {window.topbar.winfo_reqwidth()}px in a {MIN_SIZE[0]}px window")


class ForwardingTests(WindowTestCase):
    def test_pressing_a_key_reports_its_selection(self) -> None:
        selected: list[Any] = []
        window = self.make_window(WindowActions(select=selected.append))
        self.settle(window)
        press(window, point_of_key(window, "1-1"))
        release(window, point_of_key(window, "1-1"))
        self.assertEqual(selected, [("key", "1-1")])

    def test_clicking_a_side_display_selects_it_and_cycles_it(self) -> None:
        selected: list[Any] = []
        cycled: list[int] = []
        window = self.make_window(WindowActions(select=selected.append, side_cycle=cycled.append))
        self.settle(window)
        press(window, point_of_side(window, 1))
        release(window, point_of_side(window, 1))
        self.assertEqual(selected, [("side", 1)])
        self.assertEqual(cycled, [1])

    def test_dragging_a_key_onto_another_swaps_the_two_keys(self) -> None:
        swapped: list[tuple[str, str]] = []
        window = self.make_window(WindowActions(swap_keys=lambda source, target: swapped.append((source, target))))
        self.settle(window)
        press(window, point_of_key(window, "1-1"))
        drag_to(window, point_of_key(window, "1-2"))
        self.assertEqual(swapped, [("1-1", "1-2")])

    def test_dragging_a_key_onto_a_side_display_swaps_nothing(self) -> None:
        swapped_keys: list[tuple[str, str]] = []
        swapped_sides: list[tuple[int, int]] = []
        window = self.make_window(WindowActions(
            swap_keys=lambda source, target: swapped_keys.append((source, target)),
            swap_sides=lambda source, target: swapped_sides.append((source, target)),
        ))
        self.settle(window)
        press(window, point_of_key(window, "1-1"))
        drag_to(window, point_of_side(window, 0))
        self.assertEqual(swapped_keys, [])
        self.assertEqual(swapped_sides, [])

    def test_dragging_a_side_display_onto_another_swaps_the_two_sides(self) -> None:
        swapped: list[tuple[int, int]] = []
        window = self.make_window(WindowActions(swap_sides=lambda source, target: swapped.append((source, target))))
        self.settle(window)
        press(window, point_of_side(window, 0))
        drag_to(window, point_of_side(window, 2))
        self.assertEqual(swapped, [(0, 2)])

    def test_delete_on_a_filled_key_reports_its_position(self) -> None:
        cleared: list[str] = []
        window = self.make_window(WindowActions(clear=cleared.append))
        window.deck.set_profile({"1-1": COMMAND}, ["Off"] * 3)
        window.deck.set_selection(("key", "1-1"))
        window.deck._delete_selected()
        self.assertEqual(cleared, ["1-1"])

    def test_delete_on_an_empty_key_reports_nothing(self) -> None:
        cleared: list[str] = []
        window = self.make_window(WindowActions(clear=cleared.append))
        window.deck.set_profile({"1-1": COMMAND}, ["Off"] * 3)
        window.deck.set_selection(("key", "2-2"))
        window.deck._delete_selected()
        self.assertEqual(cleared, [])

    def test_each_starter_layout_entry_reports_its_name(self) -> None:
        applied: list[str] = []
        window = self.make_window(WindowActions(apply_layout=applied.append))
        for index in range(len(LAYOUT_NAMES)):
            window.panel.layouts_menu.invoke(index)
        self.assertEqual(applied, list(LAYOUT_NAMES))

    def test_activating_the_selected_action_reports_its_id(self) -> None:
        activated: list[str] = []
        window = self.make_window(WindowActions(activate_action=activated.append))
        action_id = window.panel.shown_ids()[0]
        window.panel.select(action_id)
        window.panel.activate()
        self.assertEqual(activated, [action_id])

    def test_activating_with_no_selection_reports_nothing(self) -> None:
        activated: list[str] = []
        window = self.make_window(WindowActions(activate_action=activated.append))
        window.panel.select(None)
        window.panel.activate()
        self.assertEqual(activated, [])

    def test_dropping_an_action_on_a_key_reports_the_action_and_position(self) -> None:
        dropped: list[tuple[str, str]] = []
        window = self.make_window(WindowActions(
            drop_action=lambda action_id, position: dropped.append((action_id, position))))
        self.settle(window)
        action_id = window.panel.shown_ids()[0]
        row = window.panel.row(action_id)
        window.panel._press(action_id, SimpleNamespace(x_root=row.winfo_rootx() + 5, y_root=row.winfo_rooty() + 5))
        target = screen_point(window, point_of_key(window, "2-3"))
        window.panel._drag.motion_at(*target)
        window.panel._drag.release_at(*target)
        self.assertEqual(dropped, [(action_id, "2-3")])

    def test_clear_key_button_reports_the_selected_position(self) -> None:
        cleared: list[str] = []
        window = self.make_window(WindowActions(inspector=InspectorActions(clear=cleared.append)))
        window.inspector.show(Shown(tile=("key", "2-3"), entry=dict(COMMAND)))
        window.inspector._clear_button.invoke()
        self.assertEqual(cleared, ["2-3"])

    def test_save_button_calls_the_save_action(self) -> None:
        saved: list[bool] = []
        window = self.make_window(WindowActions(top=TopBarActions(save=lambda: saved.append(True))))
        window.topbar.save_button.invoke()
        self.assertEqual(saved, [True])

    def test_undo_button_calls_undo_only_while_undo_is_available(self) -> None:
        calls: list[str] = []
        window = self.make_window(WindowActions(top=TopBarActions(undo=lambda: calls.append("undo"))))
        window.topbar.undo_button.invoke()
        self.assertEqual(calls, [])
        window.topbar.set_history(can_undo=True, can_redo=False)
        window.topbar.undo_button.invoke()
        self.assertEqual(calls, ["undo"])

    def test_redo_button_calls_redo_only_while_redo_is_available(self) -> None:
        calls: list[str] = []
        window = self.make_window(WindowActions(top=TopBarActions(redo=lambda: calls.append("redo"))))
        window.topbar.set_history(can_undo=False, can_redo=False)
        window.topbar.redo_button.invoke()
        self.assertEqual(calls, [])
        window.topbar.set_history(can_undo=False, can_redo=True)
        window.topbar.redo_button.invoke()
        self.assertEqual(calls, ["redo"])


class DefaultActionTests(WindowTestCase):
    def test_default_window_callbacks_do_nothing(self) -> None:
        actions = WindowActions()
        self.assertIsNone(actions.select(None))
        self.assertIsNone(actions.side_cycle(0))
        self.assertIsNone(actions.swap_keys("1-1", "1-2"))
        self.assertIsNone(actions.swap_sides(0, 1))
        self.assertIsNone(actions.clear("1-1"))
        self.assertIsNone(actions.drop_action("media.next", "1-1"))
        self.assertIsNone(actions.activate_action("media.next"))
        self.assertIsNone(actions.apply_layout(LAYOUT_NAMES[0]))

    def test_each_window_gets_its_own_top_bar_and_inspector_actions(self) -> None:
        first, second = WindowActions(), WindowActions()
        self.assertIsInstance(first.top, TopBarActions)
        self.assertIsInstance(first.inspector, InspectorActions)
        self.assertIsNot(first.top, second.top)
        self.assertIsNot(first.inspector, second.inspector)

    def test_clicks_on_a_window_with_default_actions_raise_nothing(self) -> None:
        window = self.make_window()
        self.settle(window)
        press(window, point_of_side(window, 0))
        release(window, point_of_side(window, 0))
        press(window, point_of_key(window, "1-1"))
        release(window, point_of_key(window, "1-1"))
        window.topbar.save_button.invoke()
        self.assertEqual(window.deck.selection(), ("key", "1-1"))


if __name__ == "__main__":
    unittest.main()
