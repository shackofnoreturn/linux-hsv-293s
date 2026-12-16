# M Box Linux Driver

![MiraBox 293S reference product photo](assets/mirabox-293s-official.jpg)

*Official MiraBox product photo for model identification. The unit tested by this project is branded M Box / HSV 2936; enclosure and branding may differ between revisions.*

## What it is

A Linux userspace driver and profile tool for a 15-key Stream Deck-style controller. The tested unit identifies as USB `6603:1014`, manufacturer `HOTSPOTEKUSB`, product `HOTSPOTEKUSB HID DEMO`.

Button presses, brightness and image upload have been tested on the device. Image placement and orientation fixes need further hardware verification.

## Install on Omarchy / Arch Linux

```sh
sudo pacman -S --needed python python-pip tk hidapi
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

The requirements install Pillow for converting profile images to the deck's reference JPEG format.

Allow the logged-in desktop user to access this device, then unplug and reconnect it:

```sh
sudo install -m 644 99-mbox-streamdeck.rules /etc/udev/rules.d/99-mbox-streamdeck.rules
sudo udevadm control --reload-rules
```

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

Open the graphical editor to select keys, choose images, set brightness and configure commands:

```sh
python gui.py
```

Select **Save profile**, then **Start device** to apply it and enable key actions. Leave the window open while using the device. Stop and start the device again to apply subsequent profile changes. Alternatively, start the saved profile from the terminal:

```sh
python driver.py run config.json
```

The optional **Clear screens before starting** setting (or `--initialize`) clears the deck screens before applying the profile. Otherwise, configured images are updated individually and other screens are left intact. Key commands are launched as argument lists (no shell expansion) when the corresponding button is pressed. Only run profiles you trust; commands execute as your Linux user. Do not run the graphical editor with `sudo`.

The profile and copied icons stay local (`config.json` and `icons/` are git-ignored).

## Direct controls

```sh
python driver.py brightness 60
python driver.py set-image 1 1 ./icon.png
python driver.py clear-key 1 1
python driver.py clear-all
```

`set-image` targets one key and does not clear other keys. `clear-all` erases all 15 screens. Placement for three keys has been observed; the remaining positions and rotation correction still need testing on the device.

## Identify your model

The reference photo is from the [official MiraBox 293S product page](https://mirabox.net/products/mirabox-293s). This project’s tested hardware reports VID/PID `6603:1014` and `HOTSPOTEKUSB HID DEMO`; use those identifiers rather than the photo alone because the same family is sold under several names and revisions.

Official software: [Windows](https://key123.vip/win) · [macOS](https://key123.vip/mac)

Development notes, test captures, protocol references and roadmap: [DEV.md](DEV.md).

