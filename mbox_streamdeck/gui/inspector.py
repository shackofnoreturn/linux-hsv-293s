"""Inspector: edits the one key or side display selected on the deck.

It shows the action and its options, the label, the picture, a preview, the test and run controls, and the side display
choice. Every change goes through InspectorActions, so this module never touches the document or the runtime itself.
"""

from __future__ import annotations

import datetime as dt
import tkinter as tk
from collections.abc import Callable, Mapping
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from mbox_streamdeck import actions
from mbox_streamdeck.gui.catalog import action_for_choice, choice_label, choices
from mbox_streamdeck.gui.deck import Rect, Tile, label_for, rounded
from mbox_streamdeck.gui.icons import IconCache
from mbox_streamdeck.gui.inspector_model import (  # re-exported: the tests and the app import these names from this module
    BUNDLED,
    InspectorActions,
    Shown,
    _without_picture,
    comparable,
    custom_picture,
    label_text,
    mapped_action,
    press_summary,
    run_summary,
    screen_text,
)
from mbox_streamdeck.gui.layouts import entry_for_action
from mbox_streamdeck.gui.model import MAX_LABEL_LENGTH
from mbox_streamdeck.gui.options import OptionForm
from mbox_streamdeck.gui.previews import PreviewCache
from mbox_streamdeck.gui.runtime import BridgeError
from mbox_streamdeck.gui.scroll import ScrollArea
from mbox_streamdeck.gui.storage import SIDE_WIDGETS

PREVIEW_SIZE = 224
PREVIEW_FACE = Rect(8, 8, PREVIEW_SIZE - 8, PREVIEW_SIZE - 8)
PREVIEW_RADIUS = 14
PICTURE_INSET = 5
PICTURE_SIZE = PREVIEW_FACE.size - 2 * PICTURE_INSET
HEADER_ICON = 32
HINT_TEXT = "Select a key or side display on the deck to edit it."
EMPTY_TITLE = "Empty key"
SIDE_TITLE = "Side display"
NO_CHOICE = ""
CHOOSE_ACTION = "Choose an action for this key."
TOO_LONG = f"Label must be {MAX_LABEL_LENGTH} characters or fewer."
EMPTY_TEXT = "+ Empty"
# Wrapped text (hint, status, result, side note) fills the panel width minus the body's 12 px margins and some air.
TEXT_INSET = 32
MIN_TEXT_WRAP = 160  # narrower than this, wrapped text would break into single words


def _bind_return(widget: tk.Misc, callback: Callable[[], Any]) -> None:
    """Return in a single-line field applies the draft. Text boxes keep Return for new lines."""
    for child in widget.winfo_children():
        if isinstance(child, (ttk.Entry, ttk.Spinbox, ttk.Combobox)):
            child.bind("<Return>", lambda _event: callback(), add="+")
        _bind_return(child, callback)


class Inspector(ttk.Frame):
    """Editor for the selected deck tile. Key edits stay in the draft until Apply; pictures, side displays and tests act at once."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        palette: Mapping[str, str],
        icons: IconCache,
        callbacks: InspectorActions | None = None,
        fonts: Mapping[str, tkfont.Font] | None = None,
        clock: Callable[[], dt.datetime] = dt.datetime.now,
    ) -> None:
        super().__init__(master, style="Panel.TFrame", padding=(12, 10, 8, 8))
        self._palette = dict(palette)
        self._icons = icons
        self._cb = callbacks if callbacks is not None else InspectorActions()
        self._clock = clock
        default = tkfont.nametofont("TkDefaultFont", root=self)
        self._small = (fonts or {}).get("small", default)
        self._previews = PreviewCache(self)
        self._choices = choices()
        self._choice_labels = [NO_CHOICE] + [label for label, _spec in self._choices]
        self._tile: Tile | None = None
        self._entry: dict[str, Any] | None = None
        self._mapped: tuple[actions.ActionSpec, dict[str, Any]] | None = None
        self._spec: actions.ActionSpec | None = None
        self._frame: Any = None
        self._font_size = "Medium"
        self._label_var = tk.StringVar(self)
        self._syncing = False
        self._key_photo: Any = None
        self._side_photo: Any = None
        self._side_name = "Off"
        self._wrapped: list[ttk.Label] = []
        self._build()

    def _build(self) -> None:
        self._header = ttk.Frame(self, style="Panel.TFrame")
        self._header_icon = tk.Label(self._header, background=self._palette["panel"], borderwidth=0)
        self._header_icon.pack(side="left", padx=(0, 10))
        texts = ttk.Frame(self._header, style="Panel.TFrame")
        texts.pack(side="left", fill="x", expand=True)
        self._title = ttk.Label(texts, style="Heading.TLabel")
        self._title.pack(anchor="w")
        self._subtitle = ttk.Label(texts, style="Panel.Muted.TLabel")
        self._subtitle.pack(anchor="w")
        self._area = ScrollArea(self, background=self._palette["panel"], style="Panel.TFrame")
        self._area.pack(fill="both", expand=True)
        self._area.inner.bind("<Configure>", self._fit_text, add="+")
        self._hint = ttk.Label(self._area.inner, text=HINT_TEXT, style="Panel.Muted.TLabel",
                               wraplength=MIN_TEXT_WRAP, justify="left")
        self._wrapped.append(self._hint)
        self._build_key_box()
        self._build_side_box()
        self._set_mode("none")

    def _build_key_box(self) -> None:
        box = ttk.Frame(self._area.inner, style="Panel.TFrame")
        self._key_box = box
        ttk.Label(box, text="Action", style="Panel.TLabel").pack(anchor="w")
        self._action_box = ttk.Combobox(box, state="readonly", values=self._choice_labels, width=34)
        self._action_box.pack(anchor="w", fill="x")
        self._action_box.bind("<<ComboboxSelected>>", self._on_action_chosen)
        self._form = OptionForm(box, palette=self._palette, on_change=self._on_form_changed,
                                browse=lambda: self._cb.pick_path(), profiles=lambda: self._cb.profile_names())
        self._form.pack(anchor="w", fill="x")
        ttk.Label(box, text="Label", style="Panel.TLabel").pack(anchor="w", pady=(12, 2))
        row = ttk.Frame(box, style="Panel.TFrame")
        row.pack(fill="x")
        self._label_entry = ttk.Entry(row, textvariable=self._label_var)
        self._label_entry.pack(side="left", fill="x", expand=True)
        self._label_entry.bind("<Return>", lambda _event: self.apply_draft())
        self._count = ttk.Label(row, width=6, anchor="e", style="Panel.Muted.TLabel")
        self._count.pack(side="left", padx=(8, 0))
        self._label_var.trace_add("write", self._on_label_typed)
        self._key_canvas = tk.Canvas(box, width=PREVIEW_SIZE, height=PREVIEW_SIZE, highlightthickness=0,
                                     borderwidth=0, background=self._palette["panel"])
        self._key_canvas.pack(anchor="w", pady=(12, 0))
        pictures = ttk.Frame(box, style="Panel.TFrame")
        pictures.pack(anchor="w", pady=(6, 0))
        self._picture_button = ttk.Button(pictures, text="Picture...", command=self._choose_picture)
        self._picture_button.pack(side="left")
        self._remove_button = ttk.Button(pictures, text="Remove picture", command=self._remove_picture)
        self._remove_button.pack(side="left", padx=(8, 0))
        buttons = ttk.Frame(box, style="Panel.TFrame")
        buttons.pack(fill="x", pady=(12, 0))
        # Apply spans the row; Duplicate and Clear key share the row below, so nothing clips at 980 px.
        buttons.columnconfigure((0, 1), weight=1, uniform="actions")
        self._apply_button = ttk.Button(buttons, text="Apply", style="Accent.TButton", command=self.apply_draft)
        self._apply_button.grid(row=0, column=0, columnspan=2, sticky="ew")
        self._duplicate_button = ttk.Button(buttons, text="Duplicate", command=self._duplicate)
        self._duplicate_button.grid(row=1, column=0, sticky="ew", padx=(0, 3), pady=(6, 0))
        self._clear_button = ttk.Button(buttons, text="Clear key", command=self._clear)
        self._clear_button.grid(row=1, column=1, sticky="ew", padx=(3, 0), pady=(6, 0))
        tests = ttk.Frame(box, style="Panel.TFrame")
        tests.pack(anchor="w", pady=(8, 0))
        self._test_button = ttk.Button(tests, text="Test press", command=self._test_press)
        self._test_button.pack(side="left")
        self._run_button = ttk.Button(tests, text="Run now...", command=self._run_now)
        self._run_button.pack(side="left", padx=(8, 0))
        self._status = ttk.Label(box, text="", style="Panel.Error.TLabel", wraplength=MIN_TEXT_WRAP, justify="left")
        self._status.pack(anchor="w", fill="x", pady=(8, 0))
        self._result = ttk.Label(box, text="", style="Panel.Muted.TLabel", wraplength=MIN_TEXT_WRAP, justify="left")
        self._result.pack(anchor="w", fill="x", pady=(4, 0))
        self._wrapped += [self._status, self._result]

    def _build_side_box(self) -> None:
        box = ttk.Frame(self._area.inner, style="Panel.TFrame")
        self._side_box = box
        ttk.Label(box, text="Shows", style="Panel.TLabel").pack(anchor="w")
        self._side_choice = ttk.Combobox(box, state="readonly", values=list(SIDE_WIDGETS), width=20)
        self._side_choice.pack(anchor="w")
        self._side_choice.bind("<<ComboboxSelected>>", self._on_side_chosen)
        self._side_canvas = tk.Canvas(box, width=PREVIEW_SIZE, height=PREVIEW_SIZE, highlightthickness=0,
                                      borderwidth=0, background=self._palette["panel"])
        self._side_canvas.pack(anchor="w", pady=(12, 0))
        note = ttk.Label(box, text="Clock and Date follow the time. Memory, CPU and Audio are shown by name here.",
                         style="Panel.Muted.TLabel", wraplength=MIN_TEXT_WRAP, justify="left")
        note.pack(anchor="w", fill="x", pady=(10, 0))
        self._wrapped.append(note)

    def _set_mode(self, mode: str) -> None:
        """mode is 'none', 'key' or 'side'. Only the matching box and header are packed."""
        for widget in (self._hint, self._key_box, self._side_box, self._header):
            widget.pack_forget()
        if mode == "none":
            self._hint.pack(anchor="w", padx=12, pady=12)
            return
        self._header.pack(fill="x", before=self._area)
        if mode == "key":
            self._key_box.pack(fill="x", padx=12, pady=(6, 12))
        else:
            self._side_box.pack(fill="x", padx=12, pady=(6, 12))

    def _fit_text(self, event: tk.Event) -> None:
        """Re-wrap the hint, status, result and side note to the panel width, so no text runs past the scrollbar."""
        width = max(MIN_TEXT_WRAP, event.width - TEXT_INSET)
        for label in self._wrapped:
            label.configure(wraplength=width)

    # Showing a tile

    def show(self, shown: Shown) -> None:
        """Show the selected tile. The draft is rebuilt only when the tile, or the entry apart from its picture, changed."""
        self._frame = shown.frame
        self._font_size = shown.font_size
        self._previews.set_base_dir(shown.base_dir)
        tile = shown.tile
        if tile is None:
            self._tile, self._entry, self._mapped, self._spec = None, None, None, None
            self._set_mode("none")
            return
        if tile[0] == "side":
            self._show_side(tile, shown.side_widget)
            return
        entry = None if shown.entry is None else dict(shown.entry)
        if tile != self._tile or _without_picture(entry) != _without_picture(self._entry):
            self._load_key(tile, entry)
        else:
            self._entry = entry
        self._refresh()

    def selected_tile(self) -> Tile | None:
        return self._tile

    def draft(self) -> dict[str, Any] | None:
        """The entry Apply would write, or None while the draft is invalid. Used by tests and the app."""
        candidate, _problem = self._candidate()
        return candidate

    def status_text(self) -> str:
        return str(self._status.cget("text"))

    def apply_enabled(self) -> bool:
        return bool(self._apply_button.instate(["!disabled"]))

    def _load_key(self, tile: Tile, entry: dict[str, Any] | None) -> None:
        """Start a fresh draft from a saved key: its action, its options and its label."""
        self._tile, self._entry = tile, entry
        self._set_mode("key")
        if entry is None:
            self._mapped = None
            self._set_draft_action(None, None)
            self._set_label("")
            return
        spec, options = mapped_action(entry)
        self._mapped = (spec, dict(options))
        self._set_draft_action(spec, options)
        self._set_label(str(entry.get("label") or ""))

    def _set_draft_action(self, spec: actions.ActionSpec | None, options: Mapping[str, Any] | None) -> None:
        self._spec = spec
        self._syncing = True
        try:
            self._action_box.set(NO_CHOICE if spec is None else choice_label(spec))
        finally:
            self._syncing = False
        self._form.show(spec, options)
        _bind_return(self._form, self.apply_draft)

    def _set_label(self, text: str) -> None:
        self._syncing = True
        try:
            self._label_var.set(text)
        finally:
            self._syncing = False

    # Draft edits

    def _on_action_chosen(self, _event: tk.Event | None = None) -> None:
        """Choosing an action fills the label when it was blank or still the old title, and the options."""
        spec = action_for_choice(self._action_box.get())
        previous = self._spec
        text = self._label_var.get()
        if spec is not None and (not text.strip() or (previous is not None and text == previous.title)):
            self._set_label(spec.title)
        same = spec is not None and self._mapped is not None and spec.id == self._mapped[0].id
        self._set_draft_action(spec, self._mapped[1] if same else None)
        self._refresh()

    def _on_label_typed(self, *_args: object) -> None:
        if not self._syncing:
            self._refresh()

    def _on_form_changed(self) -> None:
        self._refresh()

    def _draft(self) -> tuple[actions.ActionSpec, dict[str, Any], str | None]:
        """Action, normalised options and label of the draft. Raises ValueError with the first problem."""
        if self._spec is None:
            raise ValueError(CHOOSE_ACTION)
        raw = self._label_var.get()
        if len(raw) > MAX_LABEL_LENGTH:
            raise ValueError(TOO_LONG)
        return self._spec, self._form.options(), label_text(raw)

    def _candidate(self) -> tuple[dict[str, Any] | None, str]:
        """The entry Apply would write, or (None, problem) while the draft is not valid."""
        try:
            spec, options, label = self._draft()
            entry = entry_for_action(spec.id, options, label=label, image=custom_picture(self._entry))
        except ValueError as error:
            return None, str(error)
        return entry, ""

    def _changes(self, candidate: Mapping[str, Any]) -> bool:
        return comparable(candidate) != comparable(self._entry)

    def apply_draft(self) -> bool:
        """Apply the draft to the selected key. False when the draft is invalid or already matches the key."""
        if self._tile is None or self._tile[0] != "key":
            return False
        candidate, _problem = self._candidate()
        if candidate is None or not self._changes(candidate):
            return False
        spec, options, label = self._draft()
        self._cb.apply(str(self._tile[1]), spec.id, options, label)
        return True

    def _refresh(self) -> None:
        """Recompute validity, button states, the counter, the preview and the header for the selected key."""
        if self._tile is None or self._tile[0] != "key":
            return
        position = str(self._tile[1])
        candidate, problem = self._candidate()
        applicable = candidate is not None and self._changes(candidate)
        has_entry = self._entry is not None
        self._status.configure(text="" if candidate is not None else problem)
        self._apply_button.state(["!disabled"] if applicable else ["disabled"])
        free = self._cb.next_empty(position) if has_entry else None
        self._duplicate_button.state(["!disabled"] if free else ["disabled"])
        self._clear_button.state(["!disabled"] if has_entry else ["disabled"])
        self._picture_button.state(["!disabled"] if has_entry else ["disabled"])
        self._test_button.state(["!disabled"] if has_entry else ["disabled"])
        self._run_button.state(["!disabled"] if has_entry else ["disabled"])
        self._remove_button.state(["!disabled"] if custom_picture(self._entry) else ["disabled"])
        self._count.configure(text=f"{len(self._label_var.get())}/{MAX_LABEL_LENGTH}")
        shown = candidate if candidate is not None else self._entry
        frame = self._frame if comparable(shown) == comparable(self._entry) else None
        photo = self._previews.key(position, shown, frame, self._font_size, PICTURE_SIZE)
        self._key_photo = photo
        self._paint_preview(self._key_canvas, photo)
        spec = self._spec
        self._update_header(spec.title if spec else EMPTY_TITLE, label_for(self._tile), spec.icon if spec else None)

    # Side displays

    def tick(self) -> None:
        """Called about once a second by the app. Clock and Date side displays change with the time."""
        self._paint_side()

    def _show_side(self, tile: Tile, widget: str) -> None:
        if tile != self._tile:
            self._side_photo = None
        self._tile, self._entry, self._mapped, self._spec = tile, None, None, None
        self._side_name = widget if widget in SIDE_WIDGETS else "Off"
        self._set_mode("side")
        self._syncing = True
        try:
            self._side_choice.set(self._side_name)
        finally:
            self._syncing = False
        self._update_header(SIDE_TITLE, label_for(tile), None)
        self._paint_side()

    def _paint_side(self) -> None:
        if self._tile is None or self._tile[0] != "side":
            return
        photo = self._previews.side(int(self._tile[1]), self._side_name, self._font_size, PICTURE_SIZE, self._clock())
        if photo is self._side_photo:
            return
        self._side_photo = photo
        self._paint_preview(self._side_canvas, photo)

    def _on_side_chosen(self, _event: tk.Event | None = None) -> None:
        """Choosing what a side display shows applies at once. The app redraws the deck and calls show() again."""
        if self._syncing or self._tile is None or self._tile[0] != "side":
            return
        self._side_name = str(self._side_choice.get())
        self._side_photo = None
        self._cb.side_widget(int(self._tile[1]), self._side_name)
        self._paint_side()

    # Drawing

    def _paint_preview(self, canvas: tk.Canvas, photo: Any) -> None:
        """Draw a preview face. A None photo is an empty key: a dashed outline with the empty text."""
        canvas.delete("all")
        palette = self._palette
        centre = PREVIEW_SIZE // 2
        if photo is None:
            rounded(canvas, PREVIEW_FACE, PREVIEW_RADIUS, fill=palette["tile"], outline=palette["empty_line"],
                    width=1, dash=(4, 3))
            canvas.create_text(centre, centre, text=EMPTY_TEXT, fill=palette["muted"], font=self._small)
            return
        rounded(canvas, PREVIEW_FACE, PREVIEW_RADIUS, fill=palette["tile"], outline=palette["tile_edge"], width=1)
        canvas.create_image(centre, centre, image=photo)

    def _update_header(self, title: str, subtitle: str, icon_name: str | None) -> None:
        self._title.configure(text=title)
        self._subtitle.configure(text=subtitle)
        self._header_icon.configure(image=self._icons.get(icon_name, HEADER_ICON) if icon_name else "")

    # Picture, duplicate and clear. Each acts at once through the callbacks.

    def _key_position(self) -> str | None:
        """Position of the selected key, or None when a side display or nothing is selected."""
        if self._tile is None or self._tile[0] != "key":
            return None
        return str(self._tile[1])

    def _choose_picture(self) -> None:
        position = self._key_position()
        if position is None or self._entry is None:
            return
        path = self._cb.pick_picture()
        if path:
            self._cb.set_picture(position, str(path))

    def _remove_picture(self) -> None:
        position = self._key_position()
        if position is None or custom_picture(self._entry) is None:
            return
        self._cb.set_picture(position, None)

    def _duplicate(self) -> None:
        position = self._key_position()
        if position is None or self._entry is None:
            return
        target = self._cb.next_empty(position)
        if target is not None:
            self._cb.duplicate(position, target)

    def _clear(self) -> None:
        position = self._key_position()
        if position is None or self._entry is None:
            return
        self._cb.clear(position)

    # Test press and run now

    def _test_press(self) -> None:
        """Describes what a press would run. Nothing is executed."""
        position = self._key_position()
        if position is None or self._entry is None:
            return
        try:
            result = self._cb.test_press(position)
        except BridgeError as error:
            self._result.configure(text=str(error))
            return
        self._result.configure(text=press_summary(result))

    def _run_now(self) -> None:
        """The app confirms with the user and runs the key. None from the app means nothing was run."""
        position = self._key_position()
        if position is None or self._entry is None:
            return
        try:
            result = self._cb.run_now(position)
        except BridgeError as error:
            self._result.configure(text=str(error))
            return
        self._result.configure(text="Nothing was run." if result is None else run_summary(result))
