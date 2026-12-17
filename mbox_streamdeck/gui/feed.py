"""Activity feed and status line. The feed keeps the newest 100 lines, newest first, each stamped HH:MM:SS."""

from __future__ import annotations

import time
import tkinter as tk
from collections import deque
from collections.abc import Callable
from tkinter import ttk

FEED_LIMIT = 100


class ActivityFeed(ttk.Frame):
    """Read-only list of what the editor did, plus a status line (for example 'Saved 14:03:22')."""

    def __init__(self, master: tk.Misc, *, palette: dict[str, str], clock: Callable[[], float] = time.time) -> None:
        super().__init__(master, style="Panel.TFrame")
        self._clock = clock
        self._entries: deque[tuple[str, str, str]] = deque(maxlen=FEED_LIMIT)
        self._status = tk.StringVar(self, value="Ready")
        head = ttk.Frame(self, style="Panel.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text="Activity", style="Heading.TLabel").pack(side="left")
        ttk.Label(head, textvariable=self._status, style="Panel.Muted.TLabel").pack(side="right")
        body = ttk.Frame(self, style="Panel.TFrame")
        body.pack(fill="both", expand=True, pady=(4, 0))
        self._text = tk.Text(
            body,
            height=6,
            wrap="word",
            state="disabled",
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            padx=8,
            pady=6,
            cursor="arrow",
            background=palette["feed"],
            foreground=palette["text"],
        )
        scroll = ttk.Scrollbar(body, orient="vertical", command=self._text.yview)
        self._text.configure(yscrollcommand=scroll.set)
        self._text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self._text.tag_configure("time", foreground=palette["muted"])
        self._text.tag_configure("error", foreground=palette["error"])
        self._text.tag_configure("ok", foreground=palette["ok"])
        self._text.tag_configure("warn", foreground=palette["warn"])

    def stamp(self) -> str:
        return time.strftime("%H:%M:%S", time.localtime(self._clock()))

    def add(self, message: str, *, level: str = "info") -> None:
        """Add one line at the top. level is info, ok, warn or error and only changes the colour."""
        self._entries.appendleft((self.stamp(), " ".join(str(message).split()), level))
        self._render()

    def status(self, text: str) -> None:
        self._status.set(text)

    def lines(self) -> list[str]:
        """Plain text of the feed, newest first. Used by tests and the diagnostics export."""
        return [f"{stamp}  {message}" for stamp, message, _level in self._entries]

    def clear(self) -> None:
        self._entries.clear()
        self._render()

    def _render(self) -> None:
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        for stamp, message, level in self._entries:
            self._text.insert("end", f"{stamp}  ", ("time",))
            self._text.insert("end", f"{message}\n", (level,) if level in ("error", "ok", "warn") else ())
        self._text.configure(state="disabled")
