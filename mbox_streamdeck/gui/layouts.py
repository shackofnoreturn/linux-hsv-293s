"""Starter layouts and built-in pictures for new keys. Pure data: no Tk, no device."""

from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

from mbox_streamdeck import actions

LAYOUT_NAMES = ("Starter", "Blank", "Focus desk", "Media console")

_FOCUS_DESK = {
    "1-1": "focus.timer", "1-2": "focus.pomodoro", "1-3": "focus.stopwatch", "1-4": "focus.world_clock", "1-5": "focus.habit",
    "2-1": "apps.terminal", "2-2": "apps.browser", "2-3": "apps.files", "2-4": "tools.snippet", "2-5": "tools.bookmark",
    "3-1": "audio.mute_mic", "3-2": "audio.mute", "3-3": "system.lock", "3-4": "tools.network", "3-5": "fun.coin",
}

_MEDIA_CONSOLE = {
    "1-1": "media.previous", "1-2": "media.play_pause", "1-3": "media.next", "1-4": "media.stop", "1-5": "media.pause",
    "2-1": "audio.volume_down", "2-2": "audio.mute", "2-3": "audio.volume_up", "2-4": "audio.mute_mic", "2-5": "tools.sound",
    "3-1": "apps.browser", "3-2": "apps.open_website", "3-3": "tools.bookmark",
}

_LAYOUT_SLOTS = {
    "Starter": actions.STARTER_LAYOUT,
    "Blank": {},
    "Focus desk": _FOCUS_DESK,
    "Media console": _MEDIA_CONSOLE,
}


def built_in_picture(action_id: str) -> str | None:
    """Absolute path of the action's bundled icon, or None when the icon file is missing."""
    picture = actions.icon_path(actions.action_by_id(action_id).icon)
    return str(picture) if picture.is_file() else None


def entry_for_action(action_id: str, options: dict[str, Any] | None = None, *, label: str | None = None,
                     image: str | None = None) -> dict[str, Any]:
    """A key entry for one catalog action. Without an explicit picture it gets the bundled icon."""
    chosen = built_in_picture(action_id) if image is None else image
    return actions.build_key_entry(action_id, options, label=label, image=chosen)


def layout_keys(name: str) -> dict[str, dict[str, Any]]:
    """Keys for one starter layout. Unknown names raise ValueError."""
    try:
        slots = _LAYOUT_SLOTS[name]
    except KeyError as error:
        raise ValueError(f"unknown layout {name!r}") from error
    return {position: entry_for_action(action_id) for position, action_id in slots.items()}


def is_built_in_picture(image: str | None) -> bool:
    """True when a key picture is one of the bundled action icons, before or after it was copied into icons/.

    Saved copies are named key-<position>-<sha256 of the source[:16]>, so the digest suffix identifies them.
    """
    if not image:
        return False
    stem = Path(image).stem
    for spec in actions.ACTIONS:
        picture = built_in_picture(spec.id)
        if picture is not None and (image == picture or stem.endswith("-" + _digest(picture))):
            return True
    return False


@lru_cache(maxsize=None)
def _digest(path: str) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
