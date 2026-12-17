"""Guided editor for a portable M Box key profile."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from mbox_streamdeck import actions
from mbox_streamdeck.device.driver import load_profile


def _default_profile() -> dict[str, Any]:
    return {"version": 1, "brightness": 100, "keys": {}}


def _read_profile(path: Path) -> dict[str, Any]:
    if not path.exists():
        return _default_profile()
    return load_profile(path)


def _save_profile(path: Path, profile: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")


def _prompt_value(label: str, current: str | None) -> str | None:
    suffix = f" [{current}]" if current else ""
    value = input(f"{label}{suffix} (Enter keeps, - clears): ").strip()
    if not value:
        return current
    if value == "-":
        return None
    return value


def _describe(entry: Mapping[str, Any]) -> str:
    spec = actions.action_for_key(entry)
    if spec is not None:
        return spec.title
    if entry.get("switch_profile"):
        return f"switch to {entry['switch_profile']}"
    if entry.get("actions"):
        return f"{len(entry['actions'])} commands"
    if entry.get("command"):
        return str(entry["command"])
    return "label only"


def _current_action(entry: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    spec = actions.action_for_key(entry)
    if spec is not None:
        if spec.kind == "template":
            return spec.id, actions.template_options(spec, entry.get("command")) or {}
        return spec.id, (dict(entry.get("options") or {}) if spec.feature else {})
    if entry.get("switch_profile"):
        return "other.switch_profile", {"profile": entry["switch_profile"]}
    if entry.get("actions"):
        return "other.sequence", {"commands": list(entry["actions"])}
    if entry.get("command"):
        return "other.custom", {"command": entry["command"]}
    return "", {}


def _print_catalog() -> None:
    for category in actions.CATEGORIES:
        specs = [spec for spec in actions.ACTIONS if spec.category == category]
        if specs:
            print(f"\n{category}")
            for spec in specs:
                print(f"  {spec.id:<22} {spec.title}")


def _ask_position() -> str:
    while True:
        text = input("Key position row-column (1-1 through 3-5): ").strip()
        try:
            return actions.validate_position(text)
        except ValueError:
            print("Position must be row-column, for example 1-1.", file=sys.stderr)


def _ask_action(current_id: str) -> str:
    while True:
        text = input(f"Action id [{current_id or 'none'}] (Enter keeps, ? lists, - clears): ").strip()
        if text == "?":
            _print_catalog()
        elif text == "-":
            return ""
        elif not text:
            return current_id
        elif text in actions.BY_ID:
            return text
        else:
            print(f"Unknown action {text!r}. Type ? to list actions.", file=sys.stderr)


def _option_hint(option: actions.Option) -> str:
    parts = [option.help] if option.help else []
    if option.kind == "choice":
        parts.append("/".join(option.choices))
    if option.kind == "int" and option.minimum is not None and option.maximum is not None:
        parts.append(f"{option.minimum}-{option.maximum}")
    return f" ({', '.join(parts)})" if parts else ""


def _read_option(option: actions.Option, current: Any) -> Any:
    if option.kind in ("lines", "commands"):
        print(f"{option.label}{_option_hint(option)}, one per line. A blank line finishes; Enter alone keeps:")
        for line in current:
            print(f"  {line}")
        lines: list[str] = []
        while True:
            line = input("  > ").strip()
            if not line:
                break
            lines.append(line)
        return lines or list(current)
    text = input(f"{option.label}{_option_hint(option)} [{current}]: ").strip()
    if not text:
        return current
    if option.kind == "int":
        try:
            return int(text)
        except ValueError:
            raise ValueError(f"{option.label} must be a whole number") from None
    return text


def _ask_option(spec: actions.ActionSpec, option: actions.Option, current: Any) -> Any:
    while True:
        try:
            value = _read_option(option, current)
            return actions.normalize_options(spec, {option.name: value})[option.name]
        except ValueError as error:
            print(error, file=sys.stderr)


def _ask_image(current: str | None) -> tuple[str | None, Path | None]:
    while True:
        text = input(f"Icon image path [{current or ''}] (Enter keeps, - clears): ").strip()
        if not text:
            return current, None
        if text == "-":
            return None, None
        source = Path(text).expanduser().resolve()
        if source.is_file():
            return current, source
        print(f"Image file not found: {source}", file=sys.stderr)


def _copy_icon(source: Path, profile_path: Path, position: str) -> str:
    image_dir = profile_path.parent / "icons"
    image_dir.mkdir(parents=True, exist_ok=True)
    destination = image_dir / f"key-{position}{source.suffix.lower()}"
    if source.resolve() != destination.resolve():
        shutil.copy2(source, destination)
    return destination.relative_to(profile_path.parent).as_posix()


def configure_key(profile: dict[str, Any], profile_path: Path) -> None:
    position = _ask_position()
    current = profile["keys"].get(position, {})
    current_id, current_options = _current_action(current)
    action_id = _ask_action(current_id)
    spec = actions.BY_ID.get(action_id)
    options: dict[str, Any] = {}
    if spec is not None:
        defaults = actions.default_options(spec)
        base = {**defaults, **current_options} if action_id == current_id else defaults
        options = {option.name: _ask_option(spec, option, base[option.name]) for option in spec.options}
    label = _prompt_value("Display label", current.get("label") or (spec.title if spec else None)) or ""
    image, source = _ask_image(current.get("image"))
    try:
        if spec is None:
            entry: dict[str, Any] = {"label": label, "image": image, "command": None}
        else:
            entry = actions.build_key_entry(action_id, options, label=label, image=image)
        normalized = actions.normalize_key(position, entry)
    except ValueError as error:
        print(error, file=sys.stderr)
        return
    if source is not None:
        normalized["image"] = _copy_icon(source, profile_path, position)
    profile["keys"][position] = normalized
    print(f"Updated key {position}.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Configure key images and actions for the M Box.")
    parser.add_argument("--config", type=Path, default=Path("config.json"))
    args = parser.parse_args(argv)
    profile_path = args.config.expanduser().resolve()

    try:
        profile = _read_profile(profile_path)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2

    print(f"Editing profile: {profile_path}")
    print("Commands are argv-style (for example: notify-send 'M Box' 'Key 1'); shell syntax is not evaluated.")
    while True:
        print(f"\nBrightness: {profile['brightness']}")
        if profile["keys"]:
            for position in sorted(profile["keys"]):
                print(f"  {position}  {_describe(profile['keys'][position])}")
        else:
            print("  No keys configured.")
        choice = input("[b]rightness [k]ey [r]emove [s]ave and exit [q]uit: ").strip().lower()
        if choice == "b":
            raw = input("Brightness 0..100: ").strip()
            try:
                value = int(raw)
            except ValueError:
                print("Enter an integer from 0 to 100.", file=sys.stderr)
                continue
            if not 0 <= value <= 100:
                print("Brightness must be from 0 to 100.", file=sys.stderr)
                continue
            profile["brightness"] = value
        elif choice == "k":
            try:
                configure_key(profile, profile_path)
            except EOFError:
                print("Input ended; profile was not saved.")
                return 0
        elif choice == "r":
            position = input("Key position to remove (row-column): ").strip()
            if profile["keys"].pop(position, None) is None:
                print(f"No profile entry for {position}.")
            else:
                print(f"Removed key {position} from profile.")
        elif choice == "s":
            _save_profile(profile_path, profile)
            print(f"Saved {profile_path}")
            return 0
        elif choice == "q":
            print("Exited without saving changes.")
            return 0
        else:
            print("Choose b, k, r, s or q.")


if __name__ == "__main__":
    raise SystemExit(main())
