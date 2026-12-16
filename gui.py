"""Graphical profile editor for the M Box."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageOps, ImageTk

from configure import _default_profile, _read_profile
from driver import load_profile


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
    style.theme_use("clam")
    root.configure(background=colors["background"])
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

    for position, entry in keys.items():
        if not entry["image"]:
            continue
        source = Path(entry["image"]).expanduser()
        if not source.is_absolute():
            source = path.parent / source
        destination = path.parent / "icons" / f"key-{position}{source.suffix.lower()}"
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.resolve() != destination.resolve():
            shutil.copy2(source, destination)
        entry["image"] = destination.relative_to(path.parent).as_posix()

    result = {"version": 1, "brightness": profile["brightness"], "keys": keys}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    profile.update(load_profile(path))


class ProfileEditor:
    def __init__(self, root: tk.Tk, path: Path, profile: dict):
        self.root, self.path, self.profile = root, path, profile
        self.colors = apply_theme(root, dark_mode())
        self.saved_profile = json.dumps(profile, sort_keys=True)
        self.position = "1-1"
        self.process = None
        self.error_log = None
        self.photos = {}
        self.empty_photo = tk.PhotoImage(width=52, height=52)
        self.buttons = {}
        self.label = tk.StringVar()
        self.command = tk.StringVar()
        self.image = tk.StringVar()
        self.brightness = tk.IntVar(value=profile["brightness"])
        self.initialize = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="Stopped")

        root.title("M Box Configuration")
        root.minsize(720, 440)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)
        header = ttk.Frame(root, padding=(20, 16))
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(header, text="M Box", font=("TkDefaultFont", 18, "bold")).pack(side="left")
        ttk.Label(header, textvariable=self.status).pack(side="right")

        content = ttk.Frame(root, padding=(20, 0, 20, 12))
        content.grid(row=1, column=0, sticky="nsew")
        content.columnconfigure(0, weight=3)
        content.columnconfigure(1, weight=2)
        content.rowconfigure(0, weight=1)
        deck = ttk.LabelFrame(content, text="Keys", padding=12)
        deck.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        for column in range(5):
            deck.columnconfigure(column, weight=1, uniform="key")
        for row in range(3):
            deck.rowconfigure(row, weight=1, uniform="key")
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
        ttk.Button(image_actions, text="Remove", command=self.remove_image).pack(side="left", padx=6)
        ttk.Label(panel, text="Command").grid(row=6, column=0, sticky="w")
        ttk.Entry(panel, textvariable=self.command).grid(row=7, column=0, columnspan=2, sticky="ew", pady=(2, 10))
        ttk.Button(panel, text="Remove key", command=self.remove_key).grid(row=8, column=0, sticky="w")
        ttk.Separator(panel).grid(row=9, column=0, columnspan=2, sticky="ew", pady=12)
        ttk.Label(panel, text="Brightness").grid(row=10, column=0, sticky="w")
        ttk.Scale(panel, from_=0, to=100, variable=self.brightness).grid(row=11, column=0, sticky="ew")
        ttk.Label(panel, textvariable=self.brightness, width=4).grid(row=11, column=1)
        ttk.Checkbutton(panel, text="Clear screens before starting", variable=self.initialize).grid(row=12, column=0, columnspan=2, sticky="w", pady=(12, 0))

        footer = ttk.Frame(root, padding=(20, 0, 20, 16))
        footer.grid(row=2, column=0, sticky="ew")
        ttk.Button(footer, text="Save profile", command=self.save).pack(side="left")
        self.start_button = ttk.Button(footer, text="Start device", command=self.start)
        self.start_button.pack(side="right")
        self.stop_button = ttk.Button(footer, text="Stop", command=self.stop, state="disabled")
        self.stop_button.pack(side="right", padx=8)
        self.load_selection()
        self.refresh_grid()
        root.protocol("WM_DELETE_WINDOW", self.close)

    def remember_selection(self):
        entry = {"label": self.label.get(), "image": self.image.get() or None,
                 "command": self.command.get() or None}
        if any(entry.values()):
            self.profile["keys"][self.position] = entry
        else:
            self.profile["keys"].pop(self.position, None)

    def load_selection(self):
        entry = self.profile["keys"].get(self.position, {})
        self.heading.config(text=f"Key {self.position}")
        self.label.set(entry.get("label") or "")
        self.image.set(entry.get("image") or "")
        self.command.set(entry.get("command") or "")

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

    def choose_image(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose key image",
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

    def save(self):
        self.remember_selection()
        self.profile["brightness"] = self.brightness.get()
        try:
            save_profile(self.path, self.profile)
        except (OSError, ValueError) as error:
            messagebox.showerror("Could not save profile", str(error), parent=self.root)
            return False
        self.load_selection()
        self.refresh_grid()
        self.saved_profile = json.dumps(self.profile, sort_keys=True)
        self.status.set("Profile saved")
        return True

    def start(self):
        if not self.save():
            return
        arguments = [sys.executable, str(Path(__file__).with_name("driver.py")), "run", str(self.path)]
        if self.initialize.get():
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
        if result != 0:
            if "Permission denied opening" in error:
                error += "\n\nReconnect the device after installation. If access is still denied, check that your desktop session is active."
            messagebox.showerror("Device stopped", error or f"Driver exited with status {result}.", parent=self.root)

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            self.status.set("Stopping...")

    def close(self):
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
        profile = _read_profile(path) if path.exists() else _default_profile()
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

