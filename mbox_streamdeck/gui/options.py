"""Option form for one catalog action. Fields come from ActionSpec.options; validation is actions.normalize_options."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from tkinter import ttk
from typing import Any

from mbox_streamdeck import actions

INT_DEFAULT_FROM = 0
INT_DEFAULT_TO = 999999
WRAP_MARGIN = 8  # help and error text wrap inside the form, with a little room left at the right edge
MIN_WRAP = 160  # narrower than this, wrapped text would break into single words


@dataclass
class _Field:
    option: actions.Option
    read: Callable[[], Any]
    anchor: tk.Misc
    error: ttk.Label


def _display(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return "\n".join(str(item) for item in value)
    return "" if value is None else str(value)


def _as_int(text: str) -> Any:
    """Whole numbers become ints; anything else is passed on as text so the normaliser reports it."""
    try:
        return int(text.strip())
    except ValueError:
        return text


class OptionForm(ttk.Frame):
    """Fields for the options of one action. Every edit refreshes the inline errors, then calls on_change."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        palette: Mapping[str, str],
        on_change: Callable[[], None],
        browse: Callable[[], str | None] | None = None,
        profiles: Callable[[], Sequence[str]] | None = None,
    ) -> None:
        super().__init__(master, style="Panel.TFrame")
        self._palette = dict(palette)
        self._on_change = on_change
        self._browse = browse
        self._profiles = profiles or (lambda: [])
        self._spec: actions.ActionSpec | None = None
        self._fields: dict[str, _Field] = {}
        self._wrapped: list[ttk.Label] = []
        self._building = False
        self.bind("<Configure>", self._fit_wraps, add="+")

    @property
    def spec(self) -> actions.ActionSpec | None:
        return self._spec

    def show(self, spec: actions.ActionSpec | None, options: Mapping[str, Any] | None = None) -> None:
        """Rebuild the fields for spec, filled with options (defaults for anything missing)."""
        self._building = True
        try:
            for child in self.winfo_children():
                child.destroy()
            self._fields = {}
            self._wrapped = []
            self._spec = spec
            if spec is None:
                return
            if not spec.options:
                ttk.Label(self, text="This action has no settings.", style="Panel.Muted.TLabel").pack(anchor="w", pady=(8, 0))
                return
            values = {**actions.default_options(spec), **dict(options or {})}
            for option in spec.options:
                self._add_field(option, values.get(option.name))
        finally:
            self._building = False
        self._refresh()

    def values(self) -> dict[str, Any]:
        """Raw values as the widgets hold them. Use options() for normalised values."""
        return {name: field.read() for name, field in self._fields.items()}

    def errors(self) -> dict[str, str]:
        """Message for each invalid field. Empty when every field passes."""
        messages: dict[str, str] = {}
        for name, field in self._fields.items():
            message = self._field_error(field)
            if message:
                messages[name] = message
        return messages

    def options(self) -> dict[str, Any]:
        """Normalised options. Raises ValueError with the first problem when a field is invalid."""
        if self._spec is None:
            return {}
        return actions.normalize_options(self._spec, self.values())

    def _add_field(self, option: actions.Option, value: Any) -> None:
        ttk.Label(self, text=option.label, style="Panel.TLabel").pack(anchor="w", fill="x", pady=(10, 2))
        widget, read = self._make_widget(option, value)
        widget.pack(anchor="w", fill="x")
        anchor: tk.Misc = widget
        if option.help:
            help_label = ttk.Label(self, text=option.help, style="Panel.Muted.TLabel", justify="left",
                                   wraplength=self._wrap_width())
            help_label.pack(anchor="w", fill="x", pady=(3, 0))
            self._wrapped.append(help_label)
            anchor = help_label
        error = ttk.Label(self, text="", style="Panel.Error.TLabel", justify="left", wraplength=self._wrap_width())
        self._wrapped.append(error)
        self._fields[option.name] = _Field(option, read, anchor, error)

    def _make_widget(self, option: actions.Option, value: Any) -> tuple[tk.Misc, Callable[[], Any]]:
        kind = option.kind
        if kind == "bool":
            var = tk.BooleanVar(self, value=bool(value))
            var.trace_add("write", self._changed)
            return ttk.Checkbutton(self, text="Enabled", variable=var, style="Panel.TCheckbutton"), var.get
        if kind in ("lines", "commands"):
            return self._text_box(_display(value))
        var = tk.StringVar(self, value=_display(value))
        var.trace_add("write", self._changed)
        if kind == "int":
            low = INT_DEFAULT_FROM if option.minimum is None else option.minimum
            high = INT_DEFAULT_TO if option.maximum is None else option.maximum
            spin = ttk.Spinbox(self, from_=low, to=high, textvariable=var, width=12)
            return spin, lambda: _as_int(var.get())
        if kind == "choice":
            combo = ttk.Combobox(self, values=list(option.choices), state="readonly", textvariable=var)
            return combo, var.get
        if kind == "profile":
            combo = ttk.Combobox(self, values=list(self._profiles()), textvariable=var)
            return combo, var.get
        if kind == "path" and self._browse is not None:
            row = ttk.Frame(self, style="Panel.TFrame")
            ttk.Entry(row, textvariable=var).pack(side="left", fill="x", expand=True)
            ttk.Button(row, text="Browse...", command=lambda: self._pick_path(var)).pack(side="left", padx=(6, 0))
            return row, var.get
        return ttk.Entry(self, textvariable=var), var.get

    def _text_box(self, text: str) -> tuple[tk.Misc, Callable[[], str]]:
        palette = self._palette
        row = ttk.Frame(self, style="Panel.TFrame")
        box = tk.Text(
            row,
            height=4,
            width=30,
            wrap="none",
            undo=True,
            relief="flat",
            borderwidth=0,
            highlightthickness=1,
            padx=6,
            pady=4,
            background=palette["field"],
            foreground=palette["text"],
            insertbackground=palette["text"],
            highlightbackground=palette["border"],
            highlightcolor=palette["accent"],
            selectbackground=palette["accent"],
        )
        scroll = ttk.Scrollbar(row, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        # The scrollbar is packed first so a narrow form squeezes the text box, never the scrollbar.
        scroll.pack(side="right", fill="y")
        box.pack(side="left", fill="x", expand=True)
        box.insert("1.0", text)
        box.edit_modified(False)
        box.bind("<<Modified>>", self._text_modified)
        return row, lambda: box.get("1.0", "end-1c")

    def _pick_path(self, var: tk.StringVar) -> None:
        if self._browse is None:
            return
        chosen = self._browse()
        if chosen:
            var.set(chosen)

    def _text_modified(self, event: tk.Event) -> None:
        widget = event.widget
        if widget.edit_modified():
            widget.edit_modified(False)
            self._changed()

    def _changed(self, *_args: object) -> None:
        if self._building:
            return
        self._refresh()
        self._on_change()

    def _refresh(self) -> None:
        for field in self._fields.values():
            message = self._field_error(field)
            field.error.configure(text=message)
            if message and not field.error.winfo_manager():
                field.error.pack(anchor="w", fill="x", pady=(3, 0), after=field.anchor)
            elif not message and field.error.winfo_manager():
                field.error.pack_forget()

    def _field_error(self, field: _Field) -> str:
        if self._spec is None:
            return ""
        try:
            actions.normalize_options(self._spec, {field.option.name: field.read()})
        except ValueError as error:
            return str(error)
        return ""

    def _wrap_width(self) -> int:
        """Pixels the help and error text may fill. Before the form has a size, the narrowest width is used."""
        width = self.winfo_width()
        if width <= 1:
            return MIN_WRAP
        return max(MIN_WRAP, width - WRAP_MARGIN)

    def _fit_wraps(self, event: tk.Event) -> None:
        """Re-wrap the help and error text to the form's width, so a narrow window keeps every word on screen."""
        width = max(MIN_WRAP, event.width - WRAP_MARGIN)
        for label in self._wrapped:
            label.configure(wraplength=width)
