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

The app starts the device automatically. On a new installation, all 15 Default keys have actions for media, audio, applications, screen locking and fun (a die and a coin). Existing layouts are preserved; to replace Default's keys with these actions, open the **Starter layouts** menu in the Actions panel, choose **Starter** and confirm; Undo restores the previous keys. Select a key, then double-click an action in the Actions panel, press Enter, or drag it onto the key. Use the inspector to set the key's label and picture. Adjust brightness with the slider. Changes save about two seconds after your last edit (**Save** saves immediately) and are applied to the running device.

Choose **Manage** beside the profile picker to create, duplicate, rename, delete, import or export a profile, and switch between profiles with the picker. Deleting a profile asks for confirmation and switches back to Default. Key actions run while the device is started; when you close the editor with the device running, choose whether to keep it running or stop it. The **Clear screens before starting** option in the device status menu erases all key images before the profile is applied.

Each side display can show Off, Clock, Date, Memory, CPU or Audio, where Audio combines mute and playback status. Click a side display to step to the next choice, or pick one from the Shows list in the inspector. The **Command sequence** action runs several commands in order, one per line; each command is parsed as argv-style input and launched without a shell.

To switch layouts from the deck, assign **Other → Switch profile** to a key and enter an existing profile name. Use **Manage → Export profile** and **Manage → Import profile** to move a profile and its images between computers. Imported profiles can run commands, so only import profiles you trust.

Use **Text size** in the top bar to choose Small, Medium or Big for key labels, game results and side widgets. The setting is saved per profile. Text already part of an image is not resized.

Custom commands run with your user account. Only use commands and profiles you trust.

In the Actions panel, **Fun** contains **Roll a die** and **Flip a coin**; pressing a key with one of these actions shows the result on its screen.

**Export diagnostics...** in the device status menu leaves out serial numbers, profiles, commands and input captures by default. It asks before including a previously saved input capture, which can contain device serials and raw input data. Installation also registers the app for desktop-session autostart.

## Local feature helpers

The installed `features.py` module is a command-line helper for timers, stopwatches, world clocks, random dice, coins and choices, and network checks. It uses only the Python standard library. For example:

```sh
python3 ~/.local/share/mbox-streamdeck/features.py timer focus 1500 --kind pomodoro
python3 ~/.local/share/mbox-streamdeck/features.py timer-status focus
python3 ~/.local/share/mbox-streamdeck/features.py stopwatch laundry start
python3 ~/.local/share/mbox-streamdeck/features.py clock Europe/Brussels
python3 ~/.local/share/mbox-streamdeck/features.py random dice
python3 ~/.local/share/mbox-streamdeck/features.py network example.com --port 443
```

Inputs that can contain private data are explicit local files or opt-in commands; no public endpoint or clipboard capture is enabled by default.

