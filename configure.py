"""Guided editor for a portable M Box key profile."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
from typing import Any

from driver import image_id_for_position, load_profile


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


def configure_key(profile: dict[str, Any], profile_path: Path) -> None:
    position = input("Key position row-column (1-1 through 3-5): ").strip()
    try:
        row_text, column_text = position.split("-", 1)
        row, column = int(row_text), int(column_text)
        image_id_for_position(row, column)
        if position != f"{row}-{column}":
            raise ValueError("position must use canonical row-column format")
    except (ValueError, AttributeError) as error:
        print("Position must be row-column, for example 1-1.", file=sys.stderr)
        return

    current = profile["keys"].get(position, {})
    label = _prompt_value("Display label", current.get("label"))
    image_input = input(
        f"Icon image path [{current.get('image') or ''}] (Enter keeps, - clears): "
    ).strip()
    image = current.get("image") if not image_input else None if image_input == "-" else image_input
    command = _prompt_value("Command to run on key-down", current.get("command"))

    if image_input and image_input != "-":
        source = Path(image_input).expanduser().resolve()
        if not source.is_file():
            print(f"Image file not found: {source}", file=sys.stderr)
            return
        image_dir = profile_path.parent / "icons"
        image_dir.mkdir(parents=True, exist_ok=True)
        destination = image_dir / f"key-{row}-{column}{source.suffix.lower()}"
        shutil.copy2(source, destination)
        image = destination.relative_to(profile_path.parent).as_posix()

    profile["keys"][position] = {
        "label": label or "",
        "image": image,
        "command": command,
    }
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
        print(f"Configured keys: {', '.join(sorted(profile['keys'])) or 'none'}")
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

