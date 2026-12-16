# M Box Linux Driver

![MiraBox 293S reference product photo](icons/mirabox-293s-official.jpg)

Check the model sticker on your device for **HSV 2936**. The picture shows a related MiraBox model; branding can vary. Photo: [MiraBox](https://mirabox.net/products/mirabox-293s).

## What it is

Configure your 15-key M Box stream deck on Linux with custom images, brightness and actions.

## Install on Omarchy / Arch Linux

```sh
bash install.sh
```

Run this from the downloaded project directory as your normal user. The installer asks for administrator authentication to install the required Arch packages and device access rule, then opens the app. It does not require a virtual environment. Open **M Box** from your application menu afterwards. If the device is already connected and access is denied, unplug and reconnect it.

## Configure a profile

The app starts the device automatically. Select a key to choose a built-in or custom image and an action. Adjust brightness with the slider. Changes are saved and applied automatically while the device is running.

Choose **New profile** to create a separate layout, and switch between profiles using the dropdown. Keep the app open to use key actions. The optional **Clear screens before starting** setting erases all key images before applying the profile.

The three selectors beside the key grid configure side-display clock, date and memory widgets. To switch layouts from the deck, assign **Other → Switch profile** to a key and enter an existing profile name. Use **Export** and **Import** to move a profile and its images between computers. Imported profiles can run commands, so only import profiles you trust.

Custom commands run with your user account. Only use commands and profiles you trust.

