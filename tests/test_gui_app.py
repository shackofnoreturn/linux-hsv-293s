"""Tests for gui_app.EditorApp: the window it builds, the timers it starts, autosave, closing (the confirmations and the
driver it leaves running) and the keyboard shortcuts.

Each test builds a real Tk window with its config in a temporary directory. The device watch, the driver process, the
live bridge and the dialogs are fakes, and the timers are set so far ahead that none fires during a test. Tests drive
the app through its handlers, key chords on the window and the top bar buttons. Nothing waits on real time.
"""

from __future__ import annotations

import contextlib
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from mbox_streamdeck.gui import app as gui_app
from mbox_streamdeck.gui import device as gui_device
from mbox_streamdeck.gui.app import EditorApp
from mbox_streamdeck.gui.storage import blank_profile
from mbox_streamdeck.gui.topbar import NOT_FOUND_TEXT, STOP_TEXT, TITLE

FAR_MS = 3_600_000  # a timer this far ahead never fires during a test
CLOSE_QUESTION = ("Close editor", gui_app.CLOSE_TEXT, "Close", "Keep editing")
KEEP_QUESTION = ("Keep device running?", gui_app.KEEP_TEXT, "Keep running", "Stop device")


class FakeDialogs:
    """Answers confirmations from `answers` (a title not listed gets No) and records every call."""

    def __init__(self) -> None:
        self.answers: dict[str, bool] = {}
        self.confirms: list[tuple[str, str, str, str]] = []
        self.errors: list[tuple[str, str]] = []
        self.unexpected: list[str] = []  # titles of dialogs the editor should not have opened

    def confirm(self, title: str, message: str, ok: str = "OK", cancel: str = "Cancel") -> bool:
        self.confirms.append((title, message, ok, cancel))
        return self.answers.get(title, False)

    def error(self, title: str, message: str) -> None:
        self.errors.append((title, message))

    def ask_choice(self, title: str, message: str, choices: Any) -> None:
        self.unexpected.append(title)

    def ask_text(self, title: str, prompt: str, initial: str = "") -> None:
        self.unexpected.append(title)

    def open_file(self, title: str, filetypes: Any) -> None:
        self.unexpected.append(title)

    def save_file(self, title: str, filetypes: Any, default_extension: str, initial: str) -> None:
        self.unexpected.append(title)


class FakeBridge:
    """Stands in for the live deck runtime: counts frame reads and refuses test presses and runs."""

    def __init__(self) -> None:
        self.keys: dict[str, Any] = {}
        self.frame_reads = 0

    def set_keys(self, keys: Any) -> None:
        self.keys = dict(keys)

    def frames(self) -> dict[str, Any]:
        self.frame_reads += 1
        return {}

    def test_press(self, position: str) -> Any:
        raise AssertionError(f"unexpected test press on {position}")

    def run_now(self, position: str) -> Any:
        raise AssertionError(f"unexpected run on {position}")


class FakeDetect:
    """Reports that no deck is plugged in and counts the checks."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> bool:
        self.calls += 1
        return False


class FakeProcess:
    """A driver process that never exits on its own. terminate() only counts the calls."""

    def __init__(self) -> None:
        self.terminated = 0

    def poll(self) -> None:
        return None

    def terminate(self) -> None:
        self.terminated += 1


class FakePopen:
    """Stands in for subprocess.Popen. Records each launch and hands back a FakeProcess."""

    def __init__(self) -> None:
        self.launches: list[list[str]] = []
        self.processes: list[FakeProcess] = []

    def __call__(self, arguments: list[str], *, stdout: Any = None, stderr: Any = None) -> FakeProcess:
        process = FakeProcess()
        self.launches.append(list(arguments))
        self.processes.append(process)
        return process


def make_root() -> tk.Tk:
    try:
        return tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display: {error}") from error


def destroy_root(root: tk.Tk) -> None:
    with contextlib.suppress(tk.TclError):  # a test may already have destroyed the window
        root.destroy()


def stop_app(app: EditorApp) -> None:
    """Cancel every timer the app may still hold, so nothing fires after the test ends."""
    with contextlib.suppress(tk.TclError):
        app._cancel_timers()
    with contextlib.suppress(tk.TclError):
        app.window.deck.destroy()
    with contextlib.suppress(tk.TclError):
        app.session.watch.stop()
    with contextlib.suppress(tk.TclError):
        app.session.supervisor.close()


class AppTestCase(unittest.TestCase):
    """Builds an EditorApp on a fresh window, with a temporary config directory and every collaborator faked."""

    def setUp(self) -> None:
        super().setUp()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name) / "config.json"
        self.dialogs = FakeDialogs()
        self.bridge = FakeBridge()
        self.detect = FakeDetect()
        self.popen = FakePopen()
        self.patch(gui_app, "TICK_MS", FAR_MS)
        self.patch(gui_app, "AUTOSAVE_MS", FAR_MS)
        self.patch(gui_device, "CHILD_POLL_MS", FAR_MS)

    def patch(self, target: Any, name: str, value: Any) -> None:
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def build(self, *, auto_start: bool = False) -> EditorApp:
        self.root = make_root()
        self.addCleanup(destroy_root, self.root)
        self.app = EditorApp(
            self.root,
            self.config,
            blank_profile(),
            dark=False,
            dialogs=self.dialogs,
            bridge=self.bridge,
            session_options={"detect": self.detect, "auto_start": auto_start, "popen": self.popen, "interval_ms": FAR_MS},
        )
        self.addCleanup(stop_app, self.app)
        self.addCleanup(self.assertEqual, self.dialogs.unexpected, [])
        self.root.update()
        return self.app

    def press(self, sequence: str, widget: tk.Misc | None = None) -> None:
        """Press a key chord in the window or a widget in it. Keys reach only the focused window, so take focus first."""
        target = self.root if widget is None else widget
        target.focus_force()
        self.root.update()
        if self.root.focus_get() is not target:
            self.skipTest("this session will not give the test window the keyboard focus")
        target.event_generate(sequence)
        self.root.update()

    def failing_writes(self) -> Any:
        """Every profile write raises, as on a full or read-only disk."""
        return mock.patch.object(self.app._store, "write", side_effect=OSError("disk full"))

    def profile_path(self) -> Path:
        return self.config.parent / "profile-Default.json"

    def saved_font(self) -> str:
        return str(json.loads(self.profile_path().read_text(encoding="utf-8"))["font_size"])

    def assertDestroyed(self) -> None:
        with self.assertRaises(tk.TclError):
            self.root.winfo_exists()


class ConstantsTests(unittest.TestCase):
    def test_window_size_minimum_size_and_timer_periods_are_fixed(self) -> None:
        self.assertEqual(gui_app.WINDOW_SIZE, "1180x760")
        self.assertEqual(gui_app.MIN_SIZE, (980, 640))
        self.assertEqual(gui_app.TICK_MS, 1000)
        self.assertEqual(gui_app.AUTOSAVE_MS, 2000)

    def test_the_close_and_keep_running_dialogs_say_what_they_do(self) -> None:
        self.assertEqual(gui_app.CLOSE_TEXT,
                         "The last changes could not be saved. Close the editor and lose them?")
        self.assertEqual(gui_app.KEEP_TEXT,
                         "Key actions are running. Keep them running after the editor closes? "
                         "Choose Stop device to end them now.")


class WindowSetupTests(AppTestCase):
    def test_the_window_has_the_editor_title(self) -> None:
        self.build()
        self.assertEqual(self.root.title(), TITLE)

    def test_the_window_opens_at_the_default_size(self) -> None:
        self.build()
        self.assertEqual(self.root.geometry().split("+")[0], "1180x760")
        self.assertEqual((self.root.winfo_width(), self.root.winfo_height()), (1180, 760))

    def test_the_window_cannot_be_shrunk_below_the_minimum_size(self) -> None:
        self.build()
        self.assertEqual(self.root.minsize(), (980, 640))

    def test_the_top_bar_shows_the_default_profile_brightness_and_text_size(self) -> None:
        app = self.build()
        topbar = app.window.topbar
        self.assertEqual(topbar.profile(), "Default")
        self.assertEqual(topbar.brightness(), 100)
        self.assertEqual(topbar.font_size(), "Medium")

    def test_opening_writes_the_profile_and_leaves_it_clean(self) -> None:
        app = self.build()
        self.assertTrue(self.profile_path().is_file())
        self.assertFalse(app.profiles.document.dirty)
        self.assertEqual(str(app.window.topbar.save_button.cget("style")), "TButton")

    def test_opening_logs_the_profile_it_opened(self) -> None:
        app = self.build()
        self.assertTrue(any(line.endswith("Opened profile Default") for line in app.window.feed.lines()))


class StartTests(AppTestCase):
    def test_building_the_editor_gives_the_runtime_the_open_keys_and_reads_one_frame(self) -> None:
        app = self.build()
        self.assertEqual(self.bridge.keys, app.profiles.document.keys())
        self.assertEqual(self.bridge.frame_reads, 1)

    def test_start_checks_for_the_deck_and_reports_it_missing(self) -> None:
        app = self.build()
        app.start()
        self.assertEqual(self.detect.calls, 1)
        self.assertEqual(app.window.topbar.pill.text(), NOT_FOUND_TEXT)
        self.assertTrue(any(line.endswith("Deck disconnected") for line in app.window.feed.lines()))

    def test_start_takes_one_frame_read_straight_away_and_schedules_the_next(self) -> None:
        app = self.build()
        app.start()
        self.assertEqual(self.bridge.frame_reads, 2)
        self.assertIsNotNone(app._tick_id)

    def test_starting_again_does_nothing(self) -> None:
        app = self.build()
        app.start()
        app.start()
        self.assertEqual(self.detect.calls, 1)
        self.assertEqual(self.bridge.frame_reads, 2)

    def test_start_does_not_launch_the_driver_when_auto_start_is_off(self) -> None:
        app = self.build()
        app.start()
        self.assertEqual(self.popen.launches, [])
        self.assertFalse(app.session.running)

    def test_start_launches_the_driver_once_on_the_config_when_auto_start_is_on(self) -> None:
        app = self.build(auto_start=True)
        app.start()
        self.assertEqual(len(self.popen.launches), 1)
        self.assertEqual(self.popen.launches[0][-2:], ["run", str(self.config)])
        self.assertTrue(app.session.running)
        self.assertEqual(app.window.topbar.pill.menu.entrycget(0, "label"), STOP_TEXT)


class AutosaveTests(AppTestCase):
    def test_an_edit_schedules_an_autosave(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        self.assertIsNotNone(app._autosave_id)

    def test_a_second_edit_restarts_the_wait_instead_of_stacking_timers(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        first = app._autosave_id
        with mock.patch.object(self.root, "after_cancel", wraps=self.root.after_cancel) as cancel:
            app.editing.set_font_size("Small")
        cancel.assert_called_once_with(first)
        self.assertNotEqual(app._autosave_id, first)

    def test_autosave_writes_the_pending_edit_and_clears_the_dirty_mark(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        app._autosave()
        self.assertEqual(self.saved_font(), "Big")
        self.assertFalse(app.profiles.document.dirty)
        self.assertEqual(str(app.window.topbar.save_button.cget("style")), "TButton")
        self.assertIsNone(app._autosave_id)

    def test_autosave_writes_nothing_when_nothing_is_pending(self) -> None:
        app = self.build()
        with mock.patch.object(app._store, "write", wraps=app._store.write) as write:
            app._autosave()
        write.assert_not_called()

    def test_a_failed_autosave_keeps_the_edit_pending_and_stays_quiet(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        with self.failing_writes():
            app._autosave()
        self.assertTrue(app.profiles.document.dirty)
        self.assertEqual(str(app.window.topbar.save_button.cget("style")), "Accent.TButton")
        self.assertEqual(self.saved_font(), "Medium")
        self.assertEqual(self.dialogs.errors, [])
        self.assertTrue(any(line.endswith("Could not save profile: disk full") for line in app.window.feed.lines()))


class CloseTests(AppTestCase):
    def test_closing_a_saved_editor_destroys_it_without_asking(self) -> None:
        app = self.build()
        app.close()
        self.assertEqual(self.dialogs.confirms, [])
        self.assertDestroyed()

    def test_the_window_close_button_runs_the_same_close(self) -> None:
        self.build()
        self.root.tk.call(self.root.protocol("WM_DELETE_WINDOW"))
        self.assertDestroyed()

    def test_closing_cancels_the_tick_and_the_autosave_timers(self) -> None:
        app = self.build()
        app.start()
        app.editing.set_font_size("Big")
        tick, autosave = app._tick_id, app._autosave_id
        with mock.patch.object(self.root, "after_cancel", wraps=self.root.after_cancel) as cancel:
            app.close()
        self.assertIn(mock.call(tick), cancel.call_args_list)
        self.assertIn(mock.call(autosave), cancel.call_args_list)

    def test_closing_twice_destroys_the_editor_once(self) -> None:
        app = self.build()
        with mock.patch.object(self.root, "destroy", wraps=self.root.destroy) as destroy:
            app.close()
            app.close()
        self.assertEqual(destroy.call_count, 1)

    def test_declining_to_lose_unsaved_changes_keeps_the_editor_open(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        self.dialogs.answers["Close editor"] = False
        with self.failing_writes():
            app.close()
        self.assertEqual(self.dialogs.confirms, [CLOSE_QUESTION])
        self.assertEqual(self.dialogs.errors, [])
        self.assertEqual(self.root.winfo_exists(), 1)
        self.assertFalse(app._closing)
        self.assertIsNotNone(app._autosave_id)

    def test_confirming_the_lost_changes_closes_the_editor(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        self.dialogs.answers["Close editor"] = True
        with self.failing_writes():
            app.close()
        self.assertEqual(self.dialogs.confirms, [CLOSE_QUESTION])
        self.assertEqual(self.dialogs.errors, [])
        self.assertDestroyed()

    def test_stopping_the_device_on_close_terminates_the_driver(self) -> None:
        app = self.build()
        self.assertTrue(app.session.start())
        self.dialogs.answers[KEEP_QUESTION[0]] = False
        app.close()
        self.assertEqual(self.dialogs.confirms, [KEEP_QUESTION])
        self.assertEqual(self.popen.processes[0].terminated, 1)
        self.assertDestroyed()

    def test_keeping_the_device_running_leaves_the_driver_alone(self) -> None:
        app = self.build()
        self.assertTrue(app.session.start())
        self.dialogs.answers[KEEP_QUESTION[0]] = True
        app.close()
        self.assertEqual(self.dialogs.confirms, [KEEP_QUESTION])
        self.assertEqual(self.popen.processes[0].terminated, 0)
        self.assertIsNone(app.session.supervisor.process)
        self.assertDestroyed()

    def test_declining_to_close_leaves_a_running_device_alone(self) -> None:
        app = self.build()
        self.assertTrue(app.session.start())
        app.editing.set_font_size("Big")
        self.dialogs.answers["Close editor"] = False
        with self.failing_writes():
            app.close()
        self.assertEqual(self.dialogs.confirms, [CLOSE_QUESTION])
        self.assertTrue(app.session.running)
        self.assertEqual(self.popen.processes[0].terminated, 0)
        self.assertEqual(self.root.winfo_exists(), 1)

    def test_unsaved_changes_and_a_running_device_ask_both_questions_in_order(self) -> None:
        app = self.build()
        self.assertTrue(app.session.start())
        app.editing.set_font_size("Big")
        self.dialogs.answers["Close editor"] = True
        self.dialogs.answers[KEEP_QUESTION[0]] = False
        with self.failing_writes():
            app.close()
        self.assertEqual(self.dialogs.confirms, [CLOSE_QUESTION, KEEP_QUESTION])
        self.assertEqual(self.popen.processes[0].terminated, 1)
        self.assertDestroyed()


class ShortcutTests(AppTestCase):
    def test_ctrl_z_undoes_the_last_edit_and_logs_it(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        self.press("<Control-z>")
        self.assertEqual(app.window.topbar.font_size(), "Medium")
        self.assertTrue(any(line.endswith("Undid: Text size") for line in app.window.feed.lines()))

    def test_ctrl_y_redoes_the_undone_edit_and_logs_it(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        self.press("<Control-z>")
        self.press("<Control-y>")
        self.assertEqual(app.window.topbar.font_size(), "Big")
        self.assertTrue(any(line.endswith("Redid: Text size") for line in app.window.feed.lines()))

    def test_ctrl_shift_z_also_redoes(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        self.press("<Control-z>")
        self.press("<Control-Shift-Z>")
        self.assertEqual(app.window.topbar.font_size(), "Big")

    def test_undo_with_nothing_to_undo_changes_nothing(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        self.press("<Control-z>")  # the edit is undone, which proves the key arrived
        self.press("<Control-z>")  # nothing is left to undo
        self.assertEqual(app.window.topbar.font_size(), "Medium")
        self.assertEqual(sum("Undid" in line for line in app.window.feed.lines()), 1)

    def test_ctrl_z_and_ctrl_y_belong_to_a_text_field_being_typed_in(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        entry = app.window.panel._entry
        seen: list[tk.Misc] = []
        for sequence in ("<Control-z>", "<Control-y>"):
            entry.bind(sequence, lambda event: seen.append(event.widget))
        self.press("<Control-z>", entry)
        self.press("<Control-y>", entry)
        self.assertEqual(seen, [entry, entry])
        self.assertEqual(app.window.topbar.font_size(), "Big")

    def test_ctrl_s_saves_the_pending_edit_and_logs_it(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        self.press("<Control-s>")
        self.assertEqual(self.saved_font(), "Big")
        self.assertFalse(app.profiles.document.dirty)
        self.assertTrue(any(line.endswith("Saved profile Default") for line in app.window.feed.lines()))

    def test_ctrl_s_with_nothing_pending_writes_nothing(self) -> None:
        app = self.build()
        app.editing.set_font_size("Big")
        self.press("<Control-s>")  # the pending edit is written, which proves the key arrived
        with mock.patch.object(app._store, "write", wraps=app._store.write) as write:
            self.press("<Control-s>")
        write.assert_not_called()

    def test_ctrl_f_moves_the_keyboard_to_the_search_box(self) -> None:
        app = self.build()
        self.press("<Control-f>")
        self.assertIs(self.root.focus_get(), app.window.panel._entry)


if __name__ == "__main__":
    unittest.main()
