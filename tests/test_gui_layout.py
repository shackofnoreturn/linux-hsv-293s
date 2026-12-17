"""Layout checks at the two window sizes, in both themes. Controls stay inside the window and their panels, wrapped text keeps
its full width and height, and option fields stay inside their form. Each check builds the real editor, lets Tk lay it out,
then compares widget boxes. The window is never withdrawn, because geometry needs a mapped window. Without a display the
tests are skipped.
"""

from __future__ import annotations

import contextlib
import tempfile
import tkinter as tk
import unittest
from collections.abc import Iterator
from pathlib import Path
from tkinter import ttk

from mbox_streamdeck import actions
from mbox_streamdeck.gui import main as gui_main
from mbox_streamdeck.gui import deck as gui_deck
from mbox_streamdeck.gui.options import OptionForm
from mbox_streamdeck.gui.theme import palette

SIZES = ((1180, 760), (980, 640))  # the default window, and the minimum the app allows
THEMES = (True, False)
FORM_WIDTHS = (160, 240, 290)  # narrow forms; a settings text box needs about 238 px before its scrollbar gets its full width
SHRINKABLE = (tk.Canvas, tk.Text, ttk.Combobox, ttk.Entry, ttk.Scale, ttk.Spinbox)  # these may be given less than they ask
KEY = ("key", "3-4")  # Roll a die: a form, a picture preview and buttons
LONG_STATUS = ("The label is longer than the key can show, so the device will cut it. "
               "Shorten the label to 24 characters or fewer.")
LONG_RESULT = "Started: Roll a die; Skipped: Open the default browser because the device is not connected; Errors: none"
CONTROLS = (tk.Label, tk.Canvas, tk.Text, ttk.Label, ttk.Button, ttk.Checkbutton, ttk.Combobox, ttk.Entry,
            ttk.Menubutton, ttk.Scale, ttk.Scrollbar, ttk.Spinbox)


def right_edge(widget: tk.Misc) -> int:
    return widget.winfo_rootx() + widget.winfo_width()


def bottom_edge(widget: tk.Misc) -> int:
    return widget.winfo_rooty() + widget.winfo_height()


def visible_controls(widget: tk.Misc) -> list[tk.Misc]:
    """Mapped controls under widget at any depth. Hidden widgets, such as an error label with no text, are skipped."""
    found: list[tk.Misc] = []
    for child in widget.winfo_children():
        if isinstance(child, CONTROLS) and child.winfo_ismapped():
            found.append(child)
        found.extend(visible_controls(child))
    return found


def _is_managed(widget: tk.Misc) -> bool:
    """True when pack or grid places the widget. A widget with no manager was hidden on purpose."""
    try:
        if widget.pack_info():
            return True
    except tk.TclError:
        pass
    return bool(widget.grid_info())


def squeezed(widget: tk.Misc) -> list[str]:
    """Problems in the layout under widget. Pack gives each control its request in order and unmaps the rest when the room
    runs out, so a squeezed scrollbar vanishes rather than overflowing. Fields and canvases shrink by design; every other
    control must get its requested width, and a managed control inside an on-screen parent must itself be on screen."""
    problems: list[str] = []
    for child in widget.winfo_children():
        if child.winfo_ismapped():
            if (isinstance(child, CONTROLS) and not isinstance(child, SHRINKABLE)
                    and child.winfo_width() < child.winfo_reqwidth()):
                problems.append(f"{child} is {child.winfo_width()} px wide, needs {child.winfo_reqwidth()}")
            problems.extend(squeezed(child))
        elif widget.winfo_ismapped() and _is_managed(child):
            problems.append(f"{child} is managed but not on screen")
    return problems


def settle(root: tk.Misc) -> None:
    """Let Tk lay out and map everything before any geometry is read."""
    for _ in range(5):
        root.update()


def _make_root() -> tk.Tk:
    try:
        return tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display: {error}") from error


def _destroy(root: tk.Misc) -> None:
    with contextlib.suppress(tk.TclError):
        root.destroy()


@contextlib.contextmanager
def editor_at(width: int, height: int, *, dark: bool) -> Iterator[tuple[tk.Tk, gui_main.EditorApp]]:
    """The real editor at one window size, laid out and not withdrawn. Leaving the block closes it."""
    root = _make_root()
    folder = tempfile.TemporaryDirectory()
    app: gui_main.EditorApp | None = None
    try:
        app = gui_main.EditorApp(
            root,
            Path(folder.name) / "config.json",
            gui_main.starter_profile(),
            dark=dark,
            session_options={"auto_start": False, "detect": lambda: None},
        )
        root.geometry(f"{width}x{height}+40+40")
        app.start()
        settle(root)
        yield root, app
    finally:
        if app is not None:
            with contextlib.suppress(tk.TclError):
                app.close()  # cancels the timers, then destroys the root
        _destroy(root)
        folder.cleanup()


class EditorLayoutTests(unittest.TestCase):
    def test_window_is_the_requested_size(self) -> None:
        for width, height in SIZES:
            with self.subTest(size=f"{width}x{height}"):
                with editor_at(width, height, dark=True) as (root, _app):
                    self.assertEqual((root.winfo_width(), root.winfo_height()), (width, height))

    def test_top_bar_controls_sit_inside_the_window_and_the_brightness_readout_is_whole(self) -> None:
        for width, height in SIZES:
            for dark in THEMES:
                with self.subTest(size=f"{width}x{height}", dark=dark):
                    with editor_at(width, height, dark=dark) as (root, app):
                        topbar = app.window.topbar
                        for control in visible_controls(topbar):
                            self.assertLessEqual(right_edge(control), right_edge(root), f"{control} runs past the window")
                        self.assertEqual(squeezed(topbar), [], "a top bar control is squeezed")
                        readout = topbar.brightness_label
                        self.assertGreaterEqual(readout.winfo_width(), readout.winfo_reqwidth(), "the readout is clipped")

    def test_columns_do_not_overlap_and_the_deck_keeps_its_minimum_width(self) -> None:
        for width, height in SIZES:
            for dark in THEMES:
                with self.subTest(size=f"{width}x{height}", dark=dark):
                    with editor_at(width, height, dark=dark) as (root, app):
                        window = app.window
                        self.assertLessEqual(right_edge(window.panel), window.deck.winfo_rootx(),
                                             "the actions panel overlaps the deck")
                        self.assertLessEqual(right_edge(window.deck), window.inspector.winfo_rootx(),
                                             "the deck overlaps the inspector")
                        self.assertGreaterEqual(window.deck.winfo_width(), gui_deck.min_width(),
                                                "the deck is narrower than its chassis")
                        self.assertLessEqual(right_edge(window.inspector), right_edge(root),
                                             "the inspector runs past the window")
                        self.assertLessEqual(right_edge(window.feed), right_edge(root),
                                             "the activity feed runs past the window")
                        self.assertLessEqual(bottom_edge(window.feed), bottom_edge(root),
                                             "the activity feed runs past the window")

    def test_action_rows_keep_their_titles_and_details_whole(self) -> None:
        for width, height in SIZES:
            for dark in THEMES:
                with self.subTest(size=f"{width}x{height}", dark=dark):
                    with editor_at(width, height, dark=dark) as (_root, app):
                        panel = app.window.panel
                        rows = [panel.row(action_id) for action_id in panel.shown_ids()]
                        mapped = [row for row in rows if row.winfo_ismapped()]
                        self.assertTrue(mapped, "no action row is on screen")
                        for row in mapped:
                            for label in (row.title, row.detail):
                                self.assertGreaterEqual(label.winfo_width(), label.winfo_reqwidth(),
                                                        f"{label.cget('text')!r} is clipped")

    def test_inspector_content_stays_inside_its_scrolled_panel_with_long_text(self) -> None:
        for width, height in SIZES:
            for dark in THEMES:
                with self.subTest(size=f"{width}x{height}", dark=dark):
                    with editor_at(width, height, dark=dark) as (root, app):
                        app._select_tile(KEY)
                        inspector = app.window.inspector
                        inspector._status.configure(text=LONG_STATUS)
                        inspector._result.configure(text=LONG_RESULT)
                        settle(root)
                        canvas = inspector._area._canvas
                        for control in visible_controls(inspector._area.inner):
                            self.assertLessEqual(right_edge(control), right_edge(canvas),
                                                 f"{control} runs past the panel")
                        self.assertEqual(squeezed(inspector), [], "an inspector control is squeezed")
                        for control in visible_controls(inspector._header):
                            self.assertLessEqual(right_edge(control), right_edge(inspector),
                                                 f"{control} runs past the inspector")
                        labels = [*inspector._wrapped, *inspector._form._wrapped]
                        for label in labels:
                            if not label.winfo_ismapped():
                                continue
                            text = label.cget("text")
                            self.assertGreaterEqual(label.winfo_width(), label.winfo_reqwidth(), f"{text!r} is clipped")
                            self.assertGreaterEqual(label.winfo_height(), label.winfo_reqheight(), f"{text!r} is cut off")


class OptionFormLayoutTests(unittest.TestCase):
    def test_every_setting_stays_inside_a_narrow_form(self) -> None:
        specs = [spec for spec in actions.BY_ID.values() if spec.options]
        self.assertTrue(specs, "the catalogue has no actions with settings")
        for dark in THEMES:
            with self.subTest(dark=dark):
                with editor_at(980, 640, dark=dark) as (root, _app):
                    for form_width in FORM_WIDTHS:
                        holder = ttk.Frame(root)
                        holder.place(x=0, y=0, width=form_width, height=600)
                        holder.lift()
                        form = OptionForm(holder, palette=palette(dark), on_change=lambda *_: None)
                        form.pack(fill="both", expand=True)
                        try:
                            for spec in specs:
                                with self.subTest(action=spec.id, width=form_width):
                                    form.show(spec)
                                    settle(root)
                                    for control in visible_controls(form):
                                        self.assertLessEqual(right_edge(control), right_edge(holder),
                                                             f"{control} runs past the {form_width}px form")
                                    self.assertEqual(squeezed(holder), [], f"squeezed or hidden at {form_width}px")
                                    for label in form._wrapped:
                                        if label.winfo_ismapped():
                                            self.assertGreaterEqual(label.winfo_height(), label.winfo_reqheight(),
                                                                    f"{label.cget('text')!r} is cut off")
                        finally:
                            holder.destroy()


if __name__ == "__main__":
    unittest.main()
