"""Carries out deck effects as argv-only desktop commands. Nothing here starts a shell."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from threading import Thread
from typing import Any
from urllib.parse import urlsplit

from mbox_streamdeck.runtime.deck_types import Effect
from mbox_streamdeck.runtime.features import reachable

Tools = tuple[tuple[str, ...], ...]

CLIPBOARD_TOOLS: Tools = (("wl-copy",), ("xclip", "-selection", "clipboard"), ("xsel", "--clipboard", "--input"))
TYPING_TOOLS: Tools = (("wtype", "--"), ("xdotool", "type", "--clearmodifiers", "--"))
SOUND_TOOLS: Tools = (("pw-play",), ("paplay",), ("aplay", "-q"))
NOTIFY_TOOLS: Tools = (("notify-send",),)
OPEN_TOOLS: Tools = (("xdg-open",),)


def execute(
    effect: Effect,
    *,
    cwd: str | Path | None = None,
    on_result: Callable[[dict[str, Any]], None] | None = None,
    launch: Callable[..., Any] | None = None,
    find: Callable[[str], str | None] | None = None,
) -> str | None:
    """Start the program for an effect. Returns the program name when one was started."""
    launch = launch or subprocess.Popen
    find = find or shutil.which
    kind, value = effect.kind, effect.value
    if kind == "run":
        return _start(list(value), cwd=cwd, launch=launch)
    if kind == "clipboard":
        return _write_stdin(_tool(CLIPBOARD_TOOLS, find), str(value), launch)
    if kind == "type":
        return _start(_tool(TYPING_TOOLS, find, str(value)), launch=launch)
    if kind == "open":
        return _open(str(value), find, launch)
    if kind == "sound":
        return _start(_tool(SOUND_TOOLS, find, str(Path(value).expanduser().absolute())), launch=launch)
    if kind == "notify":
        return _start(_tool(NOTIFY_TOOLS, find, "--", str(value)), launch=launch)
    if kind == "probe":
        if on_result is not None:
            Thread(target=_probe, args=(dict(value), on_result), daemon=True).start()
        return None
    if kind == "switch_profile":
        return None
    raise ValueError(f"unknown effect {kind!r}")


def _tool(choices: Tools, find: Callable[[str], str | None], *arguments: str) -> list[str] | None:
    for choice in choices:
        if find(choice[0]):
            return [*choice, *arguments]
    return None


def _start(argv: list[str] | None, *, cwd: str | Path | None = None, launch: Callable[..., Any] = subprocess.Popen) -> str | None:
    if not argv:
        return None
    try:
        launch(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    except (OSError, ValueError):
        return None
    return argv[0]


def _write_stdin(argv: list[str] | None, text: str, launch: Callable[..., Any]) -> str | None:
    if not argv:
        return None
    try:
        process = launch(argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
        process.stdin.write(text.encode("utf-8"))
        process.stdin.close()
    except (OSError, ValueError):
        return None
    return argv[0]


def _open(url: str, find: Callable[[str], str | None], launch: Callable[..., Any]) -> str | None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return _start(_tool(OPEN_TOOLS, find, url), launch=launch)


def _probe(target: dict[str, Any], on_result: Callable[[dict[str, Any]], None]) -> None:
    on_result({**target, "ok": reachable(str(target["host"]), int(target["port"]))})
