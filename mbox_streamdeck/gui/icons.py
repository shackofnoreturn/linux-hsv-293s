"""Cached Tk images for catalog icons. A missing or unreadable icon gets a neutral placeholder, never an error."""

from __future__ import annotations

import tkinter as tk
from typing import Any

from PIL import Image, ImageDraw, ImageOps, ImageTk

from mbox_streamdeck import actions

DEFAULT_PLACEHOLDER = "#353a44"


def rounded(image: Image.Image, radius: int) -> Image.Image:
    """RGBA copy of image with rounded corners."""
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, image.width - 1, image.height - 1), radius=radius, fill=255)
    result = image.convert("RGBA")
    result.putalpha(mask)
    return result


def placeholder(size: int, color: str = DEFAULT_PLACEHOLDER) -> Image.Image:
    """A rounded square with a small centre dot, used when an icon is missing."""
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=max(3, size // 5), fill=color)
    dot = max(2, size // 4)
    centre = (size - dot) // 2
    draw.ellipse((centre, centre, centre + dot, centre + dot), fill=(155, 163, 175, 255))
    return image


def load_icon(name: str | None, size: int, color: str = DEFAULT_PLACEHOLDER) -> Image.Image:
    """Catalog icon scaled to size x size with rounded corners, or the placeholder."""
    if not name:
        return placeholder(size, color)
    try:
        with Image.open(actions.icon_path(name)) as picture:
            fitted = ImageOps.fit(picture.convert("RGB"), (size, size), method=Image.Resampling.LANCZOS)
    except (OSError, ValueError):
        return placeholder(size, color)
    return rounded(fitted, max(3, size // 5))


class IconCache:
    """Tk PhotoImages for action icons, one per (name, size). Keeps references alive for Tk."""

    def __init__(self, master: tk.Misc, *, placeholder_color: str = DEFAULT_PLACEHOLDER) -> None:
        self._master = master
        self._color = placeholder_color
        self._images: dict[tuple[str, int], Any] = {}

    def get(self, name: str | None, size: int = 24) -> Any:
        key = (name or "", size)
        if key not in self._images:
            self._images[key] = ImageTk.PhotoImage(load_icon(name, size, self._color), master=self._master)
        return self._images[key]

    def clear(self) -> None:
        self._images.clear()
