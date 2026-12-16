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

## Driver status

This is a discovery utility, not yet a functional button/display driver. WSL USB forwarding was attempted but the device did not attach, so native Linux is the preferred environment for the next hardware check. After confirming the descriptors on Omarchy, inspect the official Windows/macOS software or USB traffic to determine button input and display/lighting report formats. Avoid sending output reports until their format is understood.

The public repository is https://github.com/shackofnoreturn/linux-hsv-293s.

