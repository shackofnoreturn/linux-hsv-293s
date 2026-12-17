"""Linux userspace driver for the M Box / HSV293SV3 Stream Deck-style controller."""

from __future__ import annotations

import argparse
import errno
from dataclasses import dataclass
from datetime import datetime, timezone
from io import BytesIO
import json
import os
import platform
import select
import shlex
import subprocess
import sys
import tempfile
from threading import Event, Lock, Thread
import time
from pathlib import Path
from typing import Any, Callable

import features
from capture_input import discover_device

VENDOR_ID = 0x6603
PRODUCT_ID = 0x1014
INPUT_REPORT_SIZE = 512
OUTPUT_REPORT_SIZE = 1024
KEY_IMAGE_WIDTH = 112
KEY_IMAGE_HEIGHT = 112
ACK_PREFIX = b"ACK\x00\x00OK\x00\x00"
OUTPUT_PREFIX = b"\x00CRT\x00\x00"
HEARTBEAT_SECONDS = 8

KEY_ID_TO_POSITION = {
    0x0D: (1, 1), 0x0A: (1, 2), 0x07: (1, 3), 0x04: (1, 4), 0x01: (1, 5),
    0x0E: (2, 1), 0x0B: (2, 2), 0x08: (2, 3), 0x05: (2, 4), 0x02: (2, 5),
    0x0F: (3, 1), 0x0C: (3, 2), 0x09: (3, 3), 0x06: (3, 4), 0x03: (3, 5),
}
POSITION_TO_IMAGE_ID = {position: key_id for key_id, position in KEY_ID_TO_POSITION.items()}


@dataclass(frozen=True)
class KeyEvent:
    key_id: int
    row: int | None
    column: int | None
    pressed: bool


def parse_input_report(report: bytes) -> list[KeyEvent]:
    """Decode one or more ACK key reports from a hidraw read."""
    events = []
    offset = 0
    while True:
        marker = report.find(ACK_PREFIX, offset)
        if marker < 0:
            break
        key_offset = marker + len(ACK_PREFIX)
        state_offset = key_offset + 1
        if state_offset >= len(report):
            break
        key_id = report[key_offset]
        state = report[state_offset]
        if state in (0x00, 0x01):
            row, column = KEY_ID_TO_POSITION.get(key_id, (None, None))
            events.append(KeyEvent(key_id, row, column, state == 0x01))
        offset = state_offset + 1
    return events


def _output_report(command: bytes, *, brightness: int | None = None) -> bytes:
    if brightness is None:
        payload = OUTPUT_PREFIX + command
    else:
        if not 0 <= brightness <= 100:
            raise ValueError("brightness must be from 0 to 100")
        payload = OUTPUT_PREFIX + command + b"\x00\x00" + bytes([brightness])
    return payload.ljust(OUTPUT_REPORT_SIZE + 1, b"\x00")


def _write_all(fd: int, report: bytes) -> None:
    written = os.write(fd, report)
    if written != len(report):
        raise OSError(f"Short HID write: sent {written} of {len(report)} bytes")


def initialize_deck(fd: int) -> list[str]:
    """Initialize the verified 293V3-family profile; clears all key images."""
    commands = [
        ("DIS", _output_report(b"DIS")),
        ("LIG 100", _output_report(b"LIG", brightness=100)),
        ("CLE all", build_clear_report(0xFF)),
        ("STP", _output_report(b"STP")),
    ]
    for _, report in commands:
        _write_all(fd, report)
    return [name for name, _ in commands]


def image_id_for_position(row: int, column: int) -> int:
    try:
        return POSITION_TO_IMAGE_ID[(row, column)]
    except KeyError as error:
        raise ValueError("row must be 1..3 and column must be 1..5") from error


def encode_key_image(image_path: Path | None, label: str = "", font_size: str = "Medium") -> bytes:
    """Crop/fit an image to the 293V3 reference geometry and encode JPEG."""
    try:
        from PIL import Image, ImageDraw, ImageOps
    except ImportError as error:
        raise RuntimeError(
            "Image support requires Pillow. Install project dependencies with: "
            "python -m pip install -r requirements.txt"
        ) from error

    if image_path is None:
        image = Image.new("RGB", (KEY_IMAGE_WIDTH, KEY_IMAGE_HEIGHT), "#16232b")
    else:
        with Image.open(image_path) as source:
            image = ImageOps.fit(source.convert("RGB"), (KEY_IMAGE_WIDTH, KEY_IMAGE_HEIGHT), method=Image.Resampling.LANCZOS)
    if label and label.strip():
        draw = ImageDraw.Draw(image)
        size = {"Small": 12, "Medium": 17, "Big": 22}[font_size]
        text = " ".join(label.split())
        font = fitted_font(draw, text, size, KEY_IMAGE_WIDTH - 8, 24)
        while text and draw.textbbox((0, 0), text, font=font)[2] > KEY_IMAGE_WIDTH - 8:
            text = text[:-1]
        draw.rectangle((0, 84, KEY_IMAGE_WIDTH, KEY_IMAGE_HEIGHT), fill="#101619")
        draw.text((56, 98), text, font=font, fill="white", anchor="mm")
    image = image.transpose(Image.Transpose.ROTATE_90)
    output = BytesIO()
    image.save(output, format="JPEG", quality=90, optimize=True)
    encoded = output.getvalue()
    if not encoded:
        raise ValueError("Image conversion produced an empty JPEG")
    return encoded


def build_bat_report(image_data: bytes, image_id: int) -> bytes:
    if not 1 <= image_id <= 18:
        raise ValueError("image ID must be 1..18")
    if not image_data or len(image_data) > 0xFFFF:
        raise ValueError("encoded JPEG must contain 1..65535 bytes")
    length = len(image_data).to_bytes(2, "big")
    return _output_report(b"BAT\x00\x00" + length + bytes([image_id]))


def build_image_reports(image_data: bytes, image_id: int) -> list[bytes]:
    reports = [build_bat_report(image_data, image_id)]
    for offset in range(0, len(image_data), OUTPUT_REPORT_SIZE):
        chunk = image_data[offset:offset + OUTPUT_REPORT_SIZE]
        reports.append(b"\x00" + chunk.ljust(OUTPUT_REPORT_SIZE, b"\x00"))
    reports.append(_output_report(b"STP"))
    return reports


def build_clear_report(image_id: int) -> bytes:
    if image_id not in range(1, 19) and image_id != 0xFF:
        raise ValueError("clear ID must be 1..18 or 255 for all keys")
    return _output_report(b"CLE\x00\x00\x00" + bytes([image_id]))


def set_key_image(fd: int, image_data: bytes, image_id: int, *, wake: bool = True) -> int:
    if wake:
        _write_all(fd, _output_report(b"DIS"))
        _write_all(fd, _output_report(b"LIG", brightness=100))
    reports = build_image_reports(image_data, image_id)
    for report in reports:
        _write_all(fd, report)
    return len(reports) + (2 if wake else 0)


def load_profile(path: Path) -> dict[str, Any]:
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read profile {path}: {error}") from error
    if not isinstance(profile, dict) or profile.get("version") != 1:
        raise ValueError("profile must be a JSON object with version 1")
    brightness = profile.get("brightness", 100)
    if not isinstance(brightness, int) or isinstance(brightness, bool) or not 0 <= brightness <= 100:
        raise ValueError("profile brightness must be an integer from 0 to 100")
    keys = profile.get("keys", {})
    if not isinstance(keys, dict):
        raise ValueError("profile keys must be an object")
    normalized_keys = {}
    for position, entry in keys.items():
        try:
            row_text, column_text = position.split("-", 1)
            row, column = int(row_text), int(column_text)
            image_id_for_position(row, column)
            if position != f"{row}-{column}":
                raise ValueError("position must use canonical row-column format")
        except (ValueError, AttributeError) as error:
            raise ValueError(f"invalid key position {position!r}; expected row-column 1-1..3-5") from error
        if not isinstance(entry, dict):
            raise ValueError(f"key profile {position} must be an object")
        image = entry.get("image")
        command = entry.get("command")
        actions = entry.get("actions")
        label = entry.get("label", "")
        switch_profile = entry.get("switch_profile")
        feature = entry.get("feature")
        if image is not None and not isinstance(image, str):
            raise ValueError(f"key image for {position} must be a path string")
        if not isinstance(label, str):
            raise ValueError(f"key label for {position} must be a string")
        if switch_profile is not None and (not isinstance(switch_profile, str) or not switch_profile or not all(character.isalnum() or character in " -_" for character in switch_profile)):
            raise ValueError(f"invalid profile target for {position}")
        if switch_profile and command:
            raise ValueError(f"key {position} cannot have both a command and profile target")
        if feature is not None and (feature not in ("dice", "coin") or command or actions or switch_profile):
            raise ValueError(f"invalid or conflicting feature action for {position}")
        if actions is not None:
            if not isinstance(actions, list) or not actions or any(not isinstance(action, str) or not action.strip() for action in actions):
                raise ValueError(f"key actions for {position} must be a non-empty list of strings")
            try:
                for action in actions:
                    if not shlex.split(action):
                        raise ValueError("empty action")
            except ValueError as error:
                raise ValueError(f"invalid action sequence for {position}: {error}") from error
            if command or switch_profile:
                raise ValueError(f"key {position} cannot combine actions with another action")
        if command is not None:
            if not isinstance(command, str):
                raise ValueError(f"key command for {position} must be a string")
            try:
                shlex.split(command)
            except ValueError as error:
                raise ValueError(f"invalid command for {position}: {error}") from error
        normalized_keys[position] = {"label": label, "image": image, "command": command}
        if actions is not None:
            normalized_keys[position]["actions"] = actions
        if switch_profile:
            normalized_keys[position]["switch_profile"] = switch_profile
        if feature:
            normalized_keys[position]["feature"] = feature
    widgets = profile.get("side_widgets", ["Off", "Off", "Off"])
    if not isinstance(widgets, list) or len(widgets) != 3 or any(widget not in ("Off", "Clock", "Date", "Memory", "CPU", "Audio") for widget in widgets):
        raise ValueError("side_widgets must contain three valid widget selections")
    font_size = profile.get("font_size", "Medium")
    if font_size not in ("Small", "Medium", "Big"):
        raise ValueError("font_size must be Small, Medium or Big")
    return {"version": 1, "brightness": brightness, "keys": normalized_keys, "side_widgets": widgets, "font_size": font_size}


def memory_usage() -> str:
    try:
        values = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            name, _, value = line.partition(":")
            if name in ("MemTotal", "MemAvailable"):
                values[name] = int(value.split()[0])
        total, available = values["MemTotal"], values["MemAvailable"]
        if total <= 0 or not 0 <= available <= total:
            raise ValueError("Invalid memory values")
        return f"RAM {round((total - available) * 100 / total)}%"
    except (OSError, KeyError, ValueError, IndexError):
        return "RAM --"


def cpu_status() -> str:
    try:
        load = os.getloadavg()[0]
        return f"CPU {load:.2f}"
    except (AttributeError, OSError):
        return "CPU --"


def audio_status() -> str:
    mute = "?"
    playback = "--"
    try:
        result = subprocess.run(
            ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
            capture_output=True, text=True, timeout=1, check=True,
        ).stdout
        mute = "M" if "MUTED" in result.upper() else "A"
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        result = subprocess.run(
            ["playerctl", "status"],
            capture_output=True, text=True, timeout=1, check=True,
        ).stdout.strip().lower()
        playback = {"playing": "P", "paused": "p"}.get(result, "-")
    except (OSError, subprocess.SubprocessError):
        pass
    return f"{mute} {playback}"


def fitted_font(draw, text: str, size: int, width: int, height: int):
    from PIL import ImageFont
    for candidate in range(size, 7, -1):
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", candidate)
        except OSError:
            try:
                font = ImageFont.load_default(size=candidate)
            except TypeError:
                return ImageFont.load_default()
        bounds = draw.textbbox((0, 0), text, font=font)
        if bounds[2] - bounds[0] <= width and bounds[3] - bounds[1] <= height:
            return font
    return font


def render_side_widget(widget: str, now: datetime, font_size: str = "Medium") -> bytes:
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (80, 80), "#16232b")
    draw = ImageDraw.Draw(image)
    values = {"Memory": memory_usage, "CPU": cpu_status, "Audio": audio_status}
    if widget in values:
        value = values[widget]()
    else:
        value = now.strftime("%H:%M" if widget == "Clock" else "%d %b")
    font = fitted_font(draw, value, {"Small": 16, "Medium": 24, "Big": 32}[font_size], 74, 64)
    draw.text((40, 40), value, font=font, fill="white", anchor="mm")
    image = image.transpose(Image.Transpose.ROTATE_90)
    output = BytesIO()
    image.save(output, format="JPEG", quality=90)
    return output.getvalue()


def render_feature_result(label: str, value: str, font_size: str = "Medium") -> bytes:
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (KEY_IMAGE_WIDTH, KEY_IMAGE_HEIGHT), "#16232b")
    draw = ImageDraw.Draw(image)
    font = fitted_font(draw, value.upper(), {"Small": 23, "Medium": 32, "Big": 42}[font_size], 106, 50)
    small_font = fitted_font(draw, label, {"Small": 14, "Medium": 18, "Big": 22}[font_size], 106, 25)
    draw.text((56, 32), label, font=small_font, fill="#a8d8d1", anchor="mm")
    draw.text((56, 68), value.upper(), font=font, fill="white", anchor="mm")
    output = BytesIO()
    image.transpose(Image.Transpose.ROTATE_90).save(output, format="JPEG", quality=90)
    return output.getvalue()


def perform_feature_action(fd: int, row: int, column: int, feature: str, font_size: str = "Medium") -> None:
    result = features.random_result(feature)
    image = render_feature_result("DICE" if feature == "dice" else "COIN", result, font_size)
    set_key_image(fd, image, image_id_for_position(row, column), wake=False)


def update_side_widgets(fd: int, previous: list[str], current: list[str], now: datetime, refresh: bool = False, font_size: str = "Medium") -> None:
    for index, widget in enumerate(current):
        if not refresh and widget == previous[index]:
            continue
        image_id = 16 + index
        if widget != "Off":
            set_key_image(fd, render_side_widget(widget, now, font_size), image_id, wake=False)
        elif previous[index] != "Off":
            _write_all(fd, build_clear_report(image_id))
            _write_all(fd, _output_report(b"STP"))


def _launch_profile_action(profile_path: Path, position: str, entry: dict[str, Any]) -> None:
    target = entry.get("switch_profile")
    if target:
        request = profile_path.parent / "profile-switch-request"
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=profile_path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(target)
        try:
            os.replace(temporary_path, request)
        finally:
            temporary_path.unlink(missing_ok=True)
        return
    command = entry.get("command")
    actions = entry.get("actions")
    if actions:
        for action in actions:
            arguments = shlex.split(action)
            if arguments:
                subprocess.Popen(arguments, cwd=profile_path.parent)
        print(f"Launched configured action sequence for {position}.", flush=True)
        return
    if not command:
        return
    arguments = shlex.split(command)
    if not arguments:
        return
    subprocess.Popen(arguments, cwd=profile_path.parent)
    print(f"Launched configured action for {position}.", flush=True)


def apply_profile(fd: int, profile_path: Path, profile: dict[str, Any], *, initialize: bool) -> int:
    if initialize:
        initialize_deck(fd)
    else:
        _write_all(fd, _output_report(b"DIS"))
        _write_all(fd, _output_report(b"LIG", brightness=profile["brightness"]))

    report_count = 4 if initialize else 2
    if initialize and profile["brightness"] != 100:
        _write_all(fd, _output_report(b"LIG", brightness=profile["brightness"]))
        report_count += 1

    for position, entry in profile["keys"].items():
        if not entry["image"] and not entry["label"]:
            continue
        row, column = (int(value) for value in position.split("-", 1))
        image_path = Path(entry["image"]).expanduser() if entry["image"] else None
        if image_path is not None and not image_path.is_absolute():
            image_path = profile_path.parent / image_path
        image_data = encode_key_image(image_path, entry["label"], profile.get("font_size", "Medium"))
        report_count += set_key_image(
            fd, image_data, image_id_for_position(row, column), wake=False
        )
    return report_count


def update_profile(fd: int, profile_path: Path, previous: dict[str, Any], current: dict[str, Any]) -> None:
    if previous["brightness"] != current["brightness"]:
        _write_all(fd, _output_report(b"LIG", brightness=current["brightness"]))
    for position in previous["keys"].keys() | current["keys"].keys():
        old_image = previous["keys"].get(position, {}).get("image")
        image = current["keys"].get(position, {}).get("image")
        old_feature = previous["keys"].get(position, {}).get("feature")
        feature = current["keys"].get(position, {}).get("feature")
        old_label = previous["keys"].get(position, {}).get("label", "")
        label = current["keys"].get(position, {}).get("label", "")
        if image == old_image and old_feature == feature and old_label == label and previous.get("font_size", "Medium") == current.get("font_size", "Medium"):
            continue
        row, column = (int(value) for value in position.split("-"))
        image_id = image_id_for_position(row, column)
        if image or label:
            image_path = Path(image).expanduser() if image else None
            if image_path is not None and not image_path.is_absolute():
                image_path = profile_path.parent / image_path
            set_key_image(fd, encode_key_image(image_path, label, current.get("font_size", "Medium")), image_id, wake=False)
        elif old_image or old_feature or old_label:
            _write_all(fd, build_clear_report(image_id))
            _write_all(fd, _output_report(b"STP"))


def listen(
    fd: int,
    heartbeat: bool = False,
    on_press: Callable[[KeyEvent], None] | None = None,
    key_labels: dict[str, str] | None = None,
    on_tick: Callable[[], None] | None = None,
) -> None:
    stop = Event()
    write_lock = Lock()
    heartbeat_error = []
    heartbeat_thread = None
    if heartbeat:
        def send_heartbeat() -> None:
            while not stop.wait(HEARTBEAT_SECONDS):
                try:
                    with write_lock:
                        _write_all(fd, _output_report(b"CONNECT"))
                    print(
                        f"{datetime.now(timezone.utc).isoformat()} CONNECT heartbeat",
                        flush=True,
                    )
                except OSError as error:
                    print(f"Heartbeat failed: {error}", file=sys.stderr, flush=True)
                    heartbeat_error.append(error)
                    return

        heartbeat_thread = Thread(
            target=send_heartbeat, name="hid-connect-heartbeat", daemon=True
        )
        heartbeat_thread.start()

    try:
        while True:
            ready, _, _ = select.select([fd], [], [], 0.25)
            if heartbeat_error:
                error = heartbeat_error[0]
                if error.errno in (errno.ENODEV, errno.EIO, errno.ENXIO):
                    raise OSError("Device disconnected") from error
                raise error
            if on_tick is not None:
                with write_lock:
                    on_tick()
            if not ready:
                continue
            try:
                data = os.read(fd, 4096)
            except OSError as error:
                if error.errno in (errno.ENODEV, errno.EIO, errno.ENXIO):
                    raise OSError("Device disconnected") from error
                raise
            if not data:
                raise OSError("Device disconnected")
            for event in parse_input_report(data):
                key_name = (
                    f"row {event.row}, column {event.column}"
                    if event.row is not None
                    else "unmapped control"
                )
                if key_labels and event.row is not None and event.column is not None:
                    label = key_labels.get(f"{event.row}-{event.column}")
                    if label:
                        key_name = f"{key_name} ({label})"
                state = "down" if event.pressed else "up"
                print(
                    f"{datetime.now(timezone.utc).isoformat()} "
                    f"{key_name} key=0x{event.key_id:02x} {state}",
                    flush=True,
                )
                if event.pressed and on_press is not None:
                    with write_lock:
                        on_press(event)
    except KeyboardInterrupt:
        print("Stopping listener.", flush=True)
    finally:
        stop.set()
        if heartbeat_thread is not None:
            heartbeat_thread.join(timeout=HEARTBEAT_SECONDS + 1)


def _find_vendor_interface(device: dict[str, Any]) -> dict[str, Any] | None:
    return next(
        (
            interface
            for interface in device["interfaces"]
            if interface["number"] == "00"
            and interface["class"] == "03"
            and interface["subclass"] == "00"
            and interface["protocol"] == "00"
            and interface["hidraw"]
        ),
        None,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Control HSV-293SV3 key input and LCDs on Linux."
    )
    subparsers = parser.add_subparsers(dest="command")
    listen_parser = subparsers.add_parser("listen", help="Listen for key down/up events.")
    listen_parser.add_argument("--device", help="Override the discovered /dev/hidraw path.")
    listen_parser.add_argument(
        "--initialize",
        action="store_true",
        help="Send DIS/LIG/CLE-all/STP first; this erases all button images.",
    )
    brightness_parser = subparsers.add_parser("brightness", help="Set the LCD backlight level.")
    brightness_parser.add_argument("level", type=int, help="Brightness from 0 to 100.")
    brightness_parser.add_argument("--device", help="Override the discovered /dev/hidraw path.")
    image_parser = subparsers.add_parser("set-image", help="Upload one LCD key image (experimental).")
    image_parser.add_argument("row", type=int, choices=range(1, 4))
    image_parser.add_argument("column", type=int, choices=range(1, 6))
    image_parser.add_argument("image", type=Path)
    image_parser.add_argument("--device", help="Override the discovered /dev/hidraw path.")
    clear_parser = subparsers.add_parser("clear-key", help="Clear one LCD key.")
    clear_parser.add_argument("row", type=int, choices=range(1, 4))
    clear_parser.add_argument("column", type=int, choices=range(1, 6))
    clear_parser.add_argument("--device", help="Override the discovered /dev/hidraw path.")
    clear_all_parser = subparsers.add_parser("clear-all", help="Clear all 15 LCD keys.")
    clear_all_parser.add_argument("--device", help="Override the discovered /dev/hidraw path.")
    run_parser = subparsers.add_parser("run", help="Apply a saved key profile and listen for actions.")
    run_parser.add_argument("profile", type=Path, nargs="?", default=Path("config.json"))
    run_parser.add_argument("--initialize", action="store_true", help="Clear all images before applying this profile.")
    run_parser.add_argument("--device", help="Override the discovered /dev/hidraw path.")
    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args(["listen"])

    if platform.system() != "Linux":
        print("This driver requires Linux sysfs and hidraw.", file=sys.stderr)
        return 2

    device = discover_device(VENDOR_ID, PRODUCT_ID)
    if device is None:
        print(f"USB device {VENDOR_ID:04x}:{PRODUCT_ID:04x} was not found.", file=sys.stderr)
        return 1
    interface = _find_vendor_interface(device)
    if interface is None:
        print("Vendor HID interface 00 was not found.", file=sys.stderr)
        return 1
    path = args.device or interface["hidraw"][0]["path"]

    print(
        f"Found {device['product']} {device['vendor_id']}:{device['product_id']} "
        f"serial={device['serial'] or '-'} on {path}"
    )
    if args.command == "brightness" and not 0 <= args.level <= 100:
        parser.error("brightness must be between 0 and 100")
    profile = None
    profile_path = None
    if args.command == "run":
        profile_path = args.profile.expanduser().resolve()
        try:
            last_modified = profile_path.stat().st_mtime_ns
            profile = load_profile(profile_path)
        except (OSError, ValueError) as error:
            print(error, file=sys.stderr)
            return 2

    write_operation = args.command in {"brightness", "set-image", "clear-key", "clear-all", "run"}
    if args.command == "listen" and args.initialize:
        print("Initialization clears every key image on the device.")
    if args.command == "clear-all":
        print("This will clear all fifteen button images.")
    if args.command == "run" and args.initialize:
        print("Profile initialization clears every key image on the device.")

    flags = os.O_RDWR if (write_operation or (args.command == "listen" and args.initialize)) else os.O_RDONLY
    try:
        fd = os.open(path, flags | os.O_NONBLOCK)
    except PermissionError:
        print(f"Permission denied opening {path}; install a udev rule or run with sudo.", file=sys.stderr)
        return 1
    except FileNotFoundError:
        print("Device disconnected before it could be opened.", file=sys.stderr)
        return 1
    try:
        if args.command == "listen" and args.initialize:
            commands = initialize_deck(fd)
            print(f"Sent startup commands: {', '.join(commands)}")
            listen(fd, heartbeat=True)
        elif args.command == "listen":
            print("Listening without sending commands; use --initialize only if screen clearing is acceptable.")
            listen(fd)
        elif args.command == "brightness":
            _write_all(fd, _output_report(b"LIG", brightness=args.level))
            print(f"Set brightness to {args.level}.")
        elif args.command == "set-image":
            image_id = image_id_for_position(args.row, args.column)
            image_data = encode_key_image(args.image)
            report_count = set_key_image(fd, image_data, image_id)
            print(
                f"Uploaded {len(image_data)} JPEG bytes to row {args.row}, "
                f"column {args.column} (image ID {image_id}; {report_count} reports)."
            )
        elif args.command == "clear-key":
            image_id = image_id_for_position(args.row, args.column)
            _write_all(fd, build_clear_report(image_id))
            _write_all(fd, _output_report(b"STP"))
            print(f"Cleared row {args.row}, column {args.column} (image ID {image_id}).")
        elif args.command == "clear-all":
            _write_all(fd, build_clear_report(0xFF))
            _write_all(fd, _output_report(b"STP"))
            print("Cleared all fifteen button images.")
        elif args.command == "run":
            report_count = apply_profile(
                fd, profile_path, profile, initialize=args.initialize
            )
            side_widgets = profile.get("side_widgets", ["Off"] * 3)
            last_widget_minute = datetime.now().strftime("%Y%m%d%H%M")
            update_side_widgets(fd, ["Off"] * 3, side_widgets, datetime.now(), font_size=profile.get("font_size", "Medium"))
            print(f"Applied profile ({report_count} output reports). Listening for keys.")

            def on_press(event: KeyEvent) -> None:
                if event.row is None or event.column is None:
                    return
                position = f"{event.row}-{event.column}"
                entry = profile["keys"].get(position, {})
                try:
                    feature = entry.get("feature")
                    if feature:
                        perform_feature_action(fd, event.row, event.column, feature, profile.get("font_size", "Medium"))
                    else:
                        _launch_profile_action(profile_path, position, entry)
                except OSError as error:
                    print(f"Could not launch action for {position}: {error}", file=sys.stderr)

            key_labels = {
                position: entry["label"]
                for position, entry in profile["keys"].items()
                if entry["label"]
            }
            def refresh_profile() -> None:
                nonlocal last_modified, last_widget_minute
                try:
                    modified = profile_path.stat().st_mtime_ns
                    now = datetime.now()
                    if modified != last_modified:
                        updated = load_profile(profile_path)
                        update_profile(fd, profile_path, profile, updated)
                        update_side_widgets(fd, profile.get("side_widgets", ["Off"] * 3), updated["side_widgets"], now,
                                            refresh=profile.get("font_size", "Medium") != updated["font_size"], font_size=updated["font_size"])
                        profile.clear()
                        profile.update(updated)
                        key_labels.clear()
                        key_labels.update({position: entry["label"] for position, entry in profile["keys"].items() if entry["label"]})
                        last_modified = modified
                    minute = now.strftime("%Y%m%d%H%M")
                    if minute != last_widget_minute:
                        widgets = profile.get("side_widgets", ["Off"] * 3)
                        update_side_widgets(fd, widgets, widgets, now, refresh=True, font_size=profile.get("font_size", "Medium"))
                        last_widget_minute = minute
                except (OSError, RuntimeError, ValueError) as error:
                    if isinstance(error, OSError) and error.errno in (errno.ENODEV, errno.EIO, errno.ENXIO):
                        raise OSError("Device disconnected") from error
                    print(f"Could not apply profile update: {error}", file=sys.stderr, flush=True)
                    last_modified = profile_path.stat().st_mtime_ns if profile_path.exists() else 0

            listen(fd, heartbeat=True, on_press=on_press, key_labels=key_labels, on_tick=refresh_profile)
        else:
            parser.error(f"unsupported command: {args.command}")
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Driver operation failed: {error}", file=sys.stderr)
        return 1
    finally:
        os.close(fd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

