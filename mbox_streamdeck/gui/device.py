"""Deck discovery, the driver child process and diagnostics. Nothing here draws widgets; the app turns callbacks into text."""

from __future__ import annotations

import contextlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mbox_streamdeck.device.capture_input import discover_device

VENDOR_ID = 0x6603  # same as driver.py; a test keeps the two in step
PRODUCT_ID = 0x1014
POLL_INTERVAL_MS = 3000
CHILD_POLL_MS = 500
RECONNECT_MS = 2000
SWITCH_REQUEST = "profile-switch-request"
DISCONNECT_REASONS = ("was not found", "no such device", "device disconnected")
PERMISSION_HINT = (
    "\n\nReconnect the device after installation. If access is still denied, check that your desktop session is active."
)
STOPPED, RUNNING, STOPPING, RECONNECTING = "stopped", "running", "stopping", "reconnecting"


def detect_deck() -> bool | None:
    """True when the M Box USB device is plugged in, False when it is not, None when the check cannot run."""
    try:
        return discover_device(VENDOR_ID, PRODUCT_ID) is not None
    except Exception:  # the status light must never take the editor down
        return None


class DeviceWatch:
    """Re-checks for the deck every few seconds on the Tk event loop and reports only changes."""

    def __init__(
        self,
        root: tk.Misc,
        *,
        on_change: Callable[[bool | None], None],
        detect: Callable[[], bool | None] = detect_deck,
        interval_ms: int = POLL_INTERVAL_MS,
    ) -> None:
        self._root = root
        self._on_change = on_change
        self._detect = detect
        self._interval_ms = interval_ms
        self._timer: str | None = None
        self._known = False
        self.present: bool | None = None

    def start(self) -> None:
        self.check()

    def check(self) -> None:
        """Check now and schedule the next check."""
        self._cancel()
        try:
            present = self._detect()
        except Exception:
            present = None
        if not self._known or present != self.present:
            self._known = True
            self.present = present
            self._on_change(present)
        self._timer = self._root.after(self._interval_ms, self.check)

    def stop(self) -> None:
        self._cancel()

    def _cancel(self) -> None:
        if self._timer is not None:
            with contextlib.suppress(tk.TclError):
                self._root.after_cancel(self._timer)
            self._timer = None


def take_switch_request(directory: Path) -> str | None:
    """Read and delete the profile-switch-request the deck writes beside config.json. None when there is none."""
    request = Path(directory) / SWITCH_REQUEST
    try:
        target = request.read_text(encoding="utf-8").strip()
        request.unlink()
    except FileNotFoundError:
        return None
    return target or None


class DriverSupervisor:
    """Runs driver.py as a child process and watches it. Reconnects when the deck is unplugged and plugged back in."""

    def __init__(
        self,
        root: tk.Misc,
        config_path: Path,
        *,
        on_state: Callable[[str, str], None],
        on_error: Callable[[str, str], None],
        on_message: Callable[[str], None],
        confirm_initialize: Callable[[], bool],
        on_switch: Callable[[str], None],
        driver: Path | None = None,
        popen: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        self._root = root
        self._config = Path(config_path)
        self._driver = driver or Path(__file__).parents[2] / "driver.py"
        self._on_state = on_state
        self._on_error = on_error
        self._on_message = on_message
        self._confirm_initialize = confirm_initialize
        self._on_switch = on_switch
        self._popen = popen
        self.process: Any = None
        self._log: Any = None
        self._stopping = False
        self._check_timer: str | None = None
        self._reconnect_timer: str | None = None
        self._reported: str | None = None  # the last state the callbacks were told about

    @property
    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    @property
    def reconnecting(self) -> bool:
        return self._reconnect_timer is not None

    def start(self, *, initialize: bool = False, reconnect: bool = False) -> bool:
        """Launch the driver. True only when a new driver process was started; False when nothing was launched."""
        if self.running:
            if initialize:  # a clear is never skipped silently: say why it did not happen
                self._on_message(
                    "Clear screens did not start: the device is still stopping." if self._stopping
                    else "Clear screens did not start: stop the device first."
                )
            return False
        arguments = [sys.executable, str(self._driver), "run", str(self._config)]
        if initialize and not reconnect:
            if not self._confirm_initialize():
                return False
            arguments.append("--initialize")
        self._cancel_reconnect()  # only a launch that is going ahead gives up the pending retry
        self._cancel_check()  # an exit nobody has seen must not leave a second check timer behind
        self._close_log()  # the previous log is closed before a new one is opened
        self.process = None
        try:
            log = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
        except OSError as error:
            self._on_error("Could not start device", str(error))
            return False
        try:
            self.process = self._popen(arguments, stdout=subprocess.DEVNULL, stderr=log)
        except OSError as error:
            log.close()
            self._on_error("Could not start device", str(error))
            return False
        self._log = log
        self._stopping = False
        if not reconnect:  # a retry is reported only once its child survives a check
            self._report(RUNNING, "Device running")
        self._schedule_check()
        return True

    def stop(self) -> None:
        """Stop the driver on purpose. A pending reconnect is cancelled, so no retry follows a stop."""
        if self.reconnecting:
            self._cancel_reconnect()
            self._report(STOPPED, "Stopped")
        if self.process is not None:
            self._stopping = True
            if self.process.poll() is None:
                self.process.terminate()
            self._report(STOPPING, "Stopping...")

    def detach(self) -> None:
        """Stop watching the driver and leave it running. Used when the editor closes and the user keeps the device on."""
        self._cancel_reconnect()
        self._cancel_check()
        self.process = None
        self._stopping = False
        self._close_log()

    def close(self) -> None:
        """Cancel timers and terminate the driver without reporting anything. The caller has already confirmed."""
        self._cancel_reconnect()
        self._cancel_check()
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
        self._close_log()

    def _check(self) -> None:
        self._check_timer = None
        if self.process is None:
            return
        result = self.process.poll()
        if result is None:
            if not self._stopping:
                self._report(RUNNING, "Device running")  # a retry that survives its first check is back to running
            self._check_switch_request()
            self._schedule_check()
            return
        error = self._read_log()
        self.process = None
        was_stopping, self._stopping = self._stopping, False
        unexpected = result != 0 and not was_stopping
        if unexpected and any(reason in error.lower() for reason in DISCONNECT_REASONS):
            self._report(RECONNECTING, "Device disconnected; reconnecting...")
            self._reconnect_timer = self._root.after(RECONNECT_MS, self._reconnect)
            return
        self._report(STOPPED, "Stopped")
        if unexpected:
            if "Permission denied opening" in error:
                error += PERMISSION_HINT
            self._on_error("Device stopped", error or f"Driver exited with status {result}.")

    def _reconnect(self) -> None:
        self._reconnect_timer = None
        self.start(reconnect=True)

    def _check_switch_request(self) -> None:
        try:
            target = take_switch_request(self._config.parent)
        except OSError as error:
            self._on_message(f"Profile switch failed: {error}")
            return
        if target is not None:
            self._on_switch(target)

    def _read_log(self) -> str:
        log, self._log = self._log, None
        if log is None:
            return ""
        try:
            log.seek(0)
            return log.read().strip()
        finally:
            log.close()

    def _close_log(self) -> None:
        log, self._log = self._log, None
        if log is not None:
            log.close()

    def _schedule_check(self) -> None:
        self._check_timer = self._root.after(CHILD_POLL_MS, self._check)

    def _cancel_check(self) -> None:
        if self._check_timer is not None:
            with contextlib.suppress(tk.TclError):
                self._root.after_cancel(self._check_timer)
            self._check_timer = None

    def _cancel_reconnect(self) -> None:
        if self._reconnect_timer is not None:
            with contextlib.suppress(tk.TclError):
                self._root.after_cancel(self._reconnect_timer)
            self._reconnect_timer = None

    def _report(self, state: str, text: str) -> None:
        """Tell the callbacks about a real state change. A repeat of the last reported state is dropped."""
        if state != self._reported:
            self._reported = state
            self._on_state(state, text)


def diagnostics(input_capture: Path | None = None) -> dict[str, Any]:
    """Environment and device facts for a bug report. Serial numbers and profile commands are left out."""
    device = discover_device(VENDOR_ID, PRODUCT_ID)
    interface = _vendor_interface_for(device) if device else None
    result: dict[str, Any] = {
        "platform": platform.system(),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "device_detected": device is not None,
        "vendor_interface_detected": interface is not None,
        "vendor_interface_readable_writable": bool(
            interface and os.access(interface["hidraw"][0]["path"], os.R_OK | os.W_OK)
        ),
        "tools": {name: shutil.which(name) is not None for name in ("playerctl", "wpctl", "xdg-open", "xdg-terminal-exec")},
    }
    if input_capture is not None:
        result["input_capture"] = json.loads(Path(input_capture).read_text(encoding="utf-8"))
    return result


def write_diagnostics(path: Path, input_capture: Path | None = None) -> None:
    Path(path).write_text(json.dumps(diagnostics(input_capture), indent=2) + "\n", encoding="utf-8")


def _vendor_interface_for(device: dict[str, Any]) -> dict[str, Any] | None:
    from mbox_streamdeck.device.driver import _find_vendor_interface  # lazy: the driver modules load only when diagnostics are exported

    return _find_vendor_interface(device)
