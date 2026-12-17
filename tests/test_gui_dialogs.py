"""Tests for gui_dialogs.TkDialogs: buttons, defaults and answers for the Tk dialogs, window setup, and the messagebox and filedialog calls."""

from __future__ import annotations

import re
import tkinter as tk
import unittest
from collections.abc import Callable, Iterator
from tkinter import ttk
from typing import Any
from unittest.mock import patch

from mbox_streamdeck.gui.dialogs import TkDialogs

WATCHDOG_MS = 3000
PANEL_BACKGROUND = "#123456"


def make_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display available: {error}") from error
    root.withdraw()
    ttk.Style(root).configure("Panel.TFrame", background=PANEL_BACKGROUND)
    return root


def destroy_root(root: tk.Tk) -> None:
    """Run pending idle work while the interpreter is alive, so no stale callback fires in a later test."""
    root.update_idletasks()
    root.destroy()


def toplevels(root: tk.Misc) -> list[tk.Toplevel]:
    return [child for child in root.winfo_children() if isinstance(child, tk.Toplevel)]


def walk(widget: tk.Misc) -> Iterator[tk.Misc]:
    for child in widget.winfo_children():
        yield child
        yield from walk(child)


def buttons(dialog: tk.Misc) -> list[ttk.Button]:
    return [child for child in walk(dialog) if isinstance(child, ttk.Button)]


def click(dialog: tk.Misc, text: str) -> None:
    next(button for button in buttons(dialog) if button.cget("text") == text).invoke()


def press(dialog: tk.Toplevel, sequence: str) -> None:
    """Run the script Tk has bound to a key. Key events never reach a dialog under a withdrawn root."""
    script = dialog.bind(sequence)
    dialog.tk.eval(re.sub(r"%\S", "0", script))


def type_text(dialog: tk.Misc, text: str) -> None:
    entry = next(child for child in walk(dialog) if isinstance(child, ttk.Entry))
    entry.delete(0, "end")
    entry.insert(0, text)


class Scripted:
    """Runs one step inside the dialog's own wait_window loop. Errors and hangs are reported by check()."""

    def __init__(self, root: tk.Tk, step: Callable[[tk.Toplevel], None]) -> None:
        self._root = root
        self._step = step
        self.error: BaseException | None = None
        self.timed_out = False
        self._watchdog = root.after(WATCHDOG_MS, self._time_out)
        root.after(0, self._run)

    def _run(self) -> None:
        try:
            self._step(toplevels(self._root)[-1])
        except BaseException as error:  # Tk would only print this, so the test has to see it
            self.error = error
        finally:
            self._close_all()

    def _time_out(self) -> None:
        self.timed_out = True
        self._close_all()

    def _close_all(self) -> None:
        for dialog in toplevels(self._root):
            dialog.destroy()

    def check(self) -> None:
        self._root.after_cancel(self._watchdog)
        if self.error is not None:
            raise self.error
        if self.timed_out:
            raise AssertionError("the dialog was never answered")


def answer(root: tk.Tk, step: Callable[[tk.Toplevel], None], call: Callable[[], Any]) -> Any:
    """Run call(), which opens a dialog, while step answers that dialog. Returns what call returned."""
    scripted = Scripted(root, step)
    try:
        return call()
    finally:
        scripted.check()


class ConfirmTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.addCleanup(destroy_root, self.root)
        self.dialogs = TkDialogs(self.root)

    def test_confirm_offers_ok_and_cancel_with_ok_as_the_accent(self):
        seen = {}

        def step(dialog):
            seen["labels"] = [button.cget("text") for button in buttons(dialog)]
            seen["styles"] = [button.cget("style") for button in buttons(dialog)]
            click(dialog, "OK")

        result = answer(self.root, step, lambda: self.dialogs.confirm("Delete", "Remove this?"))
        self.assertIs(result, True)
        self.assertEqual(seen, {"labels": ["OK", "Cancel"], "styles": ["Accent.TButton", "TButton"]})

    def test_clicking_cancel_returns_false(self):
        result = answer(self.root, lambda dialog: click(dialog, "Cancel"), lambda: self.dialogs.confirm("Delete", "Remove?"))
        self.assertIs(result, False)

    def test_escape_cancels_a_confirm(self):
        result = answer(self.root, lambda dialog: press(dialog, "<Escape>"), lambda: self.dialogs.confirm("Delete", "Remove?"))
        self.assertIs(result, False)

    def test_return_accepts_a_confirm(self):
        result = answer(self.root, lambda dialog: press(dialog, "<Return>"), lambda: self.dialogs.confirm("Delete", "Remove?"))
        self.assertIs(result, True)

    def test_closing_the_window_counts_as_cancel(self):
        result = answer(self.root, lambda dialog: dialog.destroy(), lambda: self.dialogs.confirm("Delete", "Remove?"))
        self.assertIs(result, False)

    def test_custom_button_labels_replace_ok_and_cancel(self):
        seen = {}

        def step(dialog):
            seen["labels"] = [button.cget("text") for button in buttons(dialog)]
            click(dialog, "Keep")

        result = answer(self.root, step, lambda: self.dialogs.confirm("Delete", "Remove?", ok="Delete", cancel="Keep"))
        self.assertIs(result, False)
        self.assertEqual(seen["labels"], ["Delete", "Keep"])


class AskChoiceTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.addCleanup(destroy_root, self.root)
        self.dialogs = TkDialogs(self.root)

    def test_each_choice_becomes_a_button_in_order_and_the_first_is_the_accent(self):
        seen = {}

        def step(dialog):
            seen["labels"] = [button.cget("text") for button in buttons(dialog)]
            seen["styles"] = [button.cget("style") for button in buttons(dialog)]
            click(dialog, "Discard")

        result = answer(self.root, step, lambda: self.dialogs.ask_choice("Title X", "msg", ("Save", "Discard", "Cancel")))
        self.assertEqual(result, 1)
        self.assertEqual(seen["labels"], ["Save", "Discard", "Cancel"])
        self.assertEqual(seen["styles"], ["Accent.TButton", "TButton", "TButton"])

    def test_the_first_choice_is_the_one_return_picks(self):
        result = answer(self.root, lambda dialog: press(dialog, "<Return>"), lambda: self.dialogs.ask_choice("T", "M", ("Save", "Discard")))
        self.assertEqual(result, 0)

    def test_escape_dismisses_the_choice_without_an_answer(self):
        result = answer(self.root, lambda dialog: press(dialog, "<Escape>"), lambda: self.dialogs.ask_choice("T", "M", ("Save", "Discard")))
        self.assertIsNone(result)

    def test_the_message_is_shown_as_the_body_text(self):
        seen = {}

        def step(dialog):
            seen["message"] = [label.cget("text") for label in walk(dialog) if isinstance(label, ttk.Label)]
            click(dialog, "Save")

        answer(self.root, step, lambda: self.dialogs.ask_choice("Unsaved", "Unsaved changes", ("Save", "Discard")))
        self.assertEqual(seen["message"], ["Unsaved changes"])


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.addCleanup(destroy_root, self.root)
        self.dialogs = TkDialogs(self.root)

    def test_the_dialog_has_its_title_is_transient_fixed_size_and_takes_the_panel_colour(self):
        seen = {}

        def step(dialog):
            seen["window"] = (
                dialog.title(),
                str(dialog.wm_transient()),
                dialog.wm_resizable(),
                dialog.cget("background"),
            )
            click(dialog, "OK")

        answer(self.root, step, lambda: self.dialogs.confirm("Confirm delete", "Remove?"))
        self.assertEqual(seen["window"], ("Confirm delete", str(self.root), (0, 0), PANEL_BACKGROUND))

    def test_no_dialog_is_left_open_after_an_answer(self):
        answer(self.root, lambda dialog: click(dialog, "OK"), lambda: self.dialogs.confirm("T", "M"))
        self.assertEqual(toplevels(self.root), [])


class AskTextTests(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.addCleanup(destroy_root, self.root)
        self.dialogs = TkDialogs(self.root)

    def test_the_prompt_is_shown_and_the_initial_text_is_selected(self):
        seen = {}

        def step(dialog):
            entry = next(child for child in walk(dialog) if isinstance(child, ttk.Entry))
            seen["prompt"] = [label.cget("text") for label in walk(dialog) if isinstance(label, ttk.Label)]
            seen["text"] = entry.get()
            seen["selection"] = (entry.index("sel.first"), entry.index("sel.last")) if entry.selection_present() else None
            click(dialog, "Cancel")

        answer(self.root, step, lambda: self.dialogs.ask_text("Rename", "New name", "Work"))
        self.assertEqual(seen, {"prompt": ["New name"], "text": "Work", "selection": (0, 4)})

    def test_ok_returns_the_text_in_the_entry(self):
        def step(dialog):
            type_text(dialog, "Draft notes")
            click(dialog, "OK")

        self.assertEqual(answer(self.root, step, lambda: self.dialogs.ask_text("Note", "Title")), "Draft notes")

    def test_return_submits_the_text(self):
        def step(dialog):
            type_text(dialog, "Draft notes")
            press(dialog, "<Return>")

        self.assertEqual(answer(self.root, step, lambda: self.dialogs.ask_text("Note", "Title")), "Draft notes")

    def test_an_untouched_empty_entry_submits_an_empty_string(self):
        result = answer(self.root, lambda dialog: click(dialog, "OK"), lambda: self.dialogs.ask_text("Note", "Title"))
        self.assertEqual(result, "")

    def test_cancel_and_escape_both_return_none(self):
        cancelled = answer(self.root, lambda dialog: click(dialog, "Cancel"), lambda: self.dialogs.ask_text("Note", "Title", "Keep"))
        escaped = answer(self.root, lambda dialog: press(dialog, "<Escape>"), lambda: self.dialogs.ask_text("Note", "Title", "Keep"))
        self.assertEqual((cancelled, escaped), (None, None))

    def test_closing_the_window_counts_as_cancel(self):
        result = answer(self.root, lambda dialog: dialog.destroy(), lambda: self.dialogs.ask_text("Note", "Title"))
        self.assertIsNone(result)


class SystemDialogTests(unittest.TestCase):
    """The message box and file pickers are mocked, so no native dialog can open."""

    def setUp(self):
        self.root = make_root()
        self.addCleanup(destroy_root, self.root)
        self.dialogs = TkDialogs(self.root)
        box_patch = patch("mbox_streamdeck.gui.dialogs.messagebox")
        files_patch = patch("mbox_streamdeck.gui.dialogs.filedialog")
        self.messagebox = box_patch.start()
        self.filedialog = files_patch.start()
        self.addCleanup(box_patch.stop)
        self.addCleanup(files_patch.stop)

    def test_error_shows_the_message_box_over_the_editor(self):
        self.dialogs.error("Save failed", "Disk is full.")
        self.messagebox.showerror.assert_called_once_with("Save failed", "Disk is full.", parent=self.root)

    def test_open_file_passes_the_title_and_file_types_and_returns_the_path(self):
        self.filedialog.askopenfilename.return_value = "/work/model.json"
        path = self.dialogs.open_file("Open model", (("Model", "*.json"), ("All files", "*.*")))
        self.filedialog.askopenfilename.assert_called_once_with(
            parent=self.root, title="Open model", filetypes=[("Model", "*.json"), ("All files", "*.*")]
        )
        self.assertEqual(path, "/work/model.json")

    def test_a_cancelled_open_returns_none(self):
        self.filedialog.askopenfilename.return_value = ""
        self.assertIsNone(self.dialogs.open_file("Open model", (("Model", "*.json"),)))

    def test_save_file_passes_the_extension_and_name_and_returns_the_path(self):
        self.filedialog.asksaveasfilename.return_value = "/work/out.json"
        path = self.dialogs.save_file("Save as", (("Model", "*.json"),), ".json", "model.json")
        self.filedialog.asksaveasfilename.assert_called_once_with(
            parent=self.root,
            title="Save as",
            filetypes=[("Model", "*.json")],
            defaultextension=".json",
            initialfile="model.json",
        )
        self.assertEqual(path, "/work/out.json")

    def test_a_cancelled_save_returns_none(self):
        self.filedialog.asksaveasfilename.return_value = ""
        self.assertIsNone(self.dialogs.save_file("Save as", (("Model", "*.json"),), ".json", "model.json"))


if __name__ == "__main__":
    unittest.main()
