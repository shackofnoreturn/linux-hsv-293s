"""Pure helpers behind the inspector: the draft a saved key starts from, the callbacks the inspector fires, and the
summaries shown after a test press or a run. Nothing here builds a widget, so the logic is tested without a display.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from mbox_streamdeck import actions
from mbox_streamdeck.gui.deck import Tile
from mbox_streamdeck.gui.layouts import is_built_in_picture
from mbox_streamdeck.gui.runtime import PressResult, RunResult

BUNDLED = "<bundled picture>"


def _noop(*_args: Any) -> None:
    return None


def _empty_press(position: str) -> PressResult:
    return PressResult(position)


def _nothing_to_run(_position: str) -> RunResult | None:
    return None


@dataclass(frozen=True)
class Shown:
    """What the deck has selected, plus what is needed to show it. The app rebuilds this after every change."""

    tile: Tile | None = None
    entry: Mapping[str, Any] | None = None
    frame: Any = None
    side_widget: str = "Off"
    font_size: str = "Medium"
    base_dir: Any = None


@dataclass
class InspectorActions:
    """Callbacks the inspector fires. The app replaces each one with its handler; the defaults do nothing."""

    apply: Callable[[str, str, dict[str, Any], str | None], None] = _noop
    clear: Callable[[str], None] = _noop
    duplicate: Callable[[str, str], None] = _noop
    next_empty: Callable[[str], str | None] = lambda _position: None
    pick_picture: Callable[[], str | None] = lambda: None
    set_picture: Callable[[str, str | None], None] = _noop
    side_widget: Callable[[int, str], None] = _noop
    test_press: Callable[[str], PressResult] = _empty_press
    run_now: Callable[[str], RunResult | None] = _nothing_to_run
    profile_names: Callable[[], list[str]] = lambda: []
    pick_path: Callable[[], str | None] = lambda: None


def mapped_action(entry: Mapping[str, Any]) -> tuple[actions.ActionSpec, dict[str, Any]]:
    """The catalog action a saved key is shown as, and the options its form starts from.

    Profiles store commands, not catalog ids. A command that matches a preset or a template maps back to that action;
    anything else becomes a sequence, a profile switch or a custom command.
    """
    spec = actions.action_for_key(entry)
    if spec is not None:
        if spec.feature:
            return spec, dict(entry.get("options") or {})
        if spec.template:
            return spec, dict(actions.template_options(spec, entry.get("command")) or {})
        return spec, {}
    if entry.get("switch_profile"):
        return actions.BY_ID["other.switch_profile"], {"profile": str(entry["switch_profile"])}
    if entry.get("actions"):
        return actions.BY_ID["other.sequence"], {"commands": list(entry["actions"])}
    return actions.BY_ID["other.custom"], {"command": str(entry.get("command") or "")}


def custom_picture(entry: Mapping[str, Any] | None) -> str | None:
    """The key's own picture, or None when it uses the bundled icon (or has none)."""
    picture = None if entry is None else entry.get("image")
    if not picture or is_built_in_picture(str(picture)):
        return None
    return str(picture)


def comparable(entry: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Entry as the inspector compares it. A bundled picture counts the same whether or not it was copied into icons/."""
    if entry is None:
        return None
    data = dict(entry)
    if data.get("image") and is_built_in_picture(str(data["image"])):
        data["image"] = BUNDLED
    return data


def label_text(text: str) -> str | None:
    """Label as it is stored. An empty label passes None, so the entry takes the action's title."""
    stripped = text.strip()
    return stripped or None


def screen_text(frame: Any) -> str:
    """One line describing what the key shows right now, from a runtime frame. Empty when there is no frame."""
    if frame is None:
        return ""
    parts = (getattr(frame, "caption", ""), getattr(frame, "value", ""), getattr(frame, "footer", ""))
    return " ".join(str(part) for part in parts if part)


def _without_picture(entry: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The entry without its picture, so a picture change alone keeps the current draft."""
    if entry is None:
        return None
    return {key: value for key, value in entry.items() if key != "image"}


def press_summary(result: PressResult) -> str:
    """Lines for a test press: what would run, then the key's screen text when it has one."""
    lines = list(result.lines)
    screen = screen_text(result.frame)
    if screen:
        lines.append(f"Screen: {screen}")
    return "\n".join(lines) or "Nothing would run."


def run_summary(result: RunResult) -> str:
    """Lines for a run: what started, what was skipped, what failed, then the key's screen text."""
    parts: list[str] = []
    if result.started:
        parts.append("Started: " + "; ".join(result.started))
    if result.skipped:
        parts.append("Skipped: " + "; ".join(result.skipped))
    if result.errors:
        parts.append("Errors: " + "; ".join(result.errors))
    screen = screen_text(result.frame)
    if screen:
        parts.append(f"Screen: {screen}")
    return "\n".join(parts) or "Nothing to run."
