# Developer Notes

Internal implementation notes and hardware evidence for the M Box / HSV 2936 Linux driver. Keep user installation and ordinary usage in [README.md](README.md).

## Development Setup

The hardware-tested environment is native Linux on Omarchy. WSL USB forwarding on the Windows development laptop was not reliable, so use WSL for code/tests only.

```sh
sudo pacman -S --needed python python-pip hidapi
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Run the read-only discovery probe:

```sh
python tools/probe.py --json
```

It saves a complete report to `probe-results.json` by default, including HIDAPI fields and Linux sysfs metadata/report descriptors when available.

## Project Layout

```text
gui.py, driver.py, configure.py, features.py   launchers; the installer copies them to ~/.local/share/mbox-streamdeck/
mbox_streamdeck/
  actions.py      action catalog shared by the editor and the driver
  configure.py    terminal profile editor
  runtime/        deck state, key handlers and effects; imports nothing from device or gui
  device/         HID transport, input capture and key rendering
  gui/            Tk editor; main.py is the entry point
icons/            bundled key images and the README photo
tools/            developer tools (probe.py, generate_icons.py); not installed
tests/            unit tests
```

The editor starts `driver.py` from the application root as a child process, which is why the launcher stays at the root. Keep the layering one way: actions, then runtime, then device, then gui.

## Hardware Identity

Observed on the tested unit:

- USB VID/PID: `6603:1014`
- Manufacturer: `HOTSPOTEKUSB`
- Product: `HOTSPOTEKUSB HID DEMO`
- USB release: `0002`
- Serial: redacted; not stored in this repository
- Composite HID interfaces: vendor-defined interface `00` and boot-keyboard interface `01`
- Vendor interface report descriptor: 54 bytes; input report size 512 bytes, output report size 1024 bytes
- Keyboard interface report descriptor: 63 bytes

DeckBridge currently lists `6603:1014` as a 293V3-family / HSV293SV3 refresh, but marks `0x1014` individually unverified. Our device is hardware-tested for input, initialization, brightness and image output.

## Confirmed Input Protocol

All fifteen keys were pressed on the physical unit. Events arrive on interface `00` as 512-byte input reports:

```text
ACK 00 00 OK 00 00 KEY STATE ...
```

The fixed prefix is `ACK\0\0OK\0\0`. Byte 9 is the key ID, byte 10 is state (`0x01` down, `0x00` up). Confirmed mapping:

| Physical position | Key ID | Physical position | Key ID | Physical position | Key ID |
| --- | ---: | --- | ---: | --- | ---: |
| 1-1 | 0x0d | 1-2 | 0x0a | 1-3 | 0x07 |
| 1-4 | 0x04 | 1-5 | 0x01 | 2-1 | 0x0e |
| 2-2 | 0x0b | 2-3 | 0x08 | 2-4 | 0x05 |
| 2-5 | 0x02 | 3-1 | 0x0f | 3-2 | 0x0c |
| 3-3 | 0x09 | 3-4 | 0x06 | 3-5 | 0x03 |

The boot-keyboard interface enumerates but `evtest` showed no key events. Use the vendor HID interface for the driver.

## Confirmed Startup

The following sequence visibly initialized the unit, started input reporting and supported all-key down/up capture:

1. `DIS`
2. `LIG 100`
3. `CLE all`
4. `STP`
5. `CONNECT` every 8 seconds

Every output HID report is 1024 payload bytes plus the leading report-ID byte (`0x00`) when written through `/dev/hidraw`. Startup clears all fifteen button images, so the listener keeps initialization opt-in. The current heartbeat thread is tested on hardware; reconnect recovery and clean protocol shutdown are not implemented yet.

## Capture Tools and Evidence

- `tools/probe.py`: passive enumeration and sysfs/report-descriptor metadata.
- `mbox_streamdeck/device/capture_input.py`, run with `python3 -m mbox_streamdeck.device.capture_input`: guided, labeled input capture. `--activate-keys` and `--wake-screen` are diagnostic alternatives; `--mirabox-v3-init` runs the full startup/heartbeat profile.
- `driver.py`: current user-facing listener, brightness and image commands.
- Original input captures were removed after extracting the verified mappings. New captures default to `captures/input-capture.json`, which is ignored by Git; `--output` overrides the path.
- Original USB traces, probe results and evtest logs have been removed from the workspace. The keyboard-class node enumerated but produced no key transitions during the earlier test.

Capture JSON/pcap files include device serials, USB paths and input data. Review before sharing outside this repository.

## Current Implementation

`driver.py listen` opens interface `00` read-only and prints confirmed row/column and down/up events. `driver.py listen --initialize` opens it read/write, sends the confirmed startup sequence and maintains the heartbeat; initialization clears all images.

`driver.py brightness LEVEL` sends a `LIG` command. `driver.py set-image ROW COLUMN IMAGE` uses Pillow to fit an input image to the 112×112 v3 reference geometry, JPEG-encodes it, then sends one `BAT`, padded 1024-byte image chunks and `STP`. It wakes the display and sets brightness to 100 before upload, but does not clear other keys. `clear-key` and `clear-all` send explicit clear commands.

`gui.py` is the graphical profile editor. It uses Tk and Pillow, copies selected images under `icons/`, and starts or stops the profile runner. The original terminal editor remains available as `configure.py`. `driver.py run config.json` applies the profile and listens for key-down actions, printing configured labels with each key event; `--initialize` first clears the entire panel. Profile commands are parsed with `shlex` and launched as argument lists without a shell. Treat profiles as executable user configuration and run only profiles you trust.

`install.sh` installs Arch packages and the early udev rule with sudo, copies the application into the user's home, migrates a checkout profile only if no installed profile exists, registers a desktop launcher and autostart entry, then starts the GUI. `--no-launch` skips starting it, for testing or installation without a desktop session. The GUI stores its default profile in `$XDG_CONFIG_HOME/mbox-streamdeck/` or `~/.config/mbox-streamdeck/`, automatically starts the driver, and detects the desktop color scheme on launch. The udev rule imports USB properties and grants `uaccess` to vendor interface `00` before `73-seat-late.rules`; hardware/session validation is still required.

The previous mapping sent image IDs 11, 6 and 12 for coordinates 1-1, 2-1 and 1-2 respectively. Hardware placed those images at 2-2, 3-4 and 3-2. These match the input IDs for those physical positions, so the current mapping uses the captured input ID for each image; the other twelve positions remain inferred. The user confirmed the counterclockwise encoder rotation gives the correct orientation, and that brightness and saved profile images apply on hardware.

The GUI saves named profiles and atomically updates the active profile after edits. The running listener watches for profile changes and applies only changed brightness and key images, clearing removed images individually. Heartbeat writes are serialized with updates. Preset actions use `playerctl`, `wpctl` and `xdg-open`; custom commands remain argv-only.

The user confirmed live brightness, switching profiles from the GUI dropdown, preset actions, and Clock and Date widgets on all three side sections work on Omarchy. Switching profiles from a deck key is not yet hardware-tested.

## Feature Roadmap

### Implemented; needs hardware validation where noted

- [x] Passive USB/HID discovery and report descriptor capture.
- [x] 15-key map and press/release event parser.
- [x] Persistent input listener with read-only default.
- [x] Opt-in startup (`DIS`, `LIG`, `CLE all`, `STP`) and 8-second `CONNECT` heartbeat.
- [x] Brightness command and single-key JPEG image upload confirmed on hardware.
- [x] Graphical profile editor and profile runner for labels, icons, brightness and key-down commands.

### Remaining engineering work

- [ ] Verify corrected rotation and all fifteen inferred image positions on hardware; test colors, pacing and persistence after reconnect.
- [x] Add robust disconnect/reconnect recovery and clean shutdown without clearing saved screens. GUI retry and intentional-stop paths are implemented; hardware unplug/replug validation remains below.
- [ ] Verify the supplied udev rule grants the active desktop user access on Omarchy.
- [x] Add tests for image normalization and profile editor interaction, in addition to packet framing/chunking, invalid coordinates and malformed profiles.
- [ ] Test persistence, cold boot, unplug/replug, idle/sleep and host suspend/resume.
- [ ] Investigate side softbutton input. Clock and date placement, orientation and all three side sections are confirmed; input remains unverified. Widgets update once per minute and default to Off.
- [ ] Investigate `HAN` sleep/standby and any non-destructive firmware/device-info query only after core display behavior is reliable.
- [ ] Do not implement rotary encoders, RGB rings, vibration or firmware update without evidence this unit has them. The right-side display is present; its touch or button input remains unverified.

### Potential Features

- [ ] Hardware-test automatic reconnect after unplugging the device or resuming from sleep. The GUI retries detected disconnects without repeating clear-all initialization.
- [x] Import and export profiles, including images, brightness, side widgets and commands.
- [x] Offer configurable application and website launch actions without command entry.
- [ ] Hardware-test profile switching using a deck key. Profile targets are structured data, and the running GUI handles requests through the same save-and-switch path as its dropdown.
- [x] Add live status indicators for audio mute and media playback. The Audio side widget reports sink mute state and playerctl playback state.
- [x] Extend graphical diagnostics export with opt-in input captures. The default export excludes profiles, serial numbers and captured input.
- [ ] Add a tray control that keeps actions running when the window closes. The installer already registers desktop autostart; tray integration remains to be implemented.
- [ ] Add configurable keyboard shortcuts.
- [x] Add multi-action sequences as validated argv commands for deck-key actions.
- [ ] Add OBS scene and recording controls, meeting controls and a soundboard.
- [x] Add system monitoring widgets for CPU and audio status. Memory usage is available as a side widget, updated once per minute; hardware-test it on Omarchy.
- [ ] Add context-aware profile switching and nested folders.

### More Feature Ideas

Items marked [x] are implemented in the action catalog (`mbox_streamdeck/actions.py`) and deck feature handlers (`mbox_streamdeck/runtime/deck_features.py`), pending hardware verification on Omarchy. Items marked Partial are only partly built. The `features.py` command-line helper (`mbox_streamdeck/runtime/features.py`) offers helpers for some of these ideas, but a helper alone is not a deck feature.

- [x] Pomodoro timer with configurable focus and break durations and a key countdown.
- [x] Reusable countdown timers with an on-device countdown and desktop notification.
- [x] Stopwatch with start, pause and reset actions. Hold the key to reset.
- [ ] World-clock widget with selectable cities and time zones. Partial: a key shows one time zone; a multi-city display is not built.
- [ ] Next calendar event widget using an explicitly configured calendar source.
- [ ] Weather and forecast widgets for a selected location and provider.
- [x] Daily affirmation or quote key with a customizable local collection. Each press shows a random quote, not a daily one.
- [x] Virtual dice roller with selectable dice sizes d4, d6, d8, d10, d12, d20 and d100.
- [x] Random-choice picker for configurable lists.
- [x] Coin-flip key displaying heads or tails.
- [ ] Customizable bingo card with buttons to mark and reset squares. Partial: a 3x3 or 5x5 card marks a random square on each press and holds to reset; choosing squares is not built.
- [ ] Scorekeeper with configurable teams, adjustments and reset confirmation. Partial: one named score with a configurable step; hold resets immediately, and teams and confirmation are not built.
- [x] Habit tracker with daily check-ins and a streak display. The streak is always shown on the key.
- [x] Quick text snippets inserted into the focused application when supported. Copy is the default; typing needs `wtype` or `xdotool`.
- [ ] Opt-in clipboard history picker with a clear-history action.
- [x] Open a random item from a user-maintained bookmark collection.
- [ ] Image slideshow for idle keys with configurable interval.
- [ ] Animated key icons with adjustable frame rate and device-write limits.
- [x] Color palette tool with saved swatches and copyable color codes. Each press copies the next hex code.
- [ ] Network reachability widget for a user-specified host with configurable polling. Partial: a key checks a host and port on each press; polling is not built.

Stream-deck workflows commonly include production, gaming, creative work, communication, productivity and coding. The current action categories cover media, audio, applications and system controls; other integrations above need their own implementation and testing. See [Elgato's workflow and feature overview](https://www.elgato.com/us/en/p/stream-deck-mk2-black).

## References

- [DeckBridge supported devices](https://github.com/lukasMega/DeckBridge/blob/main/docs/devices.mdx)
- [DeckBridge device specifications](https://github.com/lukasMega/DeckBridge/blob/main/docs/device-specs.mdx)
- [DeckBridge Mirabox v3 driver](https://github.com/lukasMega/DeckBridge/tree/main/src/ts/src/devices/mirabox)
- [Bitfocus HSV-293S model profile](https://github.com/bitfocus/companion-surface-mirabox-stream-dock/blob/main/src/models/HSV-293S.ts)
- [Bitfocus Mirabox module request #1494](https://github.com/bitfocus/companion-module-requests/issues/1494)
- [Related FIFINE D6 reverse-engineering notes](https://github.com/bitfocus/companion-surface-mirabox-stream-dock/issues/32)
- Official platform software: [Windows](https://key123.vip/win), [macOS](https://key123.vip/mac)

