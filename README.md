# M Box Linux Driver

![MiraBox 293S reference product photo](assets/mirabox-293s-official.jpg)

*Official MiraBox product photo for model identification. The unit tested by this project is branded M Box / HSV 2936; enclosure and branding may differ between revisions.*

## What it is

A Linux userspace driver and profile tool for a 15-key Stream Deck-style controller. The tested unit identifies as USB `6603:1014`, manufacturer `HOTSPOTEKUSB`, product `HOTSPOTEKUSB HID DEMO`.

Button presses, brightness and image upload have been tested on the device. Image placement and orientation fixes need further hardware verification.

## Install on Omarchy / Arch Linux

```sh
bash install.sh
```

Run this from the downloaded project directory as your normal user. The installer asks for administrator authentication to install the required Arch packages and device access rule, then opens the app. It does not require a virtual environment. Open **M Box** from your application menu afterwards. If the device is already connected and access is denied, unplug and reconnect it.

## Configure a profile

The app starts the device automatically. Select keys to choose images, set brightness and configure commands. Select **Save profile**, then stop and start the device to apply changes. Leave the window open while using the device.

The optional **Clear screens before starting** setting (or `--initialize`) clears the deck screens before applying the profile. Otherwise, configured images are updated individually and other screens are left intact. Key commands are launched as argument lists (no shell expansion) when the corresponding button is pressed. Only run profiles you trust; commands execute as your Linux user. Do not run the graphical editor with `sudo`.

The profile and copied icons stay in `~/.config/mbox-streamdeck/` (or `$XDG_CONFIG_HOME/mbox-streamdeck/`). An existing checkout profile is copied on first install without overwriting an installed profile.

## Direct controls

```sh
python3 driver.py brightness 60
python3 driver.py set-image 1 1 ./icon.png
python3 driver.py clear-key 1 1
python3 driver.py clear-all
```

`set-image` targets one key and does not clear other keys. `clear-all` erases all 15 screens. Placement for three keys has been observed; the remaining positions and rotation correction still need testing on the device.

## Identify your model

The reference photo is from the [official MiraBox 293S product page](https://mirabox.net/products/mirabox-293s). This project’s tested hardware reports VID/PID `6603:1014` and `HOTSPOTEKUSB HID DEMO`; use those identifiers rather than the photo alone because the same family is sold under several names and revisions.

Official software: [Windows](https://key123.vip/win) · [macOS](https://key123.vip/mac)

Development notes, test captures, protocol references and roadmap: [DEV.md](DEV.md).

