"""A vertically scrolling panel: a canvas holding an inner frame, with a scrollbar and mouse-wheel support."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class ScrollArea(ttk.Frame):
    """Put widgets inside .inner. The area scrolls when they are taller than the panel."""

    def __init__(self, master: tk.Misc, *, background: str, style: str = "Panel.TFrame") -> None:
        super().__init__(master, style=style)
        self._canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0, background=background)
        self._scroll = ttk.Scrollbar(self, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._scroll.set)
        self.inner = ttk.Frame(self._canvas, style=style)
        self._window = self._canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.inner.bind("<Configure>", self._update_region)
        self._canvas.bind("<Configure>", self._fit_width)
        self._scroll.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)
        self.bind_all_wheel()

    def bind_all_wheel(self) -> None:
        """Mouse wheel scrolls the area under the pointer. Each area checks the pointer itself."""
        top = self.winfo_toplevel()
        top.bind_all("<MouseWheel>", self._wheel, add="+")
        top.bind_all("<Button-4>", self._wheel, add="+")
        top.bind_all("<Button-5>", self._wheel, add="+")

    def scroll_to_top(self) -> None:
        self._canvas.yview_moveto(0.0)

    def show(self, widget: tk.Misc) -> None:
        """Scroll so the top of a widget packed directly in .inner is in view. Used when the keyboard moves a selection."""
        height = max(1, self.inner.winfo_height())
        self._canvas.yview_moveto(min(1.0, max(0.0, widget.winfo_y() / height)))

    def _update_region(self, _event: tk.Event) -> None:
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _fit_width(self, event: tk.Event) -> None:
        self._canvas.itemconfigure(self._window, width=event.width)

    def _wheel(self, event: tk.Event) -> None:
        widget = self.winfo_containing(event.x_root, event.y_root)
        if widget is None:
            return
        name, prefix = str(widget), str(self)
        if name != prefix and not name.startswith(prefix + "."):
            return
        if getattr(event, "num", None) == 4:
            step = -1
        elif getattr(event, "num", None) == 5:
            step = 1
        else:
            step = -1 if event.delta > 0 else 1
        self._canvas.yview_scroll(step, "units")
