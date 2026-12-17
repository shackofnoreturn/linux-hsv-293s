"""Tests for gui_catalog: the word search over the action catalog and the grouped dropdown labels."""

from __future__ import annotations

import unittest

from mbox_streamdeck import actions
from mbox_streamdeck.gui.catalog import action_for_choice, choice_label, choices, matches, search

DOT = "·"


def spec(action_id: str) -> actions.ActionSpec:
    return actions.action_by_id(action_id)


class MatchTests(unittest.TestCase):
    def test_blank_query_matches_every_action(self):
        self.assertIs(matches(spec("media.next"), ""), True)
        self.assertIs(matches(spec("media.next"), "   \t "), True)

    def test_every_word_must_appear_and_case_is_ignored(self):
        self.assertIs(matches(spec("media.next"), "NEXT Track"), True)
        self.assertIs(matches(spec("media.next"), "next pause"), False)

    def test_title_description_category_and_id_are_all_searched(self):
        probe = actions.ActionSpec("zz.kick", "Alpha", "Media", "Beta", "play")
        for query, expected in (("alpha", True), ("beta", True), ("media", True), ("kick", True), ("gamma", False)):
            with self.subTest(query=query):
                self.assertIs(matches(probe, query), expected)


class SearchTests(unittest.TestCase):
    def test_empty_query_lists_every_action_in_category_order(self):
        groups = search()
        self.assertEqual([category for category, _ in groups], list(actions.CATEGORIES))
        flattened = [item for _, group in groups for item in group]
        expected = [item for category in actions.CATEGORIES for item in actions.ACTIONS if item.category == category]
        self.assertEqual(flattened, expected)
        self.assertEqual(len(flattened), len(actions.ACTIONS))

    def test_matches_are_grouped_and_empty_groups_are_dropped(self):
        self.assertEqual(search("pomodoro"), [("Focus", [spec("focus.pomodoro")])])

    def test_every_word_of_a_query_must_match(self):
        self.assertEqual(search("media pause"), [("Media", [spec("media.play_pause"), spec("media.pause")])])
        self.assertEqual(search("lock screen"), [("System", [spec("system.lock")])])

    def test_query_with_no_match_returns_no_groups(self):
        self.assertEqual(search("zzqx"), [])


class ChoiceTests(unittest.TestCase):
    def test_choice_label_joins_category_and_title_with_a_middle_dot(self):
        self.assertEqual(choice_label(spec("media.next")), f"Media {DOT} Next track")

    def test_choices_cover_each_action_once_in_group_order(self):
        pairs = choices()
        self.assertEqual([item for _, item in pairs], [item for _, group in search() for item in group])
        self.assertEqual(len(pairs), len(actions.ACTIONS))
        self.assertEqual(len({label for label, _ in pairs}), len(actions.ACTIONS))
        for label, item in pairs:
            self.assertEqual(label, f"{item.category} {DOT} {item.title}")
        self.assertEqual(pairs[0][0], f"Media {DOT} Play / pause")

    def test_action_for_choice_returns_the_spec_for_an_exact_label_only(self):
        for label, item in choices():
            self.assertEqual(action_for_choice(label), item)
        self.assertEqual(action_for_choice(f"Media {DOT} Next track"), spec("media.next"))
        for label in ("Next track", f"media {DOT} next track", ""):
            with self.subTest(label=label):
                self.assertIsNone(action_for_choice(label))


if __name__ == "__main__":
    unittest.main()
