"""Value types shared by the deck runtime, feature handlers and effect execution."""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

State = dict[str, Any]
Options = Mapping[str, Any]

# run: list[str] argv. clipboard, type, open, sound, notify, switch_profile: str.
# probe: {"position", "token", "host", "port"}. Its result is the same dict plus "ok", delivered to deliver().
EFFECT_KINDS = ("run", "clipboard", "type", "open", "sound", "notify", "probe", "switch_profile")


@dataclass(frozen=True)
class Frame:
    caption: str = ""
    value: str = ""
    footer: str = ""
    color: str | None = None


@dataclass(frozen=True)
class Effect:
    kind: str
    value: Any


@dataclass(frozen=True)
class Context:
    position: str
    now: float
    today: str
    rng: random.Random


@dataclass(frozen=True)
class Step:
    state: State
    effects: tuple[Effect, ...] = ()


@dataclass(frozen=True)
class Outcome:
    position: str
    frame: Frame | None = None
    effects: tuple[Effect, ...] = ()


# hold=None: a long press runs press. A None return from tick or deliver leaves the record unchanged.
@dataclass(frozen=True)
class Handler:
    initial: Callable[[Options, Context], State]
    frame: Callable[[Options, State, Context], Frame]
    press: Callable[[Options, State, Context], Step]
    hold: Callable[[Options, State, Context], Step] | None = None
    tick: Callable[[Options, State, Context], Step | None] | None = None
    deliver: Callable[[Options, State, Context, Mapping[str, Any]], Step | None] | None = None
