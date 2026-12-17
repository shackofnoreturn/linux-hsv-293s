"""Actions panel: a searchable, grouped catalog. Rows hover and select; double-click, Enter or a drag onto a key assigns."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from mbox_streamdeck import actions
from mbox_streamdeck.gui.catalog import search
from mbox_streamdeck.gui.dnd import DragController
from mbox_streamdeck.gui.icons import IconCache
from mbox_streamdeck.gui.layouts import LAYOUT_NAMES
from mbox_streamdeck.gui.scroll import ScrollArea

ICON_SIZE = 24
FALLBACK_WIDTH = 240
TEXT_FIELD_CLASSES = ("Entry", "TEntry", "Text", "TCombobox", "Spinbox", "TSpinbox")
# Pixels used by a row's margins, accent bar, icon and right padding. The description gets the rest. The icon and
# both labels use padx=0, so each one's requested width is exactly its content and this budget is exact.
ROW_CHROME = 6 + 3 + 9 + ICON_SIZE + 9 + 8 + 6
ELLIPSIS = "…"


def fit(text: str, font: tkfont.Font, width: int) -> str:
    """Shorten text with an ellipsis so it fits on one line of the given width in pixels. Breaks at a word when it can."""
    if width <= 0 or font.measure(text) <= width:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if font.measure(text[:middle].rstrip() + ELLIPSIS) <= width:
            low = middle
        else:
            high = middle - 1
    # Back up to the last space that still fits, so no word is cut in half. A single long word keeps the character cut.
    space = text.rfind(" ", 1, low + 1)
    cut = space if space > 0 else low
    return text[:cut].rstrip() + ELLIPSIS


def _within(widget: tk.Misc | None, frame: tk.Misc) -> bool:
    if widget is None:
        return False
    name, prefix = str(widget), str(frame)
    return name == prefix or name.startswith(prefix + ".")


def _pointer_widget(master: tk.Misc, x_root: int, y_root: int) -> tk.Misc | None:
    """The widget under the pointer, or None. Tk-internal widgets unknown to Python raise KeyError, so they count as nothing."""
    try:
        return master.winfo_containing(x_root, y_root)
    except (KeyError, tk.TclError):
        return None


class ActionRow(tk.Frame):
    """One catalog entry: accent bar, 24 px icon, title and one-line description. Paints itself for hover and selection."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        spec: actions.ActionSpec,
        icon: Any,
        palette: dict[str, str],
        title_font: tkfont.Font,
        detail_font: tkfont.Font,
        on_press: Callable[[str, tk.Event], None],
        on_double: Callable[[str], None],
    ) -> None:
        super().__init__(master, background=palette["panel"], cursor="hand2")
        self.action_id = spec.id
        self._palette = palette
        self._hovered = False
        self._selected = False
        self.bar = tk.Frame(self, width=3, background=palette["panel"])
        self.bar.pack(side="left", fill="y")
        self.icon = tk.Label(self, image=icon, background=palette["panel"], borderwidth=0, padx=0)
        self.icon.pack(side="left", padx=9, pady=6)
        self.text = tk.Frame(self, background=palette["panel"])
        self.text.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=5)
        self.title = tk.Label(self.text, text=spec.title, font=title_font, background=palette["panel"],
                              foreground=palette["text"], anchor="w", padx=0, borderwidth=0, highlightthickness=0)
        self.title.pack(fill="x")
        self.detail = tk.Label(self.text, text=spec.description, font=detail_font, background=palette["panel"],
                               foreground=palette["muted"], anchor="w", padx=0, borderwidth=0, highlightthickness=0)
        self.detail.pack(fill="x")
        for widget in (self, self.bar, self.icon, self.text, self.title, self.detail):
            widget.bind("<Enter>", self._enter, add="+")
            widget.bind("<Leave>", self._leave, add="+")
            widget.bind("<Button-1>", lambda event, aid=spec.id: on_press(aid, event), add="+")
            widget.bind("<Double-Button-1>", lambda _event, aid=spec.id: on_double(aid), add="+")
        self._paint()

    @property
    def selected(self) -> bool:
        return self._selected

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._paint()

    def _enter(self, _event: tk.Event) -> None:
        self._hovered = True
        self._paint()

    def _leave(self, event: tk.Event) -> None:
        # Moving onto a child widget sends a Leave here too; only a pointer that left the row counts.
        if not _within(_pointer_widget(self, event.x_root, event.y_root), self):
            self._hovered = False
            self._paint()

    def _paint(self) -> None:
        if self._hovered:
            background = self._palette["hover"]
        elif self._selected:
            background = self._palette["card"]
        else:
            background = self._palette["panel"]
        bar = self._palette["accent"] if self._selected else background
        for widget in (self, self.icon, self.text, self.title, self.detail):
            widget.configure(background=background)
        self.bar.configure(background=bar)


class ActionsPanel(ttk.Frame):
    """Left panel. Search filters the catalog; the starter-layouts menu applies a preset layout (the app confirms it)."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        palette: dict[str, str],
        icons: IconCache,
        key_at: Callable[[int, int], str | None],
        on_hover: Callable[[str | None], None],
        on_drop: Callable[[str, str], None],
        on_activate: Callable[[str], None],
        on_layout: Callable[[str], None],
        fonts: dict[str, tkfont.Font] | None = None,
    ) -> None:
        super().__init__(master, style="Panel.TFrame", padding=(12, 10, 8, 8))
        self._palette = palette
        self._icons = icons
        self._key_at = key_at
        self._on_hover = on_hover
        self._on_drop = on_drop
        self._on_activate = on_activate
        self._on_layout = on_layout
        if fonts:
            self._bold, self._small = fonts["bold"], fonts["small"]
        else:
            self._bold = self._small = tkfont.nametofont("TkDefaultFont", root=self)
        self._query = tk.StringVar(self)
        self._rows: dict[str, ActionRow] = {}
        self._details: list[tuple[tk.Label, str]] = []
        self._order: list[str] = []
        self._selected: str | None = None
        self._drag = DragController(
            self.winfo_toplevel(),
            hit=self._hit,
            on_drop=self._drop,
            on_hover=self._drag_hover,
            label_colors=(palette["accent"], palette["on_accent"]),
        )
        self._build_head()
        self._build_search()
        self._area = ScrollArea(self, background=palette["panel"], style="Panel.TFrame")
        self._area.pack(fill="both", expand=True, pady=(8, 0))
        self._area.inner.bind("<Configure>", lambda _event: self._refit(), add="+")
        self._render()

    def _build_head(self) -> None:
        head = ttk.Frame(self, style="Panel.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text="Actions", style="Heading.TLabel").pack(side="left")
        self.layouts_menu = tk.Menu(head, tearoff=False)
        for name in LAYOUT_NAMES:
            self.layouts_menu.add_command(label=name, command=lambda chosen=name: self._on_layout(chosen))
        ttk.Menubutton(head, text="Starter layouts", style="Tool.TMenubutton", menu=self.layouts_menu).pack(side="right")

    def _build_search(self) -> None:
        ttk.Label(self, text="Search (Ctrl+F or /)", style="Panel.Muted.TLabel").pack(fill="x", pady=(8, 2))
        self._entry = ttk.Entry(self, textvariable=self._query)
        self._entry.pack(fill="x")
        self._query.trace_add("write", lambda *_args: self._render())
        self._entry.bind("<Down>", lambda _event: self._step(1))
        self._entry.bind("<Up>", lambda _event: self._step(-1))
        self._entry.bind("<Return>", lambda _event: self.activate())
        self._entry.bind("<Escape>", lambda _event: self._clear_query())
        # The label promises "/" as well as Ctrl+F. A window-wide binding sees keys from every row and button.
        self.winfo_toplevel().bind("<slash>", self._slash_key)

    # Public API

    def query(self) -> str:
        return str(self._query.get())

    def set_query(self, text: str) -> None:
        self._query.set(text)

    def focus_search(self) -> None:
        self._entry.focus_set()

    def shown_ids(self) -> list[str]:
        return list(self._order)

    def row(self, action_id: str) -> ActionRow:
        return self._rows[action_id]

    def selected(self) -> str | None:
        return self._selected

    def select(self, action_id: str | None) -> None:
        self._selected = action_id if action_id in self._rows else None
        for identifier, row in self._rows.items():
            row.set_selected(identifier == self._selected)

    def activate(self) -> None:
        """Enter and double-click: assign the selected action to the selected key."""
        if self._selected is not None:
            self._on_activate(self._selected)

    # Rendering

    def _render(self) -> None:
        for child in self._area.inner.winfo_children():
            child.destroy()
        self._rows = {}
        self._details = []
        self._order = []
        groups = search(self.query())
        if not groups:
            ttk.Label(self._area.inner, text="No matching actions.", style="Panel.Muted.TLabel").pack(
                anchor="w", padx=12, pady=12)
        for category, specs in groups:
            ttk.Label(self._area.inner, text=category, style="Panel.Muted.TLabel").pack(
                fill="x", padx=12, pady=(12, 2))
            for spec in specs:
                row = ActionRow(
                    self._area.inner,
                    spec=spec,
                    icon=self._icons.get(spec.icon, ICON_SIZE),
                    palette=self._palette,
                    title_font=self._bold,
                    detail_font=self._small,
                    on_press=self._press,
                    on_double=self._double,
                )
                row.pack(fill="x", padx=6, pady=1)
                self._rows[spec.id] = row
                self._order.append(spec.id)
                self._details.append((row.detail, spec.description))
        if self._selected not in self._rows:
            self._selected = None
        self.select(self._selected)
        self._refit()
        self._area.scroll_to_top()

    def _refit(self) -> None:
        width = self._text_width()
        for label, text in self._details:
            label.configure(text=fit(text, self._small, width))

    def _text_width(self) -> int:
        width = self._area.inner.winfo_width()
        if width <= 1:
            return FALLBACK_WIDTH
        return max(80, width - ROW_CHROME)

    # Mouse and keyboard

    def _press(self, action_id: str, event: tk.Event) -> None:
        title = actions.BY_ID[action_id].title
        self._drag.begin(action_id, title, event.x_root, event.y_root, on_click=lambda: self.select(action_id))

    def _double(self, action_id: str) -> None:
        self.select(action_id)
        self.activate()

    def _hit(self, x_root: int, y_root: int) -> str | None:
        return self._key_at(x_root, y_root)

    def _drop(self, action_id: str, position: str) -> None:
        self._on_drop(action_id, position)

    def _drag_hover(self, position: str | None) -> None:
        self._on_hover(position)

    def _step(self, delta: int) -> str:
        visible = self.shown_ids()
        if not visible:
            return "break"
        if self._selected in visible:
            index = visible.index(self._selected) + delta
        else:
            index = 0 if delta > 0 else len(visible) - 1
        chosen = visible[max(0, min(len(visible) - 1, index))]
        self.select(chosen)
        self._area.show(self._rows[chosen])
        return "break"

    def _clear_query(self) -> str:
        self._query.set("")
        return "break"

    def _slash_key(self, event: tk.Event) -> str | None:
        """A slash outside a text field moves the keyboard to the search box. Inside a text field it is typed as usual."""
        widget = event.widget
        if isinstance(widget, tk.Misc) and widget.winfo_class() in TEXT_FIELD_CLASSES:
            return None
        self.focus_search()
        return "break"
