# M Box Linux Driver

![MiraBox 293S reference product photo](assets/mirabox-293s-official.jpg)

*Official MiraBox product photo for model identification. The unit tested by this project is branded M Box / HSV 2936; enclosure and branding may differ between revisions.*

## What it is

A Linux userspace driver and profile tool for a 15-key Stream Deck-style controller. The tested unit identifies as USB `6603:1014`, manufacturer `HOTSPOTEKUSB`, product `HOTSPOTEKUSB HID DEMO`.

Button presses and releases are hardware-tested. LCD image upload and brightness controls are implemented but still need a physical test on this revision.

## Install on Omarchy / Arch Linux

```sh
sudo pacman -S --needed python python-pip hidapi
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

The requirements install Pillow for converting profile images to the deck's reference JPEG format.

Connect the device and confirm the USB identity:

```sh
python probe.py --match 'HOTSPOTEKUSB HID DEMO'
```

## Listen for buttons

Read-only mode sends no commands to the deck:

```sh
python driver.py listen
```

If the deck has not been initialized and emits no events, initialize it first:

```sh
python driver.py listen --initialize
```

Initialization clears all 15 button screens, sets brightness to 100 and starts the heartbeat. Stop with Ctrl+C.

## Configure a profile

Run the guided profile editor to set overall brightness, per-key labels, optional icons and optional commands:

```sh
python configure.py
```

Then apply the profile and listen for button presses:

```sh
python driver.py run config.json --initialize
```

`--initialize` clears the deck screens before applying the profile. Without that flag, configured images are updated individually and other screens are left intact. Configured icons are resized/cropped to 112×112 JPEG. Key commands are launched as argument lists (no shell expansion) when the corresponding button is pressed. Only run profiles you trust; commands execute as your Linux user.

The profile and copied icons stay local (`config.json` and `icons/` are git-ignored).

## Direct controls

```sh
python driver.py brightness 60
python driver.py set-image 1 1 ./icon.png
python driver.py clear-key 1 1
python driver.py clear-all
```

`set-image` targets one key and does not clear other keys. `clear-all` erases all 15 screens. LCD output and brightness have not yet been validated on this hardware; see [DEV.md](DEV.md) for protocol details and the next test steps.

## Identify your model

The reference photo is from the [official MiraBox 293S product page](https://mirabox.net/products/mirabox-293s). This project’s tested hardware reports VID/PID `6603:1014` and `HOTSPOTEKUSB HID DEMO`; use those identifiers rather than the photo alone because the same family is sold under several names and revisions.

Official software: [Windows](https://key123.vip/win) · [macOS](https://key123.vip/mac)

Development notes, test captures, protocol references and roadmap: [DEV.md](DEV.md).

