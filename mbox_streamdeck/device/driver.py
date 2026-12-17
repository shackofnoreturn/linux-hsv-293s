"""Linux userspace driver for the M Box / HSV293SV3 Stream Deck-style controller."""

from __future__ import annotations

import argparse
import errno
import queue
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import platform
import select
import subprocess
import sys
import tempfile
from threading import Event, Lock, Thread
from pathlib import Path
from typing import Any, Callable

from mbox_streamdeck import actions
from mbox_streamdeck.device.capture_input import discover_device
from mbox_streamdeck.device.key_render import render_key, render_entry, render_side, to_device_jpeg
from mbox_streamdeck.runtime import effects
from mbox_streamdeck.runtime.deck_runtime import DeckRuntime, default_state_file
from mbox_streamdeck.runtime.deck_types import Frame, Outcome

VENDOR_ID = 0x6603
PRODUCT_ID = 0x1014
INPUT_REPORT_SIZE = 512
OUTPUT_REPORT_SIZE = 1024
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


def resolve_image_path(profile_path: Path, image: str) -> Path:
    path = Path(image).expanduser()
    return path if path.is_absolute() else profile_path.parent / path


def key_image_jpeg(profile_path: Path, entry: Mapping[str, Any], font_size: str, frame: Frame | None = None) -> bytes:
    if entry.get("image"):
        entry = {**entry, "image": str(resolve_image_path(profile_path, entry["image"]))}
    return to_device_jpeg(render_entry(entry, font_size, frame))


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
    normalized_keys = {position: actions.normalize_key(position, entry) for position, entry in keys.items()}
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


def render_side_widget(widget: str, now: datetime, font_size: str = "Medium") -> bytes:
    values = {"Memory": memory_usage, "CPU": cpu_status, "Audio": audio_status}
    value = values[widget]() if widget in values else now.strftime("%H:%M" if widget == "Clock" else "%d %b")
    return to_device_jpeg(render_side(value, font_size))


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


def request_profile_switch(profile_path: Path, target: str) -> None:
    request = profile_path.parent / "profile-switch-request"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=profile_path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        temporary.write(target)
    try:
        os.replace(temporary_path, request)
    finally:
        temporary_path.unlink(missing_ok=True)


def draw_key(
    fd: int,
    profile_path: Path,
    position: str,
    entry: Mapping[str, Any],
    font_size: str,
    frame: Frame | None = None,
) -> int:
    row, column = (int(value) for value in position.split("-", 1))
    image_data = key_image_jpeg(profile_path, entry, font_size, frame)
    return set_key_image(fd, image_data, image_id_for_position(row, column), wake=False)


def perform_effects(outcome: Outcome, profile_path: Path, probe_results: queue.Queue[dict[str, Any]]) -> None:
    for effect in outcome.effects:
        if effect.kind == "switch_profile":
            try:
                request_profile_switch(profile_path, str(effect.value))
            except OSError as error:
                print(f"Could not request profile switch for {outcome.position}: {error}", file=sys.stderr, flush=True)
            continue
        started = effects.execute(
            effect,
            cwd=profile_path.parent,
            on_result=lambda result, position=outcome.position: probe_results.put({**result, "position": position}),
        )
        if started is None and effect.kind != "probe":
            print(f"Could not perform {effect.kind} for {outcome.position}.", file=sys.stderr, flush=True)


def _has_face(entry: Mapping[str, Any], frame: Frame | None) -> bool:
    if frame is not None or entry.get("image") or entry.get("label"):
        return True
    return actions.action_for_key(entry) is not None


def apply_profile(fd: int, profile_path: Path, profile: dict[str, Any], *, initialize: bool, runtime: DeckRuntime) -> int:
    if initialize:
        initialize_deck(fd)
    else:
        _write_all(fd, _output_report(b"DIS"))
        _write_all(fd, _output_report(b"LIG", brightness=profile["brightness"]))

    report_count = 4 if initialize else 2
    if initialize and profile["brightness"] != 100:
        _write_all(fd, _output_report(b"LIG", brightness=profile["brightness"]))
        report_count += 1

    font_size = profile.get("font_size", "Medium")
    for position, entry in profile["keys"].items():
        frame = runtime.frame(position)
        if not _has_face(entry, frame):
            continue
        report_count += draw_key(fd, profile_path, position, entry, font_size, frame)
    return report_count


def update_profile(
    fd: int,
    profile_path: Path,
    previous: dict[str, Any],
    current: dict[str, Any],
    runtime: DeckRuntime,
) -> None:
    if previous["brightness"] != current["brightness"]:
        _write_all(fd, _output_report(b"LIG", brightness=current["brightness"]))
    font_size = current.get("font_size", "Medium")
    font_changed = previous.get("font_size", "Medium") != font_size
    for position in previous["keys"].keys() | current["keys"].keys():
        old = previous["keys"].get(position, {})
        new = current["keys"].get(position, {})
        if not font_changed and old == new:
            continue
        frame = runtime.frame(position)
        if _has_face(new, frame):
            draw_key(fd, profile_path, position, new, font_size, frame)
        elif _has_face(old, None):
            row, column = (int(value) for value in position.split("-"))
            _write_all(fd, build_clear_report(image_id_for_position(row, column)))
            _write_all(fd, _output_report(b"STP"))


def listen(
    fd: int,
    heartbeat: bool = False,
    on_key: Callable[[KeyEvent], None] | None = None,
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
                if on_key is not None:
                    with write_lock:
                        on_key(event)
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
            image_data = to_device_jpeg(render_key(args.image))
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
            runtime = DeckRuntime(default_state_file())
            runtime.set_keys(profile["keys"])
            report_count = apply_profile(
                fd, profile_path, profile, initialize=args.initialize, runtime=runtime
            )
            side_widgets = profile.get("side_widgets", ["Off"] * 3)
            last_widget_minute = datetime.now().strftime("%Y%m%d%H%M")
            update_side_widgets(fd, ["Off"] * 3, side_widgets, datetime.now(), font_size=profile.get("font_size", "Medium"))
            print(f"Applied profile ({report_count} output reports). Listening for keys.")

            probe_results: queue.Queue[dict[str, Any]] = queue.Queue()

            def apply_outcome(outcome: Outcome) -> None:
                if outcome.frame is not None:
                    draw_key(
                        fd, profile_path, outcome.position, profile["keys"][outcome.position],
                        profile.get("font_size", "Medium"), outcome.frame,
                    )
                perform_effects(outcome, profile_path, probe_results)

            def on_key(event: KeyEvent) -> None:
                if event.row is None or event.column is None:
                    return
                position = f"{event.row}-{event.column}"
                outcome = runtime.press(position) if event.pressed else runtime.release(position)
                if outcome is not None:
                    apply_outcome(outcome)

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
                        runtime.set_keys(updated["keys"])
                        update_profile(fd, profile_path, profile, updated, runtime)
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

            def on_tick() -> None:
                refresh_profile()
                for outcome in runtime.tick():
                    apply_outcome(outcome)
                while True:
                    try:
                        payload = probe_results.get_nowait()
                    except queue.Empty:
                        break
                    outcome = runtime.deliver(payload)
                    if outcome is not None:
                        apply_outcome(outcome)

            listen(fd, heartbeat=True, on_key=on_key, key_labels=key_labels, on_tick=on_tick)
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

