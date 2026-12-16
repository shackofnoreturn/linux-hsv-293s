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

## Driver status

This is a discovery utility, not yet a functional button/display driver. WSL USB forwarding was attempted but the device did not attach, so native Linux is the preferred environment for the next hardware check. After confirming the descriptors on Omarchy, inspect the official Windows/macOS software or USB traffic to determine button input and display/lighting report formats. Avoid sending output reports until their format is understood.

The public repository is https://github.com/shackofnoreturn/linux-hsv-293s.

