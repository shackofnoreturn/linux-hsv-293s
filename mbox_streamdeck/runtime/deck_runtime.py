"""Deck key runtime: feature state, press handling and what each key shows. No device or desktop access."""

from __future__ import annotations

import json
import os
import random
import shlex
import tempfile
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from mbox_streamdeck import actions
from mbox_streamdeck.runtime.deck_features import HANDLERS
from mbox_streamdeck.runtime.deck_types import Context, Effect, Frame, Outcome, Step
from mbox_streamdeck.runtime.features import state_path

LONG_PRESS_SECONDS = 0.8


def default_state_file() -> Path:
    return state_path("deck-state.json")


def preview_frame(position: str, entry: Mapping[str, Any], *, now: float | None = None) -> Frame | None:
    feature = entry.get("feature")
    if feature not in HANDLERS:
        return None
    ctx = _context(position, time.time() if now is None else now, random.Random(0))
    handler = HANDLERS[feature]
    options = dict(entry.get("options") or {})
    return handler.frame(options, handler.initial(options, ctx), ctx)


def _context(position: str, now: float, rng: random.Random) -> Context:
    return Context(position=position, now=now, today=datetime.fromtimestamp(now).date().isoformat(), rng=rng)


def _entry_effects(entry: Mapping[str, Any]) -> tuple[Effect, ...]:
    if entry.get("switch_profile"):
        return (Effect("switch_profile", entry["switch_profile"]),)
    if entry.get("actions"):
        return tuple(Effect("run", shlex.split(item)) for item in entry["actions"])
    if entry.get("command"):
        return (Effect("run", shlex.split(entry["command"])),)
    return ()


def _valid_record(record: Any) -> bool:
    return (
        isinstance(record, dict)
        and record.get("feature") in HANDLERS
        and isinstance(record.get("options"), dict)
        and isinstance(record.get("state"), dict)
    )


def _replace_file(source: str, target: Path) -> None:
    # Windows refuses to replace a file another process holds open for a moment (virus scanners, indexers).
    for _ in range(4):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            time.sleep(0.02)
    os.replace(source, target)


class DeckRuntime:
    def __init__(
        self,
        state_file: Path | None = None,
        *,
        clock: Callable[[], float] = time.time,
        rng: random.Random | None = None,
    ) -> None:
        self._file = state_file
        self._clock = clock
        self._rng = rng or random.Random()
        self._records = self._load()
        self._keys: dict[str, Mapping[str, Any]] = {}
        self._frames: dict[str, Frame] = {}
        self._pressed_at: dict[str, float] = {}

    def set_keys(self, keys: Mapping[str, Mapping[str, Any]]) -> None:
        self._keys = {position: dict(entry) for position, entry in keys.items()}
        self._frames = {}
        self._pressed_at = {}
        now = self._clock()
        for position, entry in self._keys.items():
            if entry.get("feature") in HANDLERS:
                record = self._record(position, entry, now)
                self._frames[position] = self._frame_for(position, record, now)

    def frame(self, position: str) -> Frame | None:
        return self._frames.get(position)

    def press(self, position: str) -> Outcome | None:
        entry = self._keys.get(position)
        if entry is None:
            return None
        if entry.get("feature") in HANDLERS:
            self._pressed_at[position] = self._clock()
            return None
        effects = _entry_effects(entry)
        return Outcome(position, effects=effects) if effects else None

    def release(self, position: str) -> Outcome | None:
        pressed_at = self._pressed_at.pop(position, None)
        entry = self._keys.get(position)
        if pressed_at is None or entry is None or entry.get("feature") not in HANDLERS:
            return None
        now = self._clock()
        record = self._record(position, entry, now)
        handler = HANDLERS[record["feature"]]
        held = handler.hold is not None and now - pressed_at >= LONG_PRESS_SECONDS
        action = handler.hold if held else handler.press
        step = action(record["options"], record["state"], _context(position, now, self._rng))
        return self._apply(position, record, step, now)

    def tick(self) -> list[Outcome]:
        now = self._clock()
        outcomes = []
        for position, entry in self._keys.items():
            if entry.get("feature") not in HANDLERS:
                continue
            record = self._record(position, entry, now)
            handler = HANDLERS[record["feature"]]
            effects: tuple[Effect, ...] = ()
            if handler.tick is not None:
                step = handler.tick(record["options"], record["state"], _context(position, now, self._rng))
                if step is not None:
                    self._store(record, step)
                    effects = step.effects
            frame = self._frame_for(position, record, now)
            if effects or frame != self._frames.get(position):
                self._frames[position] = frame
                outcomes.append(Outcome(position, frame, effects))
        return outcomes

    def deliver(self, payload: Mapping[str, Any]) -> Outcome | None:
        position = payload.get("position")
        entry = self._keys.get(position) if isinstance(position, str) else None
        if entry is None or entry.get("feature") not in HANDLERS:
            return None
        now = self._clock()
        record = self._record(position, entry, now)
        handler = HANDLERS[record["feature"]]
        if handler.deliver is None:
            return None
        step = handler.deliver(record["options"], record["state"], _context(position, now, self._rng), payload)
        if step is None:
            return None
        return self._apply(position, record, step, now)

    def _apply(self, position: str, record: dict[str, Any], step: Step, now: float) -> Outcome:
        self._store(record, step)
        frame = self._frame_for(position, record, now)
        self._frames[position] = frame
        return Outcome(position, frame, step.effects)

    def _store(self, record: dict[str, Any], step: Step) -> None:
        record["state"] = step.state
        self._persist()

    def _frame_for(self, position: str, record: Mapping[str, Any], now: float) -> Frame:
        handler = HANDLERS[record["feature"]]
        return handler.frame(record["options"], record["state"], _context(position, now, self._rng))

    def _record(self, position: str, entry: Mapping[str, Any], now: float) -> dict[str, Any]:
        feature = entry["feature"]
        options = dict(entry.get("options") or {})
        record = self._records.get(position)
        if record is None or record["feature"] != feature or record["options"] != options:
            initial = HANDLERS[feature].initial(options, _context(position, now, self._rng))
            record = {"feature": feature, "options": options, "state": initial}
            self._records[position] = record
            self._persist()
        return record

    def _load(self) -> dict[str, dict[str, Any]]:
        if self._file is None:
            return {}
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        keys = data.get("keys") if isinstance(data, dict) else None
        if not isinstance(keys, dict):
            return {}
        return {
            position: record
            for position, record in keys.items()
            if position in actions.POSITIONS and _valid_record(record)
        }

    def _persist(self) -> None:
        if self._file is None:
            return
        data = json.dumps({"version": 1, "keys": self._records}, sort_keys=True)
        temporary = None
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=self._file.parent, prefix=".deck-state-", suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(data)
            _replace_file(temporary, self._file)
        except OSError:
            # Deck state is best-effort: an unwritable state directory must not stop the deck.
            if temporary is not None:
                Path(temporary).unlink(missing_ok=True)
