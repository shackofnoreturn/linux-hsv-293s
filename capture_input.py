"""Capture labeled HID input reports; device writes are explicit opt-in only."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import select
import sys
from threading import Event, Thread
import time
from typing import Any

OUTPUT_REPORT_SIZE = 1024
KEY_MODE_COMMAND = b"\x00CRT\x00\x00MOD\x00\x00\x31"
HSV293S_WAKE_COMMAND = b"\x00CRT\x00\x00DIS"
HSV293S_CLEAR_ALL_COMMAND = b"\x00CRT\x00\x00CLE\x00\x00\x00\xff"
MIRABOX_LIG_100_COMMAND = b"\x00CRT\x00\x00LIG\x00\x00\x64"
MIRABOX_STP_COMMAND = b"\x00CRT\x00\x00STP"
MIRABOX_CONNECT_COMMAND = b"\x00CRT\x00\x00CONNECT"
MIRABOX_HEARTBEAT_SECONDS = 8


def _read_text(path: Path) -> str | None:
    try:
        value = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    return value or None


def discover_device(
    vendor_id: int = 0x6603,
    product_id: int = 0x1014,
    sysfs_root: Path = Path("/sys"),
    dev_root: Path = Path("/dev"),
) -> dict[str, Any] | None:
    usb_root = sysfs_root / "bus/usb/devices"
    hidraw_root = sysfs_root / "class/hidraw"

    try:
        usb_entries = list(usb_root.iterdir())
    except OSError:
        return None

    for usb_entry in usb_entries:
        if ":" in usb_entry.name:
            continue
        if _read_text(usb_entry / "idVendor") != f"{vendor_id:04x}":
            continue
        if _read_text(usb_entry / "idProduct") != f"{product_id:04x}":
            continue

        try:
            usb_path = usb_entry.resolve(strict=True)
        except OSError:
            continue

        device = {
            "bus_path": usb_entry.name,
            "vendor_id": f"{vendor_id:04x}",
            "product_id": f"{product_id:04x}",
            "release": _read_text(usb_path / "bcdDevice"),
            "manufacturer": _read_text(usb_path / "manufacturer"),
            "product": _read_text(usb_path / "product"),
            "serial": _read_text(usb_path / "serial"),
            "sysfs_path": str(usb_path),
            "interfaces": [],
        }

        try:
            interface_entries = list(usb_root.iterdir())
            hidraw_entries = list(hidraw_root.iterdir())
        except OSError:
            interface_entries = []
            hidraw_entries = []

        for interface_entry in interface_entries:
            if not interface_entry.name.startswith(f"{usb_entry.name}:"):
                continue
            try:
                interface_path = interface_entry.resolve(strict=True)
            except OSError:
                continue
            if interface_path.parent != usb_path:
                continue

            interface = {
                "number": _read_text(interface_path / "bInterfaceNumber"),
                "class": _read_text(interface_path / "bInterfaceClass"),
                "subclass": _read_text(interface_path / "bInterfaceSubClass"),
                "protocol": _read_text(interface_path / "bInterfaceProtocol"),
                "sysfs_path": str(interface_path),
                "hidraw": [],
            }
            descriptors = list(interface_path.rglob("report_descriptor"))
            if descriptors:
                try:
                    descriptor = descriptors[0].read_bytes()
                except OSError:
                    pass
                else:
                    interface["report_descriptor"] = {
                        "length": len(descriptor),
                        "hex": descriptor.hex(),
                    }

            for hidraw_entry in hidraw_entries:
                try:
                    hidraw_path = (hidraw_entry / "device").resolve(strict=True)
                except OSError:
                    continue
                if interface_path not in hidraw_path.parents:
                    continue
                interface["hidraw"].append(
                    {
                        "name": hidraw_entry.name,
                        "path": str(dev_root / hidraw_entry.name),
                    }
                )

            device["interfaces"].append(interface)

        device["interfaces"].sort(
            key=lambda item: item["number"] if item["number"] is not None else ""
        )
        return device

    return None


def capture_window(
    file_descriptors: dict[int, dict[str, Any]], duration: float, started_at: float
) -> list[dict[str, Any]]:
    deadline = time.monotonic() + duration
    events = []
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            ready, _, _ = select.select(list(file_descriptors), [], [], min(remaining, 0.1))
        except InterruptedError:
            continue
        for descriptor in ready:
            try:
                data = os.read(descriptor, 4096)
            except BlockingIOError:
                continue
            except OSError:
                continue
            if data:
                now = time.monotonic()
                events.append(
                    {
                        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
                        "elapsed_ms": round((now - started_at) * 1000, 3),
                        "hidraw": file_descriptors[descriptor]["name"],
                        "interface": file_descriptors[descriptor]["interface"],
                        "length": len(data),
                        "hex": data.hex(),
                    }
                )
    return events


def _send_output_command(file_descriptor: int, command: bytes) -> int:
    report = command.ljust(OUTPUT_REPORT_SIZE + 1, b"\x00")
    written = os.write(file_descriptor, report)
    if written != len(report):
        raise OSError(f"Short HID write: sent {written} of {len(report)} bytes")
    return written


def _send_key_mode_activation(file_descriptor: int) -> int:
    return _send_output_command(file_descriptor, KEY_MODE_COMMAND)


def _send_hsv293s_screen_wake(file_descriptor: int) -> int:
    return _send_output_command(file_descriptor, HSV293S_WAKE_COMMAND)


def mirabox_v3_init_commands() -> list[tuple[str, bytes]]:
    return [
        ("DIS", HSV293S_WAKE_COMMAND),
        ("LIG 100", MIRABOX_LIG_100_COMMAND),
        ("CLE all", HSV293S_CLEAR_ALL_COMMAND),
        ("STP", MIRABOX_STP_COMMAND),
    ]


def _save_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + os.linesep, encoding="utf-8")
    if os.geteuid() == 0 and "SUDO_UID" in os.environ:
        os.chown(path, int(os.environ["SUDO_UID"]), int(os.environ.get("SUDO_GID", "0")))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Discover a USB HID device and capture its input reports."
    )
    parser.add_argument("--vendor-id", type=lambda value: int(value, 0), default=0x6603)
    parser.add_argument("--product-id", type=lambda value: int(value, 0), default=0x1014)
    parser.add_argument("--output", default="captures/input-capture.json")
    parser.add_argument("--capture-seconds", type=float, default=2.5)
    parser.add_argument("--baseline-seconds", type=float, default=2.0)
    activation_options = parser.add_mutually_exclusive_group()
    activation_options.add_argument(
        "--activate-keys",
        action="store_true",
        help="Send one related-device MOD 1 command on vendor interface 00.",
    )
    activation_options.add_argument(
        "--wake-screen",
        action="store_true",
        help="Send the HSV-293S DIS wake command on vendor interface 00 before capture.",
    )
    activation_options.add_argument(
        "--companion-init",
        action="store_true",
        help="Send the HSV-293S Companion startup sequence; clears all button images.",
    )
    activation_options.add_argument(
        "--mirabox-v3-init",
        action="store_true",
        help="Send 293V3 DIS/LIG/CLE/STP startup and CONNECT heartbeat; clears all images.",
    )
    args = parser.parse_args(argv)

    if platform.system() != "Linux":
        print("This capture utility requires Linux sysfs and hidraw.", file=sys.stderr)
        return 2
    if args.capture_seconds <= 0 or args.baseline_seconds < 0:
        parser.error("capture duration must be positive and baseline duration cannot be negative")

    device = discover_device(args.vendor_id, args.product_id)
    if device is None:
        print(
            f"USB device {args.vendor_id:04x}:{args.product_id:04x} was not found.",
            file=sys.stderr,
        )
        return 1

    print(
        f"Found {device['manufacturer'] or '-'} {device['product'] or '-'} "
        f"({device['vendor_id']}:{device['product_id']})"
    )
    print(f"Serial: {device['serial'] or '-'}; release: {device['release'] or '-'}")
    for interface in device["interfaces"]:
        descriptor = interface.get("report_descriptor", {})
        print(
            f"Interface {interface['number'] or '-'}: class={interface['class'] or '-'} "
            f"subclass={interface['subclass'] or '-'} protocol={interface['protocol'] or '-'} "
            f"descriptor={descriptor.get('length', 0)} bytes "
            f"hidraw={', '.join(item['path'] for item in interface['hidraw']) or 'none'}"
        )

    file_descriptors: dict[int, dict[str, Any]] = {}
    activation_requested = (
        args.activate_keys
        or args.wake_screen
        or args.companion_init
        or args.mirabox_v3_init
    )
    report: dict[str, Any] = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(),
        "device": device,
        "activation": {
            "requested": activation_requested,
            "profile": "mirabox-v3" if args.mirabox_v3_init else None,
            "commands": [],
            "heartbeat_interval_seconds": (
                MIRABOX_HEARTBEAT_SECONDS if args.mirabox_v3_init else None
            ),
            "heartbeat_reports": 0,
        },
        "sessions": [],
    }
    key_interface = next(
        (
            interface
            for interface in device["interfaces"]
            if interface["number"] == "00"
            and interface["class"] == "03"
            and interface["subclass"] == "00"
            and interface["protocol"] == "00"
        ),
        None,
    )
    if activation_requested and (
        key_interface is None or not key_interface["hidraw"]
    ):
        print(
            "Cannot activate key mode: vendor HID interface 00 has no hidraw node.",
            file=sys.stderr,
        )
        return 1

    try:
        with ExitStack() as stack:
            heartbeat_stop = Event()
            heartbeat_thread = None
            for interface in device["interfaces"]:
                for hidraw in interface["hidraw"]:
                    try:
                        access_mode = (
                            os.O_RDWR
                            if activation_requested and interface is key_interface
                            else os.O_RDONLY
                        )
                        descriptor = os.open(hidraw["path"], access_mode | os.O_NONBLOCK)
                    except PermissionError:
                        print(
                            f"Permission denied opening {hidraw['path']}; rerun with sudo.",
                            file=sys.stderr,
                        )
                        return 1
                    stack.callback(os.close, descriptor)
                    file_descriptors[descriptor] = {
                        "name": hidraw["name"],
                        "interface": interface["number"],
                        "path": hidraw["path"],
                    }

            if not file_descriptors:
                print("No hidraw nodes found for this device.", file=sys.stderr)
                return 1

            if activation_requested:
                vendor_descriptor = next(
                    descriptor
                    for descriptor, details in file_descriptors.items()
                    if details["interface"] == "00"
                )
                if args.mirabox_v3_init:
                    print(
                        "Sending 293V3 startup: DIS, LIG 100, CLE all, STP. "
                        "This clears all button images; CONNECT repeats every 8 seconds."
                    )
                    commands = mirabox_v3_init_commands()
                elif args.companion_init:
                    print(
                        "Sending HSV-293S Companion startup: DIS, then CLE all twice. "
                        "This clears all button images."
                    )
                    commands = [
                        ("DIS", HSV293S_WAKE_COMMAND),
                        ("CLE all", HSV293S_CLEAR_ALL_COMMAND),
                        ("CLE all", HSV293S_CLEAR_ALL_COMMAND),
                    ]
                elif args.wake_screen:
                    print(
                        "Sending one DIS screen-wake command to interface 00; "
                        "screen contents will not be cleared."
                    )
                    commands = [("DIS", HSV293S_WAKE_COMMAND)]
                else:
                    print(
                        "Sending one MOD 1 key-mode command to interface 00; "
                        "no display or image commands will be sent."
                    )
                    commands = [("MOD 1", KEY_MODE_COMMAND)]
                for command_name, command in commands:
                    report["activation"]["commands"].append(
                        {
                            "name": command_name,
                            "report_bytes": _send_output_command(
                                vendor_descriptor, command
                            ),
                        }
                    )
                if args.mirabox_v3_init:
                    heartbeat_count = {"value": 0}

                    def send_heartbeat() -> None:
                        while not heartbeat_stop.wait(MIRABOX_HEARTBEAT_SECONDS):
                            try:
                                _send_output_command(
                                    vendor_descriptor, MIRABOX_CONNECT_COMMAND
                                )
                            except OSError as error:
                                print(
                                    f"Could not send CONNECT heartbeat: {error}",
                                    file=sys.stderr,
                                )
                                return
                            heartbeat_count["value"] += 1

                    heartbeat_thread = Thread(
                        target=send_heartbeat,
                        name="hid-connect-heartbeat",
                        daemon=True,
                    )
                    stack.callback(heartbeat_thread.join)
                    stack.callback(heartbeat_stop.set)
                    heartbeat_thread.start()
                time.sleep(0.25)

            started_at = time.monotonic()
            print(
                f"Leave the device untouched for {args.baseline_seconds:g} seconds "
                "to capture a baseline."
            )
            baseline = capture_window(
                file_descriptors, args.baseline_seconds, started_at
            )
            report["sessions"].append({"label": "baseline (no control pressed)", "events": baseline})

            while True:
                try:
                    label = input(
                        "Control label to capture (or 'done' to finish): "
                    ).strip()
                except EOFError:
                    break
                if label.casefold() in {"done", "q", "quit"}:
                    break
                if not label:
                    print("Enter a short label for one control.")
                    continue
                input(
                    f"Press Enter, then press '{label}' during the next "
                    f"{args.capture_seconds:g} seconds..."
                )
                events = capture_window(
                    file_descriptors, args.capture_seconds, started_at
                )
                report["sessions"].append({"label": label, "events": events})
                print(f"Captured {len(events)} input report(s) for '{label}'.")
            if heartbeat_thread is not None:
                heartbeat_stop.set()
                heartbeat_thread.join()
                report["activation"]["heartbeat_reports"] = heartbeat_count["value"]
    except KeyboardInterrupt:
        print("Capture interrupted; saving collected reports.")
    except OSError as error:
        print(f"Could not open/read the HID device: {error}", file=sys.stderr)
        return 1

    try:
        output_path = Path(args.output)
        _save_report(output_path, report)
    except OSError as error:
        print(f"Could not save {args.output}: {error}", file=sys.stderr)
        return 1

    print(f"Saved labeled input capture to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

