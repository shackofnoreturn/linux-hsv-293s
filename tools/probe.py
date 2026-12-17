"""List HID device metadata without opening devices or sending reports."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import sys
from collections.abc import Mapping, Sequence
from typing import Any

SYSFS_ATTRIBUTES = (
    "bInterfaceClass",
    "bInterfaceNumber",
    "bInterfaceProtocol",
    "bInterfaceSubClass",
    "idProduct",
    "idVendor",
    "manufacturer",
    "modalias",
    "product",
    "serial",
    "uevent",
)


def _text(value: Any) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _json_safe(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, str):
        return [_json_safe(item) for item in value]
    return value


def _linux_sysfs_metadata(
    device: Mapping[str, Any], sysfs_root: Path = Path("/sys")
) -> dict[str, Any] | None:
    if platform.system() != "Linux":
        return None

    device_path = _text(device.get("path"))
    if device_path.startswith("/dev/hidraw"):
        sysfs_path = (
            sysfs_root / "class/hidraw" / Path(device_path).name / "device"
        )
    elif re.fullmatch(r"\d+-[\d.]+:\d+\.\d+", device_path):
        sysfs_path = sysfs_root / "bus/usb/devices" / device_path
    else:
        return None

    try:
        resolved_path = sysfs_path.resolve(strict=True)
    except OSError as error:
        return {"lookup_error": str(error), "sysfs_path": str(sysfs_path)}

    metadata: dict[str, Any] = {
        "sysfs_path": str(resolved_path),
        "ancestors": [],
    }
    report_descriptor = None
    current_path = resolved_path
    while current_path != current_path.parent:
        attributes = {}
        for attribute in SYSFS_ATTRIBUTES:
            try:
                value = (current_path / attribute).read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):
                continue
            if value:
                attributes[attribute] = value

        if attributes:
            metadata["ancestors"].append(
                {"path": str(current_path), "attributes": attributes}
            )

        descriptor_paths = [current_path / "report_descriptor"]
        descriptor_paths.extend(current_path.glob("*/report_descriptor"))
        for descriptor_path in descriptor_paths:
            if report_descriptor is not None:
                break
            try:
                descriptor = descriptor_path.read_bytes()
            except OSError:
                continue
            hid_device_attributes = {}
            for attribute in SYSFS_ATTRIBUTES:
                try:
                    value = (descriptor_path.parent / attribute).read_text(
                        encoding="utf-8"
                    ).strip()
                except (OSError, UnicodeError):
                    continue
                if value:
                    hid_device_attributes[attribute] = value
            report_descriptor = {
                "path": str(descriptor_path),
                "length": len(descriptor),
                "hex": descriptor.hex(),
            }
            if hid_device_attributes:
                report_descriptor["hid_device_attributes"] = hid_device_attributes

        if current_path.name == "sys":
            break
        current_path = current_path.parent

    if report_descriptor is not None:
        metadata["report_descriptor"] = report_descriptor
    return metadata


def _matches(device: Mapping[str, Any], query: str | None) -> bool:
    if query is None:
        return True
    name = " ".join(
        _text(device.get(key)) for key in ("manufacturer_string", "product_string")
    )
    return query.casefold() in name.casefold()


def _format_device(device: Mapping[str, Any]) -> str:
    vendor_id = device.get("vendor_id", 0)
    product_id = device.get("product_id", 0)
    return (
        f"{vendor_id:04x}:{product_id:04x}  "
        f"{_text(device.get('manufacturer_string'))} "
        f"{_text(device.get('product_string'))}\n"
        f"  interface={_text(device.get('interface_number'))} "
        f"usage_page={device.get('usage_page', 0):04x} "
        f"usage={device.get('usage', 0):04x}\n"
        f"  path={_text(device.get('path'))}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="List HID devices without sending any device reports."
    )
    parser.add_argument("--match", help="Filter by manufacturer or product text.")
    parser.add_argument("--json", action="store_true", help="Print JSON output.")
    parser.add_argument(
        "--output",
        default="probe-results.json",
        help="Save the full report here (default: probe-results.json).",
    )
    parser.add_argument(
        "--no-save", action="store_true", help="Do not write a report file."
    )
    args = parser.parse_args(argv)

    try:
        import hid
    except ImportError:
        print(
            "Missing dependency. Install it with: python -m pip install hidapi",
            file=sys.stderr,
        )
        return 2

    devices = [item for item in hid.enumerate() if _matches(item, args.match)]
    devices.sort(
        key=lambda item: (
            int(item.get("vendor_id", 0)),
            int(item.get("product_id", 0)),
            int(item.get("interface_number", -1)),
        )
    )
    report = {
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(),
        "devices": [],
    }
    for device in devices:
        entry = {"hidapi": _json_safe(device)}
        sysfs_metadata = _linux_sysfs_metadata(device)
        if sysfs_metadata is not None:
            entry["linux_sysfs"] = sysfs_metadata
        report["devices"].append(entry)

    report_json = json.dumps(report, indent=2, ensure_ascii=False)
    if not args.no_save:
        try:
            output_path = Path(args.output)
            output_path.write_text(report_json + os.linesep, encoding="utf-8")
        except OSError as error:
            print(f"Could not save report to {args.output}: {error}", file=sys.stderr)
            return 1
        message_stream = sys.stderr if args.json else sys.stdout
        print(f"Saved {len(devices)} HID device(s) to {args.output}", file=message_stream)

    if args.json:
        print(report_json)
    elif devices:
        print("\n\n".join(_format_device(item) for item in devices))
    else:
        print("No matching HID devices found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

