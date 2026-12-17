"""Mouse drag between the action list and the deck. A drag starts only after the pointer moves a few pixels."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

THRESHOLD = 6
LABEL_OFFSET = 16


@dataclass
class _Press:
    source: Any
    text: str
    x: int
    y: int
    on_click: Callable[[], None] | None


class DragController:
    """One press at a time. begin() on button press; motion and release reach the controller through bind_all."""

    def __init__(
        self,
        root: tk.Misc,
        *,
        hit: Callable[[int, int], Any | None],
        on_drop: Callable[[Any, Any], None],
        on_hover: Callable[[Any | None], None],
        label_colors: tuple[str, str] = ("#222831", "#f2f4f7"),
    ) -> None:
        self._root = root
        self._hit = hit
        self._on_drop = on_drop
        self._on_hover = on_hover
        self._label_colors = label_colors
        self._press: _Press | None = None
        self._dragging = False
        self._target: Any = None
        self._label: tk.Label | None = None
        root.bind_all("<B1-Motion>", lambda event: self.motion_at(event.x_root, event.y_root), add="+")
        root.bind_all("<ButtonRelease-1>", lambda event: self.release_at(event.x_root, event.y_root), add="+")

    @property
    def dragging(self) -> bool:
        return self._dragging

    @property
    def pending(self) -> bool:
        return self._press is not None

    def begin(self, source: Any, text: str, x_root: int, y_root: int, on_click: Callable[[], None] | None = None) -> None:
        """Remember a press. It becomes a drag when the pointer moves THRESHOLD pixels, otherwise on_click runs."""
        self._cancel_drag()
        self._press = _Press(source, text, x_root, y_root, on_click)

    def cancel(self) -> None:
        self._press = None
        self._cancel_drag()

    def motion_at(self, x_root: int, y_root: int) -> None:
        press = self._press
        if press is None:
            return
        if not self._dragging:
            if abs(x_root - press.x) < THRESHOLD and abs(y_root - press.y) < THRESHOLD:
                return
            self._dragging = True
            self._show_label(press.text)
        self._move_label(x_root, y_root)
        target = self._hit(x_root, y_root)
        if target != self._target:
            self._target = target
            self._on_hover(target)

    def release_at(self, x_root: int, y_root: int) -> None:
        press, self._press = self._press, None
        if press is None:
            return
        if not self._dragging:
            if press.on_click is not None:
                press.on_click()
            return
        target = self._hit(x_root, y_root)
        self._cancel_drag()
        if target is not None:
            self._on_drop(press.source, target)

    def _cancel_drag(self) -> None:
        self._dragging = False
        self._target = None
        self._on_hover(None)
        if self._label is not None:
            self._label.destroy()
            self._label = None

    def _show_label(self, text: str) -> None:
        background, foreground = self._label_colors
        self._label = tk.Label(
            self._root, text=text, background=background, foreground=foreground, padx=8, pady=3, bd=0, relief="flat"
        )
        self._move_label(self._press.x, self._press.y)

    def _move_label(self, x_root: int, y_root: int) -> None:
        if self._label is None:
            return
        x = x_root - self._root.winfo_rootx() + LABEL_OFFSET
        y = y_root - self._root.winfo_rooty() + LABEL_OFFSET
        self._label.place_configure(x=x, y=y)
        self._label.lift()
