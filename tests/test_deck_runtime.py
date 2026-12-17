import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mbox_streamdeck import actions
from mbox_streamdeck.runtime import deck_runtime
from mbox_streamdeck.runtime.deck_runtime import LONG_PRESS_SECONDS, DeckRuntime, preview_frame
from mbox_streamdeck.runtime.deck_types import Effect, Frame, Handler, Outcome, Step


class FakeClock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self):
        return self.now


def counter(*, ticking=False, with_hold=True, with_deliver=True):
    def tick(options, state, ctx):
        if not ticking:
            return None
        return Step({"count": state["count"] + 1}, (Effect("notify", "tick"),))

    def hold(options, state, ctx):
        return Step({"count": 0}, (Effect("clipboard", str(state["count"])),))

    def deliver(options, state, ctx, payload):
        return Step({"count": payload["value"]}, (Effect("notify", str(payload["value"])),))

    return Handler(
        initial=lambda options, ctx: {"count": 0},
        frame=lambda options, state, ctx: Frame(caption=options.get("name", "COUNT"), value=str(state["count"])),
        press=lambda options, state, ctx: Step({"count": state["count"] + 1}),
        hold=hold if with_hold else None,
        tick=tick,
        deliver=deliver if with_deliver else None,
    )


TEST_HANDLERS = {
    "counter": counter(),
    "ticker": counter(ticking=True),
    "plain": counter(with_hold=False, with_deliver=False),
}


class RuntimeTestCase(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.state_file = self.directory / "deck-state.json"
        patcher = patch.dict(deck_runtime.HANDLERS, TEST_HANDLERS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def runtime(self, state_file=None):
        return DeckRuntime(state_file, clock=self.clock, rng=random.Random(7))

    def tap(self, runtime, position, seconds=0.1):
        runtime.press(position)
        self.clock.now += seconds
        return runtime.release(position)


class CommandKeyTests(RuntimeTestCase):
    def test_press_emits_one_argv_run_effect_on_key_down(self):
        runtime = self.runtime()
        runtime.set_keys({"1-1": {"command": "playerctl play-pause"}})
        outcome = runtime.press("1-1")
        self.assertEqual(outcome.effects, (Effect("run", ["playerctl", "play-pause"]),))
        self.assertIsNone(outcome.frame)
        self.assertIsNone(runtime.release("1-1"))

    def test_sequence_emits_each_item_as_its_own_argv(self):
        runtime = self.runtime()
        runtime.set_keys({"2-2": {"actions": ["notify-send one", "notify-send 'two words'"]}})
        outcome = runtime.press("2-2")
        self.assertEqual(
            [effect.value for effect in outcome.effects],
            [["notify-send", "one"], ["notify-send", "two words"]],
        )

    def test_profile_switch_key_emits_switch_effect(self):
        runtime = self.runtime()
        runtime.set_keys({"3-3": {"switch_profile": "Work"}})
        self.assertEqual(runtime.press("3-3").effects, (Effect("switch_profile", "Work"),))

    def test_blank_key_and_unknown_position_do_nothing(self):
        runtime = self.runtime()
        runtime.set_keys({"1-2": {"label": "Blank"}})
        self.assertIsNone(runtime.press("1-2"))
        self.assertIsNone(runtime.press("3-5"))
        self.assertIsNone(runtime.frame("1-2"))


class FeatureKeyTests(RuntimeTestCase):
    def test_short_tap_runs_press_handler_and_returns_new_frame(self):
        runtime = self.runtime()
        runtime.set_keys({"1-1": {"feature": "counter"}})
        outcome = self.tap(runtime, "1-1")
        self.assertEqual(outcome.position, "1-1")
        self.assertEqual(outcome.frame, Frame(caption="COUNT", value="1"))
        self.assertEqual(runtime.frame("1-1"), outcome.frame)
        self.assertEqual(outcome.effects, ())

    def test_long_press_uses_hold_handler(self):
        runtime = self.runtime()
        runtime.set_keys({"1-1": {"feature": "counter"}})
        self.tap(runtime, "1-1")
        outcome = self.tap(runtime, "1-1", seconds=1.0)
        self.assertEqual(outcome.frame.value, "0")
        self.assertEqual(outcome.effects, (Effect("clipboard", "1"),))

    def test_long_press_without_hold_handler_falls_back_to_press(self):
        runtime = self.runtime()
        runtime.set_keys({"1-1": {"feature": "plain"}})
        self.assertEqual(self.tap(runtime, "1-1", seconds=1.0).frame.value, "1")

    def test_release_without_press_is_ignored(self):
        runtime = self.runtime()
        runtime.set_keys({"1-1": {"feature": "counter"}})
        self.assertIsNone(runtime.release("1-1"))
        self.assertEqual(runtime.frame("1-1").value, "0")

    def test_options_reach_the_frame(self):
        runtime = self.runtime()
        runtime.set_keys({"1-1": {"feature": "counter", "options": {"name": "Clicks"}}})
        self.assertEqual(runtime.frame("1-1"), Frame(caption="Clicks", value="0"))


class TickTests(RuntimeTestCase):
    def test_tick_reports_only_frames_that_changed_or_produced_effects(self):
        runtime = self.runtime()
        runtime.set_keys({"1-1": {"feature": "counter"}, "1-2": {"feature": "ticker"}})
        outcomes = runtime.tick()
        self.assertEqual([outcome.position for outcome in outcomes], ["1-2"])
        self.assertEqual(outcomes[0].frame.value, "1")
        self.assertEqual(outcomes[0].effects, (Effect("notify", "tick"),))
        self.assertEqual(runtime.tick()[0].frame.value, "2")

    def test_tick_state_survives_restart(self):
        runtime = self.runtime(self.state_file)
        runtime.set_keys({"1-2": {"feature": "ticker"}})
        runtime.tick()
        restarted = self.runtime(self.state_file)
        restarted.set_keys({"1-2": {"feature": "ticker"}})
        self.assertEqual(restarted.frame("1-2").value, "1")


class DeliverTests(RuntimeTestCase):
    def test_deliver_routes_by_position_and_returns_frame_and_effects(self):
        runtime = self.runtime()
        runtime.set_keys({"1-1": {"feature": "counter"}})
        outcome = runtime.deliver({"position": "1-1", "value": 7})
        self.assertEqual(outcome.frame.value, "7")
        self.assertEqual(outcome.effects, (Effect("notify", "7"),))

    def test_deliver_ignores_unknown_positions_and_handlers_without_deliver(self):
        runtime = self.runtime()
        runtime.set_keys({"1-1": {"feature": "counter"}, "1-2": {"feature": "plain"}, "1-3": {"command": "true"}})
        self.assertIsNone(runtime.deliver({"value": 1}))
        self.assertIsNone(runtime.deliver({"position": "2-2", "value": 1}))
        self.assertIsNone(runtime.deliver({"position": "1-2", "value": 1}))
        self.assertIsNone(runtime.deliver({"position": "1-3", "value": 1}))


class PersistenceTests(RuntimeTestCase):
    def test_state_survives_restart_when_feature_and_options_match(self):
        entry = {"feature": "counter", "options": {"name": "Clicks"}}
        runtime = self.runtime(self.state_file)
        runtime.set_keys({"1-1": entry})
        self.tap(runtime, "1-1")
        self.tap(runtime, "1-1")
        restarted = self.runtime(self.state_file)
        restarted.set_keys({"1-1": entry})
        self.assertEqual(restarted.frame("1-1"), Frame(caption="Clicks", value="2"))

    def test_changed_options_reset_the_key_state(self):
        runtime = self.runtime(self.state_file)
        runtime.set_keys({"1-1": {"feature": "counter"}})
        self.tap(runtime, "1-1")
        runtime.set_keys({"1-1": {"feature": "counter", "options": {"name": "Other"}}})
        self.assertEqual(runtime.frame("1-1").value, "0")

    def test_corrupt_state_file_is_ignored(self):
        self.state_file.write_text("{not json", encoding="utf-8")
        runtime = self.runtime(self.state_file)
        runtime.set_keys({"1-1": {"feature": "counter"}})
        self.assertEqual(runtime.frame("1-1").value, "0")

    def test_invalid_records_are_dropped_on_load(self):
        record = {"feature": "counter", "options": {"name": "Clicks"}, "state": {"count": 5}}
        self.state_file.write_text(json.dumps({"version": 1, "keys": {
            "1-1": record,
            "9-9": record,
            "2-2": {"feature": "missing", "options": {}, "state": {}},
        }}), encoding="utf-8")
        runtime = self.runtime(self.state_file)
        runtime.set_keys({
            "1-1": {"feature": "counter", "options": {"name": "Clicks"}},
            "2-2": {"feature": "counter"},
        })
        self.assertEqual(runtime.frame("1-1").value, "5")
        self.assertEqual(runtime.frame("2-2").value, "0")

    def test_state_file_is_written_atomically_without_temp_leftovers(self):
        runtime = self.runtime(self.state_file)
        runtime.set_keys({"1-1": {"feature": "counter"}})
        self.tap(runtime, "1-1")
        self.assertEqual([path.name for path in self.directory.iterdir()], ["deck-state.json"])
        data = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(data["keys"]["1-1"]["state"], {"count": 1})

    def test_unwritable_state_location_does_not_stop_the_deck(self):
        blocker = self.directory / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        runtime = self.runtime(blocker / "deck-state.json")
        runtime.set_keys({"1-1": {"feature": "counter"}})
        self.assertEqual(self.tap(runtime, "1-1").frame.value, "1")


class PreviewAndCatalogTests(RuntimeTestCase):
    def test_preview_frame_for_feature_and_none_for_commands(self):
        entry = {"feature": "counter", "options": {"name": "Clicks"}}
        self.assertEqual(preview_frame("1-1", entry, now=1_000.0), Frame(caption="Clicks", value="0"))
        self.assertIsNone(preview_frame("1-1", {"command": "true"}))

    def test_every_catalog_feature_runs_through_the_runtime(self):
        for feature, spec in actions.FEATURES.items():
            with self.subTest(feature=feature):
                runtime = self.runtime(self.state_file)
                runtime.set_keys({"1-1": actions.build_key_entry(spec.id)})
                self.assertIsInstance(runtime.frame("1-1"), Frame)
                self.assertIsNone(runtime.press("1-1"))
                self.clock.now += 0.1
                self.assertIsInstance(runtime.release("1-1"), Outcome)
                self.assertIsInstance(self.tap(runtime, "1-1", seconds=1.0), Outcome)
                self.assertIsInstance(runtime.tick(), list)


if __name__ == "__main__":
    unittest.main()
