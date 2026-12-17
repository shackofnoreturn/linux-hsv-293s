#!/usr/bin/env bash
set -euo pipefail

if [[ $# -gt 1 || ( $# -eq 1 && $1 != --no-launch ) ]]; then
    printf '%s\n' 'Usage: bash install.sh [--no-launch]' >&2
    exit 2
fi

if [[ $(id -u) -eq 0 ]]; then
    printf '%s\n' 'Run this installer as your normal desktop user, not with sudo.' >&2
    exit 1
fi
if ! command -v pacman >/dev/null; then
    printf '%s\n' 'This installer currently supports Arch Linux and Omarchy.' >&2
    exit 1
fi

source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
app_dir="$HOME/.local/share/mbox-streamdeck"
desktop_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
autostart_dir="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/mbox-streamdeck"

printf '%s\n' 'Installing dependencies and device permissions (administrator authentication required)...'
sudo pacman -S --needed --noconfirm python python-pillow python-hidapi tk playerctl wireplumber xdg-utils xdg-terminal-exec
sudo install -m 644 "$source_dir/70-mbox-streamdeck.rules" /etc/udev/rules.d/70-mbox-streamdeck.rules
sudo udevadm control --reload-rules
sudo udevadm trigger --action=add --subsystem-match=hidraw --property-match=ID_VENDOR_ID=6603 --property-match=ID_MODEL_ID=1014
sudo udevadm settle

mkdir -p "$app_dir" "$desktop_dir" "$autostart_dir" "$config_dir"
rm -rf "$app_dir/mbox_streamdeck"
# Flat modules from earlier installs; the package replaces them.
rm -f "$app_dir"/actions.py "$app_dir"/capture_input.py "$app_dir"/deck_features.py "$app_dir"/deck_runtime.py "$app_dir"/deck_types.py "$app_dir"/effects.py "$app_dir"/key_render.py "$app_dir"/gui_*.py
tar -C "$source_dir" --exclude=__pycache__ -cf - mbox_streamdeck | tar -C "$app_dir" -xf -
install -m 644 "$source_dir/gui.py" "$source_dir/driver.py" "$source_dir/configure.py" "$source_dir/features.py" "$app_dir/"
mkdir -p "$app_dir/icons"
install -m 644 "$source_dir/icons/"*.png "$app_dir/icons/"
if [[ ! -e "$config_dir/config.json" && -f "$source_dir/config.json" ]]; then
    cp -n "$source_dir/config.json" "$config_dir/config.json"
    if [[ -d "$source_dir/icons" ]]; then
        cp -rn "$source_dir/icons" "$config_dir/"
    fi
fi
desktop_app_dir=${app_dir//%/%%}
desktop_app_dir=${desktop_app_dir//\\/\\\\}
desktop_app_dir=${desktop_app_dir//\"/\\\"}
desktop_app_dir=${desktop_app_dir//\$/\\\$}
desktop_app_dir=${desktop_app_dir//\`/\\\`}
printf '[Desktop Entry]\nType=Application\nName=M Box\nComment=Configure the M Box stream deck\nExec=/usr/bin/python3 "%s/gui.py"\nIcon=input-keyboard\nTerminal=false\nCategories=Utility;Settings;\n' "$desktop_app_dir" > "$desktop_dir/mbox-streamdeck.desktop"
printf '[Desktop Entry]\nType=Application\nName=M Box\nComment=Start M Box in the desktop session\nExec=/usr/bin/python3 "%s/gui.py"\nIcon=input-keyboard\nTerminal=false\nX-GNOME-Autostart-enabled=true\n' "$desktop_app_dir" > "$autostart_dir/mbox-streamdeck.desktop"

if [[ ${1:-} == --no-launch ]]; then
    printf '%s\n' 'Installation complete. Open M Box from your application menu.'
    exit 0
fi
printf '%s\n' 'Installation complete. Starting M Box...'
exec /usr/bin/python3 "$app_dir/gui.py"

