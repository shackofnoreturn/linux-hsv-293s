"""List HID device metadata without opening devices or sending reports."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from typing import Any


def _text(value: Any) -> str:
    if value is None or value == "":
        return "-"
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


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
    if args.json:
        print(json.dumps(devices, indent=2, default=str))
    elif devices:
        print("\n\n".join(_format_device(item) for item in devices))
    else:
        print("No matching HID devices found.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
