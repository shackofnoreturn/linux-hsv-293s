"""Edits made from the deck, the actions panel, the inspector and the top bar.

Every edit goes through one method here. A rejected edit (ValueError from the Document) is reported to the activity feed
and changes nothing. Dialogs, the selection and the feed are injected, so this module has no Tk widgets and is testable.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from mbox_streamdeck.gui.layouts import layout_keys
from mbox_streamdeck.gui.model import Change
from mbox_streamdeck.gui.runtime import DeckBridge, PressResult, RunResult
from mbox_streamdeck.gui.storage import MAX_IMAGE_BYTES, SIDE_WIDGETS

if TYPE_CHECKING:
    from mbox_streamdeck.gui.deck import Tile
    from mbox_streamdeck.gui.dialogs import Dialogs
    from mbox_streamdeck.gui.model import Document
    from mbox_streamdeck.gui.profiles import ProfileManager

PICTURE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
IMAGE_TYPES = [("Images", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"), ("All files", "*")]
PATH_TYPES = [("All files", "*")]
LAYOUT_TEXT = (
    "Replace all keys with the {name} layout? Side displays and brightness stay as they are. "
    "Undo (Ctrl+Z) brings the old keys back."
)
RUN_TEXT = "Run the action on key {position} now? Programs and commands run on this computer."
FULL_TEXT = "The deck has no empty key. Select a key to replace its action."


class Feed(Protocol):
    def add(self, message: str, *, level: str = "info") -> None: ...


def picture_problem(path: str) -> str | None:
    """Why a file cannot be used as a key picture, or None when it can. Checked before the edit, not at save time."""
    source = Path(path)
    if source.suffix.lower() not in PICTURE_SUFFIXES:
        return "use a PNG, JPEG, WebP, BMP or GIF picture"
    if not source.is_file():
        return "the file does not exist"
    if source.stat().st_size > MAX_IMAGE_BYTES:
        return f"the picture is larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB"
    return None


class Editing:
    """Applies one user action to the open profile and reports each Change to on_change."""

    def __init__(
        self,
        *,
        profiles: ProfileManager,
        bridge: DeckBridge,
        dialogs: Dialogs,
        feed: Feed,
        on_change: Callable[[Change], None],
        selected: Callable[[], Tile | None],
        select: Callable[[Tile | None], None],
    ) -> None:
        self._profiles = profiles
        self._bridge = bridge
        self._dialogs = dialogs
        self._feed = feed
        self._on_change = on_change
        self._selected = selected
        self._select = select

    @property
    def _document(self) -> Document:
        return self._profiles.document

    # Deck and actions panel

    def cycle_side(self, index: int) -> None:
        """A click on a side display moves it to the next widget in SIDE_WIDGETS."""
        current = self._document.side_widgets[index]
        following = SIDE_WIDGETS[(SIDE_WIDGETS.index(current) + 1) % len(SIDE_WIDGETS)]
        self._edit("Side display", lambda: self._document.set_side_widget(index, following))

    def swap_keys(self, first: str, second: str) -> None:
        self._edit("Swap keys", lambda: self._document.swap_keys(first, second))

    def swap_sides(self, first: int, second: int) -> None:
        self._edit("Swap side displays", lambda: self._document.swap_side_widgets(first, second))

    def clear_key(self, position: str) -> None:
        self._edit("Clear key", lambda: self._document.clear_key(position))

    def drop_action(self, action_id: str, position: str) -> None:
        """An action dropped on a key gets its default options and the key is selected."""
        self._select(("key", position))
        self._edit("Assign action", lambda: self._document.assign_action(position, action_id))

    def activate_action(self, action_id: str) -> None:
        """Enter on an action in the panel fills the selected key, or the first empty key when no key is selected."""
        tile = self._selected()
        if tile is not None and tile[0] == "key":
            position = str(tile[1])
        else:
            found = self._document.next_empty("")
            if found is None:
                self._feed.add(FULL_TEXT, level="warn")
                return
            position = found
            self._select(("key", position))
        self._edit("Assign action", lambda: self._document.assign_action(position, action_id))

    def apply_layout(self, name: str) -> None:
        """Replace the keys with a starter layout, after the user confirms. Undo restores the old keys."""
        if not self._dialogs.confirm("Apply layout", LAYOUT_TEXT.format(name=name)):
            return
        label = f"Apply {name} layout"
        self._edit(label, lambda: self._document.apply_layout(layout_keys(name), label=label))

    # Top bar

    def undo(self) -> None:
        result = self._document.undo()
        if result is not None:
            label, change = result
            self._feed.add(f"Undid: {label}")
            self._on_change(change)

    def redo(self) -> None:
        result = self._document.redo()
        if result is not None:
            label, change = result
            self._feed.add(f"Redid: {label}")
            self._on_change(change)

    def save(self) -> None:
        if not self._document.dirty:
            return
        if self._profiles.flush():
            self._feed.add(f"Saved profile {self._profiles.active}")
        self._on_change(Change())  # the top bar shows the new saved state

    def set_brightness(self, value: int) -> None:
        self._edit("Brightness", lambda: self._document.set_brightness(value))

    def set_font_size(self, size: str) -> None:
        self._edit("Text size", lambda: self._document.set_font_size(size))

    # Inspector

    def apply_entry(self, position: str, action_id: str, options: dict[str, Any], label: str | None) -> None:
        """Apply the inspector draft. A custom picture on the key is kept."""
        self._edit("Apply", lambda: self._document.assign_action(position, action_id, options, label=label))

    def duplicate_key(self, source: str, target: str) -> None:
        if self._edit("Duplicate key", lambda: self._document.duplicate_key(source, target)):
            self._select(("key", target))

    def set_picture(self, position: str, path: str | None) -> None:
        """A custom picture, or None for the bundled icon of the key's action."""
        if path is not None:
            problem = picture_problem(path)
            if problem is not None:
                self._feed.add(f"Picture not used: {problem}", level="error")
                return
        self._edit("Picture", lambda: self._document.set_image(position, path))

    def set_side(self, index: int, value: str) -> None:
        self._edit("Side display", lambda: self._document.set_side_widget(index, value))

    def next_empty(self, position: str) -> str | None:
        return self._document.next_empty(position)

    def pick_picture(self) -> str | None:
        return self._dialogs.open_file("Choose a picture", IMAGE_TYPES)

    def pick_path(self) -> str | None:
        return self._dialogs.open_file("Choose a file", PATH_TYPES)

    def test_press(self, position: str) -> PressResult:
        """Describes what a press would run. BridgeError propagates; the inspector shows its message."""
        return self._bridge.test_press(position)

    def run_now(self, position: str) -> RunResult | None:
        """Run the key's runnable effects after the user confirms. None when the user declines."""
        if not self._dialogs.confirm("Run key now", RUN_TEXT.format(position=position), ok="Run"):
            return None
        result = self._bridge.run_now(position)  # BridgeError propagates; the inspector shows its message
        for line in result.started:
            self._feed.add(f"Ran: {line}")
        for line in result.skipped:
            self._feed.add(f"Not run from the editor: {line}", level="warn")
        for line in result.errors:
            self._feed.add(f"Could not run: {line}", level="error")
        return result

    # Helpers

    def _edit(self, label: str, action: Callable[[], Change]) -> bool:
        """Run one document edit. A rejected edit is reported to the feed and the profile stays as it was."""
        try:
            change = action()
        except ValueError as error:
            self._feed.add(f"{label}: {error}", level="error")
            return False
        self._on_change(change)
        return True
