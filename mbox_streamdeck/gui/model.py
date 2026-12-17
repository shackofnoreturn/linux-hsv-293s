"""Editable profile document: keys and settings with undo, redo, coalescing and dirty tracking. Tk-free."""

from __future__ import annotations

import copy
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from mbox_streamdeck import actions
from mbox_streamdeck.gui.layouts import entry_for_action, is_built_in_picture
from mbox_streamdeck.gui.storage import FONT_SIZES, SIDE_WIDGETS, blank_profile, normalize_profile

HISTORY_LIMIT = 200
COALESCE_SECONDS = 1.0
MAX_LABEL_LENGTH = 24


@dataclass(frozen=True)
class Change:
    """What one edit touched, so the UI redraws only that part."""

    keys: frozenset[str] = frozenset()
    sides: frozenset[int] = frozenset()
    brightness: bool = False
    font: bool = False

    @property
    def empty(self) -> bool:
        return not (self.keys or self.sides or self.brightness or self.font)


def diff(before: dict[str, Any], after: dict[str, Any]) -> Change:
    keys_before, keys_after = before["keys"], after["keys"]
    changed = frozenset(
        position for position in set(keys_before) | set(keys_after)
        if keys_before.get(position) != keys_after.get(position)
    )
    sides = frozenset(
        index for index, (old, new) in enumerate(zip(before["side_widgets"], after["side_widgets"])) if old != new
    )
    return Change(changed, sides, before["brightness"] != after["brightness"], before["font_size"] != after["font_size"])


class Document:
    """The profile being edited. Every edit is validated on a copy first, so a failed edit changes nothing."""

    def __init__(self, profile: dict[str, Any] | None = None, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._profile = normalize_profile({**(profile or blank_profile()), "version": 1})
        self._clock = clock
        self._undo: list[tuple[str, dict[str, Any]]] = []
        self._redo: list[tuple[str, dict[str, Any]]] = []
        self._coalesce: str | None = None
        self._coalesce_at = 0.0
        self._saved = _dump(self._profile)

    # Reading

    def profile(self) -> dict[str, Any]:
        """A copy of the whole profile, ready to save."""
        return copy.deepcopy(self._profile)

    def keys(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self._profile["keys"])

    def entry(self, position: str) -> dict[str, Any] | None:
        entry = self._profile["keys"].get(position)
        return copy.deepcopy(entry) if entry is not None else None

    @property
    def brightness(self) -> int:
        return self._profile["brightness"]

    @property
    def font_size(self) -> str:
        return self._profile["font_size"]

    @property
    def side_widgets(self) -> list[str]:
        return list(self._profile["side_widgets"])

    @property
    def dirty(self) -> bool:
        return _dump(self._profile) != self._saved

    def mark_saved(self) -> None:
        self._saved = _dump(self._profile)

    def adopt(self, profile: dict[str, Any]) -> None:
        """Replace the document with a profile that is already saved (after a load or a switch).

        History is cleared: undo snapshots from another profile, or with old switch targets, must not come back.
        """
        self._profile = normalize_profile({**profile, "version": 1})
        self._saved = _dump(self._profile)
        self._undo.clear()
        self._redo.clear()
        self._coalesce = None

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def undo_label(self) -> str | None:
        return self._undo[-1][0] if self._undo else None

    @property
    def redo_label(self) -> str | None:
        return self._redo[-1][0] if self._redo else None

    # Key edits

    def set_key(self, position: str, entry: dict[str, Any] | None, *, label: str = "Change key") -> Change:
        position = actions.validate_position(position)

        def mutate(profile: dict[str, Any]) -> None:
            if entry is None:
                profile["keys"].pop(position, None)
            else:
                profile["keys"][position] = copy.deepcopy(entry)

        return self._edit(label, mutate)

    def clear_key(self, position: str) -> Change:
        return self.set_key(position, None, label="Clear key")

    def assign_action(self, position: str, action_id: str, options: dict[str, Any] | None = None, *,
                      label: str | None = None) -> Change:
        """Put a catalog action on a key. A custom picture is kept; a bundled icon is swapped for the new action."""
        position = actions.validate_position(position)
        current = self._profile["keys"].get(position) or {}
        picture = current.get("image")
        custom = picture if picture and not is_built_in_picture(picture) else None
        entry = entry_for_action(action_id, options, label=label, image=custom)
        return self.set_key(position, entry, label="Assign action")

    def set_label(self, position: str, text: str) -> Change:
        position = actions.validate_position(position)
        if len(text) > MAX_LABEL_LENGTH:
            raise ValueError(f"Label must be {MAX_LABEL_LENGTH} characters or fewer")

        def mutate(profile: dict[str, Any]) -> None:
            if position not in profile["keys"]:
                raise ValueError(f"No key at {position}")
            profile["keys"][position]["label"] = text

        return self._edit("Rename key", mutate, coalesce=f"label:{position}")

    def set_image(self, position: str, image: str | None) -> Change:
        """Set a custom picture, or None to return to the bundled icon of the key's action."""
        position = actions.validate_position(position)
        current = self._profile["keys"].get(position)
        if current is None:
            raise ValueError(f"No key at {position}")
        if image is None:
            spec = actions.action_for_key(current)
            image = entry_for_action(spec.id)["image"] if spec else None

        def mutate(profile: dict[str, Any]) -> None:
            profile["keys"][position]["image"] = image

        return self._edit("Change picture", mutate)

    def swap_keys(self, first: str, second: str) -> Change:
        first, second = actions.validate_position(first), actions.validate_position(second)
        if first == second:
            return Change()

        def mutate(profile: dict[str, Any]) -> None:
            keys = profile["keys"]
            moved_first, moved_second = keys.pop(first, None), keys.pop(second, None)
            if moved_first is not None:
                keys[second] = moved_first
            if moved_second is not None:
                keys[first] = moved_second

        return self._edit("Swap keys", mutate)

    def duplicate_key(self, source: str, target: str) -> Change:
        source, target = actions.validate_position(source), actions.validate_position(target)
        entry = self._profile["keys"].get(source)
        if entry is None:
            raise ValueError(f"No key at {source}")
        if target in self._profile["keys"]:
            raise ValueError(f"Key {target} is not empty")
        return self.set_key(target, entry, label="Duplicate key")

    def next_empty(self, after: str) -> str | None:
        """The next empty position after `after` in reading order, wrapping around; None when the deck is full."""
        order = list(actions.POSITIONS)
        start = order.index(after) + 1 if after in order else 0
        for position in order[start:] + order[:start]:
            if position not in self._profile["keys"]:
                return position
        return None

    def apply_layout(self, keys: dict[str, dict[str, Any]], *, label: str = "Apply layout") -> Change:
        def mutate(profile: dict[str, Any]) -> None:
            profile["keys"] = copy.deepcopy(keys)

        return self._edit(label, mutate)

    # Setting edits

    def set_brightness(self, value: int) -> Change:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("Brightness must be a whole number")
        clamped = max(0, min(100, value))

        def mutate(profile: dict[str, Any]) -> None:
            profile["brightness"] = clamped

        return self._edit("Brightness", mutate, coalesce="brightness")

    def set_font_size(self, size: str) -> Change:
        if size not in FONT_SIZES:
            raise ValueError("Font size must be Small, Medium or Big")

        def mutate(profile: dict[str, Any]) -> None:
            profile["font_size"] = size

        return self._edit("Text size", mutate)

    def set_side_widget(self, index: int, value: str) -> Change:
        if not 0 <= index < 3 or value not in SIDE_WIDGETS:
            raise ValueError("Side display must be one of the three slots and a known widget")

        def mutate(profile: dict[str, Any]) -> None:
            profile["side_widgets"][index] = value

        return self._edit("Side display", mutate)

    def swap_side_widgets(self, first: int, second: int) -> Change:
        if not (0 <= first < 3 and 0 <= second < 3):
            raise ValueError("Side display slots are 0, 1 and 2")
        if first == second:
            return Change()

        def mutate(profile: dict[str, Any]) -> None:
            widgets = profile["side_widgets"]
            widgets[first], widgets[second] = widgets[second], widgets[first]

        return self._edit("Swap side displays", mutate)

    # History

    def undo(self) -> tuple[str, Change] | None:
        if not self._undo:
            return None
        label, snapshot = self._undo.pop()
        before = self._profile
        self._redo.append((label, before))
        self._profile = snapshot
        self._coalesce = None
        return label, diff(before, snapshot)

    def redo(self) -> tuple[str, Change] | None:
        if not self._redo:
            return None
        label, snapshot = self._redo.pop()
        before = self._profile
        self._undo.append((label, before))
        self._profile = snapshot
        self._coalesce = None
        return label, diff(before, snapshot)

    def _edit(self, label: str, mutate: Callable[[dict[str, Any]], None], *, coalesce: str | None = None) -> Change:
        before = self._profile
        after = copy.deepcopy(before)
        mutate(after)
        after = normalize_profile(after)
        change = diff(before, after)
        if change.empty:
            return change
        now = self._clock()
        merging = coalesce is not None and coalesce == self._coalesce and bool(self._undo) and now - self._coalesce_at < COALESCE_SECONDS
        if not merging:
            self._undo.append((label, before))
            del self._undo[:-HISTORY_LIMIT]
        self._redo.clear()
        self._coalesce = coalesce
        self._coalesce_at = now
        self._profile = after
        return change


def _dump(profile: dict[str, Any]) -> str:
    return json.dumps(profile, sort_keys=True)
