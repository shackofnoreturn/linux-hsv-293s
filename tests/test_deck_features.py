"""Unit tests for deck_features: contract shape, JSON-safe state and feature rules."""

import inspect
import json
import random
import re
import unittest
from datetime import datetime, timezone

from mbox_streamdeck import actions
from mbox_streamdeck.runtime import deck_features
from mbox_streamdeck.runtime.deck_types import EFFECT_KINDS, Context, Effect, Frame, Step

HEX_COLOR = re.compile(r"#[0-9a-f]{6}")


def make_ctx(now=1000.0, today="2026-12-17", seed=7, position="1-1"):
    return Context(position=position, now=now, today=today, rng=random.Random(seed))


def opts(feature, **values):
    return actions.normalize_options(actions.FEATURES[feature], values)


def assert_json_state(test, state):
    test.assertIsInstance(state, dict)
    test.assertEqual(json.loads(json.dumps(state)), state)


def check_step(test, step):
    test.assertIsInstance(step, Step)
    assert_json_state(test, step.state)
    for effect in step.effects:
        test.assertIsInstance(effect, Effect)
        test.assertIn(effect.kind, EFFECT_KINDS)


def check_frame(test, frame):
    test.assertIsInstance(frame, Frame)
    test.assertLessEqual(len(frame.caption), 12)
    test.assertLessEqual(len(frame.value), 14)
    test.assertLessEqual(len(frame.footer), 18)
    test.assertTrue(frame.color is None or HEX_COLOR.fullmatch(frame.color), frame.color)


class HandlerContractTests(unittest.TestCase):
    def test_handler_keys_match_feature_catalog(self):
        self.assertEqual(set(deck_features.HANDLERS), set(actions.FEATURES))

    def test_optional_callbacks_match_spec(self):
        handlers = deck_features.HANDLERS
        self.assertEqual({k for k, h in handlers.items() if h.hold}, {"timer", "pomodoro", "stopwatch", "habit", "score", "bingo"})
        self.assertEqual({k for k, h in handlers.items() if h.tick}, {"timer", "pomodoro"})
        self.assertEqual({k for k, h in handlers.items() if h.deliver}, {"network"})

    def test_module_avoids_ambient_clock_random_and_io(self):
        source = inspect.getsource(deck_features)
        for banned in ("import random", "import socket", "import subprocess", "datetime.now", "time.time"):
            self.assertNotIn(banned, source)

    def test_every_handler_survives_its_lifecycle_with_json_state(self):
        for feature, handler in deck_features.HANDLERS.items():
            with self.subTest(feature=feature):
                options = opts(feature)
                ctx = make_ctx()
                state = handler.initial(options, ctx)
                assert_json_state(self, state)
                check_frame(self, handler.frame(options, state, ctx))
                for _ in range(3):
                    step = handler.press(options, state, ctx)
                    check_step(self, step)
                    state = step.state
                    check_frame(self, handler.frame(options, state, ctx))
                if handler.hold:
                    step = handler.hold(options, state, ctx)
                    check_step(self, step)
                    state = step.state
                    check_frame(self, handler.frame(options, state, ctx))
                if handler.tick:
                    step = handler.tick(options, state, make_ctx(now=ctx.now + 10**7))
                    if step is not None:
                        check_step(self, step)
                if handler.deliver:
                    step = handler.deliver(options, state, ctx, {"token": state["token"], "ok": True})
                    check_step(self, step)

    def test_empty_lists_never_raise_and_change_nothing(self):
        cases = {
            "picker": {"choices": []},
            "quote": {"quotes": []},
            "palette": {"colors": []},
            "snippet": {"text": []},
            "bookmark": {"urls": []},
        }
        for feature, values in cases.items():
            with self.subTest(feature=feature):
                handler = deck_features.HANDLERS[feature]
                options = {**opts(feature), **values}
                ctx = make_ctx()
                state = handler.initial(options, ctx)
                step = handler.press(options, state, ctx)
                check_step(self, step)
                self.assertEqual(step.state, state)
                self.assertEqual(step.effects, ())
                check_frame(self, handler.frame(options, state, ctx))


class TimerTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["timer"]
        self.options = opts("timer", name="Tea", minutes=2)

    def test_initial_is_ready_with_full_duration(self):
        ctx = make_ctx()
        state = self.handler.initial(self.options, ctx)
        self.assertEqual(state, {"status": "ready", "remaining": 120, "ends_at": None})
        frame = self.handler.frame(self.options, state, ctx)
        self.assertEqual((frame.caption, frame.value, frame.footer, frame.color), ("Tea", "02:00", "READY", None))

    def test_press_runs_pauses_and_resumes(self):
        state = self.handler.initial(self.options, make_ctx(now=1000.0))
        state = self.handler.press(self.options, state, make_ctx(now=1000.0)).state
        self.assertEqual(state, {"status": "running", "remaining": 120, "ends_at": 1120.0})
        frame = self.handler.frame(self.options, state, make_ctx(now=1030.0))
        self.assertEqual((frame.value, frame.footer, frame.color), ("01:30", "RUNNING", "#17352b"))
        state = self.handler.press(self.options, state, make_ctx(now=1030.0)).state
        self.assertEqual(state, {"status": "paused", "remaining": 90.0, "ends_at": None})
        frame = self.handler.frame(self.options, state, make_ctx(now=2000.0))
        self.assertEqual((frame.value, frame.footer, frame.color), ("01:30", "PAUSED", "#3d3420"))
        state = self.handler.press(self.options, state, make_ctx(now=1040.0)).state
        self.assertEqual(state["ends_at"], 1130.0)

    def test_tick_finishes_exactly_at_deadline(self):
        state = {"status": "running", "remaining": 120, "ends_at": 1120.0}
        self.assertIsNone(self.handler.tick(self.options, state, make_ctx(now=1119.5)))
        step = self.handler.tick(self.options, state, make_ctx(now=1120.0))
        self.assertEqual(step.state, {"status": "done", "remaining": 0, "ends_at": None})
        self.assertEqual(step.effects, (Effect("notify", "Tea finished"),))
        ready = {"status": "ready", "remaining": 120, "ends_at": None}
        self.assertIsNone(self.handler.tick(self.options, ready, make_ctx(now=9999.0)))

    def test_done_press_and_hold_reset_to_full_duration(self):
        ready = {"status": "ready", "remaining": 120, "ends_at": None}
        done = {"status": "done", "remaining": 0, "ends_at": None}
        self.assertEqual(self.handler.press(self.options, done, make_ctx()).state, ready)
        running = {"status": "running", "remaining": 120, "ends_at": 1500.0}
        self.assertEqual(self.handler.hold(self.options, running, make_ctx()).state, ready)
        frame = self.handler.frame(self.options, done, make_ctx())
        self.assertEqual((frame.value, frame.footer, frame.color), ("00:00", "DONE", "#4a1f24"))


class PomodoroTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["pomodoro"]
        self.options = opts("pomodoro", focus_minutes=2, break_minutes=1)

    def test_initial_is_focus_ready(self):
        ctx = make_ctx()
        state = self.handler.initial(self.options, ctx)
        self.assertEqual(state, {"phase": "focus", "status": "ready", "remaining": 120, "ends_at": None})
        frame = self.handler.frame(self.options, state, ctx)
        self.assertEqual((frame.caption, frame.value, frame.footer, frame.color), ("FOCUS", "02:00", "READY", "#15363a"))

    def test_press_toggles_running_and_hold_returns_to_focus(self):
        state = self.handler.initial(self.options, make_ctx(now=1000.0))
        state = self.handler.press(self.options, state, make_ctx(now=1000.0)).state
        self.assertEqual(state["ends_at"], 1120.0)
        state = self.handler.press(self.options, state, make_ctx(now=1060.0)).state
        self.assertEqual(state, {"phase": "focus", "status": "paused", "remaining": 60.0, "ends_at": None})
        state = self.handler.press(self.options, state, make_ctx(now=1100.0)).state
        self.assertEqual(state["ends_at"], 1160.0)
        state = self.handler.hold(self.options, state, make_ctx(now=1100.0)).state
        self.assertEqual(state, {"phase": "focus", "status": "ready", "remaining": 120, "ends_at": None})

    def test_tick_switches_to_break_then_back_at_each_boundary(self):
        state = {"phase": "focus", "status": "running", "remaining": 120, "ends_at": 1120.0}
        self.assertIsNone(self.handler.tick(self.options, state, make_ctx(now=1119.0)))
        step = self.handler.tick(self.options, state, make_ctx(now=1120.0))
        self.assertEqual(step.state, {"phase": "break", "status": "running", "remaining": 60, "ends_at": 1180.0})
        self.assertEqual(step.effects, (Effect("notify", "Break time"),))
        frame = self.handler.frame(self.options, step.state, make_ctx(now=1120.0))
        self.assertEqual((frame.caption, frame.value, frame.color), ("BREAK", "01:00", "#1d3a22"))
        step = self.handler.tick(self.options, step.state, make_ctx(now=1180.0))
        self.assertEqual(step.state, {"phase": "focus", "status": "running", "remaining": 120, "ends_at": 1300.0})
        self.assertEqual(step.effects, (Effect("notify", "Back to focus"),))


class StopwatchTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["stopwatch"]
        self.options = opts("stopwatch")

    def test_press_toggles_and_accumulates_elapsed(self):
        state = self.handler.initial(self.options, make_ctx(now=1000.0))
        state = self.handler.press(self.options, state, make_ctx(now=1000.0)).state
        self.assertEqual(state, {"elapsed": 0.0, "started_at": 1000.0})
        frame = self.handler.frame(self.options, state, make_ctx(now=1065.0))
        self.assertEqual((frame.caption, frame.value, frame.footer, frame.color), ("STOPWATCH", "1:05", "RUNNING", "#17352b"))
        state = self.handler.press(self.options, state, make_ctx(now=1065.0)).state
        self.assertEqual(state, {"elapsed": 65.0, "started_at": None})
        frame = self.handler.frame(self.options, state, make_ctx(now=5000.0))
        self.assertEqual((frame.value, frame.footer, frame.color), ("1:05", "PAUSED", None))
        state = self.handler.press(self.options, state, make_ctx(now=1100.0)).state
        frame = self.handler.frame(self.options, state, make_ctx(now=4700.0))
        self.assertEqual(frame.value, "1:01:05")

    def test_clock_text_switches_to_hours_at_3600_seconds(self):
        stopped = {"elapsed": 3599.0, "started_at": None}
        self.assertEqual(self.handler.frame(self.options, stopped, make_ctx()).value, "59:59")
        stopped = {"elapsed": 3600.0, "started_at": None}
        self.assertEqual(self.handler.frame(self.options, stopped, make_ctx()).value, "1:00:00")

    def test_hold_resets_even_while_running(self):
        running = {"elapsed": 65.0, "started_at": 1000.0}
        state = self.handler.hold(self.options, running, make_ctx(now=1010.0)).state
        self.assertEqual(state, {"elapsed": 0.0, "started_at": None})
        frame = self.handler.frame(self.options, state, make_ctx())
        self.assertEqual((frame.value, frame.footer), ("0:00", "HOLD TO RESET"))


class WorldClockTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["world_clock"]
        self.noon_utc = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc).timestamp()

    def test_shows_local_time_and_date_for_zone(self):
        options = opts("world_clock", zone="Europe/Brussels")
        frame = self.handler.frame(options, {}, make_ctx(now=self.noon_utc))
        self.assertEqual((frame.caption, frame.value, frame.footer, frame.color), ("Brussels", "13:00", "Thu 17 Dec", None))

    def test_caption_uses_last_segment_with_spaces_and_truncates(self):
        frame = self.handler.frame(opts("world_clock", zone="America/New_York"), {}, make_ctx(now=self.noon_utc))
        self.assertEqual((frame.caption, frame.value), ("New York", "07:00"))
        frame = self.handler.frame(opts("world_clock", zone="America/Port_of_Spain"), {}, make_ctx(now=self.noon_utc))
        self.assertEqual(frame.caption, "Port of S...")

    def test_unknown_zone_shows_placeholder(self):
        frame = self.handler.frame(opts("world_clock", zone="Mars/Olympus"), {}, make_ctx(now=self.noon_utc))
        self.assertEqual((frame.caption, frame.value, frame.footer), ("Olympus", "--:--", "NO ZONE"))

    def test_press_changes_nothing(self):
        state = {}
        step = self.handler.press(opts("world_clock"), state, make_ctx())
        self.assertEqual(step.state, {})
        self.assertIsNot(step.state, state)
        self.assertEqual(step.effects, ())


class HabitTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["habit"]
        self.options = opts("habit", name="Read")

    def test_consecutive_days_build_the_streak(self):
        state = self.handler.initial(self.options, make_ctx(today="2026-12-15"))
        for day, streak in (("2026-12-15", 1), ("2026-12-16", 2), ("2026-12-17", 3)):
            step = self.handler.press(self.options, state, make_ctx(today=day))
            self.assertEqual(step.state, {"last": day, "streak": streak})
            self.assertEqual(step.effects, (Effect("notify", f"Read: {streak} day streak"),))
            state = step.state
        frame = self.handler.frame(self.options, state, make_ctx(today="2026-12-17"))
        self.assertEqual((frame.caption, frame.value, frame.footer, frame.color), ("Read", "3", "DONE TODAY", "#17352b"))

    def test_second_press_on_same_day_changes_nothing(self):
        state = {"last": "2026-12-17", "streak": 3}
        step = self.handler.press(self.options, state, make_ctx(today="2026-12-17"))
        self.assertEqual(step.state, state)
        self.assertEqual(step.effects, ())

    def test_gap_resets_the_streak(self):
        state = {"last": "2026-12-15", "streak": 4}
        step = self.handler.press(self.options, state, make_ctx(today="2026-12-17"))
        self.assertEqual(step.state, {"last": "2026-12-17", "streak": 1})
        frame = self.handler.frame(self.options, state, make_ctx(today="2026-12-17"))
        self.assertEqual((frame.value, frame.footer, frame.color), ("0", "TAP TO CHECK IN", None))

    def test_yesterday_streak_still_shows_until_checked_in(self):
        state = {"last": "2026-12-16", "streak": 5}
        frame = self.handler.frame(self.options, state, make_ctx(today="2026-12-17"))
        self.assertEqual((frame.value, frame.footer), ("5", "TAP TO CHECK IN"))

    def test_hold_clears_the_habit(self):
        step = self.handler.hold(self.options, {"last": "2026-12-17", "streak": 3}, make_ctx())
        self.assertEqual(step.state, {"last": "", "streak": 0})


class SeededRandomFeatureTests(unittest.TestCase):
    def test_dice_rolls_with_the_seeded_rng(self):
        handler = deck_features.HANDLERS["dice"]
        options = opts("dice", sides="20")
        state = handler.initial(options, make_ctx())
        frame = handler.frame(options, state, make_ctx())
        self.assertEqual((frame.caption, frame.value, frame.footer), ("D20", "ROLL", "TAP TO ROLL"))
        step = handler.press(options, state, make_ctx(seed=7))
        self.assertEqual(step.state, {"roll": random.Random(7).randint(1, 20)})
        self.assertIn(step.state["roll"], range(1, 21))
        frame = handler.frame(options, step.state, make_ctx())
        self.assertEqual((frame.value, frame.footer), (str(step.state["roll"]), "TAP AGAIN"))
        self.assertIsNone(handler.hold)

    def test_coin_flips_with_the_seeded_rng(self):
        handler = deck_features.HANDLERS["coin"]
        options = opts("coin")
        state = handler.initial(options, make_ctx())
        self.assertEqual(handler.frame(options, state, make_ctx()).value, "FLIP")
        step = handler.press(options, state, make_ctx(seed=7))
        self.assertEqual(step.state, {"side": random.Random(7).choice(["heads", "tails"])})
        frame = handler.frame(options, step.state, make_ctx())
        self.assertEqual((frame.value, frame.footer), (step.state["side"].upper(), "TAP TO FLIP"))

    def test_picker_chooses_with_the_seeded_rng_and_clips_long_choices(self):
        handler = deck_features.HANDLERS["picker"]
        choices = ["Pizza", "Pasta", "Supercalifragilistic"]
        options = opts("picker", choices=choices)
        state = handler.initial(options, make_ctx())
        self.assertEqual(handler.frame(options, state, make_ctx()).value, "SPIN")
        step = handler.press(options, state, make_ctx(seed=7))
        self.assertEqual(step.state, {"choice": random.Random(7).choice(choices)})
        frame = handler.frame(options, {"choice": "Supercalifragilistic"}, make_ctx())
        self.assertEqual((frame.caption, frame.value, frame.footer), ("PICK", "Supercalifr...", "3 CHOICES"))


class QuoteTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["quote"]
        self.options = opts("quote", quotes=["The quick brown fox jumps over the lazy dog", "Short one"])

    def test_long_quote_is_cut_at_a_word_boundary(self):
        frame = self.handler.frame(self.options, {"index": 0}, make_ctx())
        self.assertEqual((frame.caption, frame.value, frame.footer), ("QUOTE", "The quick brown fox...", "TAP FOR MORE"))

    def test_short_quote_is_shown_whole_and_initial_says_tap(self):
        self.assertEqual(self.handler.frame(self.options, {"index": 1}, make_ctx()).value, "Short one")
        state = self.handler.initial(self.options, make_ctx())
        self.assertEqual(self.handler.frame(self.options, state, make_ctx()).value, "TAP")

    def test_press_never_repeats_the_previous_index(self):
        ctx = make_ctx()
        state = self.handler.initial(self.options, ctx)
        for _ in range(60):
            step = self.handler.press(self.options, state, ctx)
            self.assertNotEqual(step.state["index"], state["index"])
            self.assertIn(step.state["index"], (0, 1))
            state = step.state


class BingoTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["bingo"]
        self.options = opts("bingo", size="3")

    def test_last_square_completes_card_and_announces_bingo(self):
        step = self.handler.press(self.options, {"marked": [0, 1, 3, 4, 5, 6, 7, 8]}, make_ctx())
        self.assertEqual(step.state, {"marked": list(range(9))})
        self.assertEqual(step.effects, (Effect("notify", "BINGO!"),))

    def test_extra_square_without_new_line_is_silent(self):
        step = self.handler.press(self.options, {"marked": [0, 1, 2]}, make_ctx())
        self.assertEqual(len(step.state["marked"]), 4)
        self.assertEqual(step.effects, ())

    def test_press_on_full_card_resets_it(self):
        step = self.handler.press(self.options, {"marked": list(range(9))}, make_ctx())
        self.assertEqual(step.state, {"marked": []})
        self.assertEqual(step.effects, (Effect("notify", "Card reset"),))

    def test_frame_counts_marks_and_flags_full_lines(self):
        frame = self.handler.frame(self.options, {"marked": [0, 1, 2]}, make_ctx())
        self.assertEqual((frame.caption, frame.value, frame.footer), ("BINGO", "3/9", "LINE!"))
        for marked in ([3, 4, 5], [0, 4, 8], [2, 4, 6]):
            with self.subTest(marked=marked):
                self.assertEqual(self.handler.frame(self.options, {"marked": marked}, make_ctx()).footer, "LINE!")
        self.assertEqual(self.handler.frame(self.options, {"marked": [0, 1]}, make_ctx()).footer, "TAP TO MARK")

    def test_squares_off_the_card_are_ignored(self):
        frame = self.handler.frame(self.options, {"marked": [0, 99]}, make_ctx())
        self.assertEqual(frame.value, "1/9")

    def test_hold_clears_the_card(self):
        step = self.handler.hold(self.options, {"marked": [0, 1]}, make_ctx())
        self.assertEqual(step.state, {"marked": []})


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["score"]

    def test_positive_step_adds_points_and_shows_green(self):
        options = opts("score", name="Goal", step=3)
        state = self.handler.press(options, self.handler.initial(options, make_ctx()), make_ctx()).state
        self.assertEqual(state, {"points": 3})
        frame = self.handler.frame(options, state, make_ctx())
        self.assertEqual((frame.caption, frame.value, frame.footer, frame.color), ("Goal", "3", "+3 PER TAP", "#17352b"))

    def test_negative_step_shows_red_and_hold_resets(self):
        options = opts("score", step=-2)
        state = self.handler.press(options, {"points": 0}, make_ctx()).state
        frame = self.handler.frame(options, state, make_ctx())
        self.assertEqual((frame.value, frame.footer, frame.color), ("-2", "-2 PER TAP", "#4a1f24"))
        self.assertEqual(self.handler.hold(options, state, make_ctx()).state, {"points": 0})
        self.assertIsNone(self.handler.frame(options, {"points": 0}, make_ctx()).color)

    def test_long_name_is_clipped_to_the_caption_limit(self):
        options = opts("score", name="A very long score name")
        self.assertEqual(self.handler.frame(options, {"points": 0}, make_ctx()).caption, "A very lo...")


class PaletteTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["palette"]
        self.options = opts("palette")

    def test_frame_shows_upper_hex_with_lower_case_color(self):
        state = self.handler.initial(self.options, make_ctx())
        frame = self.handler.frame(self.options, state, make_ctx())
        self.assertEqual((frame.caption, frame.value, frame.footer, frame.color), ("COLOR", "#FF6B6B", "TAP FOR NEXT", "#ff6b6b"))

    def test_press_copies_next_hex_and_wraps_around(self):
        state = self.handler.initial(self.options, make_ctx())
        step = self.handler.press(self.options, state, make_ctx())
        self.assertEqual(step.state, {"index": 1})
        self.assertEqual(step.effects, (Effect("clipboard", "#4ecdc4"),))
        for _ in range(2):
            state = step.state
            step = self.handler.press(self.options, state, make_ctx())
        self.assertEqual(step.state, {"index": 0})
        self.assertEqual(step.effects, (Effect("clipboard", "#ff6b6b"),))


class SnippetTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["snippet"]

    def test_copy_mode_copies_each_text_in_turn(self):
        options = opts("snippet", text=["Thanks!", "Second"])
        state = self.handler.initial(options, make_ctx())
        frame = self.handler.frame(options, state, make_ctx())
        self.assertEqual((frame.caption, frame.value, frame.footer), ("COPY", "Thanks!", "TAP TO COPY"))
        step = self.handler.press(options, state, make_ctx())
        self.assertEqual(step.state, {"index": 1})
        self.assertEqual(step.effects, (Effect("clipboard", "Thanks!"),))
        step = self.handler.press(options, step.state, make_ctx())
        self.assertEqual(step.state, {"index": 0})
        self.assertEqual(step.effects, (Effect("clipboard", "Second"),))

    def test_type_mode_types_the_text_and_clips_the_preview(self):
        options = opts("snippet", text=["This is a long snippet text"], mode="type")
        state = self.handler.initial(options, make_ctx())
        frame = self.handler.frame(options, state, make_ctx())
        self.assertEqual((frame.caption, frame.value, frame.footer), ("TYPE", "This is a l...", "TAP TO TYPE"))
        step = self.handler.press(options, state, make_ctx())
        self.assertEqual(step.effects, (Effect("type", "This is a long snippet text"),))


class BookmarkTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["bookmark"]

    def test_press_opens_url_and_shows_its_host_without_www(self):
        url = "https://www.example.org/docs?q=1"
        options = opts("bookmark", urls=[url])
        state = self.handler.initial(options, make_ctx())
        self.assertEqual(self.handler.frame(options, state, make_ctx()).value, "RANDOM")
        step = self.handler.press(options, state, make_ctx())
        self.assertEqual(step.state, {"host": "example.org"})
        self.assertEqual(step.effects, (Effect("open", url),))
        self.assertEqual(self.handler.frame(options, step.state, make_ctx()).value, "example.org")

    def test_unparseable_url_still_opens_with_placeholder_host(self):
        options = opts("bookmark", urls=["https://[broken"])
        step = self.handler.press(options, {"host": ""}, make_ctx())
        self.assertEqual(step.state, {"host": ""})
        self.assertEqual(step.effects, (Effect("open", "https://[broken"),))
        self.assertEqual(self.handler.frame(options, step.state, make_ctx()).value, "RANDOM")


class SoundTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["sound"]

    def test_empty_path_shows_no_file_and_plays_nothing(self):
        options = opts("sound")
        state = self.handler.initial(options, make_ctx())
        frame = self.handler.frame(options, state, make_ctx())
        self.assertEqual((frame.caption, frame.value, frame.footer), ("SOUND", "NO FILE", "TAP TO PLAY"))
        step = self.handler.press(options, state, make_ctx())
        self.assertEqual((step.state, step.effects), ({}, ()))

    def test_path_plays_sound_and_shows_its_stem(self):
        options = opts("sound", path="/sounds/chime.wav")
        self.assertEqual(self.handler.frame(options, {}, make_ctx()).value, "chime")
        step = self.handler.press(options, {}, make_ctx())
        self.assertEqual(step.effects, (Effect("sound", "/sounds/chime.wav"),))

    def test_long_stem_is_clipped(self):
        options = opts("sound", path="/sounds/a_very_long_sound_name.wav")
        self.assertEqual(self.handler.frame(options, {}, make_ctx()).value, "a_very_long...")


class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.handler = deck_features.HANDLERS["network"]
        self.options = opts("network", host="example.com", port=443)

    def test_press_emits_probe_with_fresh_token(self):
        step = self.handler.press(self.options, {"status": "idle", "token": 0}, make_ctx(position="2-4"))
        probe = {"position": "2-4", "token": 1, "host": "example.com", "port": 443}
        self.assertEqual(step.state, {"status": "checking", "token": 1})
        self.assertEqual(step.effects, (Effect("probe", probe),))
        check_step(self, step)

    def test_stale_result_is_ignored(self):
        state = {"status": "checking", "token": 2}
        self.assertIsNone(self.handler.deliver(self.options, state, make_ctx(), {"token": 1, "ok": True}))

    def test_matching_result_marks_up_or_down(self):
        state = {"status": "checking", "token": 2}
        step = self.handler.deliver(self.options, state, make_ctx(), {"token": 2, "ok": True})
        self.assertEqual(step.state, {"status": "up", "token": 2})
        frame = self.handler.frame(self.options, step.state, make_ctx())
        self.assertEqual((frame.value, frame.color), ("UP", "#17352b"))
        step = self.handler.deliver(self.options, state, make_ctx(), {"token": 2, "ok": False})
        frame = self.handler.frame(self.options, step.state, make_ctx())
        self.assertEqual((frame.value, frame.color), ("DOWN", "#4a1f24"))

    def test_checking_shows_dots_and_long_footer_is_clipped(self):
        frame = self.handler.frame(self.options, {"status": "checking", "token": 1}, make_ctx())
        self.assertEqual((frame.caption, frame.value, frame.color), ("NETWORK", "...", None))
        options = opts("network", host="a-very-long-hostname.example.org", port=443)
        frame = self.handler.frame(options, {"status": "idle", "token": 0}, make_ctx())
        self.assertEqual((frame.value, frame.footer), ("CHECK", "a-very-long-hos..."))


if __name__ == "__main__":
    unittest.main()
