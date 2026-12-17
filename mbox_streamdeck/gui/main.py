"""Graphical profile editor for the M Box.

The driver runs only as a child process, so this module does not import it.
"""

from __future__ import annotations

import argparse
import sys
import tkinter as tk
from pathlib import Path
from typing import Any

from mbox_streamdeck.gui.app import EditorApp
from mbox_streamdeck.gui.layouts import layout_keys
from mbox_streamdeck.gui.storage import blank_profile, default_profile_path, read_profile


def starter_profile() -> dict[str, Any]:
    """The profile a new config starts from: blank settings with the Starter layout on the keys."""
    profile = blank_profile()
    profile["keys"] = layout_keys("Starter")
    return profile


def initial_profile(path: Path) -> dict[str, Any]:
    """The profile to open: config.json when it exists, otherwise the starter. Raises ValueError for a bad file."""
    return read_profile(path) if path.exists() else starter_profile()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Graphical M Box profile editor.")
    parser.add_argument("--config", type=Path, default=default_profile_path())
    args = parser.parse_args(argv)
    path = args.config.expanduser().resolve()
    try:
        initial = initial_profile(path)
    except (OSError, ValueError) as error:
        print(f"Could not open graphical editor: {error}", file=sys.stderr)
        return 1
    root: tk.Tk | None = None
    try:
        root = tk.Tk()
        app = EditorApp(root, path, initial)
    except (OSError, ValueError, tk.TclError) as error:
        if root is not None:
            root.destroy()
        print(f"Could not open graphical editor: {error}", file=sys.stderr)
        return 1
    root.after(100, app.start)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
