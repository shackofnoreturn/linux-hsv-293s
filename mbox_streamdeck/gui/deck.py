"""Centre deck canvas: a rounded chassis with the 3x5 key grid and three side displays above it.

Clicks select, a click on a side display cycles it, dragging one tile onto another swaps them, and the arrow keys move
the selection. Pictures come from PreviewCache, so a tile is re-rendered only when its inputs change.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import tkinter as tk
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from tkinter import font as tkfont
from typing import Any

from mbox_streamdeck.gui.dnd import DragController
from mbox_streamdeck.gui.previews import PreviewCache

COLS, ROWS, SIDE_COUNT = 5, 3, 3
POSITIONS = tuple(f"{row}-{col}" for row in range(1, ROWS + 1) for col in range(1, COLS + 1))
TILE_MIN, TILE_MAX = 56, 124
SIDE_MIN, SIDE_MAX = 56, 96
GAP, SIDE_GAP, PAD = 10, 12, 22
CAPTION, SECTION_GAP, INSET = 18, 18, 5
RADIUS, LIFT = 14, 3
REFRESH_MS, RESIZE_MS = 1000, 80
DEFAULT_WIDTH, DEFAULT_HEIGHT = 600, 520

Tile = tuple[str, Any]  # ("key", "1-1") or ("side", 0)


@dataclass(frozen=True)
class Rect:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def size(self) -> int:
        return self.x1 - self.x0

    @property
    def centre(self) -> tuple[int, int]:
        return (self.x0 + self.x1) // 2, (self.y0 + self.y1) // 2

    def moved(self, dy: int) -> Rect:
        return Rect(self.x0, self.y0 + dy, self.x1, self.y1 + dy)

    def grown(self, by: int) -> Rect:
        return Rect(self.x0 - by, self.y0 - by, self.x1 + by, self.y1 + by)

    def contains(self, x: int, y: int) -> bool:
        return self.x0 <= x < self.x1 and self.y0 <= y < self.y1


@dataclass(frozen=True)
class Layout:
    tile: int
    side: int
    chassis: Rect
    keys: dict[str, Rect]
    sides: list[Rect]

    def rect(self, tile: Tile) -> Rect | None:
        kind, ident = tile
        if kind == "key":
            return self.keys.get(str(ident))
        if kind == "side" and 0 <= int(ident) < len(self.sides):
            return self.sides[int(ident)]
        return None

    def tile_at(self, x: int, y: int) -> Tile | None:
        for position, rect in self.keys.items():
            if rect.contains(x, y):
                return ("key", position)
        for index, rect in enumerate(self.sides):
            if rect.contains(x, y):
                return ("side", index)
        return None


def side_size(tile: int) -> int:
    """Side displays track the key size, capped so a full-size deck keeps them at about 96 px."""
    return max(SIDE_MIN, min(SIDE_MAX, tile))


def min_width() -> int:
    """Narrowest canvas that draws five keys at TILE_MIN with the chassis edge around them."""
    return COLS * TILE_MIN + (COLS - 1) * GAP + 2 * PAD


def _height_needed(tile: int) -> int:
    grid = ROWS * tile + (ROWS - 1) * GAP
    return 2 * PAD + side_size(tile) + CAPTION + SECTION_GAP + grid


def compute_layout(width: int, height: int) -> Layout:
    """Largest tile that fits the canvas, clamped to TILE_MIN..TILE_MAX. The deck is centred in the canvas."""
    tile = max(TILE_MIN, min(TILE_MAX, (width - 2 * PAD - (COLS - 1) * GAP) // COLS))
    while tile > TILE_MIN and _height_needed(tile) > height:
        tile -= 1
    side = side_size(tile)
    chassis_w = COLS * tile + (COLS - 1) * GAP + 2 * PAD
    chassis_h = _height_needed(tile)
    left = max(0, (width - chassis_w) // 2)
    top = max(0, (height - chassis_h) // 2)
    chassis = Rect(left, top, left + chassis_w, top + chassis_h)
    grid_x = left + PAD
    grid_y = top + PAD + side + CAPTION + SECTION_GAP
    keys: dict[str, Rect] = {}
    for row in range(ROWS):
        for col in range(COLS):
            x0 = grid_x + col * (tile + GAP)
            y0 = grid_y + row * (tile + GAP)
            keys[f"{row + 1}-{col + 1}"] = Rect(x0, y0, x0 + tile, y0 + tile)
    row_w = SIDE_COUNT * side + (SIDE_COUNT - 1) * SIDE_GAP
    side_x = left + (chassis_w - row_w) // 2
    side_y = top + PAD
    sides: list[Rect] = []
    for index in range(SIDE_COUNT):
        x0 = side_x + index * (side + SIDE_GAP)
        sides.append(Rect(x0, side_y, x0 + side, side_y + side))
    return Layout(tile, side, chassis, keys, sides)


def neighbour(tile: Tile, direction: str) -> Tile:
    """Tile an arrow key moves to. The side row sits above columns 1 to 3 of the key grid."""
    kind, ident = tile
    if kind == "side":
        index = int(ident)
        if direction == "Left":
            return ("side", max(0, index - 1))
        if direction == "Right":
            return ("side", min(SIDE_COUNT - 1, index + 1))
        if direction == "Down":
            return ("key", f"1-{min(COLS, index + 1)}")
        return tile
    row, col = (int(part) for part in str(ident).split("-"))
    if direction == "Left":
        col = max(1, col - 1)
    elif direction == "Right":
        col = min(COLS, col + 1)
    elif direction == "Up":
        if row == 1:
            return ("side", min(SIDE_COUNT - 1, col - 1))
        row -= 1
    elif direction == "Down":
        row = min(ROWS, row + 1)
    return ("key", f"{row}-{col}")


def tag_for(tile: Tile) -> str:
    return f"tile-{tile[0]}-{tile[1]}"


def label_for(tile: Tile) -> str:
    if tile[0] == "key":
        return f"Key {tile[1]}"
    return f"Side {int(tile[1]) + 1}"


def rounded(canvas: tk.Canvas, rect: Rect, radius: int, **options: Any) -> int:
    """Rounded rectangle drawn as a smoothed polygon; works for filled and outlined (and dashed) shapes."""
    x0, y0, x1, y1 = rect.x0, rect.y0, rect.x1, rect.y1
    r = max(1, min(radius, (x1 - x0) // 2, (y1 - y0) // 2))
    points = (x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
              x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0)
    return canvas.create_polygon(*points, smooth=True, **options)


def _ignore(*_args: Any) -> None:
    return None


def all_tiles() -> list[Tile]:
    return [("key", position) for position in POSITIONS] + [("side", index) for index in range(SIDE_COUNT)]


class DeckView(tk.Canvas):
    """Chassis with the 3x5 key grid and three side displays. Clicks select, dragging swaps, arrows move the selection."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        palette: dict[str, str],
        fonts: dict[str, tkfont.Font] | None = None,
        on_select: Callable[[Tile | None], None] = _ignore,
        on_side_cycle: Callable[[int], None] = _ignore,
        on_swap_keys: Callable[[str, str], None] = _ignore,
        on_swap_sides: Callable[[int, int], None] = _ignore,
        on_clear: Callable[[str], None] = _ignore,
        clock: Callable[[], dt.datetime] = dt.datetime.now,
    ) -> None:
        super().__init__(master, width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT, highlightthickness=0,
                         borderwidth=0, background=palette["window"], takefocus=1)
        self._palette = palette
        small = (fonts or {}).get("small")
        self._small = small if small is not None else tkfont.nametofont("TkDefaultFont", root=self)
        self._on_select = on_select
        self._on_side_cycle = on_side_cycle
        self._on_swap_keys = on_swap_keys
        self._on_swap_sides = on_swap_sides
        self._on_clear = on_clear
        self._clock = clock
        self._layout = compute_layout(DEFAULT_WIDTH, DEFAULT_HEIGHT)
        self._keys: dict[str, dict[str, Any]] = {}
        self._sides: list[str] = ["Off"] * SIDE_COUNT
        self._font_size = "Medium"
        self._frames: dict[str, Any] = {}
        self._selection: Tile | None = None
        self._hover: Tile | None = None
        self._pressed: Tile | None = None
        self._drop: Tile | None = None
        self._side_shown: list[Any] = [None] * SIDE_COUNT
        self._previews = PreviewCache(self)
        self._alive = True
        self._tick_id: str | None = None
        self._resize_id: str | None = None
        self._drag = DragController(
            self.winfo_toplevel(),
            hit=self._tile_at_root,
            on_drop=self._drop_on,
            on_hover=self._hover_drop,
            label_colors=(palette["accent"], palette["on_accent"]),
        )
        self._bind_events()
        self._draw_all()
        self._tick_id = self.after(REFRESH_MS, self._tick)

    def _bind_events(self) -> None:
        self.bind("<ButtonPress-1>", self._on_press, add="+")
        self.bind("<Motion>", self._on_motion, add="+")
        self.bind("<Leave>", lambda _event: self._set_hover(None), add="+")
        self.bind("<Configure>", self._on_configure, add="+")
        for key, direction in (("<Left>", "Left"), ("<Right>", "Right"), ("<Up>", "Up"), ("<Down>", "Down")):
            self.bind(key, lambda _event, step=direction: self._move(step), add="+")
        self.bind("<Delete>", lambda _event: self._delete_selected(), add="+")
        self.bind("<BackSpace>", lambda _event: self._delete_selected(), add="+")
        self.bind("<Escape>", lambda _event: self._select(None), add="+")

    # Public API

    def layout(self) -> Layout:
        return self._layout

    def selection(self) -> Tile | None:
        return self._selection

    def set_selection(self, tile: Tile | None) -> None:
        """Change the selection without calling on_select. The app uses this after it changes the profile itself."""
        self._apply_selection(tile)

    def key_at(self, x_root: int, y_root: int) -> str | None:
        """Position of the key under a screen point, or None. The Actions panel uses this as its drop target."""
        tile = self._tile_at_root(x_root, y_root)
        if tile is None or tile[0] != "key":
            return None
        return str(tile[1])

    def set_drop_target(self, position: str | None) -> None:
        """Highlight the key an action dragged from the Actions panel would land on. None clears the highlight."""
        self._set_drop(None if position is None else ("key", str(position)))

    def set_profile(
        self,
        keys: Mapping[str, Mapping[str, Any] | None],
        sides: Any,
        font_size: str = "Medium",
        *,
        base_dir: Any = None,
        frames: Mapping[str, Any] | None = None,
    ) -> None:
        """Show a profile: key entries by position, the three side widget names, the text size and live frames."""
        self._keys = {str(position): dict(entry) for position, entry in keys.items() if entry}
        values = [str(value) for value in list(sides)[:SIDE_COUNT]]
        self._sides = values + ["Off"] * (SIDE_COUNT - len(values))
        self._font_size = str(font_size)
        self._frames = dict(frames or {})
        self._previews.set_base_dir(base_dir)
        self._draw_all()

    def set_frames(self, frames: Mapping[str, Any]) -> None:
        """Live frames from the in-memory runtime. Only keys whose frame changed are redrawn."""
        new = dict(frames)
        changed = [position for position in POSITIONS if self._frames.get(position) != new.get(position)]
        self._frames = new
        for position in changed:
            self._redraw(("key", position))

    def relayout(self, width: int, height: int) -> None:
        self._layout = compute_layout(int(width), int(height))
        self._draw_all()

    def destroy(self) -> None:
        if not self._alive:
            return
        self._alive = False
        for attribute in ("_tick_id", "_resize_id"):
            ident = getattr(self, attribute)
            if ident is not None:
                with contextlib.suppress(tk.TclError):
                    self.after_cancel(ident)
                setattr(self, attribute, None)
        self._drag.cancel()
        super().destroy()

    # Selection and drag handling

    def _select(self, tile: Tile | None) -> None:
        if tile == self._selection:
            return
        self._apply_selection(tile)
        self._on_select(tile)

    def _apply_selection(self, tile: Tile | None) -> None:
        old, self._selection = self._selection, tile
        self._redraw(old, tile)

    def _clicked(self, tile: Tile) -> None:
        """A press and release without a drag. Side displays cycle; keys only select."""
        if tile[0] == "side" and self._alive:
            self._on_side_cycle(int(tile[1]))

    def _on_press(self, event: tk.Event) -> None:
        self.focus_set()
        tile = self._layout.tile_at(event.x, event.y)
        self._pressed = tile
        self._select(tile)
        if tile is None:
            self._drag.cancel()
            return
        self._drag.begin(tile, label_for(tile), event.x_root, event.y_root, on_click=lambda: self._clicked(tile))

    def _on_motion(self, event: tk.Event) -> None:
        self._set_hover(None if self._drag.dragging else self._layout.tile_at(event.x, event.y))

    def _tile_at_root(self, x_root: int, y_root: int) -> Tile | None:
        if not self._alive:
            return None
        try:
            x = x_root - self.winfo_rootx()
            y = y_root - self.winfo_rooty()
        except tk.TclError:
            return None
        if not (0 <= x < self.winfo_width() and 0 <= y < self.winfo_height()):
            return None
        return self._layout.tile_at(x, y)

    def _hover_drop(self, target: Tile | None) -> None:
        """Highlight the tile under a deck drag, but only when it is the same kind (key onto key, side onto side)."""
        source = self._pressed
        usable = target is not None and source is not None and target != source and target[0] == source[0]
        self._set_drop(target if usable else None)

    def _drop_on(self, source: Tile, target: Tile | None) -> None:
        self._set_drop(None)
        if not self._alive or target is None or target == source or target[0] != source[0]:
            return
        if source[0] == "key":
            self._on_swap_keys(str(source[1]), str(target[1]))
        else:
            self._on_swap_sides(int(source[1]), int(target[1]))
        self._select(target)

    def _set_hover(self, tile: Tile | None) -> None:
        if tile == self._hover or not self._alive:
            return
        old, self._hover = self._hover, tile
        self.configure(cursor="hand2" if tile is not None else "")
        self._redraw(old, tile)

    def _set_drop(self, tile: Tile | None) -> None:
        if tile == self._drop or not self._alive:
            return
        old, self._drop = self._drop, tile
        self._redraw(old, tile)

    def _move(self, direction: str) -> str:
        target = ("key", "1-1") if self._selection is None else neighbour(self._selection, direction)
        self._select(target)
        return "break"

    def _delete_selected(self) -> str:
        tile = self._selection
        if tile is not None and tile[0] == "key" and str(tile[1]) in self._keys:
            self._on_clear(str(tile[1]))
        return "break"

    # Drawing

    def _redraw(self, *tiles: Tile | None) -> None:
        if not self._alive:
            return
        for tile in tiles:
            if tile is not None:
                self._draw_tile(tile)

    def _draw_all(self) -> None:
        if not self._alive:
            return
        self.delete("all")
        palette = self._palette
        rounded(self, self._layout.chassis, RADIUS + 6, fill=palette["chassis"], outline=palette["chassis_edge"], width=1)
        for index, rect in enumerate(self._layout.sides):
            x, _ = rect.centre
            self.create_text(x, rect.y1 + CAPTION // 2, text=label_for(("side", index)),
                             fill=palette["muted"], font=self._small, tags="caption")
        for tile in all_tiles():
            self._draw_tile(tile)

    def _draw_tile(self, tile: Tile) -> None:
        if not self._alive:
            return
        tag = tag_for(tile)
        self.delete(tag)
        base = self._layout.rect(tile)
        if base is None:
            return
        palette = self._palette
        lifted = self._hover == tile and not self._drag.dragging
        face = base.moved(-LIFT) if lifted else base
        if lifted:
            rounded(self, base, RADIUS, fill=palette["chassis_edge"], outline="", tags=tag)
        if tile[0] == "key":
            self._draw_key(str(tile[1]), face, tag)
        else:
            self._draw_side(int(tile[1]), face, tag)
        if self._selection == tile:
            rounded(self, face.grown(3), RADIUS + 3, outline=palette["accent"], width=3, fill="", tags=tag)
        if self._drop == tile:
            rounded(self, face.grown(7), RADIUS + 7, outline=palette["accent"], width=2, fill="", dash=(4, 3), tags=tag)

    def _draw_key(self, position: str, face: Rect, tag: str) -> None:
        palette = self._palette
        entry = self._keys.get(position)
        frame = self._frames.get(position)
        if entry is None and frame is None:
            rounded(self, face, RADIUS, fill=palette["tile"], outline=palette["empty_line"], width=1,
                    dash=(4, 3), tags=tag)
            self.create_text(*face.centre, text="+ Empty", fill=palette["muted"], font=self._small, tags=tag)
            return
        rounded(self, face, RADIUS, fill=palette["tile"], outline=palette["tile_edge"], width=1, tags=tag)
        photo = self._previews.key(position, entry, frame, self._font_size, face.size - 2 * INSET)
        if photo is not None:
            self.create_image(*face.centre, image=photo, tags=tag)

    def _draw_side(self, index: int, face: Rect, tag: str) -> None:
        palette = self._palette
        rounded(self, face, RADIUS, fill=palette["tile"], outline=palette["tile_edge"], width=1, tags=tag)
        photo = self._previews.side(index, self._sides[index], self._font_size, face.size - 2 * INSET, self._clock())
        self._side_shown[index] = photo
        self.create_image(*face.centre, image=photo, tags=tag)

    # Timers and resizing

    def _on_configure(self, _event: tk.Event) -> None:
        if not self._alive:
            return
        if self._resize_id is not None:
            self.after_cancel(self._resize_id)
        self._resize_id = self.after(RESIZE_MS, self._apply_resize)

    def _apply_resize(self) -> None:
        self._resize_id = None
        if not self._alive:
            return
        width, height = self.winfo_width(), self.winfo_height()
        if width > 1 and height > 1:
            self.relayout(width, height)

    def _tick(self) -> None:
        self._tick_id = None
        if not self._alive:
            return
        self._refresh_sides()
        self._tick_id = self.after(REFRESH_MS, self._tick)

    def _refresh_sides(self) -> None:
        """Clock and Date change with time, so the side displays are checked once a second and redrawn only when they change."""
        if not self._alive:
            return
        now = self._clock()
        for index, rect in enumerate(self._layout.sides):
            photo = self._previews.side(index, self._sides[index], self._font_size, rect.size - 2 * INSET, now)
            if photo is not self._side_shown[index]:
                self._draw_tile(("side", index))
