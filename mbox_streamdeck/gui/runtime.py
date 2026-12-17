"""Bridge from the editor to the deck runtime and desktop effects.

A test press runs the runtime in memory and never executes effects. Run now executes only the desktop effects
(run, open, clipboard, type, sound, notify) and is only called after the user confirms. Nothing here writes the
deck's state file: the runtime is created with state_file=None.
"""

from __future__ import annotations

import shlex
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

RUNNABLE_KINDS = ("run", "open", "clipboard", "type", "sound", "notify")
_TEXT_LIMIT = 60
_PREFIXES = {
    "clipboard": "copy to clipboard: ",
    "type": "type: ",
    "open": "open ",
    "sound": "play sound ",
    "notify": "notification: ",
}


class BridgeError(RuntimeError):
    """The deck runtime or the effects module cannot be used right now. The message goes to the activity feed."""


@dataclass(frozen=True)
class PressResult:
    position: str
    frame: Any = None
    lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunResult:
    position: str
    frame: Any = None
    started: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


def is_runnable(effect: Any) -> bool:
    return effect.kind in RUNNABLE_KINDS


def describe(effect: Any) -> str:
    """One readable line for an effect, without a 'Would run' or 'Ran' prefix."""
    kind, value = effect.kind, effect.value
    if kind == "run":
        return shlex.join(str(part) for part in value) if value else "(empty command)"
    if kind == "switch_profile":
        return f"switch to profile {value}"
    if kind == "probe":
        return "device probe (only the deck runs this)"
    if kind in _PREFIXES:
        return _PREFIXES[kind] + _short(value)
    return str(kind)


def _short(value: Any) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= _TEXT_LIMIT else text[: _TEXT_LIMIT - 3] + "..."


def _default_runtime() -> Any:
    from mbox_streamdeck.runtime.deck_runtime import DeckRuntime  # lazy: the editor still opens while the runtime is missing or half written

    return DeckRuntime(None)


def _press_effects(runtime: Any, position: str) -> tuple[Any, ...]:
    """Effects from one press and release. Plain keys answer on press; feature keys answer on release."""
    effects: list[Any] = []
    for outcome in (runtime.press(position), runtime.release(position)):
        if outcome is not None:
            effects.extend(outcome.effects)
    return tuple(effects)


class DeckBridge:
    """One in-memory deck runtime for the editor, fed the keys of the profile being edited."""

    def __init__(
        self,
        *,
        make_runtime: Callable[[], Any] | None = None,
        execute: Callable[[Any], str | None] | None = None,
    ) -> None:
        self._make_runtime = make_runtime or _default_runtime
        self._execute = execute
        self._keys: dict[str, dict[str, Any]] = {}
        self._runtime: Any = None

    def set_keys(self, keys: Mapping[str, Mapping[str, Any]]) -> None:
        self._keys = {position: dict(entry) for position, entry in keys.items()}
        if self._runtime is not None:
            self._runtime.set_keys(self._keys)

    def frames(self) -> dict[str, Any]:
        """Current frames of feature keys, after one timer tick. Empty when the runtime cannot be used.

        The tick advances timer features. Its outcomes are discarded, so nothing runs from the editor.
        """
        try:
            runtime = self._live()
        except BridgeError:
            return {}
        runtime.tick()
        frames = {position: runtime.frame(position) for position in self._keys}
        return {position: frame for position, frame in frames.items() if frame is not None}

    def plan(self, position: str) -> tuple[Any, ...]:
        """Effects a press would produce. Uses a throwaway runtime so the live feature state is not touched."""
        runtime = self._create()
        runtime.set_keys(self._keys)
        return _press_effects(runtime, position)

    def test_press(self, position: str) -> PressResult:
        """Press and release in memory. Describes the effects; executes nothing."""
        runtime = self._live()
        effects = _press_effects(runtime, position)
        lines = tuple(f"Would run: {describe(effect)}" for effect in effects)
        return PressResult(position, runtime.frame(position), lines)

    def run_now(self, position: str) -> RunResult:
        """Press and release, then execute the runnable effects. Callers confirm with the user first."""
        execute = self._effects_or_raise()
        runtime = self._live()
        effects = _press_effects(runtime, position)
        started: list[str] = []
        skipped = tuple(describe(effect) for effect in effects if not is_runnable(effect))
        errors: list[str] = []
        for effect in effects:
            if not is_runnable(effect):
                continue
            label = describe(effect)
            try:
                program = execute(effect)
            except Exception as error:  # reported in the feed; one failing effect does not stop the others
                errors.append(f"{label}: {error}")
                continue
            if program is None:
                errors.append(f"{label}: no tool found or it did not start")
            else:
                started.append(label)
        return RunResult(position, runtime.frame(position), tuple(started), skipped, tuple(errors))

    def _live(self) -> Any:
        if self._runtime is None:
            self._runtime = self._create()
            self._runtime.set_keys(self._keys)
        return self._runtime

    def _create(self) -> Any:
        try:
            return self._make_runtime()
        except Exception as error:  # ImportError, or a module that is still being written
            raise BridgeError(f"Deck runtime is not available: {error}") from error

    def _effects_or_raise(self) -> Callable[[Any], str | None]:
        if self._execute is not None:
            return self._execute
        try:
            from mbox_streamdeck.runtime.effects import execute  # lazy for the same reason as the runtime
        except Exception as error:
            raise BridgeError("Effects are not available yet") from error
        return execute
