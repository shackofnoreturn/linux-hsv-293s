"""Graphical profile editor for the M Box."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
from urllib.parse import urlsplit

from PIL import Image, ImageOps, ImageTk

from configure import _default_profile, _read_profile
from driver import PRODUCT_ID, VENDOR_ID, _find_vendor_interface, discover_device, load_profile

PRESET_ACTIONS = {
    "None": "",
    "Play / pause": "playerctl play-pause",
    "Next track": "playerctl next",
    "Previous track": "playerctl previous",
    "Volume up": "wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%+",
    "Volume down": "wpctl set-volume @DEFAULT_AUDIO_SINK@ 5%-",
    "Mute audio": "wpctl set-mute @DEFAULT_AUDIO_SINK@ toggle",
    "Mute microphone": "wpctl set-mute @DEFAULT_AUDIO_SOURCE@ toggle",
    "Open browser": "xdg-open https://www.google.com",
    "Custom command": None,
}

ACTION_CATEGORIES = {
    "Media": ["Play / pause", "Next track", "Previous track", "Stop playback", "Play", "Pause"],
    "Audio": ["Volume up", "Volume down", "Mute audio", "Mute microphone"],
    "Applications": ["Open browser", "Open website...", "Open application...", "Open files", "Open terminal"],
    "System": ["Lock screen"],
    "Fun": ["Roll a die", "Flip a coin"],
    "Other": ["None", "Switch profile...", "Action sequence...", "Custom command"],
}
PRESET_ACTIONS.update({
    "Open files": "xdg-open ~",
    "Open terminal": "xdg-terminal-exec",
    "Lock screen": "loginctl lock-session",
    "Stop playback": "playerctl stop",
    "Play": "playerctl play",
    "Pause": "playerctl pause",
    "Open website...": None,
    "Open application...": None,
    "Switch profile...": None,
    "Action sequence...": None,
    "Roll a die": None,
    "Flip a coin": None,
})
PRESET_ACTIONS["Open files"] = "xdg-open " + shlex.quote(str(Path.home()))

ICON_CATEGORIES = {
    "Media": ("play", "pause", "next", "previous"),
    "Audio": ("volume-up", "volume-down", "mute", "microphone"),
    "Applications": ("browser", "camera", "folder", "terminal"),
    "Productivity": ("clock", "calendar", "meeting", "chat", "lock", "record"),
}

ACTION_DETAILS = {
    "Play / pause": ("Toggle playback in your media player.", "play"),
    "Next track": ("Skip to the next track.", "next"),
    "Previous track": ("Return to the previous track.", "previous"),
    "Stop playback": ("Stop the current media player.", "pause"),
    "Play": ("Resume playback in your media player.", "play"),
    "Pause": ("Pause the current media player.", "pause"),
    "Volume up": ("Raise the default output volume by 5%.", "volume-up"),
    "Volume down": ("Lower the default output volume by 5%.", "volume-down"),
    "Mute audio": ("Toggle mute on the default audio output.", "mute"),
    "Mute microphone": ("Toggle mute on the default microphone.", "microphone"),
    "Open browser": ("Open your default web browser.", "browser"),
    "Open website...": ("Choose a website to open.", "browser"),
    "Open application...": ("Choose an executable application.", "folder"),
    "Open files": ("Open your home folder.", "folder"),
    "Open terminal": ("Open your default terminal.", "terminal"),
    "Lock screen": ("Lock your desktop session.", "lock"),
    "Roll a die": ("Roll a six-sided die on the key.", "play"),
    "Flip a coin": ("Display heads or tails on the key.", "record"),
    "None": ("Remove the action from this key.", "folder"),
    "Switch profile...": ("Switch to another saved layout.", "folder"),
    "Action sequence...": ("Run a sequence of commands.", "terminal"),
    "Custom command": ("Run an executable with arguments.", "terminal"),
}


def starter_profile() -> dict:
    profile = _default_profile()
    layout = {
        "1-1": "Previous track", "1-2": "Play / pause", "1-3": "Next track", "1-4": "Stop playback", "1-5": "Pause",
        "2-1": "Volume down", "2-2": "Mute audio", "2-3": "Volume up", "2-4": "Open terminal", "2-5": "Lock screen",
        "3-1": "Mute microphone", "3-2": "Open browser", "3-3": "Open files", "3-4": "Roll a die", "3-5": "Flip a coin",
    }
    for position, action in layout.items():
        icon = ACTION_DETAILS[action][1]
        profile["keys"][position] = {
            "label": action,
            "image": str(Path(__file__).parent / "icons" / f"{icon}.png"),
            "command": PRESET_ACTIONS[action],
        }
        if action in ("Roll a die", "Flip a coin"):
            profile["keys"][position]["feature"] = "dice" if action == "Roll a die" else "coin"
    return profile


def default_profile_path() -> Path:
    config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(config_home).expanduser() if config_home and Path(config_home).is_absolute() else Path.home() / ".config"
    return base / "mbox-streamdeck" / "config.json"


def dark_mode() -> bool:
    try:
        result = subprocess.run(
            ["gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop",
             "--object-path", "/org/freedesktop/portal/desktop",
             "--method", "org.freedesktop.portal.Settings.Read",
             "org.freedesktop.appearance", "color-scheme"],
            capture_output=True, text=True, timeout=1, check=True,
        ).stdout
        if "uint32 1" in result:
            return True
        if "uint32 2" in result:
            return False
    except (OSError, subprocess.SubprocessError):
        pass
    theme = os.environ.get("GTK_THEME", "").lower()
    if theme:
        return "dark" in theme
    try:
        result = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            capture_output=True, text=True, timeout=1, check=True,
        ).stdout.lower()
        if "prefer-light" in result:
            return False
        if "prefer-dark" in result:
            return True
        theme = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"],
            capture_output=True, text=True, timeout=1, check=True,
        ).stdout.strip().strip("'\"").lower()
        if theme:
            return "dark" in theme
    except (OSError, subprocess.SubprocessError):
        pass
    return True


def apply_theme(root: tk.Tk, dark: bool) -> dict[str, str]:
    colors = ({"background": "#202124", "surface": "#303237", "foreground": "#f1f3f4",
               "muted": "#45484f", "accent": "#77c6bd", "disabled": "#969ba1"}
              if dark else
              {"background": "#f3f5f4", "surface": "#ffffff", "foreground": "#222725",
               "muted": "#d8dfdc", "accent": "#176b61", "disabled": "#737b78"})
    style = ttk.Style(root)
    native_theme = next((name for name in ("gtk3", "gtk2", "gtk") if name in style.theme_names()), None)
    if native_theme:
        style.theme_use(native_theme)
        native_background = style.lookup("TFrame", "background")
        native_foreground = style.lookup("TLabel", "foreground")
        try:
            red, green, blue = root.winfo_rgb(native_background)
            native_dark = (red * 299 + green * 587 + blue * 114) / 1000 < 32768
        except tk.TclError:
            native_dark = not dark
        if native_background and native_foreground and native_dark == dark:
            colors["background"] = native_background
            colors["foreground"] = native_foreground
            colors["surface"] = style.lookup("TButton", "background") or colors["surface"]
    else:
        style.theme_use("clam")
    root.configure(background=colors["background"])
    root.option_add("*Menu.background", colors["surface"])
    root.option_add("*Menu.foreground", colors["foreground"])
    root.option_add("*Menu.activeBackground", colors["muted"])
    root.option_add("*Menu.activeForeground", colors["foreground"])
    style.configure(".", background=colors["background"], foreground=colors["foreground"])
    style.configure("TFrame", background=colors["background"])
    style.configure("TLabel", background=colors["background"], foreground=colors["foreground"])
    style.configure("TLabelframe", background=colors["background"], foreground=colors["foreground"])
    style.configure("TLabelframe.Label", background=colors["background"], foreground=colors["foreground"])
    style.configure("TButton", background=colors["surface"], foreground=colors["foreground"], padding=5)
    style.map("TButton", background=[("active", colors["muted"])], foreground=[("disabled", colors["disabled"])])
    style.configure("TEntry", fieldbackground=colors["surface"], foreground=colors["foreground"], insertcolor=colors["foreground"])
    style.configure("TCheckbutton", background=colors["background"], foreground=colors["foreground"])
    style.map("TCheckbutton", background=[("active", colors["background"])])
    style.configure("TScale", background=colors["background"], troughcolor=colors["surface"])
    style.configure("TNotebook", background=colors["background"], borderwidth=0)
    style.configure("TNotebook.Tab", background=colors["background"], foreground=colors["foreground"], padding=(14, 8))
    style.map("TNotebook.Tab", background=[("selected", colors["surface"]), ("active", colors["muted"])], foreground=[("selected", colors["foreground"])])
    style.configure("TCombobox", fieldbackground=colors["surface"], foreground=colors["foreground"], background=colors["surface"], arrowcolor=colors["foreground"])
    style.map("TCombobox", fieldbackground=[("readonly", colors["surface"])], foreground=[("readonly", colors["foreground"])])
    root.option_add("*TCombobox*Listbox.background", colors["surface"])
    root.option_add("*TCombobox*Listbox.foreground", colors["foreground"])
    root.option_add("*TCombobox*Listbox.selectBackground", colors["muted"])
    root.option_add("*TCombobox*Listbox.selectForeground", colors["foreground"])
    return colors


def save_profile(path: Path, profile: dict) -> None:
    keys = {}
    for position, entry in profile["keys"].items():
        command = entry.get("command") or None
        if command:
            shlex.split(command)
        image = entry.get("image") or None
        if image:
            source = Path(image).expanduser()
            if not source.is_absolute():
                source = path.parent / source
            if not source.is_file():
                raise ValueError(f"Image for key {position} not found: {source}")
        keys[position] = {"label": entry.get("label", ""), "image": image, "command": command}
        if entry.get("actions"):
            actions = entry["actions"]
            if not isinstance(actions, list) or not actions or any(not isinstance(action, str) or not shlex.split(action) for action in actions):
                raise ValueError(f"Invalid action sequence for key {position}")
            keys[position]["actions"] = actions
        if entry.get("switch_profile"):
            keys[position]["switch_profile"] = entry["switch_profile"]
        if entry.get("feature"):
            keys[position]["feature"] = entry["feature"]

    for position, entry in keys.items():
        if not entry["image"]:
            continue
        source = Path(entry["image"]).expanduser()
        if not source.is_absolute():
            source = path.parent / source
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        destination = path.parent / "icons" / f"key-{position}-{digest}{source.suffix.lower()}"
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.resolve() != destination.resolve():
            shutil.copy2(source, destination)
        entry["image"] = destination.relative_to(path.parent).as_posix()

    result = {"version": 1, "brightness": profile["brightness"], "keys": keys,
              "side_widgets": profile.get("side_widgets", ["Off"] * 3),
              "font_size": profile.get("font_size", "Medium")}
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            json.dump(result, temporary, indent=2)
            temporary.write("\n")
        except Exception:
            temporary_path.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
    profile.update(load_profile(path))


def export_profile(archive_path: Path, profile_path: Path) -> None:
    profile = load_profile(profile_path)
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for position, entry in profile["keys"].items():
            if not entry["image"]:
                continue
            image = Path(entry["image"]).expanduser()
            if not image.is_absolute():
                image = profile_path.parent / image
            if not image.is_file() or image.stat().st_size > 10 * 1024 * 1024:
                raise ValueError(f"Invalid or oversized image for {position}")
            member = f"images/{position}{image.suffix.lower()}"
            archive.write(image, member)
            entry["image"] = member
        archive.writestr("profile.json", json.dumps(profile, indent=2))


def import_profile(archive_path: Path, destination: Path) -> dict:
    with zipfile.ZipFile(archive_path) as archive, tempfile.TemporaryDirectory() as temporary_directory:
        infos = archive.infolist()
        names = [entry.filename for entry in infos]
        if len(infos) > 16 or len(names) != len(set(names)) or sum(entry.file_size for entry in infos) > 50 * 1024 * 1024:
            raise ValueError("Invalid or oversized profile archive")
        if "profile.json" not in names or archive.getinfo("profile.json").file_size > 1024 * 1024:
            raise ValueError("Archive must contain a profile.json file")
        temporary = Path(temporary_directory)
        data = json.loads(archive.read("profile.json"))
        (temporary / "profile.json").write_text(json.dumps(data), encoding="utf-8")
        profile = load_profile(temporary / "profile.json")
        for position, entry in profile["keys"].items():
            member = entry["image"]
            if not member:
                continue
            if not isinstance(member, str) or not member.startswith(f"images/{position}.") or "/" in member[len("images/"):] or "\\" in member or member not in names:
                raise ValueError(f"Invalid image entry for {position}")
            info = archive.getinfo(member)
            if info.file_size > 10 * 1024 * 1024:
                raise ValueError(f"Image too large for {position}")
            image_path = temporary / Path(member).name
            image_path.write_bytes(archive.read(info))
            with Image.open(image_path) as image:
                image.verify()
            entry["image"] = str(image_path)
        save_profile(destination, profile)
        return profile


def diagnostics(input_capture: Path | None = None) -> dict:
    device = discover_device(VENDOR_ID, PRODUCT_ID)
    interface = _find_vendor_interface(device) if device else None
    result = {
        "platform": platform.system(),
        "kernel": platform.release(),
        "python": platform.python_version(),
        "device_detected": device is not None,
        "vendor_interface_detected": interface is not None,
        "vendor_interface_readable_writable": bool(interface and os.access(interface["hidraw"][0]["path"], os.R_OK | os.W_OK)),
        "tools": {name: shutil.which(name) is not None for name in ("playerctl", "wpctl", "xdg-open", "xdg-terminal-exec")},
    }
    if input_capture is not None:
        result["input_capture"] = json.loads(input_capture.read_text(encoding="utf-8"))
    return result


class ProfileEditor:
    def __init__(self, root: tk.Tk, path: Path, profile: dict):
        self.root, self.path, self.profile = root, path, profile
        self.active_path = path
        self.active_profile_file = path.parent / "active-profile"
        try:
            name = self.active_profile_file.read_text(encoding="utf-8").strip()
            if not name or not all(character.isalnum() or character in " -_" for character in name) or not (path.parent / f"profile-{name}.json").is_file():
                name = "Default"
        except OSError:
            name = "Default"
        self.profile_name = tk.StringVar(value=name)
        self.current_profile_name = name
        self.loading = True
        self.save_timer = None
        self.colors = apply_theme(root, dark_mode())
        self.saved_profile = json.dumps(profile, sort_keys=True)
        self.position = "1-1"
        self.process = None
        self.stopping = False
        self.reconnect_timer = None
        self.error_log = None
        self.photos = {}
        self.empty_photo = tk.PhotoImage(width=52, height=52)
        self.buttons = {}
        self.label = tk.StringVar()
        self.command = tk.StringVar()
        self.switch_target = None
        self.action_sequence = None
        self.action = tk.StringVar(value="None")
        self.action_category = tk.StringVar(value="Other")
        self.image = tk.StringVar()
        self.brightness = tk.IntVar(value=profile["brightness"])
        self.font_size = tk.StringVar(value=profile.get("font_size", "Medium"))
        self.side_widgets = [tk.StringVar(value=value) for value in profile.get("side_widgets", ["Off"] * 3)]
        self.initialize = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="Stopped")

        root.title("M Box Configuration")
        root.minsize(720, 440)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        header = ttk.Frame(root, padding=(20, 16))
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(header, text="M BOX", font=("TkDefaultFont", 16, "bold")).pack(side="left")
        ttk.Label(header, textvariable=self.status).pack(side="right")
        self.profile_menu = ttk.Combobox(header, textvariable=self.profile_name, state="readonly", width=18)
        self.profile_menu.pack(side="left", padx=(24, 6))
        self.profile_menu.bind("<<ComboboxSelected>>", self.switch_profile)
        ttk.Button(header, text="New profile", command=self.new_profile).pack(side="left")
        self.delete_profile_button = ttk.Button(header, text="Delete profile", command=self.delete_profile)
        self.delete_profile_button.pack(side="left", padx=(6, 0))
        ttk.Button(header, text="Import", command=self.import_profile).pack(side="left", padx=(6, 0))
        ttk.Button(header, text="Export", command=self.export_profile).pack(side="left", padx=(6, 0))
        ttk.Button(header, text="Diagnostics", command=self.export_diagnostics).pack(side="left", padx=(6, 0))

        content = ttk.Frame(root, padding=(20, 0, 20, 12))
        content.grid(row=1, column=0, sticky="nsew")
        content.columnconfigure(0, weight=3)
        content.columnconfigure(1, weight=2)
        content.rowconfigure(0, weight=1)
        deck = ttk.LabelFrame(content, text="Device layout  |  Side display: experimental", padding=12)
        deck.grid(row=0, column=0, sticky="n", padx=(0, 16))
        for column in range(5):
            deck.columnconfigure(column, weight=0, uniform="key")
        for row in range(3):
            deck.rowconfigure(row, weight=0, uniform="key")
            for column in range(5):
                position = f"{row + 1}-{column + 1}"
                button = tk.Button(deck, compound="top", image=self.empty_photo,
                                   width=86, height=86, wraplength=80,
                                   bg=self.colors["surface"], fg=self.colors["foreground"],
                                   activebackground=self.colors["muted"], activeforeground=self.colors["foreground"],
                                   highlightbackground=self.colors["background"],
                                   command=lambda key=position: self.select_key(key))
                button.grid(row=row, column=column, sticky="nsew", padx=3, pady=3)
                self.buttons[position] = button
            side = ttk.Combobox(deck, textvariable=self.side_widgets[row],
                                values=("Off", "Clock", "Date", "Memory", "CPU", "Audio"), state="readonly", width=8)
            side.grid(row=row, column=5, padx=(12, 3), pady=3)

        panel = ttk.Frame(content)
        panel.grid(row=0, column=1, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        self.heading = ttk.Label(panel, font=("TkDefaultFont", 13, "bold"))
        self.heading.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))
        ttk.Label(panel, text="Label").grid(row=1, column=0, sticky="w")
        ttk.Entry(panel, textvariable=self.label).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(2, 10))
        ttk.Label(panel, text="Image").grid(row=3, column=0, sticky="w")
        ttk.Label(panel, textvariable=self.image, wraplength=230).grid(row=4, column=0, sticky="w", pady=(2, 5))
        image_actions = ttk.Frame(panel)
        image_actions.grid(row=5, column=0, columnspan=2, sticky="w", pady=(0, 10))
        ttk.Button(image_actions, text="Choose image", command=self.choose_image).pack(side="left")
        ttk.Button(image_actions, text="Built-in", command=self.choose_builtin).pack(side="left", padx=6)
        ttk.Button(image_actions, text="Remove", command=self.remove_image).pack(side="left", padx=6)
        ttk.Label(panel, text="Action").grid(row=6, column=0, sticky="w")
        action_summary = ttk.Frame(panel)
        action_summary.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(2, 10))
        ttk.Label(action_summary, textvariable=self.action).pack(side="left")
        ttk.Button(action_summary, text="Configure action...", command=self.open_action_dialog).pack(side="right")
        self.action_dialog = tk.Toplevel(root)
        self.action_dialog.withdraw()
        self.action_dialog.title("Configure action")
        self.action_dialog.transient(root)
        self.action_dialog.protocol("WM_DELETE_WINDOW", self.action_dialog.withdraw)
        self.action_dialog.geometry("760x560")
        self.action_dialog.minsize(620, 460)
        self.action_dialog.columnconfigure(0, weight=1)
        self.action_dialog.rowconfigure(1, weight=1)
        action_header = ttk.Frame(self.action_dialog, padding=(20, 16, 20, 12))
        action_header.grid(row=0, column=0, sticky="ew")
        ttk.Label(action_header, text="Choose an action", font=("TkDefaultFont", 15, "bold")).pack(side="left")
        ttk.Button(action_header, text="Done", command=self.action_dialog.withdraw).pack(side="right")
        self.action_tabs = ttk.Notebook(self.action_dialog)
        self.action_tabs.grid(row=1, column=0, sticky="nsew", padx=20)
        self.action_tiles = {}
        self.action_photos = {}
        for category, actions in ACTION_CATEGORIES.items():
            tab = ttk.Frame(self.action_tabs, padding=12)
            self.action_tabs.add(tab, text=category)
            tab.columnconfigure((0, 1), weight=1, uniform="action")
            for index, name in enumerate(actions):
                description, icon = ACTION_DETAILS[name]
                with Image.open(Path(__file__).parent / "icons" / f"{icon}.png") as source:
                    photo = ImageTk.PhotoImage(ImageOps.fit(source.convert("RGB"), (52, 52)))
                self.action_photos[name] = photo
                button = tk.Button(tab, image=photo, compound="left", anchor="w", justify="left",
                                   text=f"{name.rstrip('.')}\n{description}", wraplength=230,
                                   padx=12, pady=10, relief="flat", bd=0,
                                   bg=self.colors["surface"], fg=self.colors["foreground"],
                                   activebackground=self.colors["muted"], activeforeground=self.colors["foreground"],
                                   highlightthickness=1, highlightbackground=self.colors["muted"],
                                   command=lambda selected=name: self.choose_action(selected))
                button.grid(row=index // 2, column=index % 2, sticky="nsew", padx=4, pady=4, ipady=4)
                self.action_tiles[name] = button
        action_footer = ttk.Frame(self.action_dialog, padding=(20, 12, 20, 16))
        action_footer.grid(row=2, column=0, sticky="ew")
        action_footer.columnconfigure(0, weight=1)
        ttk.Label(action_footer, text="Custom command").grid(row=0, column=0, sticky="w")
        self.command_entry = ttk.Entry(action_footer, textvariable=self.command)
        self.command_entry.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        ttk.Button(panel, text="Remove key", command=self.remove_key).grid(row=9, column=0, sticky="w")
        ttk.Separator(panel).grid(row=10, column=0, columnspan=2, sticky="ew", pady=12)
        ttk.Label(panel, text="Brightness").grid(row=11, column=0, sticky="w")
        tk.Scale(panel, from_=0, to=100, resolution=5, orient="horizontal",
             variable=self.brightness, showvalue=False, bg=self.colors["background"],
             fg=self.colors["foreground"], highlightthickness=0,
             troughcolor=self.colors["surface"]).grid(row=12, column=0, sticky="ew")
        ttk.Label(panel, textvariable=self.brightness, width=4).grid(row=12, column=1)
        ttk.Checkbutton(panel, text="Clear screens before starting", variable=self.initialize).grid(row=13, column=0, columnspan=2, sticky="w", pady=(12, 0))
        self.starter_button = ttk.Button(panel, text="Load starter layout", command=self.load_starter_layout)
        self.starter_button.grid(row=14, column=0, columnspan=2, sticky="w", pady=(12, 0))
        ttk.Label(panel, text="Device text size").grid(row=15, column=0, sticky="w", pady=(12, 2))
        ttk.Combobox(panel, textvariable=self.font_size, values=("Small", "Medium", "Big"), state="readonly", width=12).grid(row=16, column=0, sticky="w")
        self.refresh_profiles()

        footer = ttk.Frame(root, padding=(20, 0, 20, 16))
        footer.grid(row=2, column=0, sticky="ew")
        ttk.Button(footer, text="Save profile", command=self.save).pack(side="left")
        self.start_button = ttk.Button(footer, text="Start device", command=self.start)
        self.start_button.pack(side="right")
        self.stop_button = ttk.Button(footer, text="Stop", command=self.stop, state="disabled")
        self.stop_button.pack(side="right", padx=8)
        self.load_selection()
        self.refresh_grid()
        self.loading = False
        for variable in (self.label, self.command, self.image, self.brightness, self.font_size, *self.side_widgets):
            variable.trace_add("write", self.schedule_save)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def profile_file(self, name):
        return self.active_path.parent / f"profile-{name}.json"

    def export_diagnostics(self):
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".json", filetypes=[("Diagnostics", "*.json")])
        if path:
            try:
                capture = None
                if messagebox.askyesno("Include input capture?", "Include a previously saved HID input capture? It may contain device serials and raw input data.", parent=self.root):
                    capture_path = filedialog.askopenfilename(parent=self.root, filetypes=[("Input capture", "*.json")])
                    if capture_path:
                        capture = Path(capture_path)
                Path(path).write_text(json.dumps(diagnostics(capture), indent=2) + "\n", encoding="utf-8")
            except (OSError, ValueError, json.JSONDecodeError) as error:
                messagebox.showerror("Diagnostics failed", str(error), parent=self.root)

    def export_profile(self):
        if not self.save():
            return
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".zip", filetypes=[("Profile archive", "*.zip")])
        if path:
            try:
                export_profile(Path(path), self.profile_file(self.current_profile_name))
            except (OSError, ValueError, zipfile.BadZipFile) as error:
                messagebox.showerror("Export failed", str(error), parent=self.root)

    def import_profile(self):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("Profile archive", "*.zip")])
        if not path:
            return
        name = simpledialog.askstring("Import profile", "New profile name:", parent=self.root)
        if not name:
            return
        name = name.strip()
        if not name or not all(character.isalnum() or character in " -_" for character in name) or name == "Default" or self.profile_file(name).exists():
            messagebox.showerror("Invalid profile", "Choose a unique profile name.", parent=self.root)
            return
        if not messagebox.askyesno("Import profile", "Profiles can contain commands that run when keys are pressed. Import only profiles you trust. Continue?", parent=self.root):
            return
        try:
            import_profile(Path(path), self.profile_file(name))
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
            messagebox.showerror("Import failed", str(error), parent=self.root)
            return
        self.refresh_profiles()
        self.profile_name.set(name)
        self.switch_profile()

    def refresh_profiles(self):
        names = {"Default"}
        names.update(path.stem.removeprefix("profile-") for path in self.active_path.parent.glob("profile-*.json"))
        self.profile_menu.config(values=sorted(names))
        self.delete_profile_button.config(state="disabled" if self.current_profile_name == "Default" else "normal")
        self.starter_button.config(state="normal" if self.current_profile_name == "Default" else "disabled")

    def load_starter_layout(self):
        if self.current_profile_name != "Default":
            return
        if not messagebox.askyesno("Load starter layout", "Replace the keys in the Default profile with the starter layout?", parent=self.root):
            return
        self.profile["keys"] = starter_profile()["keys"]
        self.load_selection()
        self.save()

    def delete_profile(self):
        name = self.current_profile_name
        if name == "Default":
            return
        if not messagebox.askyesno(
            "Delete profile",
            f"Delete profile '{name}' and switch to Default? Keys that switch to this profile will no longer work.",
            parent=self.root,
        ):
            return
        self.profile_name.set("Default")
        if not self.switch_profile():
            return
        try:
            self.profile_file(name).unlink()
        except OSError as error:
            messagebox.showerror("Could not delete profile", str(error), parent=self.root)
        self.refresh_profiles()

    def new_profile(self):
        name = simpledialog.askstring("New profile", "Profile name:", parent=self.root)
        if not name:
            return
        name = name.strip()
        if not name or not all(character.isalnum() or character in " -_" for character in name) or self.profile_file(name).exists() or name == "Default":
            messagebox.showerror("Invalid profile", "Choose a unique name using letters, numbers, spaces, hyphens or underscores.", parent=self.root)
            return
        if not self.save():
            return
        self.profile_name.set(name)
        self.current_profile_name = name
        self.profile = _default_profile()
        self.loading = True
        self.brightness.set(self.profile["brightness"])
        self.font_size.set(self.profile.get("font_size", "Medium"))
        for variable in self.side_widgets:
            variable.set("Off")
        self.load_selection()
        self.loading = False
        if self.save():
            self.refresh_profiles()
            self.profile_name.set(name)

    def switch_profile(self, event=None):
        name = self.profile_name.get()
        self.profile_name.set(self.current_profile_name)
        if not self.save():
            return False
        self.profile_name.set(name)
        try:
            profile = _read_profile(self.profile_file(name)) if self.profile_file(name).exists() else _default_profile()
        except ValueError as error:
            self.profile_name.set(self.current_profile_name)
            messagebox.showerror("Could not load profile", str(error), parent=self.root)
            return False
        self.current_profile_name = name
        self.profile = profile
        self.loading = True
        self.brightness.set(profile["brightness"])
        self.font_size.set(profile.get("font_size", "Medium"))
        for variable, value in zip(self.side_widgets, profile.get("side_widgets", ["Off"] * 3)):
            variable.set(value)
        self.load_selection()
        self.loading = False
        saved = self.save()
        self.refresh_profiles()
        return saved

    def schedule_save(self, *args):
        if self.loading:
            return
        if self.save_timer is not None:
            self.root.after_cancel(self.save_timer)
        self.save_timer = self.root.after(500, self.autosave)

    def autosave(self):
        self.save_timer = None
        self.save(interactive=False)

    def action_selected(self, event=None):
        if self.action.get() in ("Roll a die", "Flip a coin"):
            self.switch_target = None
            self.action_sequence = None
            self.command_entry.config(state="disabled")
            self.command.set("")
            self.schedule_save()
            return
        if self.action.get() == "Switch profile...":
            names = list(self.profile_menu.cget("values"))
            target = simpledialog.askstring("Switch profile", "Profile name (available: " + ", ".join(names) + "):", parent=self.root)
            if target not in names:
                self.load_selection()
                if target:
                    messagebox.showerror("Unknown profile", "Choose an existing profile name.", parent=self.root)
                return
            self.switch_target = target
            self.action_sequence = None
            self.command.set("")
            self.command_entry.config(state="disabled")
            self.schedule_save()
            return
        if self.action.get() == "Action sequence...":
            raw = simpledialog.askstring("Action sequence", "Commands separated by ||:", parent=self.root)
            actions = [item.strip() for item in raw.split("||")] if raw else []
            try:
                if not actions or any(not shlex.split(action) for action in actions):
                    raise ValueError
            except ValueError:
                self.load_selection()
                if raw:
                    messagebox.showerror("Invalid action sequence", "Enter one or more non-empty commands separated by ||.", parent=self.root)
                return
            self.action_sequence = actions
            self.switch_target = None
            self.command.set("")
            self.command_entry.config(state="disabled")
            self.schedule_save()
            return
        self.switch_target = None
        self.action_sequence = None
        if self.action.get() == "Open application...":
            path = filedialog.askopenfilename(parent=self.root, title="Choose an application", initialdir="/usr/bin")
            if not path:
                self.load_selection()
                return
            if not Path(path).is_file() or not os.access(path, os.X_OK):
                messagebox.showerror("Invalid application", "Select an executable file.", parent=self.root)
                self.load_selection()
                return
            self.command.set(shlex.quote(path))
            self.command_entry.config(state="disabled")
            return
        if self.action.get() == "Open website...":
            address = simpledialog.askstring("Open website", "Website URL:", parent=self.root)
            parsed = urlsplit(address.strip()) if address else None
            if not parsed or parsed.scheme not in ("http", "https") or not parsed.netloc:
                self.load_selection()
                if address:
                    messagebox.showerror("Invalid URL", "Enter a complete http:// or https:// URL.", parent=self.root)
                return
            self.command.set("xdg-open " + shlex.quote(address.strip()))
            self.command_entry.config(state="disabled")
            return
        command = PRESET_ACTIONS[self.action.get()]
        self.command_entry.config(state="normal" if command is None else "disabled")
        if command is not None:
            self.command.set(command)

    def category_selected(self, event=None):
        choices = ACTION_CATEGORIES[self.action_category.get()]
        self.action.set(choices[0])
        self.action_selected()

    def update_action_selection(self):
        for name, button in self.action_tiles.items():
            button.config(highlightbackground=self.colors["accent"] if name == self.action.get() else self.colors["muted"])

    def choose_action(self, name):
        self.action.set(name)
        self.action_selected()
        if self.action.get() == name and name != "None" and not self.image.get():
            self.image.set(str(Path(__file__).parent / "icons" / f"{ACTION_DETAILS[name][1]}.png"))
        self.update_action_selection()
        self.action_dialog.lift()

    def open_action_dialog(self):
        self.action_dialog.update_idletasks()
        self.root.update_idletasks()
        width = min(760, max(620, self.root.winfo_screenwidth() - 40))
        height = min(560, max(460, self.root.winfo_screenheight() - 40))
        left = self.root.winfo_rootx() + (self.root.winfo_width() - width) // 2
        top = self.root.winfo_rooty() + (self.root.winfo_height() - height) // 2
        categories = list(ACTION_CATEGORIES)
        self.action_tabs.select(categories.index(self.action_category.get()))
        self.update_action_selection()
        self.action_dialog.geometry(f"{width}x{height}+{max(0, left)}+{max(0, top)}")
        self.action_dialog.deiconify()
        self.action_dialog.lift()

    def remember_selection(self):
        entry = {"label": self.label.get(), "image": self.image.get() or None,
                 "command": self.command.get() or None}
        if self.switch_target:
            entry["switch_profile"] = self.switch_target
        if self.action_sequence:
            entry["command"] = None
            entry["actions"] = self.action_sequence
        if self.action.get() in ("Roll a die", "Flip a coin"):
            entry["feature"] = "dice" if self.action.get() == "Roll a die" else "coin"
        if any(entry.values()):
            self.profile["keys"][self.position] = entry
        else:
            self.profile["keys"].pop(self.position, None)

    def load_selection(self):
        was_loading = self.loading
        self.loading = True
        entry = self.profile["keys"].get(self.position, {})
        self.switch_target = entry.get("switch_profile")
        self.action_sequence = entry.get("actions")
        self.heading.config(text=f"Key {self.position}")
        self.label.set(entry.get("label") or "")
        self.image.set(entry.get("image") or "")
        self.command.set(entry.get("command") or "")
        command = self.command.get()
        feature_action = {"dice": "Roll a die", "coin": "Flip a coin"}.get(entry.get("feature"))
        self.action.set(feature_action or ("Switch profile..." if self.switch_target else "Action sequence..." if self.action_sequence else next((name for name, value in PRESET_ACTIONS.items() if value == command), "Custom command")))
        category = next(name for name, actions in ACTION_CATEGORIES.items() if self.action.get() in actions)
        self.action_category.set(category)
        self.command_entry.config(state="normal" if self.action.get() == "Custom command" else "disabled")
        self.update_action_selection()
        self.loading = was_loading

    def select_key(self, position):
        self.remember_selection()
        self.position = position
        self.load_selection()
        self.refresh_grid()

    def refresh_grid(self):
        for position, button in self.buttons.items():
            entry = self.profile["keys"].get(position, {})
            image_path = entry.get("image")
            photo = None
            if image_path:
                path = Path(image_path).expanduser()
                if not path.is_absolute():
                    path = self.path.parent / path
                try:
                    with Image.open(path) as source:
                        thumbnail = ImageOps.fit(source.convert("RGB"), (52, 52))
                    photo = ImageTk.PhotoImage(thumbnail)
                except (OSError, ValueError):
                    pass
            self.photos[position] = photo
            button.config(image=photo or self.empty_photo, text=entry.get("label") or position,
                          relief="sunken" if position == self.position else "raised",
                          highlightthickness=2 if position == self.position else 0,
                          highlightcolor=self.colors["accent"],
                          highlightbackground=self.colors["accent"] if position == self.position else self.colors["background"])

    def choose_builtin(self):
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title("Choose an icon")
        dialog.transient(self.root)
        dialog.configure(bg=self.colors["background"])
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        footer = ttk.Frame(dialog, padding=(16, 0, 16, 16))
        footer.pack(side="bottom", fill="x")
        ttk.Button(footer, text="Cancel", command=dialog.destroy).pack(side="right")
        tabs = ttk.Notebook(dialog)
        tabs.pack(fill="both", expand=True, padx=16, pady=16)
        dialog.photos = []
        for category, names in ICON_CATEGORIES.items():
            frame = ttk.Frame(tabs, padding=12)
            tabs.add(frame, text=category)
            for index, name in enumerate(names):
                path = Path(__file__).parent / "icons" / f"{name}.png"
                try:
                    with Image.open(path) as image:
                        photo = ImageTk.PhotoImage(ImageOps.fit(image.convert("RGB"), (64, 64)))
                except OSError:
                    continue
                dialog.photos.append(photo)
                def select_icon(selected=path):
                    self.image.set(str(selected))
                    self.remember_selection()
                    self.refresh_grid()
                    dialog.destroy()
                ttk.Button(frame, image=photo, text=name.replace("-", " ").title(), compound="top", command=select_icon).grid(row=index // 4, column=index % 4, padx=4, pady=4)
        dialog.update_idletasks()
        self.root.update_idletasks()
        left = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_reqwidth()) // 2
        top = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_reqheight()) // 2
        dialog.geometry(f"+{max(0, left)}+{max(0, top)}")
        dialog.deiconify()
        dialog.focus_set()

    def choose_image(self, initial_dir=None):
        path = filedialog.askopenfilename(parent=self.root, title="Choose key image",
                                          initialdir=str(initial_dir) if initial_dir else None,
                                          filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"), ("All files", "*")])
        if path:
            try:
                with Image.open(path) as image:
                    image.verify()
            except (OSError, ValueError) as error:
                messagebox.showerror("Invalid image", str(error), parent=self.root)
                return
            self.image.set(path)
            self.remember_selection()
            self.refresh_grid()

    def remove_image(self):
        self.image.set("")
        self.remember_selection()
        self.refresh_grid()

    def remove_key(self):
        self.profile["keys"].pop(self.position, None)
        self.load_selection()
        self.refresh_grid()
        self.schedule_save()

    def save(self, interactive=True):
        self.remember_selection()
        self.profile["brightness"] = self.brightness.get()
        self.profile["font_size"] = self.font_size.get()
        self.profile["side_widgets"] = [variable.get() for variable in self.side_widgets]
        try:
            save_profile(self.profile_file(self.current_profile_name), self.profile)
            save_profile(self.active_path, self.profile)
            self.active_profile_file.write_text(self.current_profile_name + "\n", encoding="utf-8")
        except (OSError, ValueError) as error:
            self.status.set(f"Not saved: {error}")
            if interactive:
                messagebox.showerror("Could not save profile", str(error), parent=self.root)
            return False
        self.loading = True
        self.image.set(self.profile["keys"].get(self.position, {}).get("image") or "")
        self.loading = False
        self.refresh_grid()
        self.saved_profile = json.dumps(self.profile, sort_keys=True)
        self.status.set("Device running" if self.process is not None and self.process.poll() is None else "Profile saved")
        return True

    def start(self, reconnect=False):
        self.reconnect_timer = None
        if not self.save():
            return
        arguments = [sys.executable, str(Path(__file__).with_name("driver.py")), "run", str(self.path)]
        if self.initialize.get() and not reconnect:
            if not messagebox.askyesno("Clear screens?", "Starting will clear all key screens first. Continue?", parent=self.root):
                return
            arguments.append("--initialize")
        try:
            self.error_log = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
            self.process = subprocess.Popen(arguments, stdout=subprocess.DEVNULL, stderr=self.error_log)
        except OSError as error:
            if self.error_log:
                self.error_log.close()
                self.error_log = None
            messagebox.showerror("Could not start device", str(error), parent=self.root)
            return
        self.start_button.config(state="disabled")
        self.stop_button.config(state="normal")
        self.status.set("Device running")
        self.root.after(500, self.check_process)

    def check_process(self):
        if self.process is None:
            return
        result = self.process.poll()
        if result is None:
            self.check_profile_switch_request()
            self.root.after(500, self.check_process)
            return
        self.error_log.seek(0)
        error = self.error_log.read().strip()
        self.error_log.close()
        self.error_log = None
        self.process = None
        self.start_button.config(state="normal")
        self.stop_button.config(state="disabled")
        self.status.set("Stopped")
        was_stopping = self.stopping
        self.stopping = False
        if result != 0 and not was_stopping:
            if any(reason in error.lower() for reason in ("was not found", "no such device", "device disconnected")):
                self.status.set("Device disconnected; reconnecting...")
                self.start_button.config(state="disabled")
                self.stop_button.config(state="normal")
                self.reconnect_timer = self.root.after(2000, lambda: self.start(reconnect=True))
                return
            if "Permission denied opening" in error:
                error += "\n\nReconnect the device after installation. If access is still denied, check that your desktop session is active."
            messagebox.showerror("Device stopped", error or f"Driver exited with status {result}.", parent=self.root)

    def check_profile_switch_request(self):
        request = self.active_path.parent / "profile-switch-request"
        try:
            target = request.read_text(encoding="utf-8").strip()
            request.unlink()
        except FileNotFoundError:
            return
        except OSError as error:
            self.status.set(f"Profile switch failed: {error}")
            return
        if target not in self.profile_menu.cget("values"):
            self.status.set(f"Profile not found: {target}")
            return
        if target != self.current_profile_name:
            self.profile_name.set(target)
            self.switch_profile()

    def stop(self):
        if self.reconnect_timer is not None:
            self.root.after_cancel(self.reconnect_timer)
            self.reconnect_timer = None
            self.status.set("Stopped")
            self.start_button.config(state="normal")
            self.stop_button.config(state="disabled")
        if self.process is not None:
            self.stopping = True
            if self.process.poll() is None:
                self.process.terminate()
            self.status.set("Stopping...")

    def close(self):
        if self.reconnect_timer is not None:
            self.root.after_cancel(self.reconnect_timer)
            self.reconnect_timer = None
        if self.save_timer is not None:
            self.root.after_cancel(self.save_timer)
            self.save_timer = None
            if not self.save():
                return
        self.remember_selection()
        self.profile["brightness"] = self.brightness.get()
        if json.dumps(self.profile, sort_keys=True) != self.saved_profile:
            answer = messagebox.askyesnocancel("Unsaved changes", "Save profile changes before closing?", parent=self.root)
            if answer is None or (answer and not self.save()):
                return
        if self.process is not None and self.process.poll() is None:
            if not messagebox.askyesno("Stop device?", "Closing will stop key actions. Continue?", parent=self.root):
                return
            self.process.terminate()
        self.root.destroy()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Graphical M Box profile editor.")
    parser.add_argument("--config", type=Path, default=default_profile_path())
    args = parser.parse_args(argv)
    path = args.config.expanduser().resolve()
    try:
        profile = _read_profile(path) if path.exists() else starter_profile()
        root = tk.Tk()
    except (ValueError, tk.TclError) as error:
        print(f"Could not open graphical editor: {error}", file=sys.stderr)
        return 1
    editor = ProfileEditor(root, path, profile)
    root.after(100, editor.start)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

