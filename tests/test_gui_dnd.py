"""Tests for gui_dnd.DragController: the movement threshold, drops, hover tracking, the drag label and cancellation."""

from __future__ import annotations

import tkinter as tk
import unittest

from mbox_streamdeck.gui.dnd import LABEL_OFFSET, THRESHOLD, DragController

# Two drop targets on the root's screen: (left, top, right, bottom). Anything else is no target.
BOXES = {"2-2": (100, 100, 200, 200), "3-3": (300, 100, 400, 200)}


def target_at(x: int, y: int) -> str | None:
    for name, (left, top, right, bottom) in BOXES.items():
        if left <= x < right and top <= y < bottom:
            return name
    return None


def make_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display: {error}") from error
    root.withdraw()
    return root


class DragTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_root()
        self.addCleanup(self.root.destroy)
        self.hit_calls: list[tuple[int, int]] = []
        self.hovers: list[str | None] = []
        self.drops: list[tuple[str, str]] = []
        self.clicks: list[str] = []
        self.controller = DragController(self.root, hit=self.hit, on_drop=self.on_drop, on_hover=self.hovers.append)

    def hit(self, x: int, y: int) -> str | None:
        self.hit_calls.append((x, y))
        return target_at(x, y)

    def on_drop(self, source: str, target: str) -> None:
        self.drops.append((source, target))

    def begin(self, source: str = "1-1", text: str = "Play", x: int = 10, y: int = 10) -> None:
        self.controller.begin(source, text, x, y, on_click=lambda: self.clicks.append(source))


class ClickTests(DragTestCase):
    def test_press_and_release_without_movement_is_a_click(self) -> None:
        self.begin()
        self.controller.release_at(10, 10)
        self.assertEqual(self.clicks, ["1-1"])
        self.assertEqual(self.drops, [])
        self.assertFalse(self.controller.dragging)
        self.assertFalse(self.controller.pending)

    def test_a_click_without_a_handler_does_nothing(self) -> None:
        self.controller.begin("1-1", "Play", 10, 10)
        self.controller.release_at(10, 10)
        self.assertEqual(self.clicks, [])
        self.assertEqual(self.drops, [])
        self.assertFalse(self.controller.pending)

    def test_movement_under_the_threshold_on_both_axes_is_still_a_click(self) -> None:
        self.begin()
        self.hovers.clear()  # begin() itself reports a cleared hover; only the motion is under test here
        self.controller.motion_at(10 + THRESHOLD - 1, 10 + THRESHOLD - 1)
        self.assertFalse(self.controller.dragging)
        self.assertEqual(self.hit_calls, [])
        self.assertEqual(self.hovers, [])
        self.controller.release_at(15, 15)
        self.assertEqual(self.clicks, ["1-1"])
        self.assertEqual(self.drops, [])

    def test_movement_of_exactly_the_threshold_starts_a_drag(self) -> None:
        self.begin()
        self.controller.motion_at(10 + THRESHOLD, 10)
        self.assertTrue(self.controller.dragging)

    def test_vertical_movement_alone_can_start_a_drag(self) -> None:
        self.begin()
        self.controller.motion_at(10, 10 + THRESHOLD)
        self.assertTrue(self.controller.dragging)

    def test_threshold_constant_is_six_pixels(self) -> None:
        self.assertEqual(THRESHOLD, 6)


class DragStateTests(DragTestCase):
    def test_pending_and_dragging_states_follow_the_gesture(self) -> None:
        self.begin()
        self.assertTrue(self.controller.pending)
        self.assertFalse(self.controller.dragging)
        self.controller.motion_at(120, 120)
        self.assertTrue(self.controller.pending)
        self.assertTrue(self.controller.dragging)
        self.controller.release_at(50, 50)
        self.assertFalse(self.controller.pending)
        self.assertFalse(self.controller.dragging)

    def test_the_drag_label_shows_the_press_text_with_default_colours(self) -> None:
        self.begin("1-1", "Play", 10, 10)
        self.controller.motion_at(30, 30)
        label = self.controller._label
        self.assertIsNotNone(label)
        self.assertEqual(label.cget("text"), "Play")
        self.assertEqual(str(label.cget("background")), "#222831")
        self.assertEqual(str(label.cget("foreground")), "#f2f4f7")

    def test_the_label_follows_the_pointer_with_a_fixed_offset(self) -> None:
        self.begin()
        self.controller.motion_at(30, 40)
        label = self.controller._label
        self.assertEqual(int(label.place_info()["x"]), 30 - self.root.winfo_rootx() + LABEL_OFFSET)
        self.assertEqual(int(label.place_info()["y"]), 40 - self.root.winfo_rooty() + LABEL_OFFSET)
        self.controller.motion_at(60, 90)
        self.assertEqual(int(label.place_info()["x"]), 60 - self.root.winfo_rootx() + LABEL_OFFSET)
        self.assertEqual(int(label.place_info()["y"]), 90 - self.root.winfo_rooty() + LABEL_OFFSET)

    def test_custom_label_colours_are_used(self) -> None:
        custom = DragController(self.root, hit=self.hit, on_drop=self.on_drop, on_hover=self.hovers.append,
                                label_colors=("#000001", "#fffffe"))
        custom.begin("1-1", "Stop", 10, 10)
        custom.motion_at(30, 30)
        self.assertEqual(str(custom._label.cget("background")), "#000001")
        self.assertEqual(str(custom._label.cget("foreground")), "#fffffe")
        custom.cancel()

    def test_every_pointer_position_past_the_threshold_is_hit_tested(self) -> None:
        self.begin()
        self.controller.motion_at(120, 120)
        self.controller.motion_at(125, 125)
        self.assertEqual(self.hit_calls, [(120, 120), (125, 125)])

    def test_hover_is_reported_only_when_the_target_changes(self) -> None:
        self.begin()
        self.hovers.clear()
        self.controller.motion_at(120, 120)
        self.controller.motion_at(125, 125)
        self.controller.motion_at(320, 120)
        self.controller.motion_at(50, 50)
        self.assertEqual(self.hovers, ["2-2", "3-3", None])


class DropTests(DragTestCase):
    def test_dropping_on_a_target_reports_source_and_target(self) -> None:
        self.begin("1-1", "Play", 10, 10)
        self.controller.motion_at(120, 120)
        self.controller.release_at(130, 130)
        self.assertEqual(self.drops, [("1-1", "2-2")])
        self.assertEqual(self.clicks, [])
        self.assertFalse(self.controller.dragging)
        self.assertFalse(self.controller.pending)

    def test_dropping_on_the_second_target_reports_that_target(self) -> None:
        self.begin("2-1", "Mute", 10, 10)
        self.controller.motion_at(320, 120)
        self.controller.release_at(320, 120)
        self.assertEqual(self.drops, [("2-1", "3-3")])

    def test_dropping_outside_every_target_does_nothing(self) -> None:
        self.begin()
        self.controller.motion_at(120, 120)
        self.controller.release_at(50, 50)
        self.assertEqual(self.drops, [])
        self.assertEqual(self.clicks, [])
        self.assertFalse(self.controller.dragging)

    def test_a_drop_clears_the_hover_and_removes_the_label(self) -> None:
        self.begin()
        self.controller.motion_at(120, 120)
        label = self.controller._label
        self.controller.release_at(130, 130)
        self.assertIsNone(self.hovers[-1])
        self.assertIsNone(self.controller._label)
        self.assertNotIn(label, self.root.winfo_children())


class CancelTests(DragTestCase):
    def test_cancel_during_a_drag_removes_the_label_and_the_drop(self) -> None:
        self.begin()
        self.controller.motion_at(120, 120)
        label = self.controller._label
        self.controller.cancel()
        self.assertFalse(self.controller.dragging)
        self.assertFalse(self.controller.pending)
        self.assertNotIn(label, self.root.winfo_children())
        self.controller.release_at(130, 130)
        self.assertEqual(self.drops, [])
        self.assertEqual(self.clicks, [])

    def test_cancel_before_movement_forgets_the_press(self) -> None:
        self.begin()
        self.controller.cancel()
        self.controller.release_at(10, 10)
        self.assertEqual(self.clicks, [])
        self.assertEqual(self.drops, [])

    def test_a_new_press_replaces_a_pending_one(self) -> None:
        self.begin("1-1", "Play", 10, 10)
        self.begin("1-2", "Stop", 10, 10)
        self.controller.release_at(10, 10)
        self.assertEqual(self.clicks, ["1-2"])

    def test_a_new_press_during_a_drag_ends_the_old_drag(self) -> None:
        self.begin("1-1", "Play", 10, 10)
        self.controller.motion_at(120, 120)
        label = self.controller._label
        self.begin("1-2", "Stop", 10, 10)
        self.assertFalse(self.controller.dragging)
        self.assertIsNone(self.controller._label)
        self.assertNotIn(label, self.root.winfo_children())
        self.assertIsNone(self.hovers[-1])
        self.controller.release_at(10, 10)
        self.assertEqual(self.clicks, ["1-2"])
        self.assertEqual(self.drops, [])


class StrayEventTests(DragTestCase):
    def test_motion_without_a_press_is_ignored(self) -> None:
        self.controller.motion_at(120, 120)
        self.assertEqual(self.hit_calls, [])
        self.assertEqual(self.hovers, [])
        self.assertFalse(self.controller.dragging)

    def test_release_without_a_press_is_ignored(self) -> None:
        self.controller.release_at(120, 120)
        self.assertEqual(self.hit_calls, [])
        self.assertEqual(self.drops, [])
        self.assertEqual(self.clicks, [])

    def test_a_second_release_does_not_repeat_the_click(self) -> None:
        self.begin()
        self.controller.release_at(10, 10)
        self.controller.release_at(10, 10)
        self.assertEqual(self.clicks, ["1-1"])


if __name__ == "__main__":
    unittest.main()
