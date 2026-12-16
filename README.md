# M Box Linux

Linux support for the M Box Stream Deck-style controller.

## Device

- Product name: M Box
- Model: HSV 2936
- Windows software: https://key123.vip/win
- Mac software: https://key123.vip/mac
- Existing driver support: Windows and macOS, according to the project owner
- Windows USB observation: `6603:1014`, reported as `HOTSPOTEKUSB HID DEMO`

This is a candidate identification from Windows enumeration, not yet confirmed by a Linux HID scan. Windows exposed a composite device with a vendor-defined HID interface and a keyboard interface.

## Identify the device on Linux

On an Arch-based system such as Omarchy, install Python and HIDAPI, then use a virtual environment for the Python binding:

```sh
sudo pacman -S --needed python python-pip hidapi
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

Connect the M Box and list all HID devices as JSON. Match the candidate by vendor/product ID (`6603:1014`), since its reported name does not contain “M Box”:

```sh
python probe.py --json
```

The probe automatically saves the complete scan to `probe-results.json`, including every HIDAPI field, capture time, platform, and (on Linux) readable sysfs USB/interface attributes and the HID report descriptor in hex. Missing sysfs values usually mean the kernel or permissions do not expose them; HIDAPI cannot fill in strings the device does not provide. Use `--output another-file.json` to choose another filename or `--no-save` to disable file output. The JSON file is not ignored, so it can be committed and pushed from Omarchy.

If the Linux product string matches the Windows observation, the text filter can narrow the output:

```sh
python probe.py --match 'HOTSPOTEKUSB HID DEMO'
```

The probe only enumerates HID descriptors and reads Linux sysfs metadata. It does not open devices or send reports. Review `probe-results.json` for each matching interface's usage page, usage, path, USB identity, serial, and report descriptor. Run the dependency-free tests with `python -m unittest discover -s tests -v`.

## Listen for Button Events

The first functional driver layer is available in `driver.py`. Default mode opens only the vendor interface for reading and does not send anything:

```sh
python driver.py listen
```

If the deck has not been initialized by its vendor software, opt in to the captured 293V3-family startup and heartbeat:

```sh
python driver.py listen --initialize
```

Initialization sends `DIS`, `LIG 100`, `CLE all`, and `STP`, then sends `CONNECT` every eight seconds. **This clears all button images on the deck.** Stop the listener with Ctrl+C. If access is denied, use the udev permissions described below once that task is implemented, or run with `sudo` for now.

The listener prints physical row/column and down/up state. All 15 key IDs were observed on this unit: top row `0x0d, 0x0a, 0x07, 0x04, 0x01`; middle row `0x0e, 0x0b, 0x08, 0x05, 0x02`; bottom row `0x0f, 0x0c, 0x09, 0x06, 0x03`. Each report begins `ACK\0\0OK\0\0`; key ID is byte 9 and state is byte 10 (`0x01` down, `0x00` up). The listener decodes the captured 512-byte input reports.

## Capture button input

After pulling the latest changes, run the guided capture utility while the M Box is connected. The default remains read-only:

```sh
python capture_input.py --output input-capture.json
```

For comparison, `--activate-keys` sends a `MOD 1` command reported for a related FIFINE device. It did not produce input reports on this unit. The reference HSV-293S Companion driver instead starts with a `DIS` screen-wake command. To test that exact-model startup step, use `--wake-screen`:

```sh
python capture_input.py --wake-screen --output input-capture-dis.json --capture-seconds 5
```

This sends one zero-padded `DIS` output report on vendor interface `00`, then captures input from the device's HID interfaces. It does not send the reference driver's following `CLE` command, so it will not clear existing screen images. The default remains read-only. The previous `MOD 1` option remains available for comparison. The script records the requested command in the JSON. It finds the device, displays interface details, captures a short untouched baseline, then prompts for a label and capture window for each control. Enter a label such as `top-left key`, press Enter at the next prompt, then press that one control during the capture window. Type `done` when finished. The JSON includes captured input bytes in hex, timestamps, labels, and the interface that produced each report. If device access is denied, rerun with `sudo`; the script gives the output file back to the invoking user when launched through sudo. Review the report before committing because it contains the USB serial and input data.

The reference HSV-293S Companion startup also sends `CLE all` twice after `DIS`. To reproduce that initialization exactly, opt in to `--companion-init`:

```sh
python capture_input.py --companion-init --output input-capture-companion-init.json --capture-seconds 5
```

This clears every button image currently stored on the device. Run it only if you are okay with blanking those screens; the normal capture and `--wake-screen` modes do not clear them.

Newer DeckBridge research identifies USB ID `6603:1014` as the 293V3-family refresh. To test its separate startup profile, use `--mirabox-v3-init`:

```sh
python capture_input.py --mirabox-v3-init --output input-capture-v3-init.json --capture-seconds 5
```

This sends `DIS`, `LIG 100`, `CLE all`, then `STP`, and sends `CONNECT` every 8 seconds while the capture runs. It clears all button images. Use it only if you are okay with blanking the screens. It is separate from both `--wake-screen` and the older `--companion-init` profile.

This capture requires only Python's standard library. The discovery test is covered by `python -m unittest discover -s tests -v`.

## Driver Roadmap

The unit in the captures identifies as `HOTSPOTEKUSB HID DEMO`, VID/PID `6603:1014`, release `0002`, serial `4250D278113B`. Recent [DeckBridge device notes](https://github.com/lukasMega/DeckBridge/blob/main/docs/devices.mdx#mirabox-293) classify `6603:1014` as the HSV293SV3 / 293V3-family refresh. Their evidence says PID `0x1005` is the hardware-verified reference while `0x1014` is not individually verified there. The [Bitfocus HSV-293S profile](https://github.com/bitfocus/companion-surface-mirabox-stream-dock/blob/main/src/models/HSV-293S.ts) also lists this VID/PID, but its source marks the IDs as needing verification. Treat family behavior below as a strong starting hypothesis, not a finished specification for every feature of this unit.

### Confirmed on this unit

- [x] USB identity and composite HID layout: vendor-defined interface `00` (`hidraw14` in the capture) and boot-keyboard interface `01` (`hidraw15`). Node numbers can change after reconnecting.
- [x] Read-only discovery of the USB identity and report descriptors.
- [x] Vendor-interface input format: 512-byte reports with `ACK\0\0OK\0\0` prefix, key code at byte 9 and state at byte 10 (`0x01` down, `0x00` up).
- [x] All 15 physical key positions and their key IDs, captured as one down/up pair per key.
- [x] A host initialization sequence containing `DIS`, `LIG 100`, `CLE all`, and `STP` visibly clears the key screens. `CONNECT` was sent periodically during the successful full-key capture.
- [x] The capture tool records labeled input bytes and preserves reports already queued when a capture window begins.
- [x] `driver.py listen --initialize` was run successfully on Omarchy: startup worked, `CONNECT` heartbeats continued, and all 15 keys emitted both down and up events through the driver.
- [x] The listener defaults to read-only access and makes image-clearing initialization explicit.

### Core driver targets

- [x] Map all 15 physical keys and decode press/release reports on this unit.
- [x] Implement the first persistent input listener with command-line events, 293V3 startup, and periodic heartbeat.
- [ ] Add robust disconnect/reconnect handling and define a clean shutdown policy. Do not send `CLE all` during ordinary startup if preserving saved button images is required; initialization stays opt-in because it clears the screens.
- [ ] Implement per-key LCD writes after the input path is stable. Family references indicate 15 JPEG key displays and 1024-byte output reports. Verify this unit's actual resolution, rotation, image numbering, packet boundaries, pacing, commit command, and which report descriptor's sizes the kernel expects before enabling display writes by default.
- [ ] Add adjustable backlight brightness using the family `LIG` command; verify range, behavior at zero, and whether it persists across reconnects.
- [ ] Add explicit user-facing commands for identify/probe, listen, set brightness, set one key image, clear one key, and clear all keys, with destructive screen-clearing actions clearly named.
- [ ] Add Linux access setup: a narrowly scoped udev rule for VID/PID `6603:1014`, user/group permissions, reconnect instructions, and tests for running without root.
- [ ] Turn the protocol captures into fixtures and tests: ACK parsing, press/release state, key mapping, report framing, startup order, heartbeat, image payload boundaries, and failure handling.
- [ ] Test persistence, cold boot, unplug/replug, idle/sleep, host suspend/resume, and behavior when the vendor app or another process already owns the HID interface.

### Possible hardware features to investigate

- [ ] Three extra side displays / softbuttons: the Bitfocus HSV-293S profile contains outputs and push inputs with wire IDs `0x10`–`0x12`, and a user report says the side screen worked. Our Linux descriptors expose two HID interfaces but do not prove these controls exist on this particular unit. Check the physical layout, key map and report events before implementing them.
- [ ] Device sleep/standby command (`HAN`) and wake behavior. This is present in related-family references, but is not yet verified for this unit; test only after normal input and display operation work.
- [ ] Firmware/version and device-information reads. Add only if the feature report or official SDK confirms a non-destructive query.
- [ ] Companion integration, desktop GUI, profiles/macros, image conversion tooling, service/daemon mode, and system tray status. These are product-layer features after the low-level protocol is dependable.

### Not currently evidenced

There is no evidence from this unit's USB descriptors or captures for rotary encoders, a touch strip, RGB rings, audio control, vibration, or firmware updating. Do not plan these as supported features unless the physical device or a protocol capture demonstrates them. The 293V3-family and AKP05 sibling devices have encoders/touch features, but that does not establish that the 15-key HSV293SV3 has them.

### Research References

- [DeckBridge supported devices](https://github.com/lukasMega/DeckBridge/blob/main/docs/devices.mdx) and [device specifications](https://github.com/lukasMega/DeckBridge/blob/main/docs/device-specs.mdx): v3-family IDs, 112×112 JPEG profile, 1024-byte output / 512-byte input reports, and per-PID evidence caveats.
- [Bitfocus HSV-293S model profile](https://github.com/bitfocus/companion-surface-mirabox-stream-dock/blob/main/src/models/HSV-293S.ts): candidate button/image map and side-display definitions; VID/PID entry is marked unverified in source.
- [Bitfocus Mirabox module request #1494](https://github.com/bitfocus/companion-module-requests/issues/1494): owner reports for PID `0x1014`, button mapping, brightness and side-screen behavior, including revision variability.
- [Bitfocus FIFINE D6 issue #32](https://github.com/bitfocus/companion-surface-mirabox-stream-dock/issues/32): related-family reverse-engineering notes. Useful protocol precedent, but not proof that every D6 behavior applies to `6603:1014`.

WSL USB forwarding was attempted but the device did not attach, so native Linux on Omarchy is the hardware test environment. The public repository is https://github.com/shackofnoreturn/linux-hsv-293s.

