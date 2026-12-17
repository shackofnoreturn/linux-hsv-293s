"""Tests for gui_options.OptionForm: fields built from an ActionSpec, values and errors read back, and change notifications."""

from __future__ import annotations

import tkinter as tk
import unittest
from collections.abc import Iterator
from tkinter import ttk
from unittest.mock import Mock

from mbox_streamdeck.actions import ActionSpec, Option
from mbox_streamdeck.gui.options import OptionForm

PALETTE = {"field": "#2b2b2b", "text": "#eeeeee", "border": "#444444", "accent": "#5599ff"}

COUNT = Option("count", "Count", "int", 3, minimum=1, maximum=10)
TITLE = Option("title", "Title", "text", "Hello")
MODE = Option("mode", "Mode", "choice", "fast", choices=("fast", "slow"))
TINT = Option("tint", "Tint", "text", "#ff6b6b", check="hex_color", help="Use #rrggbb.")
PROFILE = Option("profile", "Profile", "profile", "")
COMMAND = Option("command", "Command", "command", "echo hi")
STEPS = Option("steps", "Steps", "lines", ("one", "two"))
JOBS = Option("jobs", "Jobs", "commands", ("echo a",))
FILE = Option("file", "File", "path", "")


def make_root() -> tk.Tk:
    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise unittest.SkipTest(f"no display available: {error}") from error
    root.withdraw()
    return root


def destroy_root(root: tk.Tk) -> None:
    """Run pending idle work while the interpreter is alive, so no stale callback fires in a later test."""
    root.update_idletasks()
    root.destroy()


def start_form(test: unittest.TestCase, **kwargs: object) -> tuple[OptionForm, Mock]:
    """A form under a withdrawn root, plus the mock that receives on_change calls."""
    root = make_root()
    test.addCleanup(destroy_root, root)
    changed = Mock()
    return OptionForm(root, palette=PALETTE, on_change=changed, **kwargs), changed


def make_spec(*options: Option) -> ActionSpec:
    return ActionSpec(id="demo.action", title="Demo action", category="Tools", description="Demo.", icon="demo", command="demo", options=options)


def walk(widget: tk.Misc) -> Iterator[tk.Misc]:
    for child in widget.winfo_children():
        yield child
        yield from walk(child)


def find(widget: tk.Misc, class_name: str, text: str | None = None) -> tk.Misc:
    """First descendant with the given winfo_class, and with the given text when one is asked for."""
    for child in walk(widget):
        if child.winfo_class() == class_name and (text is None or child.cget("text") == text):
            return child
    raise AssertionError(f"no {class_name} under {widget} with text {text!r}")


def fields(form: OptionForm) -> dict[str, tuple[tk.Misc, ttk.Label]]:
    """Field label -> (input widget, error label), in the order the form packs its children."""
    children = form.winfo_children()
    found = {}
    for index, child in enumerate(children):
        if isinstance(child, ttk.Label) and child.cget("style") == "Panel.TLabel":
            error = next(later for later in children[index + 1 :] if isinstance(later, ttk.Label) and later.cget("style") == "Panel.Error.TLabel")
            found[child.cget("text")] = (children[index + 1], error)
    return found


def type_into(entry: tk.Misc, text: str) -> None:
    """Replace the text of an entry or spinbox. Its textvariable follows, so the form sees the change."""
    entry.delete(0, "end")
    entry.insert(0, text)


def type_lines(box: tk.Misc, text: str) -> None:
    box.delete("1.0", "end")
    box.insert("1.0", text)


class ShowTests(unittest.TestCase):
    def test_no_spec_builds_nothing(self):
        form, _ = start_form(self)
        form.show(None)
        self.assertIsNone(form.spec)
        self.assertEqual(form.winfo_children(), [])
        self.assertEqual((form.values(), form.errors(), form.options()), ({}, {}, {}))

    def test_an_action_without_settings_says_so(self):
        form, _ = start_form(self)
        form.show(make_spec())
        (note,) = form.winfo_children()
        self.assertEqual((note.cget("text"), note.cget("style")), ("This action has no settings.", "Panel.Muted.TLabel"))
        self.assertEqual(form.options(), {})

    def test_each_option_gets_its_label_and_then_its_input(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT, TITLE))
        found = fields(form)
        self.assertEqual(list(found), ["Count", "Title"])
        self.assertEqual([widget.winfo_class() for widget, _error in found.values()], ["TSpinbox", "TEntry"])

    def test_defaults_fill_in_missing_values_and_given_ones_replace_them(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT, TITLE), {"count": 7})
        self.assertEqual(form.values(), {"count": 7, "title": "Hello"})

    def test_showing_another_action_replaces_the_fields(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT))
        form.show(make_spec(TITLE))
        self.assertEqual(list(fields(form)), ["Title"])
        self.assertEqual(form.values(), {"title": "Hello"})

    def test_a_bool_default_is_shown_as_a_ticked_checkbox(self):
        form, _ = start_form(self)
        form.show(make_spec(Option("enabled", "Notify", "bool", True)))
        self.assertEqual(find(form, "TCheckbutton").cget("text"), "Enabled")
        self.assertEqual(form.values(), {"enabled": True})

    def test_a_list_default_is_shown_one_line_per_item(self):
        form, _ = start_form(self)
        form.show(make_spec(STEPS))
        box = find(fields(form)["Steps"][0], "Text")
        self.assertEqual(box.get("1.0", "end-1c"), "one\ntwo")
        self.assertEqual(form.options(), {"steps": ["one", "two"]})

    def test_help_text_is_shown_as_a_muted_label(self):
        form, _ = start_form(self)
        form.show(make_spec(TINT))
        muted = [child.cget("text") for child in form.winfo_children() if child.cget("style") == "Panel.Muted.TLabel"]
        self.assertEqual(muted, ["Use #rrggbb."])


class ValueTests(unittest.TestCase):
    def test_a_whole_number_is_read_as_an_int(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT))
        type_into(fields(form)["Count"][0], "7")
        self.assertEqual(form.values(), {"count": 7})
        self.assertEqual(form.options(), {"count": 7})

    def test_text_that_is_not_a_number_is_kept_and_reported(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT))
        type_into(fields(form)["Count"][0], "abc")
        self.assertEqual(form.values(), {"count": "abc"})
        self.assertEqual(form.errors(), {"count": "Count must be a whole number"})
        with self.assertRaises(ValueError) as caught:
            form.options()
        self.assertEqual(str(caught.exception), "Count must be a whole number")

    def test_numbers_outside_the_limits_are_reported(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT))
        entry = fields(form)["Count"][0]
        type_into(entry, "11")
        self.assertEqual(form.errors(), {"count": "Count must be at most 10"})
        type_into(entry, "0")
        self.assertEqual(form.errors(), {"count": "Count must be at least 1"})

    def test_a_valid_number_clears_the_error(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT))
        entry = fields(form)["Count"][0]
        type_into(entry, "abc")
        type_into(entry, "4")
        self.assertEqual(form.errors(), {})
        self.assertEqual(form.options(), {"count": 4})

    def test_text_is_stripped_when_the_options_are_read(self):
        form, _ = start_form(self)
        form.show(make_spec(TITLE))
        type_into(fields(form)["Title"][0], "  Hi  ")
        self.assertEqual(form.values(), {"title": "  Hi  "})
        self.assertEqual(form.options(), {"title": "Hi"})

    def test_blank_text_is_reported(self):
        form, _ = start_form(self)
        form.show(make_spec(TITLE))
        type_into(fields(form)["Title"][0], "   ")
        self.assertEqual(form.errors(), {"title": "Title must be 1 to 500 characters"})

    def test_options_raises_the_first_problem_in_spec_order(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT, TITLE))
        type_into(fields(form)["Count"][0], "x")
        type_into(fields(form)["Title"][0], "")
        self.assertEqual(
            form.errors(),
            {"count": "Count must be a whole number", "title": "Title must be 1 to 500 characters"},
        )
        with self.assertRaises(ValueError) as caught:
            form.options()
        self.assertEqual(str(caught.exception), "Count must be a whole number")

    def test_choice_values_are_read_and_the_combobox_is_read_only(self):
        form, _ = start_form(self)
        form.show(make_spec(MODE))
        combo = fields(form)["Mode"][0]
        self.assertEqual((str(combo.cget("state")), tuple(combo.cget("values"))), ("readonly", ("fast", "slow")))
        combo.set("slow")
        self.assertEqual(form.options(), {"mode": "slow"})

    def test_hex_colours_are_checked_when_the_option_asks_for_it(self):
        form, _ = start_form(self)
        form.show(make_spec(TINT))
        entry = fields(form)["Tint"][0]
        type_into(entry, "red")
        self.assertEqual(form.errors(), {"tint": "Tint must be hex colors such as #ff6b6b"})
        type_into(entry, "#00aaff")
        self.assertEqual(form.errors(), {})

    def test_profile_names_allow_spaces_dashes_and_underscores_only(self):
        form, _ = start_form(self)
        form.show(make_spec(PROFILE))
        entry = fields(form)["Profile"][0]
        type_into(entry, "bad/name")
        self.assertEqual(form.errors(), {"profile": "Profile may use letters, numbers, spaces, dashes and underscores"})
        type_into(entry, "Home Office-1_a")
        self.assertEqual(form.options(), {"profile": "Home Office-1_a"})

    def test_a_command_must_parse_as_arguments(self):
        form, _ = start_form(self)
        form.show(make_spec(COMMAND))
        entry = fields(form)["Command"][0]
        type_into(entry, "echo 'open")
        self.assertEqual(form.errors(), {"command": "Command must be a command with optional arguments"})
        type_into(entry, "echo hi")
        self.assertEqual(form.options(), {"command": "echo hi"})

    def test_lines_are_split_and_a_blank_line_is_reported(self):
        form, _ = start_form(self)
        form.show(make_spec(STEPS))
        type_lines(find(fields(form)["Steps"][0], "Text"), "a\n\nb")
        self.assertEqual(form.errors(), {"steps": "Steps lines must be 1 to 500 characters"})

    def test_more_than_200_lines_is_reported(self):
        form, _ = start_form(self)
        form.show(make_spec(STEPS))
        type_lines(find(fields(form)["Steps"][0], "Text"), "\n".join(["x"] * 201))
        self.assertEqual(form.errors(), {"steps": "Steps needs 1 to 200 lines"})

    def test_commands_must_have_valid_quoting(self):
        form, _ = start_form(self)
        form.show(make_spec(JOBS))
        type_lines(find(fields(form)["Jobs"][0], "Text"), "echo 'open")
        self.assertEqual(form.errors(), {"jobs": "Jobs must contain commands with valid quoting"})


class ChangeTests(unittest.TestCase):
    def test_typing_in_a_field_calls_on_change_once(self):
        form, changed = start_form(self)
        form.show(make_spec(TITLE))
        fields(form)["Title"][0].insert("end", "!")
        changed.assert_called_once_with()
        self.assertEqual(form.options(), {"title": "Hello!"})

    def test_showing_a_spec_does_not_call_on_change(self):
        form, changed = start_form(self)
        form.show(make_spec(COUNT, TITLE, STEPS, JOBS))
        form.update()
        changed.assert_not_called()

    def test_an_invalid_edit_shows_its_message_and_a_valid_one_hides_it(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT))
        entry, error = fields(form)["Count"]
        self.assertEqual(error.winfo_manager(), "")
        type_into(entry, "x")
        self.assertEqual((error.winfo_manager(), error.cget("text")), ("pack", "Count must be a whole number"))
        type_into(entry, "4")
        self.assertEqual((error.winfo_manager(), error.cget("text")), ("", ""))

    def test_a_value_that_is_invalid_when_shown_is_flagged_at_once(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT), {"count": "x"})
        _entry, error = fields(form)["Count"]
        self.assertEqual((error.winfo_manager(), error.cget("text")), ("pack", "Count must be a whole number"))

    def test_a_bool_toggle_calls_on_change_with_the_new_value(self):
        form, changed = start_form(self)
        form.show(make_spec(Option("enabled", "Notify", "bool", False)))
        find(form, "TCheckbutton").invoke()
        changed.assert_called_once_with()
        self.assertEqual(form.values(), {"enabled": True})

    def test_each_text_box_edit_is_reported_separately(self):
        form, changed = start_form(self)
        form.show(make_spec(STEPS))
        box = find(fields(form)["Steps"][0], "Text")
        box.insert("end", "\nthree")
        form.update()
        box.insert("end", "\nfour")
        form.update()
        self.assertEqual(changed.call_count, 2)
        self.assertEqual(form.options(), {"steps": ["one", "two", "three", "four"]})

    def test_browse_sets_the_path_and_calls_on_change(self):
        browse = Mock(return_value="/tmp/picked.txt")
        form, changed = start_form(self, browse=browse)
        form.show(make_spec(FILE))
        find(form, "TButton", "Browse...").invoke()
        browse.assert_called_once_with()
        self.assertEqual(form.values(), {"file": "/tmp/picked.txt"})
        changed.assert_called_once_with()

    def test_a_cancelled_browse_keeps_the_path_and_reports_nothing(self):
        form, changed = start_form(self, browse=Mock(return_value=None))
        form.show(make_spec(FILE), {"file": "/tmp/kept.txt"})
        find(form, "TButton", "Browse...").invoke()
        self.assertEqual(form.values(), {"file": "/tmp/kept.txt"})
        changed.assert_not_called()


class WidgetTests(unittest.TestCase):
    def test_number_fields_take_their_limits_from_the_option(self):
        form, _ = start_form(self)
        form.show(make_spec(COUNT, Option("total", "Total", "int", 5)))
        count, total = fields(form)["Count"][0], fields(form)["Total"][0]
        self.assertEqual((float(count.cget("from")), float(count.cget("to"))), (1.0, 10.0))
        self.assertEqual((float(total.cget("from")), float(total.cget("to"))), (0.0, 999999.0))

    def test_a_path_field_gets_a_browse_button_only_when_a_browser_is_given(self):
        form, _ = start_form(self)
        form.show(make_spec(FILE))
        self.assertEqual(fields(form)["File"][0].winfo_class(), "TEntry")
        form, _ = start_form(self, browse=Mock(return_value=None))
        form.show(make_spec(FILE))
        row = fields(form)["File"][0]
        self.assertEqual(row.winfo_class(), "TFrame")
        self.assertEqual(find(row, "TButton", "Browse...").winfo_class(), "TButton")

    def test_profile_suggestions_come_from_the_profiles_callable(self):
        form, _ = start_form(self, profiles=lambda: ["home", "office"])
        form.show(make_spec(PROFILE))
        self.assertEqual(tuple(fields(form)["Profile"][0].cget("values")), ("home", "office"))


if __name__ == "__main__":
    unittest.main()
