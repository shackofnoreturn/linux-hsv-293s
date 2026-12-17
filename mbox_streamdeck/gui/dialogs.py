"""Dialogs behind one small interface, so tests can answer them without a window."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Sequence
from tkinter import filedialog, messagebox, ttk
from typing import Any, Protocol


class Dialogs(Protocol):
    def confirm(self, title: str, message: str, ok: str = "OK", cancel: str = "Cancel") -> bool: ...

    def ask_choice(self, title: str, message: str, choices: Sequence[str]) -> int | None: ...

    def ask_text(self, title: str, prompt: str, initial: str = "") -> str | None: ...

    def error(self, title: str, message: str) -> None: ...

    def open_file(self, title: str, filetypes: Sequence[tuple[str, str]]) -> str | None: ...

    def save_file(self, title: str, filetypes: Sequence[tuple[str, str]], default_extension: str, initial: str) -> str | None: ...


class TkDialogs:
    """Dialogs parented to the editor window. Our own modal boxes keep the theme and let buttons say what they do."""

    def __init__(self, root: tk.Misc) -> None:
        self._root = root

    def confirm(self, title: str, message: str, ok: str = "OK", cancel: str = "Cancel") -> bool:
        return self.ask_choice(title, message, (ok, cancel)) == 0

    def ask_choice(self, title: str, message: str, choices: Sequence[str]) -> int | None:
        """Index of the chosen button. The first choice is the default (Enter); Escape returns None."""
        dialog, body = _modal(self._root, title)
        ttk.Label(body, text=message, style="Panel.TLabel", wraplength=380, justify="left").pack(anchor="w")
        row = ttk.Frame(body, style="Panel.TFrame")
        row.pack(fill="x", pady=(20, 0))
        result: list[int | None] = [None]

        def pick(index: int | None) -> None:
            if dialog.winfo_exists():
                result[0] = index
                dialog.destroy()

        for index, label in enumerate(choices):
            style = "Accent.TButton" if index == 0 else "TButton"
            ttk.Button(row, text=label, style=style, command=lambda i=index: pick(i)).pack(side="right", padx=(8, 0))
        dialog.bind("<Return>", lambda _event: pick(0))
        dialog.bind("<Escape>", lambda _event: pick(None))
        return _run(self._root, dialog, result)

    def ask_text(self, title: str, prompt: str, initial: str = "") -> str | None:
        dialog, body = _modal(self._root, title)
        ttk.Label(body, text=prompt, style="Panel.TLabel", wraplength=380, justify="left").pack(anchor="w")
        entry = ttk.Entry(body, width=36)
        entry.insert(0, initial)
        entry.pack(fill="x", pady=(12, 0))
        row = ttk.Frame(body, style="Panel.TFrame")
        row.pack(fill="x", pady=(18, 0))
        result: list[str | None] = [None]

        def submit() -> None:
            if dialog.winfo_exists():
                result[0] = entry.get()
                dialog.destroy()

        def cancel() -> None:
            if dialog.winfo_exists():
                dialog.destroy()

        ttk.Button(row, text="OK", style="Accent.TButton", command=submit).pack(side="right", padx=(8, 0))
        ttk.Button(row, text="Cancel", command=cancel).pack(side="right")
        dialog.bind("<Return>", lambda _event: submit())
        dialog.bind("<Escape>", lambda _event: cancel())
        entry.focus_set()
        entry.select_range(0, "end")
        _run(self._root, dialog, result)
        return result[0]

    def error(self, title: str, message: str) -> None:
        messagebox.showerror(title, message, parent=self._root)

    def open_file(self, title: str, filetypes: Sequence[tuple[str, str]]) -> str | None:
        path = filedialog.askopenfilename(parent=self._root, title=title, filetypes=list(filetypes))
        return path or None

    def save_file(self, title: str, filetypes: Sequence[tuple[str, str]], default_extension: str, initial: str) -> str | None:
        path = filedialog.asksaveasfilename(
            parent=self._root,
            title=title,
            filetypes=list(filetypes),
            defaultextension=default_extension,
            initialfile=initial,
        )
        return path or None


def _panel_color(root: tk.Misc) -> str:
    return str(ttk.Style(root).lookup("Panel.TFrame", "background") or root.cget("background"))


def _modal(root: tk.Misc, title: str) -> tuple[tk.Toplevel, ttk.Frame]:
    dialog = tk.Toplevel(root)
    dialog.title(title)
    dialog.transient(root)
    dialog.resizable(False, False)
    dialog.configure(background=_panel_color(root))
    body = ttk.Frame(dialog, padding=(22, 20, 22, 16), style="Panel.TFrame")
    body.pack(fill="both", expand=True)
    return dialog, body


def _run(root: tk.Misc, dialog: tk.Toplevel, result: list) -> Any:
    dialog.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - dialog.winfo_reqwidth()) // 2
    y = root.winfo_rooty() + (root.winfo_height() - dialog.winfo_reqheight()) // 3
    dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
    try:
        dialog.grab_set()  # fails when the window is not viewable yet; the dialog still works without a grab
    except tk.TclError:
        pass
    dialog.focus_set()
    root.wait_window(dialog)
    return result[0]
