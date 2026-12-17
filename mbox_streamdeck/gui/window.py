"""Places the editor widgets: top bar, Actions panel, deck, inspector and activity feed. Holds no profile state.

The app creates the callbacks in WindowActions and the window hands each one to the widget that fires it.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass, field
from tkinter import ttk
from typing import Any

from mbox_streamdeck.gui.actions_panel import ActionsPanel
from mbox_streamdeck.gui.deck import DeckView, Tile, min_width as deck_min_width
from mbox_streamdeck.gui.feed import ActivityFeed
from mbox_streamdeck.gui.inspector import Inspector, InspectorActions
from mbox_streamdeck.gui.topbar import TopBar, TopBarActions

MIN_PANEL_WIDTH = 250  # the Actions panel and the inspector keep at least these widths
MIN_DECK_WIDTH = deck_min_width()  # the chassis must fit five minimum-size keys, or the last column is clipped
MIN_INSPECTOR_WIDTH = 300
OUTER_PAD = 14
COLUMN_PAD = 8  # gap between the three columns; the deck has this on both sides


def _ignore(*_args: Any) -> None:
    return None


@dataclass
class WindowActions:
    """Every callback the window fires. The app replaces each one; the defaults do nothing."""

    select: Callable[[Tile | None], None] = _ignore
    side_cycle: Callable[[int], None] = _ignore
    swap_keys: Callable[[str, str], None] = _ignore
    swap_sides: Callable[[int, int], None] = _ignore
    clear: Callable[[str], None] = _ignore
    drop_action: Callable[[str, str], None] = _ignore
    activate_action: Callable[[str], None] = _ignore
    apply_layout: Callable[[str], None] = _ignore
    top: TopBarActions = field(default_factory=TopBarActions)
    inspector: InspectorActions = field(default_factory=InspectorActions)


class EditorWindow:
    """Grid: top bar across the top, Actions panel | deck | inspector in the middle, activity feed at the bottom."""

    def __init__(
        self,
        root: tk.Tk,
        *,
        palette: dict[str, str],
        fonts: dict[str, Any] | None,
        icons: Any,
        feed: ActivityFeed,
        actions: WindowActions,
    ) -> None:
        self.topbar = TopBar(root, palette=palette, actions=actions.top)
        self.feed = feed
        body = ttk.Frame(root)
        self.deck = DeckView(
            body,
            palette=palette,
            fonts=fonts,
            on_select=actions.select,
            on_side_cycle=actions.side_cycle,
            on_swap_keys=actions.swap_keys,
            on_swap_sides=actions.swap_sides,
            on_clear=actions.clear,
        )
        self.panel = ActionsPanel(
            body,
            palette=palette,
            icons=icons,
            key_at=self.deck.key_at,
            on_hover=self.deck.set_drop_target,
            on_drop=actions.drop_action,
            on_activate=actions.activate_action,
            on_layout=actions.apply_layout,
            fonts=fonts,
        )
        self.inspector = Inspector(body, palette=palette, icons=icons, callbacks=actions.inspector, fonts=fonts)
        self._place(root, body)

    def _place(self, root: tk.Misc, body: ttk.Frame) -> None:
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        self.topbar.grid(row=0, column=0, sticky="ew")
        body.grid(row=1, column=0, sticky="nsew", padx=OUTER_PAD)
        self.feed.grid(row=2, column=0, sticky="ew", padx=OUTER_PAD, pady=(0, OUTER_PAD))
        body.rowconfigure(0, weight=1)
        # Every column has a weight, so Tk can shrink all three toward their minimums on a small window. An unweighted
        # column keeps its requested width and pushes the inspector past the window edge.
        body.columnconfigure(0, weight=1, minsize=MIN_PANEL_WIDTH + COLUMN_PAD)
        body.columnconfigure(1, weight=2, minsize=MIN_DECK_WIDTH + 2 * COLUMN_PAD)
        body.columnconfigure(2, weight=1, minsize=MIN_INSPECTOR_WIDTH + COLUMN_PAD)
        self.panel.grid(row=0, column=0, sticky="nsew", padx=(0, COLUMN_PAD))
        self.deck.grid(row=0, column=1, sticky="nsew", padx=COLUMN_PAD)
        self.inspector.grid(row=0, column=2, sticky="nsew", padx=(COLUMN_PAD, 0))
