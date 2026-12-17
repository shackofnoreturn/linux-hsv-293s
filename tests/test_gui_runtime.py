"""Tests for gui_runtime: labels for effects, test presses, run-now results and the lazily built deck runtime.

Headless. No device, no driver process and no effect runs: the deck runtime and the effect executor are fakes, or the real
DeckRuntime with no state file. gui_runtime itself does not touch Tk, so no root window is built.
"""

from __future__ import annotations

import dataclasses
import random
import sys
import types
import unittest
from unittest.mock import patch

from mbox_streamdeck.runtime import deck_runtime
from mbox_streamdeck.runtime.deck_types import EFFECT_KINDS, Effect, Frame, Outcome
from mbox_streamdeck.gui.runtime import (
    RUNNABLE_KINDS,
    BridgeError,
    DeckBridge,
    PressResult,
    RunResult,
    describe,
    is_runnable,
)

KEYS = {"1-1": {"label": "Play", "command": "playerctl play-pause"}, "1-2": {"label": "Tick", "feature": "timer"}}


def fixed_clock() -> float:
    return 1000.0


class FakeRuntime:
    """Stands in for DeckRuntime. Press and release answer from scripted outcomes; every call is recorded."""

    def __init__(self, *, press: dict | None = None, release: dict | None = None, frames: dict | None = None,
                 tick: list | None = None) -> None:
        self.press_outcomes = press or {}
        self.release_outcomes = release or {}
        self.frames_by_position = frames or {}
        self.tick_outcomes = tick or []
        self.keys = None
        self.calls: list[tuple[str, object]] = []

    def set_keys(self, keys) -> None:
        self.keys = keys
        self.calls.append(("set_keys", dict(keys)))

    def press(self, position: str) -> Outcome | None:
        self.calls.append(("press", position))
        return self.press_outcomes.get(position)

    def release(self, position: str) -> Outcome | None:
        self.calls.append(("release", position))
        return self.release_outcomes.get(position)

    def tick(self) -> list[Outcome]:
        self.calls.append(("tick", None))
        return list(self.tick_outcomes)

    def frame(self, position: str) -> Frame | None:
        return self.frames_by_position.get(position)


class RuntimeFactory:
    """Builds FakeRuntimes. Set error to make creation fail; clear it to let creation succeed again."""

    def __init__(self, **scripted) -> None:
        self.scripted = scripted
        self.error: Exception | None = None
        self.built: list[FakeRuntime] = []

    def __call__(self) -> FakeRuntime:
        if self.error is not None:
            raise self.error
        runtime = FakeRuntime(**self.scripted)
        self.built.append(runtime)
        return runtime


class FakeExecutor:
    """Stands in for effects.execute. Records each effect; answers per kind with a program name, None, or by raising."""

    def __init__(self, *, answers: dict | None = None, errors: dict | None = None) -> None:
        self.answers = answers or {}  # kind -> return value (None means no tool found)
        self.errors = errors or {}  # kind -> exception to raise
        self.calls: list[Effect] = []

    def __call__(self, effect: Effect) -> str | None:
        self.calls.append(effect)
        if effect.kind in self.errors:
            raise self.errors[effect.kind]
        return self.answers.get(effect.kind, "started")


class DescribeTests(unittest.TestCase):
    def test_run_effect_is_shown_as_its_shell_quoted_argv(self) -> None:
        self.assertEqual(describe(Effect("run", ["notify-send", "Deck", "Sequence ran"])),
                         "notify-send Deck 'Sequence ran'")

    def test_missing_or_empty_argv_is_shown_as_an_empty_command(self) -> None:
        self.assertEqual(describe(Effect("run", [])), "(empty command)")
        self.assertEqual(describe(Effect("run", None)), "(empty command)")

    def test_switch_probe_and_unknown_effects_have_their_own_labels(self) -> None:
        self.assertEqual(describe(Effect("switch_profile", "Work")), "switch to profile Work")
        self.assertEqual(describe(Effect("probe", {"position": "1-1"})),
                         "device probe (only the deck runs this)")
        self.assertEqual(describe(Effect("mystery", 1)), "mystery")

    def test_value_effects_show_their_prefix_then_the_value(self) -> None:
        self.assertEqual(describe(Effect("clipboard", "#ff6b6b")), "copy to clipboard: #ff6b6b")
        self.assertEqual(describe(Effect("type", "hello")), "type: hello")
        self.assertEqual(describe(Effect("open", "https://example.com")), "open https://example.com")
        self.assertEqual(describe(Effect("sound", "chime.wav")), "play sound chime.wav")
        self.assertEqual(describe(Effect("notify", "Done")), "notification: Done")

    def test_values_have_their_whitespace_collapsed_and_are_cut_at_sixty_characters(self) -> None:
        self.assertEqual(describe(Effect("type", "a\n  b\tc")), "type: a b c")
        exactly_sixty = "x" * 60
        self.assertEqual(describe(Effect("type", exactly_sixty)), "type: " + exactly_sixty)
        too_long = "x" * 61
        cut = describe(Effect("type", too_long))
        self.assertEqual(cut, "type: " + "x" * 57 + "...")
        self.assertEqual(len(cut), len("type: ") + 60)

    def test_only_the_six_desktop_kinds_are_runnable(self) -> None:
        self.assertEqual(RUNNABLE_KINDS, ("run", "open", "clipboard", "type", "sound", "notify"))
        self.assertEqual(set(RUNNABLE_KINDS), set(EFFECT_KINDS) - {"probe", "switch_profile"})
        self.assertTrue(is_runnable(Effect("run", ["ls"])))
        self.assertFalse(is_runnable(Effect("probe", {})))
        self.assertFalse(is_runnable(Effect("switch_profile", "Work")))
        self.assertFalse(is_runnable(Effect("mystery", None)))


def real_runtime() -> deck_runtime.DeckRuntime:
    """The real runtime, as the editor builds it: no state file, a fixed clock, a seeded rng."""
    return deck_runtime.DeckRuntime(None, clock=fixed_clock, rng=random.Random(0))


class ResultTests(unittest.TestCase):
    def test_results_default_to_no_frame_and_nothing_listed_and_cannot_change(self) -> None:
        press = PressResult("1-1")
        run = RunResult("1-1")
        self.assertEqual((press.frame, press.lines), (None, ()))
        self.assertEqual((run.frame, run.started, run.skipped, run.errors), (None, (), (), ()))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            press.position = "2-2"  # type: ignore[misc]
        with self.assertRaises(dataclasses.FrozenInstanceError):
            run.errors = ("x",)  # type: ignore[misc]


class TestPressTests(unittest.TestCase):
    def test_test_press_lists_each_effect_and_returns_the_frame_after_release(self) -> None:
        screen = Frame(caption="TIMER", value="25:00")
        factory = RuntimeFactory(
            press={"1-1": Outcome("1-1", None, (Effect("run", ["playerctl", "play-pause"]),))},
            release={"1-1": Outcome("1-1", None, (Effect("notify", "Started"),))},
            frames={"1-1": screen},
        )
        bridge = DeckBridge(make_runtime=factory)
        bridge.set_keys(KEYS)
        self.assertEqual(
            bridge.test_press("1-1"),
            PressResult("1-1", screen, ("Would run: playerctl play-pause", "Would run: notification: Started")),
        )

    def test_test_press_never_executes_anything(self) -> None:
        executor = FakeExecutor()
        factory = RuntimeFactory(press={"1-1": Outcome("1-1", None, (Effect("run", ["ls"]),))})
        bridge = DeckBridge(make_runtime=factory, execute=executor)
        bridge.set_keys(KEYS)
        self.assertEqual(bridge.test_press("1-1").lines, ("Would run: ls",))
        self.assertEqual(executor.calls, [])

    def test_test_press_with_the_real_runtime_describes_a_command_key(self) -> None:
        bridge = DeckBridge(make_runtime=real_runtime)
        bridge.set_keys({"1-1": {"label": "Hi", "command": "echo 'hello there'"}})
        self.assertEqual(bridge.test_press("1-1").lines, ("Would run: echo 'hello there'",))

class RunNowTests(unittest.TestCase):
    def test_run_now_runs_only_desktop_effects_and_lists_the_rest_as_skipped(self) -> None:
        executor = FakeExecutor()
        probe = Effect("probe", {"position": "1-1", "token": "t", "host": "example.com", "port": 80})
        factory = RuntimeFactory(press={"1-1": Outcome("1-1", None, (
            Effect("run", ["playerctl", "next"]),
            probe,
            Effect("switch_profile", "Work"),
            Effect("clipboard", "#ff6b6b"),
        ))})
        bridge = DeckBridge(make_runtime=factory, execute=executor)
        bridge.set_keys(KEYS)
        result = bridge.run_now("1-1")
        self.assertEqual([effect.kind for effect in executor.calls], ["run", "clipboard"])
        self.assertEqual(result.started, ("playerctl next", "copy to clipboard: #ff6b6b"))
        self.assertEqual(result.skipped, ("device probe (only the deck runs this)", "switch to profile Work"))
        self.assertEqual(result.errors, ())

    def test_run_now_keeps_going_after_one_effect_raises(self) -> None:
        executor = FakeExecutor(errors={"run": OSError("permission denied")})
        factory = RuntimeFactory(press={"1-1": Outcome("1-1", None, (
            Effect("run", ["ls"]),
            Effect("notify", "Done"),
        ))})
        bridge = DeckBridge(make_runtime=factory, execute=executor)
        bridge.set_keys(KEYS)
        result = bridge.run_now("1-1")
        self.assertEqual(len(executor.calls), 2)
        self.assertEqual(result.started, ("notification: Done",))
        self.assertEqual(result.errors, ("ls: permission denied",))

    def test_run_now_reports_an_effect_that_found_no_tool(self) -> None:
        executor = FakeExecutor(answers={"type": None})
        factory = RuntimeFactory(press={"1-1": Outcome("1-1", None, (Effect("type", "abc"),))})
        bridge = DeckBridge(make_runtime=factory, execute=executor)
        bridge.set_keys(KEYS)
        result = bridge.run_now("1-1")
        self.assertEqual(result.started, ())
        self.assertEqual(result.errors, ("type: abc: no tool found or it did not start",))

    def test_run_now_without_an_executor_uses_effects_execute(self) -> None:
        executor = FakeExecutor()
        fake_effects = types.ModuleType("mbox_streamdeck.runtime.effects")
        fake_effects.execute = executor  # type: ignore[attr-defined]
        factory = RuntimeFactory(press={"1-1": Outcome("1-1", None, (Effect("run", ["ls"]),))})
        bridge = DeckBridge(make_runtime=factory)
        bridge.set_keys(KEYS)
        with patch.dict(sys.modules, {"mbox_streamdeck.runtime.effects": fake_effects}):
            result = bridge.run_now("1-1")
        self.assertEqual(result.started, ("ls",))
        self.assertEqual(executor.calls, [Effect("run", ["ls"])])

    def test_run_now_without_the_effects_module_raises_before_building_anything(self) -> None:
        factory = RuntimeFactory(press={"1-1": Outcome("1-1", None, (Effect("run", ["ls"]),))})
        bridge = DeckBridge(make_runtime=factory)
        bridge.set_keys(KEYS)
        with patch.dict(sys.modules, {"mbox_streamdeck.runtime.effects": None}):
            with self.assertRaises(BridgeError) as raised:
                bridge.run_now("1-1")
        self.assertEqual(str(raised.exception), "Effects are not available yet")
        self.assertIsInstance(raised.exception.__cause__, ImportError)
        self.assertEqual(factory.built, [])

class RuntimeLifecycleTests(unittest.TestCase):
    def test_runtime_is_built_lazily_once_and_then_reused(self) -> None:
        factory = RuntimeFactory()
        bridge = DeckBridge(make_runtime=factory, execute=FakeExecutor())
        bridge.set_keys(KEYS)
        self.assertEqual(factory.built, [])
        bridge.test_press("1-1")
        bridge.frames()
        bridge.run_now("1-1")
        self.assertEqual(len(factory.built), 1)

    def test_set_keys_reaches_a_live_runtime_as_a_snapshot(self) -> None:
        factory = RuntimeFactory()
        bridge = DeckBridge(make_runtime=factory)
        bridge.set_keys(KEYS)
        bridge.test_press("1-1")  # builds the live runtime
        edited = {"1-1": {"label": "Pause", "command": "playerctl pause"}}
        bridge.set_keys(edited)
        edited["1-1"]["command"] = "changed after set_keys"  # the bridge keeps its own copy
        self.assertEqual(factory.built[0].keys, {"1-1": {"label": "Pause", "command": "playerctl pause"}})

    def test_plan_uses_a_throwaway_runtime_and_leaves_the_live_one_alone(self) -> None:
        factory = RuntimeFactory(press={"1-1": Outcome("1-1", None, (Effect("run", ["ls"]),))})
        bridge = DeckBridge(make_runtime=factory)
        bridge.set_keys(KEYS)
        bridge.frames()  # builds the live runtime
        live = factory.built[0]
        live_calls = list(live.calls)
        self.assertEqual(bridge.plan("1-1"), (Effect("run", ["ls"]),))
        self.assertEqual(len(factory.built), 2)  # one throwaway runtime for the plan
        self.assertEqual(factory.built[1].keys, KEYS)
        self.assertEqual(live.calls, live_calls)  # the live runtime saw no press

    def test_frames_keeps_only_the_keys_that_have_a_frame_after_one_tick(self) -> None:
        screen = Frame(caption="FOCUS", value="25:00")
        factory = RuntimeFactory(frames={"1-2": screen})
        bridge = DeckBridge(make_runtime=factory)
        bridge.set_keys(KEYS)
        self.assertEqual(bridge.frames(), {"1-2": screen})
        self.assertEqual([name for name, _ in factory.built[0].calls].count("tick"), 1)

    def test_frames_discards_tick_effects_so_nothing_runs_from_the_editor(self) -> None:
        executor = FakeExecutor()
        factory = RuntimeFactory(tick=[Outcome("1-2", None, (Effect("notify", "Time is up"),))])
        bridge = DeckBridge(make_runtime=factory, execute=executor)
        bridge.set_keys(KEYS)
        bridge.frames()
        self.assertEqual(executor.calls, [])

    def test_frames_is_empty_while_the_runtime_is_unavailable_and_retries_later(self) -> None:
        screen = Frame(caption="FOCUS")
        factory = RuntimeFactory(frames={"1-2": screen})
        factory.error = RuntimeError("module still being written")
        bridge = DeckBridge(make_runtime=factory)
        bridge.set_keys(KEYS)
        self.assertEqual(bridge.frames(), {})
        factory.error = None
        self.assertEqual(bridge.frames(), {"1-2": screen})

class BridgeErrorTests(unittest.TestCase):
    def test_creation_failure_becomes_a_bridge_error_that_keeps_the_cause(self) -> None:
        cause = RuntimeError("boom")
        factory = RuntimeFactory()
        factory.error = cause
        executor = FakeExecutor()
        bridge = DeckBridge(make_runtime=factory, execute=executor)
        bridge.set_keys(KEYS)
        with self.assertRaises(BridgeError) as raised:
            bridge.test_press("1-1")
        self.assertEqual(str(raised.exception), "Deck runtime is not available: boom")
        self.assertIs(raised.exception.__cause__, cause)
        with self.assertRaises(BridgeError):
            bridge.run_now("1-1")
        self.assertEqual(executor.calls, [])

    def test_missing_deck_runtime_module_is_a_bridge_error(self) -> None:
        bridge = DeckBridge()  # the default factory imports deck_runtime when the runtime is first needed
        bridge.set_keys(KEYS)
        with patch.dict(sys.modules, {"mbox_streamdeck.runtime.deck_runtime": None}):
            with self.assertRaises(BridgeError) as raised:
                bridge.test_press("1-1")
        self.assertTrue(str(raised.exception).startswith("Deck runtime is not available: "))
        self.assertIsInstance(raised.exception.__cause__, ImportError)

    def test_default_runtime_is_built_with_no_state_file(self) -> None:
        fake = FakeRuntime(frames={"1-2": Frame(caption="FOCUS")})
        with patch.object(deck_runtime, "DeckRuntime", return_value=fake) as build:
            bridge = DeckBridge()
            bridge.set_keys(KEYS)
            self.assertEqual(bridge.frames(), {"1-2": Frame(caption="FOCUS")})
        build.assert_called_once_with(None)


if __name__ == "__main__":
    unittest.main()

