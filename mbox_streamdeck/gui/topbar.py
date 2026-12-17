"""Top bar: title, device status pill, profile picker, undo, redo and save, brightness and text size."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from tkinter import ttk
from typing import Any

from mbox_streamdeck.gui.storage import FONT_SIZES

TITLE = "M Box Configuration"
BRIGHTNESS_STEP = 5
CONNECTED_TEXT = "Deck connected"
NOT_FOUND_TEXT = "No deck found"
UNKNOWN_TEXT = "Deck status unknown"
START_TEXT = "Start device"
STOP_TEXT = "Stop device"


def _noop(*_args: Any) -> None:
    return None


@dataclass
class TopBarActions:
    """Callbacks fired by the top bar. The editor replaces each one with its handler."""

    select_profile: Callable[[str], None] = _noop
    new_profile: Callable[[], None] = _noop
    duplicate_profile: Callable[[], None] = _noop
    rename_profile: Callable[[], None] = _noop
    delete_profile: Callable[[], None] = _noop
    import_profile: Callable[[], None] = _noop
    export_profile: Callable[[], None] = _noop
    undo: Callable[[], None] = _noop
    redo: Callable[[], None] = _noop
    save: Callable[[], None] = _noop
    brightness: Callable[[int], None] = _noop
    font_size: Callable[[str], None] = _noop
    toggle_device: Callable[[], None] = _noop
    check_device: Callable[[], None] = _noop
    export_diagnostics: Callable[[], None] = _noop


def snap_brightness(value: float | str) -> int:
    """Round to the nearest step of five and keep the result between 0 and 100."""
    stepped = round(float(value) / BRIGHTNESS_STEP) * BRIGHTNESS_STEP
    return max(0, min(100, int(stepped)))


class DevicePill(tk.Frame):
    """Status pill: a coloured dot and the device state. Its menu starts or stops the driver and exports diagnostics."""

    def __init__(self, master: tk.Misc, *, palette: dict[str, str], actions: TopBarActions) -> None:
        super().__init__(master, background=palette["pill"], bd=0, highlightthickness=1,
                         highlightbackground=palette["border"], highlightcolor=palette["border"])
        self._palette = palette
        self.clear_var = tk.BooleanVar(self, value=False)
        self._dot = tk.Canvas(self, width=10, height=10, background=palette["pill"], highlightthickness=0, bd=0)
        self._dot_item = self._dot.create_oval(1, 1, 9, 9, fill=palette["muted"], outline="")
        self._dot.pack(side="left", padx=(10, 0))
        self._button = ttk.Menubutton(self, style="Pill.TMenubutton", text=UNKNOWN_TEXT)
        self._button.pack(side="left")
        self.menu = tk.Menu(self._button, tearoff=False)
        self.menu.add_command(label=START_TEXT, command=lambda: actions.toggle_device())
        self.menu.add_checkbutton(label="Clear screens before starting", variable=self.clear_var)
        self.menu.add_command(label="Check now", command=lambda: actions.check_device())
        self.menu.add_separator()
        self.menu.add_command(label="Export diagnostics...", command=lambda: actions.export_diagnostics())
        self._button["menu"] = self.menu

    def set_present(self, present: bool | None) -> None:
        """True when the deck is plugged in, False when it is not, None when the check cannot run."""
        if present is True:
            text, dot = CONNECTED_TEXT, self._palette["ok"]
        elif present is False:
            text, dot = NOT_FOUND_TEXT, self._palette["muted"]
        else:
            text, dot = UNKNOWN_TEXT, self._palette["muted"]
        self._button.configure(text=text)
        self._dot.itemconfigure(self._dot_item, fill=dot)

    def set_running(self, running: bool) -> None:
        self.menu.entryconfigure(0, label=STOP_TEXT if running else START_TEXT)

    def text(self) -> str:
        return str(self._button.cget("text"))

    def dot_color(self) -> str:
        return str(self._dot.itemcget(self._dot_item, "fill"))


class TopBar(ttk.Frame):
    """Two rows. Top: title, device pill, Undo, Redo, Save. Below: profile picker, brightness and text size."""

    def __init__(self, master: tk.Misc, *, palette: dict[str, str], actions: TopBarActions | None = None) -> None:
        super().__init__(master, padding=(14, 10, 14, 6))
        self._actions = actions if actions is not None else TopBarActions()
        self._brightness = 100
        self._font_size = "Medium"
        self._syncing = False
        self._size_buttons: dict[str, ttk.Button] = {}
        self._build_first_row(palette)
        self._build_second_row()
        self.set_history(can_undo=False, can_redo=False)
        self.set_dirty(False)
        self.set_device(None)
        self.set_brightness(100)
        self.set_font_size("Medium")

    def _build_first_row(self, palette: dict[str, str]) -> None:
        row = ttk.Frame(self)
        row.pack(fill="x")
        ttk.Label(row, text=TITLE, style="Title.TLabel").pack(side="left")
        self.pill = DevicePill(row, palette=palette, actions=self._actions)
        self.pill.pack(side="left", padx=(16, 0))
        self.save_button = ttk.Button(row, text="Save", command=lambda: self._actions.save())
        self.redo_button = ttk.Button(row, text="Redo", command=lambda: self._actions.redo())
        self.undo_button = ttk.Button(row, text="Undo", command=lambda: self._actions.undo())
        for button in (self.save_button, self.redo_button, self.undo_button):
            button.pack(side="right", padx=(8, 0))

    def _build_second_row(self) -> None:
        row = ttk.Frame(self)
        row.pack(fill="x", pady=(10, 0))
        # Only the brightness slider gives way on a narrow window. The profile picker and the text size buttons keep their
        # widths, so the brightness readout stays visible at the 980 px minimum.
        # The brightness cell keeps a floor: the slider (96 px), the label and the readout, plus the 22 px margins.
        row.columnconfigure(1, weight=1, minsize=265)
        profile = ttk.Frame(row)
        profile.grid(row=0, column=0, sticky="w")
        ttk.Label(profile, text="Profile", style="Muted.TLabel").pack(side="left", padx=(0, 8))
        self.profile_box = ttk.Combobox(profile, state="readonly", width=18)
        self.profile_box.pack(side="left")
        self.profile_box.bind("<<ComboboxSelected>>", self._on_profile_chosen)
        self.profile_menu = tk.Menu(row, tearoff=False)
        self.profile_menu.add_command(label="New profile...", command=lambda: self._actions.new_profile())
        self.profile_menu.add_command(label="Duplicate profile...", command=lambda: self._actions.duplicate_profile())
        self.profile_menu.add_command(label="Rename profile...", command=lambda: self._actions.rename_profile())
        self.profile_menu.add_command(label="Delete profile...", command=lambda: self._actions.delete_profile())
        self.profile_menu.add_separator()
        self.profile_menu.add_command(label="Import profile...", command=lambda: self._actions.import_profile())
        self.profile_menu.add_command(label="Export profile...", command=lambda: self._actions.export_profile())
        manage = ttk.Menubutton(profile, text="Manage", style="Tool.TMenubutton", menu=self.profile_menu)
        manage.pack(side="left", padx=(6, 0))

        light = ttk.Frame(row)
        light.grid(row=0, column=1, sticky="ew", padx=22)
        light.columnconfigure(1, weight=1, minsize=96)
        ttk.Label(light, text="Brightness", style="Muted.TLabel").grid(row=0, column=0, padx=(0, 8))
        self.brightness_scale = ttk.Scale(light, from_=0, to=100, orient="horizontal", length=160,
                                          command=self._on_brightness_moved)
        self.brightness_scale.grid(row=0, column=1, sticky="ew")
        self.brightness_scale.bind("<Left>", lambda _event: self._nudge(-BRIGHTNESS_STEP))
        self.brightness_scale.bind("<Right>", lambda _event: self._nudge(BRIGHTNESS_STEP))
        self.brightness_label = ttk.Label(light, width=5, anchor="e", style="Muted.TLabel")
        self.brightness_label.grid(row=0, column=2, padx=(8, 0))

        text_group = ttk.Frame(row)
        text_group.grid(row=0, column=2, sticky="e")
        ttk.Label(text_group, text="Text size", style="Muted.TLabel").pack(side="left", padx=(0, 8))
        for size in FONT_SIZES:
            button = ttk.Button(text_group, text=size, command=partial(self._pick_size, size))
            button.pack(side="left")
            self._size_buttons[size] = button

    # Reading and updating

    def set_device(self, present: bool | None) -> None:
        self.pill.set_present(present)

    def set_running(self, running: bool) -> None:
        self.pill.set_running(running)

    def clear_screens(self) -> bool:
        return bool(self.pill.clear_var.get())

    def set_profiles(self, names: Iterable[str], active: str) -> None:
        self.profile_box.configure(values=list(names))
        self.profile_box.set(active)

    def profile(self) -> str:
        return str(self.profile_box.get())

    def profile_names(self) -> tuple[str, ...]:
        return tuple(str(name) for name in self.profile_box["values"])

    def set_history(self, *, can_undo: bool, can_redo: bool) -> None:
        self.undo_button.state(["!disabled"] if can_undo else ["disabled"])
        self.redo_button.state(["!disabled"] if can_redo else ["disabled"])

    def set_dirty(self, dirty: bool) -> None:
        self.save_button.configure(style="Accent.TButton" if dirty else "TButton")

    def set_brightness(self, value: int) -> None:
        self._brightness = snap_brightness(value)
        self._syncing = True
        try:
            self.brightness_scale.set(self._brightness)
        finally:
            self._syncing = False
        self.brightness_label.configure(text=f"{self._brightness}%")

    def brightness(self) -> int:
        return self._brightness

    def set_font_size(self, size: str) -> None:
        self._font_size = size
        for name, button in self._size_buttons.items():
            button.configure(style="Accent.TButton" if name == size else "TButton")

    def font_size(self) -> str:
        return self._font_size

    # Events

    def _on_profile_chosen(self, _event: tk.Event) -> None:
        self._actions.select_profile(self.profile())

    def _pick_size(self, size: str) -> None:
        self.set_font_size(size)
        self._actions.font_size(size)

    def _on_brightness_moved(self, raw: str) -> None:
        if self._syncing:
            return
        previous = self._brightness
        self.set_brightness(snap_brightness(raw))
        if self._brightness != previous:
            self._actions.brightness(self._brightness)

    def _nudge(self, delta: int) -> str:
        """Arrow keys move the slider one step. Returning 'break' stops the slider's own one-unit step."""
        previous = self._brightness
        self.set_brightness(self._brightness + delta)
        if self._brightness != previous:
            self._actions.brightness(self._brightness)
        return "break"
