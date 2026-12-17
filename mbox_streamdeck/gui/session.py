"""The deck as the editor sees it: the presence light, the driver process, profile switch requests and diagnostics.

Errors from the driver go to the activity feed and the status line, never to modal dialogs. Nothing here draws widgets.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from mbox_streamdeck.gui.device import (
    POLL_INTERVAL_MS,
    RECONNECTING,
    RUNNING,
    STOPPING,
    DeviceWatch,
    DriverSupervisor,
    detect_deck,
    write_diagnostics,
)

if TYPE_CHECKING:
    from mbox_streamdeck.gui.dialogs import Dialogs

CAPTURE_TEXT = "Include a previously saved HID input capture? It may contain device serials and raw input data."
CLEAR_TEXT = "Starting will clear all key screens first. Continue?"


class Feed(Protocol):
    def add(self, message: str, *, level: str = "info") -> None: ...

    def status(self, text: str) -> None: ...


def _one_line(text: str) -> str:
    return " ".join(text.split())


class DeviceSession:
    """Presence watch, driver supervisor and diagnostics export, wired to the top bar and the feed by callbacks."""

    def __init__(
        self,
        root: Any,
        config_path: Path,
        *,
        feed: Feed,
        dialogs: Dialogs,
        on_switch: Callable[[str], None],
        on_presence: Callable[[bool | None], None],
        on_running: Callable[[bool], None],
        auto_start: bool = sys.platform.startswith("linux"),
        detect: Callable[[], bool | None] = detect_deck,
        interval_ms: int = POLL_INTERVAL_MS,
        driver: Path | None = None,
        popen: Callable[..., Any] = subprocess.Popen,
    ) -> None:
        self._feed = feed
        self._dialogs = dialogs
        self._on_presence = on_presence
        self._on_running = on_running
        self._auto_start = auto_start
        self.watch = DeviceWatch(root, on_change=self._presence_changed, detect=detect, interval_ms=interval_ms)
        self.supervisor = DriverSupervisor(
            root,
            config_path,
            on_state=self._state_changed,
            on_error=self._error,
            on_message=self._message,
            confirm_initialize=self._confirm_initialize,
            on_switch=on_switch,
            driver=driver,
            popen=popen,
        )

    @property
    def running(self) -> bool:
        """True while the driver runs, including while it waits to reconnect and while it is stopping."""
        return self.supervisor.running or self.supervisor.reconnecting

    def start_watching(self) -> None:
        self.watch.start()

    def check_now(self) -> None:
        self.watch.check()

    def auto_start(self) -> None:
        """Start the driver when the editor opens. Only on Linux, where the driver can reach the device."""
        if self._auto_start and not self.running:
            self.supervisor.start()

    def start(self, *, clear_screens: bool = False) -> bool:
        """Start the driver. True only when it launched.

        clear_screens asks for confirmation first and adds --initialize when confirmed. While the driver runs or stops
        nothing launches, and the feed says why a requested clear did not happen.
        """
        return self.supervisor.start(initialize=clear_screens)

    def stop(self) -> None:
        self.supervisor.stop()

    def toggle(self, *, clear_screens: bool = False) -> bool:
        if self.running:
            self.stop()
            return True
        return self.start(clear_screens=clear_screens)

    def shutdown(self, *, keep_running: bool) -> None:
        """Called when the editor closes. keep_running leaves the driver going; otherwise it is terminated."""
        self.watch.stop()
        if keep_running:
            self.supervisor.detach()
        else:
            self.supervisor.close()

    def export_diagnostics(self) -> bool:
        """Write a diagnostics file. The user decides whether to include a saved input capture first."""
        capture: Path | None = None
        if self._dialogs.confirm("Include input capture?", CAPTURE_TEXT, ok="Yes", cancel="No"):
            picked = self._dialogs.open_file("Input capture", [("Input capture", "*.json")])
            capture = Path(picked) if picked else None
        path = self._dialogs.save_file("Save diagnostics", [("Diagnostics", "*.json")], ".json", "diagnostics.json")
        if not path:
            return False
        try:
            write_diagnostics(Path(path), input_capture=capture)
        except Exception as error:  # a bad capture file or a device probe must not take the editor down
            self._dialogs.error("Diagnostics failed", _one_line(str(error)))
            return False
        self._feed.add(f"Diagnostics saved to {Path(path).name}")
        return True

    # Callbacks from the watch and the supervisor

    def _presence_changed(self, present: bool | None) -> None:
        self._on_presence(present)
        if present is not None:
            self._feed.add("Deck connected" if present else "Deck disconnected")

    def _state_changed(self, state: str, text: str) -> None:
        self._feed.status(text)
        self._on_running(state in (RUNNING, RECONNECTING, STOPPING))
        if state != STOPPING:
            self._feed.add(text, level="warn" if state == RECONNECTING else "info")

    def _error(self, title: str, message: str) -> None:
        self._feed.add(f"{title}: {_one_line(message)}", level="error")

    def _message(self, text: str) -> None:
        self._feed.add(_one_line(text), level="error")

    def _confirm_initialize(self) -> bool:
        return self._dialogs.confirm("Clear screens?", CLEAR_TEXT)
