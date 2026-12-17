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

The app starts the device automatically. On a new installation, all 15 Default keys have actions for media, audio, applications, screen locking and games. Existing layouts are preserved; to replace Default's keys with these actions, select Default and choose **Load starter layout**. Select a key to choose a built-in or custom image and an action. Close the built-in picker with **Cancel** or Escape. Adjust brightness with the slider. Changes are saved and applied automatically while the device is running.

Choose **New profile** to create a separate layout, and switch between profiles using the dropdown. To remove the selected profile, choose **Delete profile** and confirm; the app switches back to Default. Keep the app open to use key actions. The optional **Clear screens before starting** setting erases all key images before applying the profile.

Side displays can show Clock, Date, Memory, CPU load, or combined audio mute and playback status. The action picker also supports sequences of commands separated by `||`; each command is parsed as argv-style input and launched without a shell.

The three selectors beside the key grid configure side-display clock, date and memory widgets. To switch layouts from the deck, assign **Other → Switch profile** to a key and enter an existing profile name. Use **Export** and **Import** to move a profile and its images between computers. Imported profiles can run commands, so only import profiles you trust.

Use **Device text size** to choose Small, Medium or Big for key labels, game results and side widgets. The setting is saved per profile. Text already part of an image is not resized.

Custom commands run with your user account. Only use commands and profiles you trust.

Select a key and choose **Configure action...** to browse action categories. Under **Fun**, choose **Roll a die** or **Flip a coin**; pressing that key displays the result on its screen.

Diagnostics exports exclude serial numbers, profiles, commands, and input captures by default. The diagnostics dialog can explicitly include a previously saved input capture when sharing that raw device data is intended. Installation also registers the app for desktop-session autostart.

## Local feature helpers

The installed `features.py` module provides the remaining local feature ideas without requiring extra services. Use it for timers, Pomodoro sessions, stopwatches, world clocks, calendar JSON, configured weather endpoints, quotes, dice, choices, coins, bingo, scores, habits, snippets, opt-in clipboard history, bookmarks, slideshows, animation frames, palettes, and network reachability. For example:

```sh
python3 ~/.local/share/mbox-streamdeck/features.py timer focus 1500 --kind pomodoro
python3 ~/.local/share/mbox-streamdeck/features.py timer-status focus
python3 ~/.local/share/mbox-streamdeck/features.py random dice
```

Inputs that can contain private data are explicit local files or opt-in commands; no public endpoint or clipboard capture is enabled by default.

