"""The editor application: builds the window and the collaborators, and wires them together.

Handlers that the window calls look up the collaborators on the app when they run, so the window can be built first.
Timers (deck frames, autosave) run from start() and are cancelled in close(). This module draws no widgets itself.
"""

from __future__ import annotations

import dataclasses
import tkinter as tk
from pathlib import Path
from typing import TYPE_CHECKING, Any

from mbox_streamdeck.gui.dialogs import TkDialogs
from mbox_streamdeck.gui.editing import Editing
from mbox_streamdeck.gui.feed import ActivityFeed
from mbox_streamdeck.gui.icons import IconCache
from mbox_streamdeck.gui.inspector import InspectorActions, Shown
from mbox_streamdeck.gui.profiles import ProfileManager
from mbox_streamdeck.gui.runtime import DeckBridge
from mbox_streamdeck.gui.session import DeviceSession
from mbox_streamdeck.gui.storage import ProfileStore
from mbox_streamdeck.gui.theme import apply_theme, dark_mode, make_fonts
from mbox_streamdeck.gui.topbar import TITLE, TopBarActions
from mbox_streamdeck.gui.window import EditorWindow, WindowActions

if TYPE_CHECKING:
    from mbox_streamdeck.gui.deck import Tile
    from mbox_streamdeck.gui.dialogs import Dialogs
    from mbox_streamdeck.gui.model import Change, Document

WINDOW_SIZE = "1180x760"
MIN_SIZE = (980, 640)
TICK_MS = 1000
AUTOSAVE_MS = 2000
CLOSE_TEXT = "The last changes could not be saved. Close the editor and lose them?"
KEEP_TEXT = "Key actions are running. Keep them running after the editor closes? Choose Stop device to end them now."


class EditorApp:
    """Owns the window and every collaborator. Build it, then call start() once the main loop is running."""

    def __init__(
        self,
        root: tk.Tk,
        config_path: Path,
        initial: dict[str, Any],
        *,
        dark: bool | None = None,
        dialogs: Dialogs | None = None,
        bridge: DeckBridge | None = None,
        session_options: dict[str, Any] | None = None,
    ) -> None:
        self._root = root
        self._closing = False
        self._started = False
        self._tick_id: str | None = None
        self._autosave_id: str | None = None
        self._frames: dict[str, Any] = {}
        self._shown: Shown | None = None  # the last Shown, frame removed, so an unchanged selection is not rebuilt
        fonts = make_fonts(root)
        palette = apply_theme(root, dark_mode() if dark is None else dark, fonts)
        icons = IconCache(root, placeholder_color=palette["border"])
        self._store = ProfileStore(config_path)
        self._dialogs: Dialogs = dialogs if dialogs is not None else TkDialogs(root)
        self._bridge = bridge if bridge is not None else DeckBridge()
        feed = ActivityFeed(root, palette=palette)
        root.title(TITLE)
        root.geometry(WINDOW_SIZE)
        root.minsize(*MIN_SIZE)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._window = EditorWindow(
            root, palette=palette, fonts=fonts, icons=icons, feed=feed, actions=self._window_actions()
        )
        self._profiles = ProfileManager(self._store, self._dialogs, feed=feed, on_change=self._profile_changed)
        self._editing = Editing(
            profiles=self._profiles,
            bridge=self._bridge,
            dialogs=self._dialogs,
            feed=feed,
            on_change=self._changed,
            selected=self._window.deck.selection,
            select=self._select_tile,
        )
        self._session = DeviceSession(
            root,
            config_path,
            feed=feed,
            dialogs=self._dialogs,
            on_switch=self._profiles.on_switch_request,
            on_presence=self._window.topbar.set_device,
            on_running=self._window.topbar.set_running,
            **(session_options or {}),
        )
        self._profiles.start(initial)  # raises ValueError or OSError before any widget is used
        self._load_keys()
        self._refresh_all()
        feed.add(f"Opened profile {self._profiles.active}")
        self._bind_keys()

    @property
    def window(self) -> EditorWindow:
        return self._window

    @property
    def profiles(self) -> ProfileManager:
        return self._profiles

    @property
    def editing(self) -> Editing:
        return self._editing

    @property
    def session(self) -> DeviceSession:
        return self._session

    @property
    def _document(self) -> Document:
        return self._profiles.document

    def _window_actions(self) -> WindowActions:
        """Every callback the window can fire, bound to the handlers on this app."""
        top = TopBarActions(
            select_profile=lambda name: self._profiles.switch(name),
            new_profile=lambda: self._profiles.new_profile(),
            duplicate_profile=lambda: self._profiles.duplicate_profile(),
            rename_profile=lambda: self._profiles.rename_profile(),
            delete_profile=lambda: self._profiles.delete_profile(),
            import_profile=lambda: self._profiles.import_profile(),
            export_profile=lambda: self._profiles.export_profile(),
            undo=lambda: self._editing.undo(),
            redo=lambda: self._editing.redo(),
            save=lambda: self._editing.save(),
            brightness=lambda value: self._editing.set_brightness(value),
            font_size=lambda size: self._editing.set_font_size(size),
            toggle_device=lambda: self._session.toggle(clear_screens=self._window.topbar.clear_screens()),
            check_device=lambda: self._session.check_now(),
            export_diagnostics=lambda: self._session.export_diagnostics(),
        )
        inspector = InspectorActions(
            apply=lambda position, action_id, options, label: self._editing.apply_entry(
                position, action_id, options, label
            ),
            clear=lambda position: self._editing.clear_key(position),
            duplicate=lambda source, target: self._editing.duplicate_key(source, target),
            next_empty=lambda position: self._editing.next_empty(position),
            pick_picture=lambda: self._editing.pick_picture(),
            set_picture=lambda position, path: self._editing.set_picture(position, path),
            side_widget=lambda index, value: self._editing.set_side(index, value),
            test_press=lambda position: self._editing.test_press(position),
            run_now=lambda position: self._editing.run_now(position),
            profile_names=lambda: self._profiles.names(),
            pick_path=lambda: self._editing.pick_path(),
        )
        return WindowActions(
            select=lambda _tile: self._show_selection(),
            side_cycle=lambda index: self._editing.cycle_side(index),
            swap_keys=lambda first, second: self._editing.swap_keys(first, second),
            swap_sides=lambda first, second: self._editing.swap_sides(first, second),
            clear=lambda position: self._editing.clear_key(position),
            drop_action=lambda action_id, position: self._editing.drop_action(action_id, position),
            activate_action=lambda action_id: self._editing.activate_action(action_id),
            apply_layout=lambda name: self._editing.apply_layout(name),
            top=top,
            inspector=inspector,
        )

    def _bind_keys(self) -> None:
        root = self._root
        root.bind("<Control-z>", self._key_undo)
        root.bind("<Control-y>", self._key_redo)
        root.bind("<Control-Z>", self._key_redo)
        root.bind("<Control-s>", self._key_save)
        root.bind("<Control-f>", self._key_find)

    @staticmethod
    def _typing(event: tk.Event) -> bool:
        """True when a text field has the keyboard. Ctrl+Z and Ctrl+Y then belong to that field."""
        return isinstance(event.widget, (tk.Entry, tk.Text))

    def _key_undo(self, event: tk.Event) -> str | None:
        if self._typing(event):
            return None
        self._editing.undo()
        return "break"

    def _key_redo(self, event: tk.Event) -> str | None:
        if self._typing(event):
            return None
        self._editing.redo()
        return "break"

    def _key_save(self, _event: tk.Event) -> str:
        self._editing.save()
        return "break"

    def _key_find(self, _event: tk.Event) -> str:
        self._window.panel.focus_search()
        return "break"

    # Start, timers and refresh

    def start(self) -> None:
        """Begin the device watch, start the driver on Linux and run the one-second timer. Runs once."""
        if self._started or self._closing:
            return
        self._started = True
        self._session.start_watching()
        self._session.auto_start()
        self._tick()

    def _tick(self) -> None:
        """Advance the live deck frames and repaint the side displays. Reschedules itself."""
        self._tick_id = self._root.after(TICK_MS, self._tick)
        before = self._frames
        self._frames = self._bridge.frames()
        self._window.deck.set_frames(self._frames)
        self._window.inspector.tick()
        tile = self._window.deck.selection()
        if tile is not None and tile[0] == "key":
            position = str(tile[1])
            changed = self._frames.get(position) != before.get(position)
            if changed and not self._window.inspector.apply_enabled():
                self._show_selection(force=True)  # the key preview shows the new frame; a pending draft is kept

    def _show_selection(self, *, force: bool = False) -> None:
        """Show the selected tile. Nothing is rebuilt when the selection is unchanged, so an unapplied draft survives."""
        shown = self._shown_for(self._window.deck.selection())
        stripped = dataclasses.replace(shown, frame=None)
        if not force and stripped == self._shown:
            return
        self._shown = stripped
        self._window.inspector.show(shown)

    def _shown_for(self, tile: Tile | None) -> Shown:
        document = self._document
        base = self._store.directory
        if tile is None:
            return Shown(font_size=document.font_size, base_dir=base)
        if tile[0] == "side":
            widget = document.side_widgets[int(tile[1])]
            return Shown(tile=tile, side_widget=widget, font_size=document.font_size, base_dir=base)
        position = str(tile[1])
        return Shown(
            tile=tile,
            entry=document.entry(position),
            frame=self._frames.get(position),
            font_size=document.font_size,
            base_dir=base,
        )

    def _select_tile(self, tile: Tile | None) -> None:
        self._window.deck.set_selection(tile)
        self._show_selection()

    def _load_keys(self) -> None:
        """Give the live runtime the keys of the open profile and read its frames once."""
        self._bridge.set_keys(self._document.keys())
        self._frames = self._bridge.frames()

    def _redraw_deck(self) -> None:
        document = self._document
        self._window.deck.set_profile(
            document.keys(),
            document.side_widgets,
            document.font_size,
            base_dir=self._store.directory,
            frames=self._frames,
        )

    def _refresh_all(self) -> None:
        """Redraw everything from the open profile. Used at startup and after the active profile changes."""
        self._window.topbar.set_profiles(self._profiles.names(), self._profiles.active)
        self._redraw_deck()
        self._show_selection(force=True)
        self._sync_topbar()

    def _sync_topbar(self) -> None:
        document = self._document
        topbar = self._window.topbar
        topbar.set_history(can_undo=document.can_undo, can_redo=document.can_redo)
        topbar.set_dirty(document.dirty)
        topbar.set_brightness(document.brightness)
        topbar.set_font_size(document.font_size)

    def _profile_changed(self) -> None:
        """The active profile changed: a switch, new, duplicate, rename, delete, import, or a failed switch."""
        self._load_keys()
        self._refresh_all()
        if self._document.dirty:
            self._schedule_autosave()

    def _changed(self, change: Change) -> None:
        """Redraw only what an edit touched, sync the top bar and schedule an autosave."""
        if change.keys:
            self._load_keys()
        if change.keys or change.sides or change.font:
            self._redraw_deck()
        if change.keys or change.sides:
            self._show_selection()
        self._sync_topbar()
        if not change.empty and self._document.dirty:
            self._schedule_autosave()

    # Saving and closing

    def _schedule_autosave(self) -> None:
        """Save about two seconds after the last edit. Each edit restarts the wait."""
        if self._autosave_id is not None:
            self._root.after_cancel(self._autosave_id)
        self._autosave_id = self._root.after(AUTOSAVE_MS, self._autosave)

    def _autosave(self) -> None:
        self._autosave_id = None
        if not self._closing:
            self._profiles.flush(quiet=True)  # a failure stays in the feed and the dirty mark stays on
            self._sync_topbar()

    def close(self) -> None:
        """Window close: save, confirm if needed, stop the timers and the device session, then destroy the window."""
        if self._closing:
            return
        self._closing = True
        self._cancel_timers()
        if not self._profiles.flush(quiet=True):
            if not self._dialogs.confirm("Close editor", CLOSE_TEXT, ok="Close", cancel="Keep editing"):
                self._closing = False
                self._resume_timers()
                return
        keep_running = False
        if self._session.running:
            keep_running = self._dialogs.confirm(
                "Keep device running?", KEEP_TEXT, ok="Keep running", cancel="Stop device"
            )
        self._session.shutdown(keep_running=keep_running)
        self._window.deck.destroy()
        self._root.destroy()

    def _cancel_timers(self) -> None:
        if self._tick_id is not None:
            self._root.after_cancel(self._tick_id)
            self._tick_id = None
        if self._autosave_id is not None:
            self._root.after_cancel(self._autosave_id)
            self._autosave_id = None

    def _resume_timers(self) -> None:
        """Restart the timers after a close was cancelled."""
        if self._started:
            self._tick()
        if self._document.dirty:
            self._schedule_autosave()
