"""Feature handlers for the deck runtime.

Every handler is pure: frames and steps come only from the options, the state
and the Context. Time is read from ctx.now and ctx.today, randomness only from
ctx.rng, and nothing here touches files, sockets or processes.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from pathlib import PurePath
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mbox_streamdeck.runtime.deck_types import Context, Effect, Frame, Handler, Options, State, Step

GREEN = "#17352b"
AMBER = "#3d3420"
RED = "#4a1f24"
TEAL = "#15363a"
BREAK_GREEN = "#1d3a22"
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _same(state: State) -> State:
    return copy.deepcopy(state)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _clock(seconds: float) -> str:
    """MM:SS for a countdown: partial seconds round up and the floor is zero."""
    total = max(0, math.ceil(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"


def _remaining_now(state: State, ctx: Context) -> float:
    if state["status"] == "running" and state.get("ends_at") is not None:
        return max(0.0, state["ends_at"] - ctx.now)
    return float(state["remaining"])


def _pick_index(ctx: Context, count: int, previous: int) -> int:
    candidates = [index for index in range(count) if index != previous] or list(range(count))
    return ctx.rng.choice(candidates)


# ---- timer -----------------------------------------------------------------

def _timer_initial(options: Options, ctx: Context) -> State:
    return {"status": "ready", "remaining": int(options["minutes"]) * 60, "ends_at": None}


def _timer_frame(options: Options, state: State, ctx: Context) -> Frame:
    status = state["status"]
    footers = {"ready": "READY", "running": "RUNNING", "paused": "PAUSED", "done": "DONE"}
    colors = {"running": GREEN, "paused": AMBER, "done": RED}
    return Frame(
        caption=_clip(options["name"], 12),
        value=_clock(_remaining_now(state, ctx)),
        footer=footers[status],
        color=colors.get(status),
    )


def _timer_press(options: Options, state: State, ctx: Context) -> Step:
    status = state["status"]
    if status in ("ready", "paused"):
        new = {"status": "running", "remaining": state["remaining"], "ends_at": ctx.now + state["remaining"]}
        return Step(state=new)
    if status == "running":
        new = {"status": "paused", "remaining": max(0.0, state["ends_at"] - ctx.now), "ends_at": None}
        return Step(state=new)
    return Step(state=_timer_initial(options, ctx))


def _timer_hold(options: Options, state: State, ctx: Context) -> Step:
    return Step(state=_timer_initial(options, ctx))


def _timer_tick(options: Options, state: State, ctx: Context) -> Step | None:
    if state["status"] != "running" or state.get("ends_at") is None or ctx.now < state["ends_at"]:
        return None
    done = {"status": "done", "remaining": 0, "ends_at": None}
    return Step(state=done, effects=(Effect("notify", f"{options['name']} finished"),))


# ---- pomodoro --------------------------------------------------------------

def _pomodoro_initial(options: Options, ctx: Context) -> State:
    return {"phase": "focus", "status": "ready", "remaining": int(options["focus_minutes"]) * 60, "ends_at": None}


def _pomodoro_frame(options: Options, state: State, ctx: Context) -> Frame:
    focus = state["phase"] == "focus"
    footers = {"ready": "READY", "running": "RUNNING", "paused": "PAUSED"}
    return Frame(
        caption="FOCUS" if focus else "BREAK",
        value=_clock(_remaining_now(state, ctx)),
        footer=footers.get(state["status"], "READY"),
        color=TEAL if focus else BREAK_GREEN,
    )


def _pomodoro_press(options: Options, state: State, ctx: Context) -> Step:
    status = state["status"]
    if status == "running":
        new = {**state, "status": "paused", "remaining": max(0.0, state["ends_at"] - ctx.now), "ends_at": None}
        return Step(state=new)
    if status in ("ready", "paused"):
        return Step(state={**state, "status": "running", "ends_at": ctx.now + state["remaining"]})
    return Step(state=_same(state))


def _pomodoro_hold(options: Options, state: State, ctx: Context) -> Step:
    return Step(state=_pomodoro_initial(options, ctx))


def _pomodoro_tick(options: Options, state: State, ctx: Context) -> Step | None:
    if state["status"] != "running" or state.get("ends_at") is None or ctx.now < state["ends_at"]:
        return None
    if state["phase"] == "focus":
        phase, minutes, text = "break", int(options["break_minutes"]), "Break time"
    else:
        phase, minutes, text = "focus", int(options["focus_minutes"]), "Back to focus"
    seconds = minutes * 60
    new = {"phase": phase, "status": "running", "remaining": seconds, "ends_at": ctx.now + seconds}
    return Step(state=new, effects=(Effect("notify", text),))


# ---- stopwatch -------------------------------------------------------------

def _stopwatch_initial(options: Options, ctx: Context) -> State:
    return {"elapsed": 0.0, "started_at": None}


def _stopwatch_total(state: State, ctx: Context) -> float:
    total = float(state["elapsed"])
    if state["started_at"] is not None:
        total += max(0.0, ctx.now - state["started_at"])
    return total


def _stopwatch_text(seconds: float) -> str:
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _stopwatch_frame(options: Options, state: State, ctx: Context) -> Frame:
    running = state["started_at"] is not None
    if running:
        footer = "RUNNING"
    elif state["elapsed"] > 0:
        footer = "PAUSED"
    else:
        footer = "HOLD TO RESET"
    return Frame(
        caption="STOPWATCH",
        value=_stopwatch_text(_stopwatch_total(state, ctx)),
        footer=footer,
        color=GREEN if running else None,
    )


def _stopwatch_press(options: Options, state: State, ctx: Context) -> Step:
    if state["started_at"] is None:
        return Step(state={"elapsed": float(state["elapsed"]), "started_at": ctx.now})
    return Step(state={"elapsed": _stopwatch_total(state, ctx), "started_at": None})


def _stopwatch_hold(options: Options, state: State, ctx: Context) -> Step:
    return Step(state={"elapsed": 0.0, "started_at": None})


# ---- world clock -----------------------------------------------------------

def _world_clock_initial(options: Options, ctx: Context) -> State:
    return {}


def _world_clock_frame(options: Options, state: State, ctx: Context) -> Frame:
    zone = options["zone"]
    caption = _clip(zone.rsplit("/", 1)[-1].replace("_", " "), 12)
    try:
        local = datetime.fromtimestamp(ctx.now, tz=ZoneInfo(zone))
    except (ZoneInfoNotFoundError, ValueError, OverflowError, OSError):
        return Frame(caption=caption, value="--:--", footer="NO ZONE")
    footer = f"{DAYS[local.weekday()]} {local.day:02d} {MONTHS[local.month - 1]}"
    return Frame(caption=caption, value=local.strftime("%H:%M"), footer=footer)


def _world_clock_press(options: Options, state: State, ctx: Context) -> Step:
    return Step(state=_same(state))


# ---- habit -----------------------------------------------------------------

def _yesterday(ctx: Context) -> str:
    return (date.fromisoformat(ctx.today) - timedelta(days=1)).isoformat()


def _habit_initial(options: Options, ctx: Context) -> State:
    return {"last": "", "streak": 0}


def _habit_frame(options: Options, state: State, ctx: Context) -> Frame:
    done = state["last"] == ctx.today
    streak = state["streak"] if state["last"] in (ctx.today, _yesterday(ctx)) else 0
    return Frame(
        caption=_clip(options["name"], 12),
        value=str(streak),
        footer="DONE TODAY" if done else "TAP TO CHECK IN",
        color=GREEN if done else None,
    )


def _habit_press(options: Options, state: State, ctx: Context) -> Step:
    if state["last"] == ctx.today:
        return Step(state=_same(state))
    streak = state["streak"] + 1 if state["last"] == _yesterday(ctx) else 1
    effect = Effect("notify", f"{options['name']}: {streak} day streak")
    return Step(state={"last": ctx.today, "streak": streak}, effects=(effect,))


def _habit_hold(options: Options, state: State, ctx: Context) -> Step:
    return Step(state={"last": "", "streak": 0})


# ---- dice ------------------------------------------------------------------

def _dice_initial(options: Options, ctx: Context) -> State:
    return {"roll": 0}


def _dice_frame(options: Options, state: State, ctx: Context) -> Frame:
    rolled = state["roll"] > 0
    return Frame(
        caption=f"D{options['sides']}",
        value=str(state["roll"]) if rolled else "ROLL",
        footer="TAP AGAIN" if rolled else "TAP TO ROLL",
    )


def _dice_press(options: Options, state: State, ctx: Context) -> Step:
    return Step(state={"roll": ctx.rng.randint(1, int(options["sides"]))})


# ---- coin ------------------------------------------------------------------

def _coin_initial(options: Options, ctx: Context) -> State:
    return {"side": ""}


def _coin_frame(options: Options, state: State, ctx: Context) -> Frame:
    return Frame(caption="COIN", value=state["side"].upper() or "FLIP", footer="TAP TO FLIP")


def _coin_press(options: Options, state: State, ctx: Context) -> Step:
    return Step(state={"side": ctx.rng.choice(["heads", "tails"])})


# ---- picker ----------------------------------------------------------------

def _picker_initial(options: Options, ctx: Context) -> State:
    return {"choice": ""}


def _picker_frame(options: Options, state: State, ctx: Context) -> Frame:
    value = _clip(state["choice"], 14) if state["choice"] else "SPIN"
    return Frame(caption="PICK", value=value, footer=f"{len(options['choices'])} CHOICES")


def _picker_press(options: Options, state: State, ctx: Context) -> Step:
    choices = list(options["choices"])
    if not choices:
        return Step(state=_same(state))
    return Step(state={"choice": ctx.rng.choice(choices)})


# ---- quote -----------------------------------------------------------------

def _quote_excerpt(text: str, limit: int = 24) -> str:
    """Return the quote unchanged when short, else cut at a word boundary and add '...'."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    if not text[limit].isspace():
        space = head.rfind(" ")
        if space > 0:
            head = head[:space]
    return head.rstrip() + "..."


def _quote_initial(options: Options, ctx: Context) -> State:
    return {"index": -1}


def _quote_frame(options: Options, state: State, ctx: Context) -> Frame:
    quotes = list(options["quotes"])
    index = state["index"]
    value = _quote_excerpt(quotes[index]) if 0 <= index < len(quotes) else "TAP"
    return Frame(caption="QUOTE", value=value, footer="TAP FOR MORE")


def _quote_press(options: Options, state: State, ctx: Context) -> Step:
    quotes = list(options["quotes"])
    if not quotes:
        return Step(state=_same(state))
    return Step(state={"index": _pick_index(ctx, len(quotes), state["index"])})


# ---- bingo -----------------------------------------------------------------

def _bingo_lines(size: int) -> list[list[int]]:
    rows = [[row * size + col for col in range(size)] for row in range(size)]
    columns = [[row * size + col for row in range(size)] for col in range(size)]
    diagonals = [
        [index * size + index for index in range(size)],
        [index * size + (size - 1 - index) for index in range(size)],
    ]
    return rows + columns + diagonals


def _bingo_full_lines(size: int, marked: list[int]) -> int:
    done = set(marked)
    return sum(1 for line in _bingo_lines(size) if all(square in done for square in line))


def _bingo_card(options: Options, state: State) -> tuple[int, list[int]]:
    """Return the card size and its marked squares, dropping any square off the card."""
    size = int(options["size"])
    marked = sorted({square for square in state["marked"] if 0 <= square < size * size})
    return size, marked


def _bingo_initial(options: Options, ctx: Context) -> State:
    return {"marked": []}


def _bingo_frame(options: Options, state: State, ctx: Context) -> Frame:
    size, marked = _bingo_card(options, state)
    has_line = _bingo_full_lines(size, marked) > 0
    return Frame(
        caption="BINGO",
        value=f"{len(marked)}/{size * size}",
        footer="LINE!" if has_line else "TAP TO MARK",
    )


def _bingo_press(options: Options, state: State, ctx: Context) -> Step:
    size, marked = _bingo_card(options, state)
    squares = size * size
    if len(marked) == squares:
        return Step(state={"marked": []}, effects=(Effect("notify", "Card reset"),))
    chosen = ctx.rng.choice([square for square in range(squares) if square not in marked])
    after = sorted(marked + [chosen])
    effects: tuple[Effect, ...] = ()
    if _bingo_full_lines(size, after) > _bingo_full_lines(size, marked):
        effects = (Effect("notify", "BINGO!"),)
    return Step(state={"marked": after}, effects=effects)


def _bingo_hold(options: Options, state: State, ctx: Context) -> Step:
    return Step(state={"marked": []})


# ---- score -----------------------------------------------------------------

def _score_initial(options: Options, ctx: Context) -> State:
    return {"points": 0}


def _score_frame(options: Options, state: State, ctx: Context) -> Frame:
    points = state["points"]
    color = GREEN if points > 0 else (RED if points < 0 else None)
    return Frame(
        caption=_clip(options["name"], 12),
        value=_clip(str(points), 14),
        footer=f"{options['step']:+d} PER TAP",
        color=color,
    )


def _score_press(options: Options, state: State, ctx: Context) -> Step:
    return Step(state={"points": state["points"] + int(options["step"])})


def _score_hold(options: Options, state: State, ctx: Context) -> Step:
    return Step(state={"points": 0})


# ---- palette ---------------------------------------------------------------

def _palette_initial(options: Options, ctx: Context) -> State:
    return {"index": 0}


def _palette_frame(options: Options, state: State, ctx: Context) -> Frame:
    colors = list(options["colors"])
    if not colors:
        return Frame(caption="COLOR", value="NONE", footer="TAP FOR NEXT")
    current = colors[state["index"] % len(colors)]
    return Frame(caption="COLOR", value=current.upper(), footer="TAP FOR NEXT", color=current.lower())


def _palette_press(options: Options, state: State, ctx: Context) -> Step:
    colors = list(options["colors"])
    if not colors:
        return Step(state=_same(state))
    index = (state["index"] + 1) % len(colors)
    return Step(state={"index": index}, effects=(Effect("clipboard", colors[index]),))


# ---- snippet ---------------------------------------------------------------

def _snippet_initial(options: Options, ctx: Context) -> State:
    return {"index": 0}


def _snippet_frame(options: Options, state: State, ctx: Context) -> Frame:
    texts = list(options["text"])
    typing = options["mode"] == "type"
    text = texts[state["index"] % len(texts)] if texts else ""
    return Frame(
        caption="TYPE" if typing else "COPY",
        value=_clip(text, 14),
        footer="TAP TO TYPE" if typing else "TAP TO COPY",
    )


def _snippet_press(options: Options, state: State, ctx: Context) -> Step:
    texts = list(options["text"])
    if not texts:
        return Step(state=_same(state))
    index = state["index"] % len(texts)
    kind = "type" if options["mode"] == "type" else "clipboard"
    return Step(state={"index": (index + 1) % len(texts)}, effects=(Effect(kind, texts[index]),))


# ---- bookmark --------------------------------------------------------------

def _host_of(url: str) -> str:
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _bookmark_initial(options: Options, ctx: Context) -> State:
    return {"host": ""}


def _bookmark_frame(options: Options, state: State, ctx: Context) -> Frame:
    host = state["host"]
    return Frame(caption="BOOKMARK", value=_clip(host, 14) if host else "RANDOM", footer="TAP FOR ANOTHER")


def _bookmark_press(options: Options, state: State, ctx: Context) -> Step:
    urls = list(options["urls"])
    if not urls:
        return Step(state=_same(state))
    url = ctx.rng.choice(urls)
    return Step(state={"host": _host_of(url)}, effects=(Effect("open", url),))


# ---- sound -----------------------------------------------------------------

def _sound_initial(options: Options, ctx: Context) -> State:
    return {}


def _sound_frame(options: Options, state: State, ctx: Context) -> Frame:
    stem = PurePath(options["path"]).stem if options["path"] else ""
    return Frame(caption="SOUND", value=_clip(stem, 14) if stem else "NO FILE", footer="TAP TO PLAY")


def _sound_press(options: Options, state: State, ctx: Context) -> Step:
    path = options["path"]
    if not path:
        return Step(state=_same(state))
    return Step(state=_same(state), effects=(Effect("sound", path),))


# ---- network ---------------------------------------------------------------

def _network_initial(options: Options, ctx: Context) -> State:
    return {"status": "idle", "token": 0}


def _network_frame(options: Options, state: State, ctx: Context) -> Frame:
    status = state["status"]
    values = {"idle": "CHECK", "checking": "...", "up": "UP", "down": "DOWN"}
    colors = {"up": GREEN, "down": RED}
    return Frame(
        caption="NETWORK",
        value=values.get(status, "CHECK"),
        footer=_clip(f"{options['host']}:{options['port']}", 18),
        color=colors.get(status),
    )


def _network_press(options: Options, state: State, ctx: Context) -> Step:
    token = state["token"] + 1
    probe = {"position": ctx.position, "token": token, "host": options["host"], "port": int(options["port"])}
    return Step(state={"status": "checking", "token": token}, effects=(Effect("probe", probe),))


def _network_deliver(options: Options, state: State, ctx: Context, payload: Mapping[str, Any]) -> Step | None:
    if payload.get("token") != state["token"]:
        return None
    status = "up" if payload.get("ok") else "down"
    return Step(state={"status": status, "token": state["token"]})


HANDLERS: dict[str, Handler] = {
    "timer": Handler(initial=_timer_initial, frame=_timer_frame, press=_timer_press, hold=_timer_hold, tick=_timer_tick),
    "pomodoro": Handler(
        initial=_pomodoro_initial, frame=_pomodoro_frame, press=_pomodoro_press, hold=_pomodoro_hold, tick=_pomodoro_tick,
    ),
    "stopwatch": Handler(initial=_stopwatch_initial, frame=_stopwatch_frame, press=_stopwatch_press, hold=_stopwatch_hold),
    "world_clock": Handler(initial=_world_clock_initial, frame=_world_clock_frame, press=_world_clock_press),
    "habit": Handler(initial=_habit_initial, frame=_habit_frame, press=_habit_press, hold=_habit_hold),
    "dice": Handler(initial=_dice_initial, frame=_dice_frame, press=_dice_press),
    "coin": Handler(initial=_coin_initial, frame=_coin_frame, press=_coin_press),
    "picker": Handler(initial=_picker_initial, frame=_picker_frame, press=_picker_press),
    "quote": Handler(initial=_quote_initial, frame=_quote_frame, press=_quote_press),
    "bingo": Handler(initial=_bingo_initial, frame=_bingo_frame, press=_bingo_press, hold=_bingo_hold),
    "score": Handler(initial=_score_initial, frame=_score_frame, press=_score_press, hold=_score_hold),
    "palette": Handler(initial=_palette_initial, frame=_palette_frame, press=_palette_press),
    "snippet": Handler(initial=_snippet_initial, frame=_snippet_frame, press=_snippet_press),
    "bookmark": Handler(initial=_bookmark_initial, frame=_bookmark_frame, press=_bookmark_press),
    "sound": Handler(initial=_sound_initial, frame=_sound_frame, press=_sound_press),
    "network": Handler(
        initial=_network_initial, frame=_network_frame, press=_network_press, deliver=_network_deliver,
    ),
}
