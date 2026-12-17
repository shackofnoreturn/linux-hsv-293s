"""Tests for gui_session: the device session that joins the presence watch, the driver supervisor and diagnostics export."""

from __future__ import annotations

import inspect
import itertools
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mbox_streamdeck.gui.device import SWITCH_REQUEST
from mbox_streamdeck.gui.session import CAPTURE_TEXT, CLEAR_TEXT, DeviceSession


def scratch(case: unittest.TestCase) -> Path:
    temporary = tempfile.TemporaryDirectory()
    case.addCleanup(temporary.cleanup)
    return Path(temporary.name)


class FakeRoot:
    """Keeps after() timers. fire() runs the oldest pending one."""

    def __init__(self) -> None:
        self.timers, self._ids = {}, itertools.count(1)

    def after(self, ms, func):
        token = f"timer{next(self._ids)}"
        self.timers[token] = (ms, func)
        return token

    def after_cancel(self, token):
        self.timers.pop(token, None)

    def fire(self) -> None:
        _, func = self.timers.pop(next(iter(self.timers)))
        func()


class FakeProcess:
    """Stands in for subprocess.Popen; the test decides when it exits."""

    def __init__(self) -> None:
        self.returncode, self.terminated = None, False

    def poll(self):
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True


class FakePopen:
    """Records each launch. stderr_text is written to the log, the way a dying driver's output lands there."""

    def __init__(self, process: FakeProcess) -> None:
        self.process, self.stderr_text, self.calls = process, "", []

    def __call__(self, arguments, **kwargs):
        self.calls.append(list(arguments))
        if self.stderr_text:
            kwargs["stderr"].write(self.stderr_text)
        return self.process


class FakeFeed:
    def __init__(self) -> None:
        self.lines, self.statuses = [], []

    def add(self, message: str, *, level: str = "info") -> None:
        self.lines.append((message, level))

    def status(self, text: str) -> None:
        self.statuses.append(text)


class FakeDialogs:
    """Answers the confirm, picker and save prompts and records what the session asked."""

    def __init__(self) -> None:
        self.answers, self.asked, self.opened, self.saves, self.errors = [], [], [], [], []
        self.picked, self.saved = None, None

    def confirm(self, title, text, **options):
        self.asked.append((title, text, options))
        return self.answers.pop(0)

    def open_file(self, title, filetypes):
        self.opened.append((title, filetypes))
        return self.picked

    def save_file(self, title, filetypes, extension, default):
        self.saves.append((title, filetypes, extension, default))
        return self.saved

    def error(self, title, message):
        self.errors.append((title, message))


class SessionSetup(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = scratch(self)
        self.root, self.process = FakeRoot(), FakeProcess()
        self.popen, self.feed, self.dialogs = FakePopen(self.process), FakeFeed(), FakeDialogs()
        self.presence_calls, self.running_calls, self.switch_calls = [], [], []

    def build(self, *, detect=lambda: True, **options) -> None:
        self.session = DeviceSession(
            self.root, self.directory / "config.json", feed=self.feed, dialogs=self.dialogs,
            on_switch=self.switch_calls.append, on_presence=self.presence_calls.append,
            on_running=self.running_calls.append, detect=detect, driver=self.directory / "driver.py",
            popen=self.popen, **options,
        )
        self.addCleanup(self.session.shutdown, keep_running=False)  # closes any log a still-running fake driver holds

    def crash(self, code: int = 1) -> None:
        """The driver exits and its child check runs. Tests that call this never start the presence watch."""
        self.process.returncode = code
        self.root.fire()


class StartStopTests(SessionSetup):
    def test_auto_start_defaults_to_linux_only(self):
        default = inspect.signature(DeviceSession).parameters["auto_start"].default
        self.assertEqual(default, sys.platform.startswith("linux"))

    def test_auto_start_launches_once_and_only_when_enabled(self):
        self.build(auto_start=False)
        self.session.auto_start()
        self.build(auto_start=True)
        self.session.auto_start()
        self.session.auto_start()
        self.assertEqual(len(self.popen.calls), 1)

    def test_toggle_starts_then_stops_the_driver(self):
        self.build()
        self.assertTrue(self.session.toggle())
        self.assertEqual((len(self.popen.calls), self.session.running), (1, True))
        self.assertTrue(self.session.toggle())
        self.assertEqual((self.process.terminated, self.running_calls), (True, [True, True]))

    def test_clear_screens_asks_first_and_adds_initialize_when_confirmed(self):
        self.build()
        self.dialogs.answers = [True]
        self.assertTrue(self.session.toggle(clear_screens=True))
        self.assertEqual(self.dialogs.asked, [("Clear screens?", CLEAR_TEXT, {})])
        self.assertEqual(self.popen.calls[0][-1], "--initialize")

    def test_declined_clear_screens_launches_nothing_and_start_reports_false(self):
        self.build()
        self.dialogs.answers = [False]
        self.assertFalse(self.session.start(clear_screens=True))
        self.assertEqual((len(self.dialogs.asked), self.popen.calls, self.session.running, self.running_calls),
                         (1, [], False, []))

    def test_a_refused_clear_screens_start_shows_one_error_line_and_launches_nothing(self):
        self.build()
        self.session.start()
        self.assertEqual((self.session.start(clear_screens=True), len(self.popen.calls), self.dialogs.asked), (False, 1, []))
        self.assertEqual(self.feed.lines[-1], ("Clear screens did not start: stop the device first.", "error"))

    def test_a_plain_toggle_never_asks_or_adds_initialize(self):
        self.build()
        self.session.toggle()
        self.assertEqual((self.dialogs.asked, "--initialize" in self.popen.calls[0]), ([], False))

    def test_toggle_during_a_reconnect_wait_stops_and_cancels_the_retry(self):
        self.popen.stderr_text = "Vendor HID interface 00 was not found.\n"
        self.build()
        self.session.toggle()
        self.crash(1)
        self.assertTrue(self.session.running)  # a pending reconnect counts as running
        self.assertTrue(self.session.toggle())
        self.assertEqual((len(self.popen.calls), self.root.timers, self.running_calls[-1]), (1, {}, False))


class StateWiringTests(SessionSetup):
    def test_state_changes_drive_the_status_line_the_feed_and_the_running_flag(self):
        self.build()
        self.session.toggle()
        self.session.toggle()
        self.crash(0)
        self.assertEqual((self.feed.statuses, self.running_calls),
                         (["Device running", "Stopping...", "Stopped"], [True, True, False]))
        self.assertEqual(self.feed.lines, [("Device running", "info"), ("Stopped", "info")])

    def test_a_disconnect_shows_a_warning_and_keeps_the_session_running(self):
        self.popen.stderr_text = "Device disconnected\n"
        self.build()
        self.session.toggle()
        self.crash(1)
        self.assertEqual((self.feed.lines[-1], self.feed.statuses[-1], self.running_calls[-1], self.session.running),
                         (("Device disconnected; reconnecting...", "warn"), "Device disconnected; reconnecting...",
                          True, True))

    def test_retries_while_unplugged_add_one_warning_line_not_one_per_retry(self):
        self.popen.stderr_text = "Vendor HID interface 00 was not found.\n"
        self.build()
        self.session.toggle()
        self.crash(1)
        for _ in range(10):
            self.root.fire()  # the 2000 ms retry
            self.crash(1)
        self.assertEqual(self.feed.lines, [("Device running", "info"), ("Device disconnected; reconnecting...", "warn")])


class ShutdownTests(SessionSetup):
    def test_shutdown_keep_running_stops_watching_and_leaves_the_driver_alive(self):
        self.build()
        self.session.start_watching()
        self.session.toggle()
        self.session.shutdown(keep_running=True)
        self.assertEqual((self.process.terminated, self.root.timers, self.session.supervisor.process), (False, {}, None))

    def test_shutdown_without_keep_running_terminates_the_driver_silently(self):
        self.build()
        self.session.toggle()
        lines = list(self.feed.lines)
        self.session.shutdown(keep_running=False)
        self.assertEqual((self.process.terminated, self.root.timers, self.running_calls, self.feed.lines),
                         (True, {}, [True], lines))


class PresenceAndErrorTests(SessionSetup):
    def test_presence_changes_reach_the_top_bar_and_feed_but_unknown_is_silent(self):
        answers = iter([True, True, None, False])
        self.build(detect=lambda: next(answers))
        self.session.start_watching()
        self.session.check_now()
        self.session.check_now()
        self.session.check_now()
        self.assertEqual((self.presence_calls, self.feed.lines),
                         ([True, None, False], [("Deck connected", "info"), ("Deck disconnected", "info")]))

    def test_a_switch_request_from_the_driver_is_forwarded_to_on_switch(self):
        self.build()
        self.session.toggle()
        request = self.directory / SWITCH_REQUEST
        request.write_text("Focus desk\n", encoding="utf-8")
        self.root.fire()
        self.assertEqual((self.switch_calls, request.exists()), (["Focus desk"], False))

    def test_a_failed_switch_read_is_an_error_line_not_a_dialog(self):
        self.build()
        self.session.toggle()
        with patch("mbox_streamdeck.gui.device.take_switch_request", side_effect=OSError("disk gone")):
            self.root.fire()
        self.assertEqual((self.feed.lines[-1], self.dialogs.errors), (("Profile switch failed: disk gone", "error"), []))

    def test_driver_errors_go_to_the_feed_as_one_line_not_a_dialog(self):
        self.popen.stderr_text = "boom:\n  bad state\n"
        self.build()
        self.session.toggle()
        self.crash(2)
        self.assertEqual((self.feed.lines[-1], self.dialogs.errors), (("Device stopped: boom: bad state", "error"), []))


class DiagnosticsExportTests(SessionSetup):
    def setUp(self) -> None:
        super().setUp()
        self.build()
        patcher = patch("mbox_streamdeck.gui.session.write_diagnostics")  # replaces the real probe, which would touch the device
        self.write = patcher.start()
        self.addCleanup(patcher.stop)
        self.target = str(self.directory / "diag.json")

    def test_declining_the_capture_saves_without_one(self):
        self.dialogs.answers, self.dialogs.saved = [False], self.target
        self.assertTrue(self.session.export_diagnostics())
        self.assertEqual((self.dialogs.asked, self.dialogs.opened),
                         ([("Include input capture?", CAPTURE_TEXT, {"ok": "Yes", "cancel": "No"})], []))
        self.write.assert_called_once_with(Path(self.target), input_capture=None)
        self.assertEqual(self.feed.lines, [("Diagnostics saved to diag.json", "info")])

    def test_yes_opens_the_picked_capture_and_passes_it_on(self):
        capture = str(self.directory / "capture.json")
        self.dialogs.answers, self.dialogs.picked, self.dialogs.saved = [True], capture, self.target
        self.assertTrue(self.session.export_diagnostics())
        self.assertEqual((self.dialogs.opened, self.dialogs.saves),
                         ([("Input capture", [("Input capture", "*.json")])],
                          [("Save diagnostics", [("Diagnostics", "*.json")], ".json", "diagnostics.json")]))
        self.write.assert_called_once_with(Path(self.target), input_capture=Path(capture))

    def test_a_cancelled_picker_saves_without_a_capture(self):
        self.dialogs.answers, self.dialogs.saved = [True], self.target
        self.assertTrue(self.session.export_diagnostics())
        self.write.assert_called_once_with(Path(self.target), input_capture=None)

    def test_a_cancelled_save_returns_false_and_writes_nothing(self):
        self.dialogs.answers = [False]
        self.assertFalse(self.session.export_diagnostics())
        self.assertEqual((self.write.called, self.feed.lines), (False, []))

    def test_a_failing_write_shows_one_line_of_error_and_returns_false(self):
        self.dialogs.answers, self.dialogs.saved = [False], self.target
        self.write.side_effect = ValueError("bad capture\n  file")
        self.assertFalse(self.session.export_diagnostics())
        self.assertEqual((self.dialogs.errors, self.feed.lines), ([("Diagnostics failed", "bad capture file")], []))


if __name__ == "__main__":
    unittest.main()
