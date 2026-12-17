import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from mbox_streamdeck import actions
from mbox_streamdeck import configure


class ConfigureKeyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "config.json"
        self.profile = {"version": 1, "brightness": 100, "keys": {}}

    def edit(self, *answers):
        out, err = StringIO(), StringIO()
        with patch("builtins.input", side_effect=list(answers)), redirect_stdout(out), redirect_stderr(err):
            configure.configure_key(self.profile, self.path)
        return out.getvalue(), err.getvalue()

    def test_feature_key_takes_options_and_default_label(self):
        self.edit("1-1", "focus.timer", "Tea", "3", "", "")
        self.assertEqual(self.profile["keys"]["1-1"], {
            "label": "Countdown timer",
            "image": None,
            "command": None,
            "feature": "timer",
            "options": {"name": "Tea", "minutes": 3},
        })

    def test_invalid_position_action_and_option_are_asked_again(self):
        _, err = self.edit("9-9", "1-1", "nope", "focus.timer", "Tea", "0", "5", "", "")
        self.assertIn("Position must be row-column", err)
        self.assertIn("Unknown action", err)
        self.assertIn("at least 1", err)
        self.assertEqual(self.profile["keys"]["1-1"]["options"]["minutes"], 5)

    def test_unbalanced_command_is_asked_again(self):
        _, err = self.edit("2-2", "other.custom", "echo 'open", "notify-send Hi", "", "")
        self.assertIn("must be a command", err)
        self.assertEqual(self.profile["keys"]["2-2"]["command"], "notify-send Hi")
        self.assertEqual(self.profile["keys"]["2-2"]["label"], "Custom command")

    def test_dash_clears_action_and_keeps_label_and_image(self):
        self.profile["keys"]["1-1"] = {"label": "Music", "image": None, "command": "playerctl play-pause"}
        self.edit("1-1", "-", "", "")
        self.assertEqual(self.profile["keys"]["1-1"], {"label": "Music", "image": None, "command": None})

    def test_keeping_an_action_keeps_its_options(self):
        before = {
            "label": "Countdown timer",
            "image": None,
            "command": None,
            "feature": "timer",
            "options": {"name": "Tea", "minutes": 3},
        }
        self.profile["keys"]["1-1"] = dict(before)
        self.edit("1-1", "", "", "", "", "")
        self.assertEqual(self.profile["keys"]["1-1"], before)

    def test_template_key_keeps_its_url(self):
        entry = actions.build_key_entry("apps.open_website", {"url": "https://example.com"})
        self.profile["keys"]["1-4"] = dict(entry)
        self.edit("1-4", "", "", "", "")
        self.assertEqual(self.profile["keys"]["1-4"], entry)

    def test_lines_option_reads_one_entry_per_line(self):
        self.edit("1-3", "fun.picker", "Rock", "Paper", "", "", "")
        self.assertEqual(self.profile["keys"]["1-3"]["options"], {"choices": ["Rock", "Paper"]})

    def test_image_is_copied_into_the_profile_icons_folder(self):
        source = self.root / "pic.png"
        source.write_bytes(b"icon")
        self.edit("3-5", "media.next", "", str(source))
        self.assertEqual(self.profile["keys"]["3-5"]["image"], "icons/key-3-5.png")
        self.assertEqual((self.root / "icons" / "key-3-5.png").read_bytes(), b"icon")

    def test_question_mark_lists_actions_before_choosing(self):
        out, _ = self.edit("1-2", "?", "media.next", "", "")
        self.assertIn("media.next", out)
        self.assertEqual(self.profile["keys"]["1-2"]["command"], "playerctl next")


class ConfigureMenuTests(unittest.TestCase):
    def test_menu_adds_a_key_and_saves_it(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "config.json"
        with patch("builtins.input", side_effect=["k", "1-1", "focus.stopwatch", "", "", "s"]), redirect_stdout(StringIO()):
            self.assertEqual(configure.main(["--config", str(path)]), 0)
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["keys"]["1-1"], {
            "label": "Stopwatch",
            "image": None,
            "command": None,
            "feature": "stopwatch",
            "options": {},
        })


if __name__ == "__main__":
    unittest.main()
