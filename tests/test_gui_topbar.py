"""Tests for gui_topbar: brightness snapping, the device status pill, and the top bar's buttons, profile menu and sliders."""

from __future__ import annotations

import tkinter as tk
import unittest
from tkinter import ttk
from typing import Any

from mbox_streamdeck.gui.storage import FONT_SIZES
from mbox_streamdeck.gui.theme import apply_theme, make_fonts, palette
from mbox_streamdeck.gui.topbar import (
    BRIGHTNESS_STEP,
    CONNECTED_TEXT,
    NOT_FOUND_TEXT,
    START_TEXT,
    STOP_TEXT,
    TITLE,
    UNKNOWN_TEXT,
    DevicePill,
    TopBar,
    TopBarActions,
    snap_brightness,
)


def make_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display: {error}") from error
    root.withdraw()
    return root


class Recorder:
    """Fake callbacks for TopBarActions. Every call is appended to calls as (name, args)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def actions(self) -> TopBarActions:
        names = (
            "select_profile", "new_profile", "duplicate_profile", "rename_profile", "delete_profile",
            "import_profile", "export_profile", "undo", "redo", "save", "brightness", "font_size",
            "toggle_device", "check_device", "export_diagnostics",
        )
        kwargs = {name: self._recording(name) for name in names}
        return TopBarActions(**kwargs)

    def _recording(self, name: str):
        def record(*args: Any) -> None:
            self.calls.append((name, args))
        return record

    def names(self) -> list[str]:
        return [name for name, _ in self.calls]


class TopBarTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = make_root()
        self.addCleanup(self.root.destroy)
        self.recorder = Recorder()

    def theme(self, dark: bool) -> dict[str, str]:
        return apply_theme(self.root, dark, make_fonts(self.root))

    def build(self, *, dark: bool = True) -> TopBar:
        bar = TopBar(self.root, palette=self.theme(dark), actions=self.recorder.actions())
        bar.pack()
        self.addCleanup(bar.destroy)
        return bar


def find_widgets(widget: tk.Misc, cls: type) -> list[Any]:
    found: list[Any] = []
    for child in widget.winfo_children():
        if isinstance(child, cls):
            found.append(child)
        found.extend(find_widgets(child, cls))
    return found


class SnapBrightnessTests(unittest.TestCase):
    def test_step_constant_is_five(self) -> None:
        self.assertEqual(BRIGHTNESS_STEP, 5)

    def test_exact_multiples_of_five_are_unchanged(self) -> None:
        for value in range(0, 101, 5):
            with self.subTest(value=value):
                self.assertEqual(snap_brightness(value), value)

    def test_values_just_either_side_of_a_step_snap_to_that_step(self) -> None:
        self.assertEqual(snap_brightness(47), 45)
        self.assertEqual(snap_brightness(48), 50)
        self.assertEqual(snap_brightness(52), 50)
        self.assertEqual(snap_brightness(53), 55)

    def test_halfway_values_round_to_even_multiples_as_python_round_does(self) -> None:
        # snap_brightness uses round(value / 5), which is banker's rounding at exact halves.
        self.assertEqual(snap_brightness(2.5), 0)
        self.assertEqual(snap_brightness(7.5), 10)
        self.assertEqual(snap_brightness(12.5), 10)
        self.assertEqual(snap_brightness(17.5), 20)

    def test_values_below_zero_are_clamped_to_zero(self) -> None:
        self.assertEqual(snap_brightness(-1), 0)
        self.assertEqual(snap_brightness(-400), 0)
        self.assertEqual(snap_brightness(-2.4), 0)

    def test_values_above_one_hundred_are_clamped_to_one_hundred(self) -> None:
        self.assertEqual(snap_brightness(101), 100)
        self.assertEqual(snap_brightness(999), 100)
        self.assertEqual(snap_brightness(100.4), 100)

    def test_string_input_is_accepted_as_the_slider_sends_it(self) -> None:
        self.assertEqual(snap_brightness("62.4"), 60)
        self.assertEqual(snap_brightness("63"), 65)
        self.assertEqual(snap_brightness("-3"), 0)
        self.assertEqual(snap_brightness("100"), 100)

    def test_result_is_always_an_int(self) -> None:
        self.assertIsInstance(snap_brightness(33.3), int)
        self.assertIsInstance(snap_brightness("12"), int)


class TitleTests(unittest.TestCase):
    def test_title_text_is_the_editor_name(self) -> None:
        self.assertEqual(TITLE, "M Box Configuration")


def menu_index(menu: tk.Menu, label: str) -> int:
    for index in range(int(menu.index("end")) + 1):
        if menu.type(index) != "separator" and menu.entrycget(index, "label") == label:
            return index
    raise AssertionError(f"no menu entry labelled {label!r}")


class DevicePillTests(TopBarTestCase):
    def pill(self, *, dark: bool = True) -> DevicePill:
        pill = DevicePill(self.root, palette=self.theme(dark), actions=self.recorder.actions())
        pill.pack()
        self.addCleanup(pill.destroy)
        return pill

    def test_starts_unknown_with_a_muted_dot(self) -> None:
        pill = self.pill()
        self.assertEqual(pill.text(), UNKNOWN_TEXT)
        self.assertEqual(pill.dot_color(), palette(True)["muted"])

    def test_connected_state_uses_the_ok_colour_of_its_theme(self) -> None:
        for dark in (True, False):
            with self.subTest(dark=dark):
                pill = self.pill(dark=dark)
                pill.set_present(True)
                self.assertEqual(pill.text(), CONNECTED_TEXT)
                self.assertEqual(pill.dot_color(), palette(dark)["ok"])

    def test_not_found_state_uses_the_muted_colour_of_its_theme(self) -> None:
        for dark in (True, False):
            with self.subTest(dark=dark):
                pill = self.pill(dark=dark)
                pill.set_present(False)
                self.assertEqual(pill.text(), NOT_FOUND_TEXT)
                self.assertEqual(pill.dot_color(), palette(dark)["muted"])

    def test_a_check_that_cannot_run_returns_to_the_unknown_state(self) -> None:
        pill = self.pill(dark=False)
        pill.set_present(True)
        pill.set_present(None)
        self.assertEqual(pill.text(), UNKNOWN_TEXT)
        self.assertEqual(pill.dot_color(), palette(False)["muted"])

    def test_first_menu_entry_reads_start_or_stop(self) -> None:
        pill = self.pill()
        self.assertEqual(pill.menu.entrycget(0, "label"), START_TEXT)
        pill.set_running(True)
        self.assertEqual(pill.menu.entrycget(0, "label"), STOP_TEXT)
        pill.set_running(False)
        self.assertEqual(pill.menu.entrycget(0, "label"), START_TEXT)

    def test_start_and_stop_entries_both_call_toggle_device(self) -> None:
        pill = self.pill()
        pill.menu.invoke(menu_index(pill.menu, START_TEXT))
        pill.set_running(True)
        pill.menu.invoke(menu_index(pill.menu, STOP_TEXT))
        self.assertEqual(self.recorder.names(), ["toggle_device", "toggle_device"])

    def test_check_and_export_entries_call_their_actions(self) -> None:
        pill = self.pill()
        for label, action in (("Check now", "check_device"), ("Export diagnostics...", "export_diagnostics")):
            with self.subTest(label=label):
                self.recorder.calls.clear()
                pill.menu.invoke(menu_index(pill.menu, label))
                self.assertEqual(self.recorder.names(), [action])

    def test_clear_screens_checkbox_starts_off_and_toggles_without_an_action(self) -> None:
        pill = self.pill()
        index = menu_index(pill.menu, "Clear screens before starting")
        self.assertIs(pill.clear_var.get(), False)
        pill.menu.invoke(index)
        self.assertIs(pill.clear_var.get(), True)
        pill.menu.invoke(index)
        self.assertIs(pill.clear_var.get(), False)
        self.assertEqual(self.recorder.calls, [])

    def test_menubutton_opens_the_pill_menu(self) -> None:
        pill = self.pill()
        buttons = find_widgets(pill, ttk.Menubutton)
        self.assertEqual(len(buttons), 1)
        self.assertEqual(str(buttons[0].cget("menu")), str(pill.menu))


class TopBarButtonTests(TopBarTestCase):
    def test_title_label_shows_the_editor_name_and_the_pill_starts_unknown(self) -> None:
        bar = self.build()
        texts = [str(label.cget("text")) for label in find_widgets(bar, ttk.Label)]
        self.assertIn(TITLE, texts)
        self.assertEqual(bar.pill.text(), UNKNOWN_TEXT)
        self.assertFalse(bar.clear_screens())

    def test_save_button_calls_save(self) -> None:
        bar = self.build()
        bar.save_button.invoke()
        self.assertEqual(self.recorder.names(), ["save"])

    def test_undo_and_redo_start_disabled_and_ignore_presses(self) -> None:
        bar = self.build()
        self.assertTrue(bar.undo_button.instate(["disabled"]))
        self.assertTrue(bar.redo_button.instate(["disabled"]))
        bar.undo_button.invoke()
        bar.redo_button.invoke()
        self.assertEqual(self.recorder.names(), [])

    def test_undo_and_redo_call_their_actions_once_enabled(self) -> None:
        bar = self.build()
        bar.set_history(can_undo=True, can_redo=True)
        self.assertFalse(bar.undo_button.instate(["disabled"]))
        self.assertFalse(bar.redo_button.instate(["disabled"]))
        bar.undo_button.invoke()
        bar.redo_button.invoke()
        self.assertEqual(self.recorder.names(), ["undo", "redo"])

    def test_set_history_disables_each_button_independently(self) -> None:
        bar = self.build()
        bar.set_history(can_undo=True, can_redo=False)
        self.assertFalse(bar.undo_button.instate(["disabled"]))
        self.assertTrue(bar.redo_button.instate(["disabled"]))

    def test_save_button_is_accented_only_while_dirty(self) -> None:
        bar = self.build()
        self.assertEqual(str(bar.save_button.cget("style")), "TButton")
        bar.set_dirty(True)
        self.assertEqual(str(bar.save_button.cget("style")), "Accent.TButton")
        bar.set_dirty(False)
        self.assertEqual(str(bar.save_button.cget("style")), "TButton")
        self.assertEqual(self.recorder.calls, [])

    def test_manage_menubutton_opens_the_profile_menu(self) -> None:
        bar = self.build()
        manage = [mb for mb in find_widgets(bar, ttk.Menubutton) if str(mb.cget("text")) == "Manage"]
        self.assertEqual(len(manage), 1)
        self.assertEqual(str(manage[0].cget("menu")), str(bar.profile_menu))

    def test_profile_menu_entries_call_their_profile_actions(self) -> None:
        bar = self.build()
        expected = (
            ("New profile...", "new_profile"),
            ("Duplicate profile...", "duplicate_profile"),
            ("Rename profile...", "rename_profile"),
            ("Delete profile...", "delete_profile"),
            ("Import profile...", "import_profile"),
            ("Export profile...", "export_profile"),
        )
        for label, action in expected:
            with self.subTest(label=label):
                self.recorder.calls.clear()
                bar.profile_menu.invoke(menu_index(bar.profile_menu, label))
                self.assertEqual(self.recorder.names(), [action])


class ProfilePickerTests(TopBarTestCase):
    def test_picker_lists_the_names_it_is_given_and_shows_the_active_one(self) -> None:
        bar = self.build()
        bar.set_profiles(["Default", "Focus desk", "Media console"], "Focus desk")
        self.assertEqual(bar.profile_names(), ("Default", "Focus desk", "Media console"))
        self.assertEqual(bar.profile(), "Focus desk")
        self.assertEqual(str(bar.profile_box.cget("state")), "readonly")

    def test_setting_profiles_does_not_call_select_profile(self) -> None:
        bar = self.build()
        bar.set_profiles(["Default", "Focus desk"], "Default")
        self.assertEqual(self.recorder.calls, [])

    def test_choosing_a_name_calls_select_profile_with_that_name(self) -> None:
        bar = self.build()
        bar.set_profiles(["Default", "Focus desk"], "Default")
        bar.profile_box.set("Focus desk")
        bar.profile_box.event_generate("<<ComboboxSelected>>")
        self.assertEqual(self.recorder.calls, [("select_profile", ("Focus desk",))])


class TextSizeTests(TopBarTestCase):
    def size_buttons(self, bar: TopBar) -> dict[str, ttk.Button]:
        found = {str(button.cget("text")): button for button in find_widgets(bar, ttk.Button)}
        return {size: found[size] for size in FONT_SIZES}

    def test_medium_is_active_at_start(self) -> None:
        bar = self.build()
        buttons = self.size_buttons(bar)
        self.assertEqual(bar.font_size(), "Medium")
        self.assertEqual(str(buttons["Medium"].cget("style")), "Accent.TButton")
        self.assertEqual(str(buttons["Small"].cget("style")), "TButton")

    def test_choosing_a_size_calls_font_size_and_moves_the_accent(self) -> None:
        bar = self.build()
        buttons = self.size_buttons(bar)
        buttons["Big"].invoke()
        self.assertEqual(self.recorder.calls, [("font_size", ("Big",))])
        self.assertEqual(bar.font_size(), "Big")
        self.assertEqual(str(buttons["Big"].cget("style")), "Accent.TButton")
        self.assertEqual(str(buttons["Medium"].cget("style")), "TButton")

    def test_programmatic_size_change_does_not_call_font_size(self) -> None:
        bar = self.build()
        bar.set_font_size("Small")
        self.assertEqual(bar.font_size(), "Small")
        self.assertEqual(self.recorder.calls, [])


def move_slider(bar: TopBar, value: float) -> None:
    """Drive the brightness slider the way a mouse drag does: call the scale's registered -command with the new value."""
    bar.tk.call(str(bar.brightness_scale.cget("command")), value)


def press_key(root: tk.Tk, widget: tk.Misc, key: str) -> None:
    """Keys reach only a mapped window that holds focus. Map the root for one key press, then withdraw it again."""
    root.deiconify()
    root.update()
    widget.focus_force()
    root.update()
    if str(root.focus_get()) != str(widget):
        raise unittest.SkipTest("the window could not take keyboard focus in this session")
    widget.event_generate(key)
    root.withdraw()
    root.update()


class BrightnessTests(TopBarTestCase):
    def test_dragging_reports_the_snapped_value_to_the_brightness_action(self) -> None:
        bar = self.build()
        move_slider(bar, 63)
        self.assertEqual(self.recorder.calls, [("brightness", (65,))])
        self.assertEqual(bar.brightness(), 65)
        self.assertEqual(bar.brightness_label.cget("text"), "65%")
        self.assertEqual(float(bar.brightness_scale.get()), 65.0)

    def test_drag_between_steps_snaps_down_and_reports_once(self) -> None:
        bar = self.build()
        move_slider(bar, 62.4)
        self.assertEqual(self.recorder.calls, [("brightness", (60,))])

    def test_drag_that_snaps_back_to_the_current_value_reports_nothing(self) -> None:
        bar = self.build()
        move_slider(bar, 98)
        self.assertEqual(self.recorder.calls, [])
        self.assertEqual(bar.brightness(), 100)

    def test_drag_past_either_end_is_clamped_and_reported(self) -> None:
        bar = self.build()
        bar.set_brightness(40)
        move_slider(bar, -20)
        self.assertEqual(self.recorder.calls, [("brightness", (0,))])
        move_slider(bar, 140)
        self.assertEqual(self.recorder.calls, [("brightness", (0,)), ("brightness", (100,))])

    def test_programmatic_brightness_updates_the_label_but_not_the_action(self) -> None:
        bar = self.build()
        bar.set_brightness(43)
        self.assertEqual(bar.brightness(), 45)
        self.assertEqual(bar.brightness_label.cget("text"), "45%")
        self.assertEqual(self.recorder.calls, [])

    def test_arrow_keys_move_one_step_and_report_each_change(self) -> None:
        bar = self.build()
        bar.set_brightness(50)
        press_key(self.root, bar.brightness_scale, "<Left>")
        self.assertEqual(self.recorder.calls, [("brightness", (45,))])
        self.assertEqual(float(bar.brightness_scale.get()), 45.0)
        press_key(self.root, bar.brightness_scale, "<Right>")
        self.assertEqual(self.recorder.calls, [("brightness", (45,)), ("brightness", (50,))])
        self.assertEqual(float(bar.brightness_scale.get()), 50.0)

    def test_arrow_keys_stop_at_the_ends_without_reporting(self) -> None:
        bar = self.build()
        bar.set_brightness(0)
        press_key(self.root, bar.brightness_scale, "<Left>")
        self.assertEqual(self.recorder.calls, [])
        bar.set_brightness(100)
        press_key(self.root, bar.brightness_scale, "<Right>")
        self.assertEqual(self.recorder.calls, [])
        self.assertEqual(bar.brightness(), 100)


class PaletteAndDefaultsTests(TopBarTestCase):
    def test_bar_builds_in_both_palettes_and_uses_their_colours(self) -> None:
        for dark in (True, False):
            with self.subTest(dark=dark):
                bar = self.build(dark=dark)
                colors = palette(dark)
                self.assertEqual(str(bar.pill.cget("background")), colors["pill"])
                self.assertEqual(bar.pill.dot_color(), colors["muted"])
                bar.set_device(True)
                self.assertEqual(bar.pill.dot_color(), colors["ok"])
                bar.set_device(False)
                self.assertEqual(bar.pill.dot_color(), colors["muted"])
                self.assertEqual(ttk.Style(self.root).lookup("Title.TLabel", "foreground"), colors["text"])

    def test_bar_without_actions_builds_and_its_buttons_do_nothing(self) -> None:
        bar = TopBar(self.root, palette=palette(True))
        bar.pack()
        self.addCleanup(bar.destroy)
        bar.save_button.invoke()
        bar.profile_menu.invoke(menu_index(bar.profile_menu, "Export profile..."))
        move_slider(bar, 50)
        self.assertEqual(bar.brightness(), 50)


if __name__ == "__main__":
    unittest.main()
