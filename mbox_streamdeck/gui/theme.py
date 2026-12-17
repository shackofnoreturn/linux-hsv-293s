"""Colors, OS light/dark detection and ttk styling for the profile editor."""

from __future__ import annotations

import os
import platform
import subprocess
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

_DARK = {
    "window": "#17191e", "panel": "#1e2127", "card": "#272b33", "field": "#2a2e36",
    "border": "#353a44", "text": "#eceef2", "muted": "#9ba3af", "accent": "#6fc3b8",
    "on_accent": "#0b1f1c", "hover": "#2f343e", "chassis": "#0d0f12", "chassis_edge": "#262a31",
    "tile": "#1b1f26", "tile_edge": "#343a45", "empty_line": "#4d5560", "ok": "#5fd39a",
    "error": "#ff8a80", "warn": "#f5c86b", "feed": "#14161a", "pill": "#262a31",
}

_LIGHT = {
    "window": "#eef1ef", "panel": "#ffffff", "card": "#f5f7f6", "field": "#ffffff",
    "border": "#d3dad6", "text": "#1d2421", "muted": "#5c6762", "accent": "#17675d",
    "on_accent": "#ffffff", "hover": "#e4ece8", "chassis": "#d5dcd8", "chassis_edge": "#bfc9c4",
    "tile": "#e6ebe8", "tile_edge": "#c3cdc8", "empty_line": "#8f9b95", "ok": "#1e7d4a",
    "error": "#b3261e", "warn": "#8a5a00", "feed": "#f7f9f8", "pill": "#ffffff",
}

PALETTES = {True: _DARK, False: _LIGHT}


def palette(dark: bool) -> dict[str, str]:
    return dict(PALETTES[bool(dark)])


def dark_mode(system: str | None = None) -> bool:
    """Follow the desktop light/dark setting. Unknown settings fall back to dark."""
    system = system or platform.system()
    if system == "Windows":
        light = _windows_uses_light_theme()
        if light is not None:
            return not light
    elif system == "Darwin":
        dark = _macos_dark_style()
        if dark is not None:
            return dark
    else:
        dark = _linux_dark_mode()
        if dark is not None:
            return dark
    return True


def _windows_uses_light_theme() -> bool | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return bool(value)
    except (ImportError, OSError, ValueError):
        return None


def _macos_dark_style() -> bool | None:
    try:
        result = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"],
                                capture_output=True, text=True, timeout=1)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode == 0:
        return result.stdout.strip().lower() == "dark"
    return False


def _linux_dark_mode() -> bool | None:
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
    if "dark" in theme:
        return True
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
    return None


def make_fonts(root: tk.Misc) -> dict[str, tkfont.Font]:
    """Named fonts used across the editor. Falls back to the platform default family."""
    family = "Segoe UI" if platform.system() == "Windows" else tkfont.nametofont("TkDefaultFont", root=root).actual("family")
    return {
        "title": tkfont.Font(root=root, family=family, size=15, weight="bold"),
        "heading": tkfont.Font(root=root, family=family, size=11, weight="bold"),
        "body": tkfont.Font(root=root, family=family, size=10),
        "bold": tkfont.Font(root=root, family=family, size=10, weight="bold"),
        "small": tkfont.Font(root=root, family=family, size=9),
        "mono": tkfont.Font(root=root, family="Consolas" if platform.system() == "Windows" else "TkFixedFont", size=9),
    }


def apply_theme(root: tk.Misc, dark: bool, fonts: dict[str, tkfont.Font] | None = None) -> dict[str, str]:
    """Style ttk and option-database widgets for one theme. Returns the palette in use."""
    colors = palette(dark)
    style = ttk.Style(root)
    style.theme_use("clam")
    names = {key: str(value) for key, value in (fonts or {}).items()}
    body = names.get("body", "TkDefaultFont")
    root.configure(background=colors["window"])
    root.option_add("*Font", body)
    root.option_add("*Menu.background", colors["card"])
    root.option_add("*Menu.foreground", colors["text"])
    root.option_add("*Menu.activeBackground", colors["hover"])
    root.option_add("*Menu.activeForeground", colors["text"])
    root.option_add("*TCombobox*Listbox.background", colors["field"])
    root.option_add("*TCombobox*Listbox.foreground", colors["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", colors["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", colors["on_accent"])

    style.configure(".", background=colors["window"], foreground=colors["text"], bordercolor=colors["border"],
                    lightcolor=colors["window"], darkcolor=colors["window"], troughcolor=colors["card"],
                    focuscolor=colors["accent"], insertcolor=colors["text"])
    style.configure("TFrame", background=colors["window"])
    style.configure("Panel.TFrame", background=colors["panel"])
    style.configure("Panel.TLabel", background=colors["panel"], foreground=colors["text"])
    style.configure("TLabel", background=colors["window"], foreground=colors["text"])
    style.configure("Muted.TLabel", background=colors["window"], foreground=colors["muted"])
    style.configure("Panel.Muted.TLabel", background=colors["panel"], foreground=colors["muted"])
    style.configure("Error.TLabel", background=colors["window"], foreground=colors["error"])
    style.configure("Panel.Error.TLabel", background=colors["panel"], foreground=colors["error"])
    style.configure("Heading.TLabel", background=colors["panel"], foreground=colors["text"],
                    font=names.get("heading", "TkDefaultFont"))
    style.configure("Title.TLabel", background=colors["window"], foreground=colors["text"],
                    font=names.get("title", "TkDefaultFont"))
    style.configure("TButton", background=colors["card"], foreground=colors["text"], bordercolor=colors["border"],
                    padding=(10, 5), relief="flat")
    style.map("TButton", background=[("pressed", colors["border"]), ("active", colors["hover"]), ("disabled", colors["window"])],
              foreground=[("disabled", colors["muted"])])
    style.configure("Accent.TButton", background=colors["accent"], foreground=colors["on_accent"],
                    bordercolor=colors["accent"], padding=(12, 5), font=names.get("bold", "TkDefaultFont"))
    style.map("Accent.TButton", background=[("pressed", colors["border"]), ("active", colors["accent"]), ("disabled", colors["border"])],
              foreground=[("disabled", colors["muted"])])
    style.configure("TEntry", fieldbackground=colors["field"], foreground=colors["text"], bordercolor=colors["border"],
                    insertcolor=colors["text"], padding=(6, 4))
    style.map("TEntry", bordercolor=[("focus", colors["accent"])], fieldbackground=[("disabled", colors["card"])])
    style.configure("TSpinbox", fieldbackground=colors["field"], foreground=colors["text"], arrowcolor=colors["text"],
                    bordercolor=colors["border"], padding=(6, 4))
    style.configure("TCombobox", fieldbackground=colors["field"], foreground=colors["text"], background=colors["card"],
                    arrowcolor=colors["text"], bordercolor=colors["border"], padding=(6, 3))
    style.map("TCombobox", fieldbackground=[("readonly", colors["field"]), ("disabled", colors["card"])],
              foreground=[("readonly", colors["text"])], bordercolor=[("focus", colors["accent"])])
    style.configure("TCheckbutton", background=colors["window"], foreground=colors["text"],
                    indicatorbackground=colors["field"], indicatorforeground=colors["accent"])
    style.map("TCheckbutton", background=[("active", colors["window"])])
    style.configure("Panel.TCheckbutton", background=colors["panel"], foreground=colors["text"])
    style.map("Panel.TCheckbutton", background=[("active", colors["panel"])])
    style.configure("Vertical.TScrollbar", background=colors["card"], troughcolor=colors["window"],
                    bordercolor=colors["window"], arrowcolor=colors["muted"])
    style.configure("TSeparator", background=colors["border"])
    style.configure("Pill.TLabel", background=colors["pill"], foreground=colors["text"])
    style.configure("Tool.TMenubutton", background=colors["card"], foreground=colors["text"],
                    bordercolor=colors["border"], arrowcolor=colors["text"], padding=(10, 5))
    style.map("Tool.TMenubutton", background=[("active", colors["hover"]), ("disabled", colors["window"])],
              foreground=[("disabled", colors["muted"])])
    style.configure("Pill.TMenubutton", background=colors["pill"], foreground=colors["text"],
                    bordercolor=colors["pill"], lightcolor=colors["pill"], darkcolor=colors["pill"],
                    arrowcolor=colors["muted"], padding=(10, 4))
    style.map("Pill.TMenubutton", background=[("active", colors["hover"])])
    style.configure("Horizontal.TScale", background=colors["accent"], troughcolor=colors["card"],
                    bordercolor=colors["border"], lightcolor=colors["accent"], darkcolor=colors["accent"])
    return colors
