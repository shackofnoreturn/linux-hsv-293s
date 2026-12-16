"""Minimal HSV-293SV3 input driver for Linux hidraw."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import os
import platform
import select
import sys
from threading import Event, Thread
import time
from typing import Any

from capture_input import discover_device

VENDOR_ID = 0x6603
PRODUCT_ID = 0x1014
INPUT_REPORT_SIZE = 512
OUTPUT_REPORT_SIZE = 1024
ACK_PREFIX = b"ACK\x00\x00OK\x00\x00"
OUTPUT_PREFIX = b"\x00CRT\x00\x00"
HEARTBEAT_SECONDS = 8

KEY_ID_TO_POSITION = {
    0x0D: (1, 1),
    0x0A: (1, 2),
    0x07: (1, 3),
    0x04: (1, 4),
    0x01: (1, 5),
    0x0E: (2, 1),
    0x0B: (2, 2),
    0x08: (2, 3),
    0x05: (2, 4),
    0x02: (2, 5),
    0x0F: (3, 1),
    0x0C: (3, 2),
    0x09: (3, 3),
    0x06: (3, 4),
    0x03: (3, 5),
}


@dataclass(frozen=True)
class KeyEvent:
    key_id: int
    row: int | None
    column: int | None
    pressed: bool


def parse_input_report(report: bytes) -> list[KeyEvent]:
    """Decode ACK reports; tolerate multiple records in one hidraw read."""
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
        payload = OUTPUT_PREFIX + command + b"\x00\x00" + bytes([brightness])
    return payload.ljust(OUTPUT_REPORT_SIZE + 1, b"\x00")


def _write_all(fd: int, report: bytes) -> None:
    written = os.write(fd, report)
    if written != len(report):
        raise OSError(f"Short HID write: sent {written} of {len(report)} bytes")


def initialize_deck(fd: int) -> list[str]:
    """Run the captured 293V3 startup; this clears all key images."""
    commands = [
        ("DIS", _output_report(b"DIS")),
        ("LIG 100", _output_report(b"LIG", brightness=100)),
        ("CLE all", _output_report(b"CLE\x00\x00\x00\xff")),
        ("STP", _output_report(b"STP")),
    ]
    for _, report in commands:
        _write_all(fd, report)
    return [name for name, _ in commands]


def listen(fd: int, heartbeat: bool = False) -> None:
    stop = Event()
    heartbeat_thread = None
    if heartbeat:
        def send_heartbeat() -> None:
            while not stop.wait(HEARTBEAT_SECONDS):
                try:
                    _write_all(fd, _output_report(b"CONNECT"))
                    print(
                        f"{datetime.now(timezone.utc).isoformat()} CONNECT heartbeat",
                        flush=True,
                    )
                except OSError as error:
                    print(f"Heartbeat failed: {error}", file=sys.stderr, flush=True)
                    return

        heartbeat_thread = Thread(
            target=send_heartbeat, name="hid-connect-heartbeat", daemon=True
        )
        heartbeat_thread.start()

    try:
        while True:
            ready, _, _ = select.select([fd], [], [], 0.25)
            if not ready:
                continue
            data = os.read(fd, 4096)
            for event in parse_input_report(data):
                key_name = (
                    f"row {event.row}, column {event.column}"
                    if event.row is not None
                    else "unmapped control"
                )
                state = "down" if event.pressed else "up"
                print(
                    f"{datetime.now(timezone.utc).isoformat()} "
                    f"{key_name} key=0x{event.key_id:02x} {state}",
                    flush=True,
                )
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
        description="Listen for HSV-293SV3 key events on Linux."
    )
    parser.add_argument(
        "command", nargs="?", choices=("listen",), default="listen"
    )
    parser.add_argument("--device", help="Override the discovered /dev/hidraw path.")
    parser.add_argument(
        "--initialize",
        action="store_true",
        help="Send DIS/LIG/CLE-all/STP first; this erases all button images.",
    )
    args = parser.parse_args(argv)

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
    if args.initialize:
        print("Initialization clears every key image on the device.")

    flags = os.O_RDWR if args.initialize else os.O_RDONLY
    try:
        fd = os.open(path, flags | os.O_NONBLOCK)
    except PermissionError:
        print(f"Permission denied opening {path}; install a udev rule or run with sudo.", file=sys.stderr)
        return 1
    try:
        if args.initialize:
            commands = initialize_deck(fd)
            print(f"Sent startup commands: {', '.join(commands)}")
            listen(fd, heartbeat=True)
        else:
            print("Listening without sending commands; use --initialize only if screen clearing is acceptable.")
            listen(fd)
    except OSError as error:
        print(f"HID I/O failed: {error}", file=sys.stderr)
        return 1
    finally:
        os.close(fd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

