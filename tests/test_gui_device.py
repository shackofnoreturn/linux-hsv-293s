"""Tests for gui_device: deck detection, the presence watch, the driver child process, switch requests and diagnostics."""

from __future__ import annotations

import inspect
import itertools
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mbox_streamdeck.gui import device as gui_device
from mbox_streamdeck.gui.device import (
    CHILD_POLL_MS, DISCONNECT_REASONS, PERMISSION_HINT, POLL_INTERVAL_MS, PRODUCT_ID, RECONNECT_MS, RECONNECTING,
    RUNNING, STOPPED, STOPPING, SWITCH_REQUEST, VENDOR_ID, DeviceWatch, DriverSupervisor, detect_deck, diagnostics,
    take_switch_request, write_diagnostics,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def scratch(case: unittest.TestCase) -> Path:
    temporary = tempfile.TemporaryDirectory()
    case.addCleanup(temporary.cleanup)
    return Path(temporary.name)


class FakeRoot:
    """Stands in for a Tk root: keeps after() timers so a test can fire them by hand."""

    def __init__(self) -> None:
        self.timers, self.cancelled, self._ids = {}, [], itertools.count(1)

    def after(self, ms, func):
        token = f"timer{next(self._ids)}"
        self.timers[token] = (ms, func)
        return token

    def after_cancel(self, token):
        self.cancelled.append(token)
        self.timers.pop(token, None)

    def pending_ms(self) -> list[int]:
        return [ms for ms, _ in self.timers.values()]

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
    """Records argv and kwargs, and can write stderr like a dying driver."""

    def __init__(self, process: FakeProcess, stderr_text: str = "") -> None:
        self.process, self.stderr_text, self.error, self.calls = process, stderr_text, None, []

    def __call__(self, arguments, **kwargs):
        self.calls.append((list(arguments), kwargs))
        if self.error is not None:
            raise self.error
        if self.stderr_text:
            kwargs["stderr"].write(self.stderr_text)
        return self.process


class Events:
    """What the supervisor reported, and the answer to the initialize confirmation."""

    def __init__(self, answer: bool = True) -> None:
        self.states, self.errors, self.messages, self.switches = [], [], [], []
        self.answer, self.asked = answer, 0

    def confirm(self) -> bool:
        self.asked += 1
        return self.answer


def make_supervisor(root, config, popen, events, driver=None) -> DriverSupervisor:
    return DriverSupervisor(
        root, config,
        on_state=lambda state, text: events.states.append((state, text)),
        on_error=lambda title, message: events.errors.append((title, message)),
        on_message=events.messages.append, confirm_initialize=events.confirm,
        on_switch=events.switches.append, driver=driver, popen=popen,
    )


class DeviceIdentityTests(unittest.TestCase):
    def test_usb_ids_timings_and_disconnect_reasons(self):
        self.assertEqual((VENDOR_ID, PRODUCT_ID), (0x6603, 0x1014))
        self.assertEqual((POLL_INTERVAL_MS, CHILD_POLL_MS, RECONNECT_MS), (3000, 500, 2000))
        self.assertEqual(DISCONNECT_REASONS, ("was not found", "no such device", "device disconnected"))

    def test_usb_ids_match_the_values_written_in_driver_py(self):
        source = (REPO_ROOT / "mbox_streamdeck" / "device" / "driver.py").read_text(encoding="utf-8")  # read as text, never imported
        found = re.findall(r"^(?:VENDOR|PRODUCT)_ID = (0x[0-9a-fA-F]+)", source, re.MULTILINE)
        self.assertEqual([int(value, 16) for value in found], [VENDOR_ID, PRODUCT_ID])


class DetectDeckTests(unittest.TestCase):
    def test_true_when_the_device_is_found_with_the_driver_ids(self):
        with patch("mbox_streamdeck.gui.device.discover_device", return_value={"bus_path": "1-2"}) as found:
            self.assertIs(detect_deck(), True)
        found.assert_called_once_with(VENDOR_ID, PRODUCT_ID)

    def test_false_when_nothing_is_found(self):
        with patch("mbox_streamdeck.gui.device.discover_device", return_value=None):
            self.assertIs(detect_deck(), False)

    def test_none_when_the_check_itself_fails(self):
        with patch("mbox_streamdeck.gui.device.discover_device", side_effect=OSError("no sysfs")):
            self.assertIsNone(detect_deck())


class DeviceWatchTests(unittest.TestCase):
    def make_watch(self, root, answers, interval_ms=1234):
        values, seen = iter(answers), []

        def detect():
            answer = next(values)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        return DeviceWatch(root, on_change=seen.append, detect=detect, interval_ms=interval_ms), seen

    def test_first_check_reports_and_schedules_the_next_one(self):
        root = FakeRoot()
        watch, seen = self.make_watch(root, [True])
        watch.start()
        self.assertEqual((seen, watch.present, root.pending_ms()), ([True], True, [1234]))

    def test_reports_only_changes_and_a_failing_probe_as_unknown(self):
        root = FakeRoot()
        watch, seen = self.make_watch(root, [True, True, False, RuntimeError("probe broke"), None])
        watch.start()
        for _ in range(4):
            root.fire()
        self.assertEqual((seen, watch.present), ([True, False, None], None))

    def test_stop_cancels_the_pending_check(self):
        root = FakeRoot()
        watch, seen = self.make_watch(root, [True])
        watch.start()
        token = next(iter(root.timers))
        watch.stop()
        self.assertEqual((root.cancelled, root.timers, seen), ([token], {}, [True]))

    def test_default_detector_and_interval_are_the_app_settings(self):
        parameters = inspect.signature(DeviceWatch).parameters
        self.assertEqual((parameters["detect"].default, parameters["interval_ms"].default), (detect_deck, POLL_INTERVAL_MS))


class TakeSwitchRequestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = scratch(self)
        self.request = self.directory / SWITCH_REQUEST

    def test_returns_the_stripped_target_and_removes_the_file(self):
        self.request.write_text("  Focus desk \n", encoding="utf-8")
        self.assertEqual(take_switch_request(self.directory), "Focus desk")
        self.assertFalse(self.request.exists())

    def test_blank_and_missing_requests_return_none(self):
        self.request.write_text("   \n", encoding="utf-8")
        self.assertIsNone(take_switch_request(self.directory))
        self.assertFalse(self.request.exists())
        self.assertIsNone(take_switch_request(self.directory))

    def test_file_name_is_the_one_driver_py_writes(self):
        source = (REPO_ROOT / "mbox_streamdeck" / "device" / "driver.py").read_text(encoding="utf-8")
        self.assertEqual(SWITCH_REQUEST, "profile-switch-request")
        self.assertIn('"profile-switch-request"', source)


class SupervisorSetup:
    """Shared fixture: a fake root and popen, and a driver path that is never read."""

    def setUp(self) -> None:
        self.directory = scratch(self)
        self.config = self.directory / "config.json"
        self.build()

    def build(self, stderr_text: str = "") -> None:
        self.root, self.process = FakeRoot(), FakeProcess()
        self.popen, self.events = FakePopen(self.process, stderr_text), Events()
        self.supervisor = make_supervisor(self.root, self.config, self.popen, self.events, self.directory / "driver.py")
        self.addCleanup(self.supervisor.close)  # closes the log a still-running fake driver keeps open

    def args(self, *extra: str) -> list[str]:
        return [sys.executable, str(self.directory / "driver.py"), "run", str(self.config), *extra]

    def crash(self, code: int = 1) -> None:
        """The driver exits and the supervisor's child check runs once."""
        self.process.returncode = code
        self.root.fire()


class LaunchTests(SupervisorSetup, unittest.TestCase):
    def test_launch_runs_the_driver_with_the_config_path_and_hides_stdout(self):
        self.assertTrue(self.supervisor.start())
        arguments, keywords = self.popen.calls[0]
        self.assertEqual((arguments, keywords["stdout"]), (self.args(), subprocess.DEVNULL))
        self.assertEqual((self.events.states, self.root.pending_ms()), ([(RUNNING, "Device running")], [CHILD_POLL_MS]))

    def test_default_driver_is_the_root_driver_launcher(self):
        other = make_supervisor(self.root, self.config, self.popen, self.events)
        self.addCleanup(other.close)
        other.start()
        self.assertEqual(self.popen.calls[0][0][1], str(REPO_ROOT / "driver.py"))

    def test_initialize_is_added_only_after_the_user_confirms(self):
        self.assertTrue(self.supervisor.start(initialize=True))
        self.assertEqual((self.events.asked, self.popen.calls[0][0]), (1, self.args("--initialize")))

    def test_declined_initialize_launches_nothing_and_a_plain_start_never_asks(self):
        self.events.answer = False
        self.assertFalse(self.supervisor.start(initialize=True))
        self.assertEqual((self.events.asked, self.popen.calls, self.events.states, self.root.timers), (1, [], [], {}))
        self.assertTrue(self.supervisor.start())
        self.assertEqual((self.events.asked, self.popen.calls[0][0]), (1, self.args()))

    def test_reconnect_start_never_adds_initialize_or_asks_again(self):
        self.supervisor.start(initialize=True, reconnect=True)
        self.assertEqual((self.events.asked, self.popen.calls[0][0]), (0, self.args()))

    def test_start_while_running_launches_nothing_and_returns_false(self):
        self.supervisor.start()
        self.assertEqual((self.supervisor.start(), len(self.popen.calls)), (False, 1))

    def test_launch_failure_is_reported_and_nothing_is_left_running(self):
        self.popen.error = OSError("exec failed")
        self.assertFalse(self.supervisor.start())
        self.assertEqual((self.events.errors, self.supervisor.running, self.root.timers),
                         ([("Could not start device", "exec failed")], False, {}))


class ExitTests(SupervisorSetup, unittest.TestCase):
    def test_a_clean_exit_is_quiet_and_never_retries_even_with_a_disconnect_message(self):
        self.build("Device disconnected\n")
        self.supervisor.start()
        self.crash(0)
        self.assertEqual((self.events.states[-1], self.events.errors, self.root.pending_ms()), ((STOPPED, "Stopped"), [], []))

    def test_an_unexpected_exit_reports_the_driver_output(self):
        self.build("boom: bad state\n")
        self.supervisor.start()
        self.crash(2)
        self.assertEqual((self.events.states[-1], self.events.errors), ((STOPPED, "Stopped"), [("Device stopped", "boom: bad state")]))

    def test_an_unexpected_exit_without_output_names_the_status(self):
        self.supervisor.start()
        self.crash(3)
        self.assertEqual(self.events.errors, [("Device stopped", "Driver exited with status 3.")])

    def test_permission_denied_adds_the_reconnect_hint_and_does_not_retry(self):
        message = "Permission denied opening /dev/hidraw3; install a udev rule or run with sudo."
        self.build(message + "\n")
        self.supervisor.start()
        self.crash(1)
        self.assertEqual((self.events.errors, self.root.pending_ms()), ([("Device stopped", message + PERMISSION_HINT)], []))


class ReconnectTests(SupervisorSetup, unittest.TestCase):
    def unplug(self, text: str = "Vendor HID interface 00 was not found.") -> None:
        self.build(text + "\n")
        self.supervisor.start()
        self.crash(1)

    def test_an_unplugged_deck_reports_reconnecting_and_retries_after_2000_ms(self):
        self.unplug()
        self.assertEqual((self.events.states[-1], self.root.pending_ms(), self.supervisor.reconnecting, self.events.errors),
                         ((RECONNECTING, "Device disconnected; reconnecting..."), [RECONNECT_MS], True, []))

    def test_the_retry_relaunches_without_initialize_and_without_asking(self):
        self.unplug()
        self.root.fire()
        self.assertEqual((len(self.popen.calls), self.popen.calls[-1][0], self.events.asked), (2, self.args(), 0))
        self.assertEqual((self.events.states[-1], self.supervisor.reconnecting),
                         ((RECONNECTING, "Device disconnected; reconnecting..."), False))

    def test_a_retry_that_finds_the_deck_still_gone_waits_another_2000_ms(self):
        self.unplug()
        self.root.fire()
        self.crash(1)
        self.assertEqual((len(self.popen.calls), self.root.pending_ms()), (2, [RECONNECT_MS]))

    def test_a_manual_start_cancels_the_pending_retry(self):
        self.unplug()
        self.assertTrue(self.supervisor.start())
        self.assertEqual((len(self.popen.calls), self.root.pending_ms(), self.supervisor.reconnecting, len(self.root.cancelled)),
                         (2, [CHILD_POLL_MS], False, 1))

    def test_every_disconnect_reason_retries_whatever_the_case(self):
        for reason in DISCONNECT_REASONS:
            with self.subTest(reason=reason):
                self.unplug(reason.title())
                self.assertEqual((self.events.states[-1], self.root.pending_ms()),
                                 ((RECONNECTING, "Device disconnected; reconnecting..."), [RECONNECT_MS]))


class ReportingTests(SupervisorSetup, unittest.TestCase):
    """Only real state changes are reported, and a restart inside the child-exit window leaves one timer and no open log."""

    def unplugged(self) -> None:
        self.build("Vendor HID interface 00 was not found.\n")
        self.supervisor.start()
        self.crash(1)

    def test_retries_while_unplugged_report_the_disconnect_once(self):
        self.unplugged()
        for _ in range(20):
            self.root.fire()  # the 2000 ms retry relaunches the driver
            self.crash(1)  # it dies again at its first child check
        self.assertEqual(self.events.states,
                         [(RUNNING, "Device running"), (RECONNECTING, "Device disconnected; reconnecting...")])
        self.assertEqual((len(self.popen.calls), self.root.pending_ms()), (21, [RECONNECT_MS]))

    def test_a_retry_is_silent_until_its_child_survives_a_check(self):
        self.unplugged()
        self.process.returncode = None  # the next retry finds the deck back
        self.root.fire()
        self.assertEqual((len(self.events.states), self.events.states[-1]),
                         (2, (RECONNECTING, "Device disconnected; reconnecting...")))
        self.root.fire()  # the child check sees the driver alive
        self.assertEqual((len(self.events.states), self.events.states[-1], self.supervisor.reconnecting),
                         (3, (RUNNING, "Device running"), False))

    def test_a_restart_inside_the_exit_window_keeps_one_check_timer_and_closes_the_old_log(self):
        self.supervisor.start()
        first_log = self.popen.calls[0][1]["stderr"]
        self.process.returncode = 1  # the driver exits, but no child check has seen it yet
        self.popen.process = FakeProcess()
        closed_when_opened, real_temporary_file = [], tempfile.TemporaryFile

        def spy(*args, **kwargs):
            closed_when_opened.append(first_log.closed)
            return real_temporary_file(*args, **kwargs)

        with patch("mbox_streamdeck.gui.device.tempfile.TemporaryFile", side_effect=spy):
            self.assertTrue(self.supervisor.start())
        self.assertEqual((closed_when_opened, first_log.closed, self.root.pending_ms()), ([True], True, [CHILD_POLL_MS]))

    def test_clear_screens_while_running_is_refused_with_a_message_and_no_prompt(self):
        self.supervisor.start()
        self.assertEqual((self.supervisor.start(initialize=True), len(self.popen.calls), self.events.asked), (False, 1, 0))
        self.assertEqual(self.events.messages, ["Clear screens did not start: stop the device first."])

    def test_clear_screens_while_stopping_is_refused_with_a_message(self):
        self.supervisor.start()
        self.supervisor.stop()  # terminate() was called; the child has not exited yet
        self.assertEqual((self.supervisor.start(initialize=True), len(self.popen.calls)), (False, 1))
        self.assertEqual(self.events.messages, ["Clear screens did not start: the device is still stopping."])

    def test_a_declined_clear_screens_prompt_leaves_the_pending_retry_alone(self):
        self.unplugged()
        self.events.answer = False
        self.assertFalse(self.supervisor.start(initialize=True))
        self.assertEqual((self.events.asked, self.supervisor.reconnecting, self.root.pending_ms()), (1, True, [RECONNECT_MS]))


class StopTests(SupervisorSetup, unittest.TestCase):
    def test_stop_terminates_the_driver_and_reports_stopping(self):
        self.supervisor.start()
        self.supervisor.stop()
        self.assertEqual((self.process.terminated, self.events.states[-1]), (True, (STOPPING, "Stopping...")))

    def test_the_exit_after_a_stop_is_quiet_even_with_a_disconnect_message(self):
        self.build("Device disconnected\n")
        self.supervisor.start()
        self.supervisor.stop()
        self.crash(1)
        self.assertEqual((self.events.states[-1], self.events.errors, self.root.pending_ms()), ((STOPPED, "Stopped"), [], []))

    def test_stop_during_the_retry_wait_cancels_the_retry(self):
        self.build("was not found\n")
        self.supervisor.start()
        self.crash(1)
        self.supervisor.stop()
        self.assertEqual((self.root.timers, self.supervisor.reconnecting, self.events.states[-1], len(self.popen.calls)),
                         ({}, False, (STOPPED, "Stopped"), 1))

    def test_stop_with_nothing_running_does_nothing(self):
        self.supervisor.stop()
        self.assertEqual((self.events.states, self.popen.calls, self.root.timers), ([], [], {}))


class SwitchRequestTests(SupervisorSetup, unittest.TestCase):
    def test_a_request_beside_the_config_is_forwarded_once_and_removed(self):
        self.supervisor.start()
        request = self.directory / SWITCH_REQUEST
        request.write_text("Focus desk\n", encoding="utf-8")
        self.root.fire()
        self.assertEqual((self.events.switches, request.exists(), self.root.pending_ms()), (["Focus desk"], False, [CHILD_POLL_MS]))

    def test_a_blank_request_is_removed_without_forwarding(self):
        self.supervisor.start()
        request = self.directory / SWITCH_REQUEST
        request.write_text("  \n", encoding="utf-8")
        self.root.fire()
        self.assertEqual((self.events.switches, request.exists(), self.events.messages), ([], False, []))

    def test_a_read_error_is_reported_and_the_child_check_keeps_running(self):
        self.supervisor.start()
        with patch("mbox_streamdeck.gui.device.take_switch_request", side_effect=OSError("disk gone")):
            self.root.fire()
        self.assertEqual((self.events.messages, self.events.switches, self.root.pending_ms()),
                         (["Profile switch failed: disk gone"], [], [CHILD_POLL_MS]))


def run_diagnostics(*, device=None, interface=None, system="Linux", which=(), input_capture=None):
    found = set(which)
    with (patch("mbox_streamdeck.gui.device.discover_device", return_value=device),
          patch("mbox_streamdeck.gui.device._vendor_interface_for", return_value=interface),
          patch("platform.system", return_value=system),
          patch("mbox_streamdeck.gui.device.shutil.which", side_effect=lambda name: f"/usr/bin/{name}" if name in found else None)):
        return diagnostics(input_capture)


class DiagnosticsTests(unittest.TestCase):
    def test_without_a_device_the_report_says_so_and_lists_the_tools(self):
        report = run_diagnostics(which=["wpctl", "xdg-open"])
        self.assertEqual((report["platform"], report["device_detected"], report["vendor_interface_detected"],
                          report["vendor_interface_readable_writable"]), ("Linux", False, False, False))
        self.assertEqual(report["tools"], {"playerctl": False, "wpctl": True, "xdg-open": True, "xdg-terminal-exec": False})
        self.assertNotIn("input_capture", report)

    def test_a_readable_writable_vendor_interface_is_reported_and_serials_stay_out(self):
        node = scratch(self) / "hidraw3"
        node.write_bytes(b"")
        report = run_diagnostics(device={"bus_path": "1-2", "serial": "SN-SECRET"}, interface={"hidraw": [{"path": str(node)}]})
        self.assertEqual((report["device_detected"], report["vendor_interface_detected"], report["vendor_interface_readable_writable"]),
                         (True, True, True))
        self.assertNotIn("SN-SECRET", json.dumps(report))

    def test_an_interface_whose_node_is_missing_is_not_readable(self):
        missing = scratch(self) / "hidraw9"
        report = run_diagnostics(device={"bus_path": "1-2"}, interface={"hidraw": [{"path": str(missing)}]})
        self.assertEqual((report["vendor_interface_detected"], report["vendor_interface_readable_writable"]), (True, False))

    def test_an_input_capture_file_is_embedded_as_parsed_json(self):
        capture = scratch(self) / "capture.json"
        capture.write_text('{"keys": ["KEY_A"]}', encoding="utf-8")
        self.assertEqual(run_diagnostics(input_capture=capture)["input_capture"], {"keys": ["KEY_A"]})

    def test_write_diagnostics_saves_indented_json_with_a_trailing_newline(self):
        target = scratch(self) / "report.json"
        with patch("mbox_streamdeck.gui.device.discover_device", return_value=None), patch("mbox_streamdeck.gui.device.shutil.which", return_value=None):
            write_diagnostics(target)
        text = target.read_text(encoding="utf-8")
        self.assertEqual((text.startswith('{\n  "'), text.endswith("}\n"), json.loads(text)["device_detected"]), (True, True, False))


if __name__ == "__main__":
    unittest.main()
