"""Shared catalog of deck actions, feature options and profile key validation."""

from __future__ import annotations

import re
import shlex
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Option:
    name: str
    label: str
    kind: str
    default: Any
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    help: str = ""
    check: str = ""


@dataclass(frozen=True)
class ActionSpec:
    id: str
    title: str
    category: str
    description: str
    icon: str
    command: str | None = None
    feature: str | None = None
    template: str | None = None
    mode: str = ""
    options: tuple[Option, ...] = ()

    @property
    def kind(self) -> str:
        if self.feature:
            return "feature"
        if self.template:
            return "template"
        return self.mode or "command"


CATEGORIES = ("Media", "Audio", "Apps", "System", "Focus", "Fun", "Tools", "Other")

PRESET_COMMANDS: dict[str, str | None] = {
    "media.play_pause": "playerctl play-pause",
    "media.next": "playerctl next",
    "media.previous": "playerctl previous",
    "media.play": "playerctl play",
    "media.pause": "playerctl pause",
    "media.stop": "playerctl stop",
    "audio.volume_up": "wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%+",
    "audio.volume_down": "wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-",
    "audio.mute": "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle",
    "audio.mute_mic": "wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle",
    "apps.browser": "xdg-open https://www.google.com",
    "apps.files": "xdg-open " + shlex.quote(str(Path.home())),
    "apps.terminal": "xdg-terminal-exec",
    "system.lock": "loginctl lock-session",
}

ACTIONS: tuple[ActionSpec, ...] = (
    ActionSpec("media.play_pause", "Play / pause", "Media", "Toggle playback in your media player.", "play", command=PRESET_COMMANDS["media.play_pause"]),
    ActionSpec("media.next", "Next track", "Media", "Skip to the next track.", "next", command=PRESET_COMMANDS["media.next"]),
    ActionSpec("media.previous", "Previous track", "Media", "Return to the previous track.", "previous", command=PRESET_COMMANDS["media.previous"]),
    ActionSpec("media.play", "Play", "Media", "Resume playback in your media player.", "play", command=PRESET_COMMANDS["media.play"]),
    ActionSpec("media.pause", "Pause", "Media", "Pause the current media player.", "pause", command=PRESET_COMMANDS["media.pause"]),
    ActionSpec("media.stop", "Stop playback", "Media", "Stop the current media player.", "pause", command=PRESET_COMMANDS["media.stop"]),
    ActionSpec("audio.volume_up", "Volume up", "Audio", "Raise the default output volume by 5%.", "volume-up", command=PRESET_COMMANDS["audio.volume_up"]),
    ActionSpec("audio.volume_down", "Volume down", "Audio", "Lower the default output volume by 5%.", "volume-down", command=PRESET_COMMANDS["audio.volume_down"]),
    ActionSpec("audio.mute", "Mute audio", "Audio", "Toggle mute on the default audio output.", "mute", command=PRESET_COMMANDS["audio.mute"]),
    ActionSpec("audio.mute_mic", "Mute microphone", "Audio", "Toggle mute on the default microphone.", "microphone", command=PRESET_COMMANDS["audio.mute_mic"]),
    ActionSpec("apps.browser", "Open browser", "Apps", "Open your default web browser.", "browser", command=PRESET_COMMANDS["apps.browser"]),
    ActionSpec("apps.files", "Open files", "Apps", "Open your home folder.", "folder", command=PRESET_COMMANDS["apps.files"]),
    ActionSpec("apps.terminal", "Open terminal", "Apps", "Open your default terminal.", "terminal", command=PRESET_COMMANDS["apps.terminal"]),
    ActionSpec("system.lock", "Lock screen", "System", "Lock your desktop session.", "lock", command=PRESET_COMMANDS["system.lock"]),
    ActionSpec("focus.timer", "Countdown timer", "Focus", "Count down a set time and show it on the key.", "clock", feature="timer", options=(
        Option("name", "Name", "text", "Timer"),
        Option("minutes", "Minutes", "int", 5, minimum=1, maximum=1440),
    )),
    ActionSpec("focus.pomodoro", "Pomodoro", "Focus", "Alternate focus and break intervals on the key.", "calendar", feature="pomodoro", options=(
        Option("focus_minutes", "Focus minutes", "int", 25, minimum=1, maximum=180),
        Option("break_minutes", "Break minutes", "int", 5, minimum=1, maximum=60),
    )),
    ActionSpec("focus.stopwatch", "Stopwatch", "Focus", "Start and pause a stopwatch. Hold the key to reset.", "clock", feature="stopwatch"),
    ActionSpec("focus.world_clock", "World clock", "Focus", "Show the current time in another time zone.", "clock", feature="world_clock", options=(
        Option("zone", "Time zone", "text", "Europe/Brussels", check="timezone", help="IANA name such as America/New_York"),
    )),
    ActionSpec("focus.habit", "Habit check-in", "Focus", "Tap once per day to record a habit and show the streak.", "meeting", feature="habit", options=(
        Option("name", "Habit", "text", "Habit"),
    )),
    ActionSpec("fun.dice", "Roll a die", "Fun", "Roll a die and show the result on the key.", "play", feature="dice", options=(
        Option("sides", "Sides", "choice", "6", choices=("4", "6", "8", "10", "12", "20", "100")),
    )),
    ActionSpec("fun.coin", "Flip a coin", "Fun", "Show heads or tails on the key.", "record", feature="coin"),
    ActionSpec("fun.picker", "Random pick", "Fun", "Pick one item at random from a list you choose.", "shuffle", feature="picker", options=(
        Option("choices", "Choices", "lines", ("Pizza", "Pasta", "Salad"), help="One choice per line"),
    )),
    ActionSpec("fun.quote", "Quote", "Fun", "Show a random quote from your list on the key.", "chat", feature="quote", options=(
        Option("quotes", "Quotes", "lines", ("Keep going.",), help="One quote per line"),
    )),
    ActionSpec("fun.bingo", "Bingo card", "Fun", "Tap to mark a random square of a bingo card.", "shuffle", feature="bingo", options=(
        Option("size", "Card size", "choice", "5", choices=("3", "5")),
    )),
    ActionSpec("fun.score", "Score", "Fun", "Add points on each press. Hold the key to reset.", "meeting", feature="score", options=(
        Option("name", "Name", "text", "Score"),
        Option("step", "Points per press", "int", 1, minimum=-100, maximum=100),
    )),
    ActionSpec("fun.palette", "Color swatch", "Fun", "Cycle through colors and copy the hex code.", "palette", feature="palette", options=(
        Option("colors", "Colors", "lines", ("#ff6b6b", "#4ecdc4", "#ffe66d"), check="hex_color", help="Hex colors, one per line"),
    )),
    ActionSpec("tools.snippet", "Text snippet", "Tools", "Type or copy a saved piece of text.", "keyboard", feature="snippet", options=(
        Option("text", "Text", "lines", ("Thanks!",)),
        Option("mode", "Mode", "choice", "copy", choices=("copy", "type")),
    )),
    ActionSpec("tools.bookmark", "Random bookmark", "Tools", "Open a random website from your list.", "browser", feature="bookmark", options=(
        Option("urls", "Websites", "lines", ("https://www.google.com",), check="http_url", help="One URL per line"),
    )),
    ActionSpec("tools.sound", "Play sound", "Tools", "Play a sound file from your computer.", "volume-up", feature="sound", options=(
        Option("path", "Sound file", "path", ""),
    )),
    ActionSpec("tools.network", "Network check", "Tools", "Show whether a host or service is reachable.", "chat", feature="network", options=(
        Option("host", "Host", "text", "example.com", check="hostname"),
        Option("port", "Port", "int", 443, minimum=1, maximum=65535),
    )),
    ActionSpec("apps.open_website", "Open website", "Apps", "Open a web address in your browser.", "browser", template="xdg-open {url}", options=(
        Option("url", "Web address", "text", "https://www.google.com", check="http_url"),
    )),
    ActionSpec("apps.open_app", "Open application", "Apps", "Start an application or executable by path.", "folder", template="{path}", options=(
        Option("path", "Application", "path", ""),
    )),
    ActionSpec("other.switch_profile", "Switch profile", "Other", "Switch to another saved layout on this deck.", "folder", mode="profile", options=(
        Option("profile", "Profile name", "profile", "Default"),
    )),
    ActionSpec("other.sequence", "Command sequence", "Other", "Run several commands in order, one per line.", "terminal", mode="sequence", options=(
        Option("commands", "Commands", "commands", ("notify-send Deck 'Sequence ran'",)),
    )),
    ActionSpec("other.custom", "Custom command", "Other", "Run an executable with arguments.", "terminal", mode="custom", options=(
        Option("command", "Command", "command", "notify-send Deck"),
    )),
)

STARTER_LAYOUT = {
    "1-1": "media.previous", "1-2": "media.play_pause", "1-3": "media.next", "1-4": "media.stop", "1-5": "media.pause",
    "2-1": "audio.volume_down", "2-2": "audio.mute", "2-3": "audio.volume_up", "2-4": "apps.terminal", "2-5": "system.lock",
    "3-1": "audio.mute_mic", "3-2": "apps.browser", "3-3": "apps.files", "3-4": "fun.dice", "3-5": "fun.coin",
}

POSITIONS = tuple(f"{row}-{column}" for row in range(1, 4) for column in range(1, 6))
BY_ID = {spec.id: spec for spec in ACTIONS}
FEATURES = {spec.feature: spec for spec in ACTIONS if spec.feature}
MAX_LINES = 200
MAX_LINE_LENGTH = 500
_HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_HOSTNAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
_TIMEZONE = re.compile(r"[A-Za-z][A-Za-z0-9_+\-]*(?:/[A-Za-z0-9_+\-]+)*")
_PROFILE_NAME_CHARACTERS = " -_"


def action_by_id(action_id: str) -> ActionSpec:
    try:
        return BY_ID[action_id]
    except KeyError as error:
        raise ValueError(f"unknown action {action_id!r}") from error


def action_for_key(entry: Mapping[str, Any]) -> ActionSpec | None:
    feature = entry.get("feature")
    if isinstance(feature, str) and feature in FEATURES:
        return FEATURES[feature]
    command = entry.get("command")
    for spec in ACTIONS:
        if spec.command and command == spec.command:
            return spec
    for spec in ACTIONS:
        if template_options(spec, command) is not None:
            return spec
    return None


def template_options(spec: ActionSpec, command: Any) -> dict[str, str] | None:
    if spec.kind != "template" or not isinstance(command, str):
        return None
    template = spec.template or ""
    names = re.findall(r"\{(\w+)\}", template)
    marks = {name: f"\x00{name}\x00" for name in names}
    sentinels = {mark: name for name, mark in marks.items()}
    try:
        expected = shlex.split(template.format(**marks))
        actual = shlex.split(command)
    except ValueError:
        return None
    if len(expected) != len(actual):
        return None
    found: dict[str, str] = {}
    for want, got in zip(expected, actual):
        if want in sentinels:
            found[sentinels[want]] = got
        elif want != got:
            return None
    if set(found) != set(names) or not all(found.values()):
        return None
    # A template made only of placeholders would claim every one-word command.
    if all(word in sentinels for word in expected):
        return None
    try:
        normalize_options(spec, found)
    except ValueError:
        return None
    return found


def default_options(spec: ActionSpec) -> dict[str, Any]:
    return {option.name: _copy_default(option.default) for option in spec.options}


def normalize_options(spec: ActionSpec, values: Mapping[str, Any] | None) -> dict[str, Any]:
    values = dict(values or {})
    known = {option.name for option in spec.options}
    unknown = sorted(name for name in values if name not in known)
    if unknown:
        raise ValueError(f"unknown option {unknown[0]!r} for {spec.title}")
    return {
        option.name: _normalize_value(option, values.get(option.name, option.default))
        for option in spec.options
    }


def validate_position(position: Any) -> str:
    if not isinstance(position, str) or position not in POSITIONS:
        raise ValueError(f"invalid key position {position!r}; expected row-column 1-1..3-5")
    return position


def normalize_key(position: str, entry: Any) -> dict[str, Any]:
    validate_position(position)
    if not isinstance(entry, dict):
        raise ValueError(f"key profile {position} must be an object")
    image = entry.get("image")
    label = entry.get("label", "")
    command = entry.get("command")
    actions = entry.get("actions")
    switch_profile = entry.get("switch_profile")
    feature = entry.get("feature")
    options = entry.get("options")
    if image is not None and not isinstance(image, str):
        raise ValueError(f"key image for {position} must be a path string")
    if not isinstance(label, str):
        raise ValueError(f"key label for {position} must be a string")
    if switch_profile is not None and (
        not isinstance(switch_profile, str)
        or not switch_profile
        or not all(character.isalnum() or character in _PROFILE_NAME_CHARACTERS for character in switch_profile)
    ):
        raise ValueError(f"invalid profile target for {position}")
    if switch_profile and command:
        raise ValueError(f"key {position} cannot have both a command and profile target")
    if feature is not None:
        if not isinstance(feature, str) or feature not in FEATURES or command or actions or switch_profile:
            raise ValueError(f"invalid or conflicting feature action for {position}")
    elif options is not None:
        raise ValueError(f"key {position} has options without a feature")
    if actions is not None:
        if not isinstance(actions, list) or not actions or any(not isinstance(item, str) or not item.strip() for item in actions):
            raise ValueError(f"key actions for {position} must be a non-empty list of strings")
        try:
            for item in actions:
                if not shlex.split(item):
                    raise ValueError("empty action")
        except ValueError as error:
            raise ValueError(f"invalid action sequence for {position}: {error}") from error
        if command or switch_profile:
            raise ValueError(f"key {position} cannot combine actions with another action")
    if command is not None:
        if not isinstance(command, str):
            raise ValueError(f"key command for {position} must be a string")
        try:
            if command and not shlex.split(command):
                raise ValueError("command is empty")
        except ValueError as error:
            raise ValueError(f"invalid command for {position}: {error}") from error
    normalized = {"label": label, "image": image, "command": command}
    if actions is not None:
        normalized["actions"] = actions
    if switch_profile:
        normalized["switch_profile"] = switch_profile
    if feature:
        spec = FEATURES[feature]
        if options is not None and not isinstance(options, dict):
            raise ValueError(f"options for {position} must be an object")
        normalized["feature"] = feature
        normalized["options"] = normalize_options(spec, options)
    return normalized


def build_key_entry(action_id: str, options: Mapping[str, Any] | None = None, *, label: str | None = None, image: str | None = None) -> dict[str, Any]:
    spec = action_by_id(action_id)
    values = normalize_options(spec, options)
    entry: dict[str, Any] = {"label": spec.title if label is None else label, "image": image, "command": spec.command}
    if spec.kind == "feature":
        entry["feature"] = spec.feature
        entry["options"] = values
    elif spec.kind == "template":
        entry["command"] = _fill_template(spec.template or "", values)
    elif spec.kind == "profile":
        entry["command"] = None
        entry["switch_profile"] = values["profile"]
    elif spec.kind == "sequence":
        entry["actions"] = values["commands"]
    elif spec.kind == "custom":
        entry["command"] = values["command"]
    return entry


def icon_path(name: str) -> Path:
    return Path(__file__).resolve().parents[1] / "icons" / f"{name}.png"


def _fill_template(template: str, values: Mapping[str, Any]) -> str:
    fields = {}
    for name, value in values.items():
        text = str(value)
        if not text:
            raise ValueError(f"{name} is required")
        fields[name] = shlex.quote(text)
    return template.format(**fields)


def _copy_default(value: Any) -> Any:
    return list(value) if isinstance(value, tuple) else value


def _normalize_value(option: Option, raw: Any) -> Any:
    kind = option.kind
    if kind == "int":
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ValueError(f"{option.label} must be a whole number")
        if option.minimum is not None and raw < option.minimum:
            raise ValueError(f"{option.label} must be at least {option.minimum}")
        if option.maximum is not None and raw > option.maximum:
            raise ValueError(f"{option.label} must be at most {option.maximum}")
        return raw
    if kind == "choice":
        text = str(raw)
        if text not in option.choices:
            raise ValueError(f"{option.label} must be one of {', '.join(option.choices)}")
        return text
    if kind == "text":
        if not isinstance(raw, str):
            raise ValueError(f"{option.label} must be text")
        text = raw.strip()
        if not text or len(text) > MAX_LINE_LENGTH:
            raise ValueError(f"{option.label} must be 1 to {MAX_LINE_LENGTH} characters")
        _check_text(option, text)
        return text
    if kind == "path":
        if not isinstance(raw, str) or len(raw) > 4096:
            raise ValueError(f"{option.label} must be a file path")
        return raw.strip()
    if kind == "lines":
        if isinstance(raw, str):
            raw = raw.splitlines()
        if not isinstance(raw, (list, tuple)) or not raw or len(raw) > MAX_LINES:
            raise ValueError(f"{option.label} needs 1 to {MAX_LINES} lines")
        lines = []
        for item in raw:
            if not isinstance(item, str):
                raise ValueError(f"{option.label} must contain only text")
            line = item.strip()
            if not line or len(line) > MAX_LINE_LENGTH:
                raise ValueError(f"{option.label} lines must be 1 to {MAX_LINE_LENGTH} characters")
            _check_text(option, line)
            lines.append(line)
        return lines
    if kind == "profile":
        text = raw.strip() if isinstance(raw, str) else ""
        if not 1 <= len(text) <= 64 or not all(character.isalnum() or character in _PROFILE_NAME_CHARACTERS for character in text):
            raise ValueError(f"{option.label} may use letters, numbers, spaces, dashes and underscores")
        return text
    if kind == "command":
        text = raw.strip() if isinstance(raw, str) else ""
        if not text or len(text) > 2000 or not _parses_as_argv(text):
            raise ValueError(f"{option.label} must be a command with optional arguments")
        return text
    if kind == "commands":
        lines = _normalize_value(replace(option, kind="lines"), raw)
        if not all(_parses_as_argv(line) for line in lines):
            raise ValueError(f"{option.label} must contain commands with valid quoting")
        return lines
    if kind == "bool":
        if not isinstance(raw, bool):
            raise ValueError(f"{option.label} must be true or false")
        return raw
    raise ValueError(f"unsupported option kind {kind!r}")


def _parses_as_argv(text: str) -> bool:
    try:
        return bool(shlex.split(text))
    except ValueError:
        return False


def _check_text(option: Option, text: str) -> None:
    if option.check == "hex_color" and not _HEX_COLOR.fullmatch(text):
        raise ValueError(f"{option.label} must be hex colors such as #ff6b6b")
    if option.check == "hostname" and not _HOSTNAME.fullmatch(text):
        raise ValueError(f"{option.label} must be a host name or IP address")
    if option.check == "timezone" and not _TIMEZONE.fullmatch(text):
        raise ValueError(f"{option.label} must be a time zone such as Europe/Brussels")
    if option.check == "http_url" and not (text.startswith(("http://", "https://")) and not any(c.isspace() for c in text)):
        raise ValueError(f"{option.label} must be http or https web addresses")
