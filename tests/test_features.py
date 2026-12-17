import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mbox_streamdeck.runtime import features


class FeatureTests(unittest.TestCase):
    def test_timers_stopwatch_and_world_clock(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_STATE_HOME": directory}):
            created = features.timer("focus", 60, "pomodoro")
            self.assertEqual(created["focus"]["kind"], "pomodoro")
            self.assertEqual(features.timer_status("focus")["finished"], False)
            self.assertTrue(features.stopwatch("work", "start")["work"]["running"])
            self.assertRegex(features.world_clock("UTC"), r"^20")

    def test_random_games_scores_habits_and_palette(self):
        self.assertIn(features.random_result("dice"), {str(value) for value in range(1, 7)})
        self.assertIn(features.random_result("coin"), {"heads", "tails"})
        self.assertEqual(features.random_result("choice", ["a"]), "a")
        self.assertEqual(len(features.bingo(5)), 5)
        self.assertEqual(features.score({"A": 2}, "A", 3)["A"], 5)
        self.assertTrue(features.habit({}, "stretch")["stretch"])
        self.assertEqual(features.palette(["#fff"], 9), "#fff")

    def test_local_collections_and_network_helpers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "quotes.txt").write_text("Keep going\n", encoding="utf-8")
            (root / "bookmarks.txt").write_text("https://example.com\n", encoding="utf-8")
            (root / "snippets.json").write_text(json.dumps({"hello": "Hello"}), encoding="utf-8")
            image = root / "frame.png"
            image.write_bytes(b"frame")
            self.assertEqual(features.affirmation(root / "quotes.txt"), "Keep going")
            self.assertEqual(features.random_bookmark(root / "bookmarks.txt"), "https://example.com")
            self.assertEqual(features.snippet(root / "snippets.json", "hello"), "Hello")
            self.assertEqual(features.animate(["a"], 4), "a")
            self.assertEqual(features.slideshow(root, 3), str(image))
        with patch.object(features.socket, "create_connection", side_effect=OSError):
            self.assertFalse(features.reachable("example.invalid"))


if __name__ == "__main__":
    unittest.main()

