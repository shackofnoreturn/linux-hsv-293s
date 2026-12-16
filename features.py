"""Local, opt-in helpers for the M Box feature ideas.

State is stored below XDG_STATE_HOME and all integrations degrade to local
data or a clear error when an optional desktop command is unavailable.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import random
import shutil
import socket
import subprocess
import urllib.request
import uuid


def state_path(name: str = "features.json") -> Path:
    root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "mbox-streamdeck"
    root.mkdir(parents=True, exist_ok=True)
    return root / name


def _read(name: str = "features.json") -> dict:
    path = state_path(name)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _write(data: dict, name: str = "features.json") -> dict:
    path = state_path(name)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


def timer(name: str, seconds: int, kind: str = "countdown") -> dict:
    if seconds <= 0:
        raise ValueError("duration must be positive")
    data = _read("timers.json")
    now = datetime.now(timezone.utc)
    data[name] = {"kind": kind, "started": now.isoformat(), "seconds": seconds, "ends": (now + timedelta(seconds=seconds)).isoformat()}
    return _write(data, "timers.json")


def timer_status(name: str) -> dict:
    entry = _read("timers.json").get(name)
    if not entry:
        raise ValueError(f"unknown timer: {name}")
    remaining = max(0, int((datetime.fromisoformat(entry["ends"]) - datetime.now(timezone.utc)).total_seconds()))
    return {**entry, "remaining": remaining, "finished": remaining == 0}


def stopwatch(name: str, command: str = "start") -> dict:
    data = _read("stopwatches.json")
    if command == "start":
        data[name] = {"started": datetime.now(timezone.utc).isoformat(), "elapsed": 0, "running": True}
    elif name not in data:
        raise ValueError(f"unknown stopwatch: {name}")
    elif command == "pause":
        entry = data[name]
        entry["elapsed"] += (datetime.now(timezone.utc) - datetime.fromisoformat(entry["started"])).total_seconds()
        entry["running"] = False
    elif command == "reset":
        data.pop(name)
    else:
        raise ValueError("stopwatch command must be start, pause, or reset")
    return _write(data, "stopwatches.json")


def world_clock(zone: str) -> str:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(zone)).isoformat(timespec="minutes")
    except (KeyError, ValueError):
        raise ValueError(f"unknown timezone: {zone}")


def next_event(source: Path) -> dict | None:
    events = json.loads(source.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    upcoming = [event for event in events if datetime.fromisoformat(event["start"]) >= now]
    return min(upcoming, key=lambda event: event["start"]) if upcoming else None


def weather(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def random_result(kind: str, values: list[str] | None = None, sides: int = 6) -> str:
    if kind == "dice":
        if sides < 2:
            raise ValueError("dice must have at least two sides")
        return str(random.randint(1, sides))
    if kind == "coin":
        return random.choice(["heads", "tails"])
    if kind == "choice" and values:
        return random.choice(values)
    raise ValueError("random result needs dice, coin, or choice values")


def bingo(size: int = 5) -> list[list[int | None]]:
    if not 3 <= size <= 9:
        raise ValueError("bingo size must be from 3 to 9")
    values = random.sample(range(1, size * size * 4), size * size - 1)
    board = []
    for row in range(size):
        line = values[row * size:(row + 1) * size]
        if row == size // 2:
            line[size // 2] = None
        board.append(line)
    return board


def score(state: dict, team: str, delta: int = 1, reset: bool = False) -> dict:
    result = {} if reset else dict(state)
    result[team] = 0 if reset else result.get(team, 0) + delta
    return result


def habit(state: dict, habit_name: str, day: str | None = None) -> dict:
    day = day or datetime.now().date().isoformat()
    result = dict(state)
    result.setdefault(habit_name, {})[day] = True
    return result


def clipboard_text() -> str:
    command = shutil.which("wl-paste") or shutil.which("xclip")
    if not command:
        raise RuntimeError("wl-paste or xclip is required")
    arguments = [command] if command.endswith("wl-paste") else [command, "-selection", "clipboard", "-o"]
    return subprocess.run(arguments, capture_output=True, text=True, check=True).stdout


def random_bookmark(source: Path) -> str:
    bookmarks = [line.strip() for line in source.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    if not bookmarks:
        raise ValueError("bookmark collection is empty")
    return random.choice(bookmarks)


def affirmation(source: Path) -> str:
    return random_result("choice", [line.strip() for line in source.read_text(encoding="utf-8").splitlines() if line.strip()])


def snippet(source: Path, name: str) -> str:
    snippets = json.loads(source.read_text(encoding="utf-8"))
    if name not in snippets or not isinstance(snippets[name], str):
        raise ValueError(f"unknown snippet: {name}")
    return snippets[name]


def clipboard_history(entry: str | None = None, limit: int = 20) -> list[str]:
    path = state_path("clipboard-history.json")
    history = _read("clipboard-history.json")
    entries = history.get("entries", [])
    if entry:
        entries = [entry] + [value for value in entries if value != entry]
    history["entries"] = entries[:limit]
    _write(history, "clipboard-history.json")
    return history["entries"]


def slideshow(source: Path, index: int = 0) -> str:
    images = sorted(path for path in source.iterdir() if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"})
    if not images:
        raise ValueError("image collection is empty")
    return str(images[index % len(images)])


def animate(frames: list[str], index: int = 0) -> str:
    if not frames:
        raise ValueError("animation has no frames")
    return frames[index % len(frames)]


def palette(colors: list[str], index: int = 0) -> str:
    if not colors:
        raise ValueError("palette is empty")
    return colors[index % len(colors)]


def reachable(host: str, port: int = 443, timeout: float = 2) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="M Box local feature helpers")
    sub = parser.add_subparsers(dest="feature", required=True)
    timer_parser = sub.add_parser("timer"); timer_parser.add_argument("name"); timer_parser.add_argument("seconds", type=int); timer_parser.add_argument("--kind", default="countdown")
    status_parser = sub.add_parser("timer-status"); status_parser.add_argument("name")
    watch_parser = sub.add_parser("stopwatch"); watch_parser.add_argument("name"); watch_parser.add_argument("command", choices=("start", "pause", "reset"))
    clock_parser = sub.add_parser("clock"); clock_parser.add_argument("timezone")
    dice_parser = sub.add_parser("random"); dice_parser.add_argument("kind", choices=("dice", "coin", "choice")); dice_parser.add_argument("values", nargs="*")
    network_parser = sub.add_parser("network"); network_parser.add_argument("host"); network_parser.add_argument("--port", type=int, default=443)
    args = parser.parse_args(argv)
    if args.feature == "timer": result = timer(args.name, args.seconds, args.kind)
    elif args.feature == "timer-status": result = timer_status(args.name)
    elif args.feature == "stopwatch": result = stopwatch(args.name, args.command)
    elif args.feature == "clock": result = world_clock(args.timezone)
    elif args.feature == "random": result = random_result(args.kind, args.values or None)
    else: result = reachable(args.host, args.port)
    print(json.dumps(result) if not isinstance(result, str) else result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

