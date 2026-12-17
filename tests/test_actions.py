import shlex
import unittest

from mbox_streamdeck import actions


class CatalogTests(unittest.TestCase):
    def test_ids_and_titles_are_unique(self):
        ids = [spec.id for spec in actions.ACTIONS]
        titles = [spec.title for spec in actions.ACTIONS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(titles), len(set(titles)))

    def test_every_action_has_known_category_and_icon_file(self):
        for spec in actions.ACTIONS:
            with self.subTest(action=spec.id):
                self.assertIn(spec.category, actions.CATEGORIES)
                self.assertTrue(actions.icon_path(spec.icon).is_file(), spec.icon)

    def test_feature_ids_are_unique_and_cover_existing_dice_and_coin(self):
        features = [spec.feature for spec in actions.ACTIONS if spec.feature]
        self.assertEqual(len(features), len(set(features)))
        self.assertIn("dice", features)
        self.assertIn("coin", features)

    def test_every_option_default_is_accepted(self):
        for spec in actions.ACTIONS:
            with self.subTest(action=spec.id):
                values = actions.normalize_options(spec, actions.default_options(spec))
                self.assertEqual(set(values), {option.name for option in spec.options})

    def test_starter_layout_uses_known_actions_for_every_position(self):
        self.assertEqual(set(actions.STARTER_LAYOUT), set(actions.POSITIONS))
        for action_id in actions.STARTER_LAYOUT.values():
            self.assertIn(action_id, actions.BY_ID)

    def test_preset_commands_are_argv_parseable(self):
        for spec in actions.ACTIONS:
            if spec.command:
                with self.subTest(action=spec.id):
                    self.assertTrue(shlex.split(spec.command))


class OptionTests(unittest.TestCase):
    def setUp(self):
        self.timer = actions.action_by_id("focus.timer")
        self.palette = actions.action_by_id("fun.palette")
        self.network = actions.action_by_id("tools.network")
        self.bookmark = actions.action_by_id("tools.bookmark")

    def test_unknown_option_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown option"):
            actions.normalize_options(self.timer, {"seconds": 3})

    def test_int_bounds_and_bool_rejection(self):
        with self.assertRaisesRegex(ValueError, "at least"):
            actions.normalize_options(self.timer, {"minutes": 0})
        with self.assertRaisesRegex(ValueError, "at most"):
            actions.normalize_options(self.timer, {"minutes": 1441})
        with self.assertRaisesRegex(ValueError, "whole number"):
            actions.normalize_options(self.timer, {"minutes": True})

    def test_choice_accepts_integer_text_and_rejects_others(self):
        dice = actions.action_by_id("fun.dice")
        self.assertEqual(actions.normalize_options(dice, {"sides": 20})["sides"], "20")
        with self.assertRaisesRegex(ValueError, "one of"):
            actions.normalize_options(dice, {"sides": "7"})

    def test_text_is_trimmed_and_must_not_be_empty(self):
        self.assertEqual(actions.normalize_options(self.timer, {"name": "  Focus  "})["name"], "Focus")
        with self.assertRaisesRegex(ValueError, "1 to"):
            actions.normalize_options(self.timer, {"name": "   "})

    def test_lines_accept_text_or_list_and_drop_nothing_silently(self):
        values = actions.normalize_options(self.palette, {"colors": "#ffffff\n#000000"})
        self.assertEqual(values["colors"], ["#ffffff", "#000000"])
        with self.assertRaisesRegex(ValueError, "1 to"):
            actions.normalize_options(self.palette, {"colors": ["#ffffff", " "]})

    def test_hex_colors_are_checked(self):
        with self.assertRaisesRegex(ValueError, "hex colors"):
            actions.normalize_options(self.palette, {"colors": ["red"]})

    def test_hostname_and_http_url_checks(self):
        with self.assertRaisesRegex(ValueError, "host name"):
            actions.normalize_options(self.network, {"host": "bad host!"})
        self.assertEqual(actions.normalize_options(self.network, {"host": "example.com"})["host"], "example.com")
        with self.assertRaisesRegex(ValueError, "http or https"):
            actions.normalize_options(self.bookmark, {"urls": ["file:///etc/passwd"]})


class BuildKeyEntryTests(unittest.TestCase):
    def test_preset_builds_command_with_icon_image(self):
        entry = actions.build_key_entry("media.play_pause", image="/tmp/play.png")
        self.assertEqual(entry, {"label": "Play / pause", "image": "/tmp/play.png", "command": "playerctl play-pause"})

    def test_feature_entry_carries_normalized_options(self):
        entry = actions.build_key_entry("focus.pomodoro", {"break_minutes": 10})
        self.assertEqual(entry["feature"], "pomodoro")
        self.assertEqual(entry["options"], {"focus_minutes": 25, "break_minutes": 10})
        self.assertIsNone(entry["command"])

    def test_template_quotes_arguments_so_they_stay_one_argv_item(self):
        url = "https://example.com/?a=1&b=two%20words;$(id)"
        entry = actions.build_key_entry("apps.open_website", {"url": url})
        self.assertEqual(shlex.split(entry["command"]), ["xdg-open", url])

    def test_template_rejects_empty_application_path(self):
        with self.assertRaisesRegex(ValueError, "path is required"):
            actions.build_key_entry("apps.open_app", {"path": ""})

    def test_profile_switch_and_sequence_entries(self):
        self.assertEqual(
            actions.build_key_entry("other.switch_profile", {"profile": "Work"})["switch_profile"], "Work"
        )
        entry = actions.build_key_entry("other.sequence", {"commands": ["notify-send Hi", "wpctl set-mute @DEFAULT_AUDIO_SINK@ 1"]})
        self.assertEqual(entry["actions"][0], "notify-send Hi")

    def test_custom_command_must_parse_and_profile_name_is_restricted(self):
        with self.assertRaisesRegex(ValueError, "command"):
            actions.build_key_entry("other.custom", {"command": "echo 'unterminated"})
        with self.assertRaisesRegex(ValueError, "letters"):
            actions.build_key_entry("other.switch_profile", {"profile": "../etc"})


class NormalizeKeyTests(unittest.TestCase):
    def test_starter_entries_round_trip_through_normalize_key(self):
        for position, action_id in actions.STARTER_LAYOUT.items():
            with self.subTest(position=position):
                entry = actions.build_key_entry(action_id)
                normalized = actions.normalize_key(position, entry)
                self.assertEqual(normalized["label"], entry["label"])

    def test_rejects_non_canonical_or_unknown_positions(self):
        for position in ("0-1", "1-6", "01-1", "1-1 ", 11, None):
            with self.subTest(position=position):
                with self.assertRaisesRegex(ValueError, "invalid key position"):
                    actions.normalize_key(position, {"label": "x"})

    def test_rejects_unknown_feature_and_conflicting_fields(self):
        with self.assertRaisesRegex(ValueError, "invalid or conflicting"):
            actions.normalize_key("1-1", {"feature": "rocket"})
        with self.assertRaisesRegex(ValueError, "invalid or conflicting"):
            actions.normalize_key("1-1", {"feature": "dice", "command": "true"})
        with self.assertRaisesRegex(ValueError, "options without a feature"):
            actions.normalize_key("1-1", {"command": "true", "options": {}})

    def test_feature_options_are_validated_and_defaulted(self):
        normalized = actions.normalize_key("1-1", {"feature": "dice"})
        self.assertEqual(normalized["options"], {"sides": "6"})
        with self.assertRaisesRegex(ValueError, "one of"):
            actions.normalize_key("1-1", {"feature": "dice", "options": {"sides": "9"}})

    def test_command_and_profile_target_cannot_be_combined(self):
        with self.assertRaisesRegex(ValueError, "both a command and profile"):
            actions.normalize_key("1-1", {"command": "true", "switch_profile": "Work"})

    def test_profile_name_characters_are_restricted(self):
        with self.assertRaisesRegex(ValueError, "invalid profile target"):
            actions.normalize_key("1-1", {"switch_profile": "a/b"})

    def test_action_sequence_items_must_parse(self):
        with self.assertRaisesRegex(ValueError, "invalid action sequence"):
            actions.normalize_key("1-1", {"actions": ["echo 'open"]})
        normalized = actions.normalize_key("1-1", {"actions": ["notify-send hi"]})
        self.assertEqual(normalized["actions"], ["notify-send hi"])

    def test_action_for_key_recognises_presets_and_features(self):
        self.assertEqual(actions.action_for_key({"command": "playerctl next"}).id, "media.next")
        self.assertEqual(actions.action_for_key({"feature": "coin"}).id, "fun.coin")
        self.assertIsNone(actions.action_for_key({"command": "make tea"}))

    def test_template_keys_are_recognised_from_their_command(self):
        entry = actions.build_key_entry("apps.open_website", {"url": "https://example.com"})
        self.assertEqual(actions.action_for_key(entry).id, "apps.open_website")
        self.assertEqual(
            actions.template_options(actions.BY_ID["apps.open_website"], entry["command"]),
            {"url": "https://example.com"},
        )
        self.assertEqual(actions.action_for_key({"command": "xdg-open https://a.example"}).id, "apps.open_website")
        self.assertIsNone(actions.action_for_key({"command": "xdg-open"}))
        self.assertIsNone(actions.action_for_key({"command": "xdg-open notes.txt"}))

    def test_preset_command_wins_over_template_match(self):
        self.assertEqual(actions.action_for_key({"command": "xdg-open https://www.google.com"}).id, "apps.browser")

    def test_whitespace_only_command_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "command is empty"):
            actions.normalize_key("1-1", {"command": "   "})


if __name__ == "__main__":
    unittest.main()
