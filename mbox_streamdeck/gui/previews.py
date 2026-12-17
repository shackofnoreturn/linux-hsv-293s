"""Key and side-display pictures for the deck and inspector. A tile is re-rendered only when its inputs change."""

from __future__ import annotations

import datetime as dt
import json
import tkinter as tk
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from PIL import Image, ImageTk

from mbox_streamdeck.device import key_render


def side_value(widget: str, now: dt.datetime) -> str:
    """Text shown on a side display. Memory, CPU and Audio need live device values, so the editor shows their name."""
    if widget == "Clock":
        return now.strftime("%H:%M")
    if widget == "Date":
        return now.strftime("%d %b").upper()
    if widget == "Off":
        return ""
    return widget.upper()


def resolve_entry(entry: Mapping[str, Any], base_dir: Path | None) -> dict[str, Any]:
    """Copy of a key entry whose picture path is ready for key_render.

    key_render opens picture paths as given, so a stored path such as icons/key-1-1-<digest>.png would otherwise
    resolve against the working directory and silently fall back to a plain key. A relative path is joined to the
    profile directory when there is one, and a leading ~ is expanded to the home directory.
    """
    resolved = dict(entry)
    image = resolved.get("image")
    if image:
        path = Path(str(image)).expanduser()
        if path.is_absolute():
            resolved["image"] = str(path)
        elif base_dir is not None:
            resolved["image"] = str(Path(base_dir) / path)
    return resolved


def _fit(image: Image.Image, size: int) -> Image.Image:
    if image.size == (size, size):
        return image
    return image.resize((size, size), Image.Resampling.LANCZOS)


def key_picture(
    entry: Mapping[str, Any] | None,
    frame: Any,
    font_size: str,
    size: int,
    base_dir: Path | None = None,
) -> Image.Image | None:
    """Picture for one key at size x size, or None when the key is empty and has no runtime frame."""
    if entry is None and frame is None:
        return None
    source = resolve_entry(entry, base_dir) if entry else {}
    return _fit(key_render.render_entry(source, font_size, frame), size)


def side_picture(widget: str, font_size: str, size: int, now: dt.datetime) -> Image.Image:
    return _fit(key_render.render_side(side_value(widget, now), font_size), size)


class PreviewCache:
    """Tk PhotoImages for key tiles and side displays. Each cached picture remembers the inputs it was drawn from."""

    def __init__(self, master: tk.Misc, *, base_dir: Path | None = None) -> None:
        self._master = master
        self._base_dir = None if base_dir is None else Path(base_dir)
        self._keys: dict[str, tuple[Any, Any]] = {}
        self._sides: dict[int, tuple[Any, Any]] = {}

    def set_base_dir(self, base_dir: Path | None) -> None:
        """Point relative picture paths at another profile directory. Everything cached is drawn again."""
        new = None if base_dir is None else Path(base_dir)
        if new != self._base_dir:
            self._base_dir = new
            self.clear()

    def key(self, position: str, entry: Mapping[str, Any] | None, frame: Any, font_size: str, size: int) -> Any:
        """PhotoImage for a key tile, or None for an empty tile. Re-rendered only when the entry, frame, text size or tile size changed."""
        signature = (_freeze(entry), frame, font_size, size)
        cached = self._keys.get(position)
        if cached is not None and cached[0] == signature:
            return cached[1]
        picture = key_picture(entry, frame, font_size, size, self._base_dir)
        photo = None if picture is None else ImageTk.PhotoImage(picture, master=self._master)
        self._keys[position] = (signature, photo)
        return photo

    def side(self, index: int, widget: str, font_size: str, size: int, now: dt.datetime) -> Any:
        """PhotoImage for a side display. Redraws only when the text it shows changes (the clock once a minute)."""
        signature = (side_value(widget, now), font_size, size)
        cached = self._sides.get(index)
        if cached is not None and cached[0] == signature:
            return cached[1]
        photo = ImageTk.PhotoImage(side_picture(widget, font_size, size, now), master=self._master)
        self._sides[index] = (signature, photo)
        return photo

    def clear(self) -> None:
        self._keys.clear()
        self._sides.clear()


def _freeze(entry: Mapping[str, Any] | None) -> str | None:
    return None if entry is None else json.dumps(entry, sort_keys=True)
