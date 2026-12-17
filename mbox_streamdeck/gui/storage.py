"""Profile files on disk: validated reads and saves, image copies, archives and named profiles."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
import zipfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from PIL import Image

from mbox_streamdeck import actions

DEFAULT_NAME = "Default"
SIDE_WIDGETS = ("Off", "Clock", "Date", "Memory", "CPU", "Audio")
FONT_SIZES = ("Small", "Medium", "Big")
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 16
MAX_PROFILE_JSON_BYTES = 1024 * 1024
MAX_NAME_LENGTH = 64
_NAME_CHARACTERS = " -_"


def default_profile_path() -> Path:
    config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(config_home).expanduser() if config_home and Path(config_home).is_absolute() else Path.home() / ".config"
    return base / "mbox-streamdeck" / "config.json"


def blank_profile() -> dict[str, Any]:
    return {"version": 1, "brightness": 100, "keys": {}, "side_widgets": ["Off"] * 3, "font_size": "Medium"}


def is_valid_name(name: str) -> bool:
    return 1 <= len(name) <= MAX_NAME_LENGTH and all(character.isalnum() or character in _NAME_CHARACTERS for character in name)


def clean_new_name(name: str, taken: Iterable[str]) -> str:
    """Return the trimmed name for a new profile, or raise ValueError explaining what is wrong."""
    text = name.strip()
    if not is_valid_name(text):
        raise ValueError("Use 1 to 64 letters, numbers, spaces, hyphens or underscores.")
    if text == DEFAULT_NAME or text in set(taken):
        raise ValueError("Choose a unique profile name.")
    return text


def read_profile(path: Path) -> dict[str, Any]:
    """Read and validate one profile file. Keys are normalized with the shared action catalog."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"Could not read profile {path}: {error}") from error
    return normalize_profile(data)


def normalize_profile(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("profile must be a JSON object with version 1")
    brightness = data.get("brightness", 100)
    if isinstance(brightness, bool) or not isinstance(brightness, int) or not 0 <= brightness <= 100:
        raise ValueError("profile brightness must be an integer from 0 to 100")
    keys = data.get("keys", {})
    if not isinstance(keys, dict):
        raise ValueError("profile keys must be an object")
    widgets = data.get("side_widgets", ["Off"] * 3)
    if not isinstance(widgets, list) or len(widgets) != 3 or any(widget not in SIDE_WIDGETS for widget in widgets):
        raise ValueError("side_widgets must contain three valid widget selections")
    font_size = data.get("font_size", "Medium")
    if font_size not in FONT_SIZES:
        raise ValueError("font_size must be Small, Medium or Big")
    return {
        "version": 1,
        "brightness": brightness,
        "keys": {position: actions.normalize_key(position, entry) for position, entry in keys.items()},
        "side_widgets": list(widgets),
        "font_size": font_size,
    }


def save_profile(path: Path, profile: dict[str, Any]) -> None:
    """Validate everything first, copy key pictures beside the profile, then write atomically.

    On success the in-memory profile is refreshed from the saved file, so it holds normalized values.
    """
    checked = normalize_profile({**profile, "version": 1})
    sources: dict[str, Path] = {}
    for position, entry in checked["keys"].items():
        if entry.get("image"):
            source = _image_source(path, entry["image"])
            if not source.is_file():
                raise ValueError(f"Image for key {position} not found: {source}")
            sources[position] = source
    keys = {}
    for position, entry in checked["keys"].items():
        keys[position] = dict(entry)
        if position in sources:
            keys[position]["image"] = _store_image(path, position, sources[position])
    _write_json_atomic(path, {**checked, "keys": keys})
    profile.update(read_profile(path))


def export_profile(archive_path: Path, profile_path: Path) -> None:
    profile = read_profile(profile_path)
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for position, entry in profile["keys"].items():
            if not entry.get("image"):
                continue
            image = _image_source(profile_path, entry["image"])
            if not image.is_file() or image.stat().st_size > MAX_IMAGE_BYTES:
                raise ValueError(f"Invalid or oversized image for {position}")
            member = f"images/{position}{image.suffix.lower()}"
            archive.write(image, member)
            entry["image"] = member
        archive.writestr("profile.json", json.dumps(profile, indent=2))


def import_profile(archive_path: Path, destination: Path) -> dict[str, Any]:
    """Import a profile archive into destination. Rejects traversal, oversized and non-picture members."""
    with zipfile.ZipFile(archive_path) as archive, tempfile.TemporaryDirectory() as temporary_directory:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        if len(infos) > MAX_ARCHIVE_MEMBERS or len(names) != len(set(names)) or sum(info.file_size for info in infos) > MAX_ARCHIVE_BYTES:
            raise ValueError("Invalid or oversized profile archive")
        if "profile.json" not in names or archive.getinfo("profile.json").file_size > MAX_PROFILE_JSON_BYTES:
            raise ValueError("Archive must contain a profile.json file")
        try:
            data = json.loads(archive.read("profile.json").decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise ValueError(f"profile.json is not valid JSON: {error}") from error
        profile = normalize_profile(data)
        temporary = Path(temporary_directory)
        for position, entry in profile["keys"].items():
            member = entry.get("image")
            if not member:
                continue
            if (not isinstance(member, str) or not member.startswith(f"images/{position}.")
                    or "/" in member[len("images/"):] or "\\" in member or member not in names):
                raise ValueError(f"Invalid image entry for {position}")
            info = archive.getinfo(member)
            if info.file_size > MAX_IMAGE_BYTES:
                raise ValueError(f"Image too large for {position}")
            image_path = temporary / Path(member).name
            image_path.write_bytes(archive.read(info))
            try:
                with Image.open(image_path) as picture:
                    picture.verify()
            except (OSError, SyntaxError) as error:
                raise ValueError(f"Image for {position} is not a valid picture") from error
            entry["image"] = str(image_path)
        save_profile(destination, profile)
        return read_profile(destination)


class ProfileStore:
    """Named profiles beside the active config.json: profile-<name>.json files plus the active-profile pointer."""

    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path
        self.directory = config_path.parent

    @property
    def pointer_file(self) -> Path:
        return self.directory / "active-profile"

    def profile_file(self, name: str) -> Path:
        return self.directory / f"profile-{name}.json"

    def names(self) -> list[str]:
        found = {DEFAULT_NAME}
        for path in self.directory.glob("profile-*.json"):
            name = path.stem.removeprefix("profile-")
            if is_valid_name(name):
                found.add(name)
        return sorted(found, key=lambda name: (name != DEFAULT_NAME, name.lower()))

    def active_name(self) -> str:
        """The name recorded in the pointer file, or Default when the pointer is missing or stale."""
        name = self._pointer_text()
        if name and is_valid_name(name) and self.profile_file(name).is_file():
            return name
        return DEFAULT_NAME

    def ensure_active(self, profile: dict[str, Any]) -> str:
        """Return the active profile name. When its file is missing, profile (the config copy) becomes that file.

        This adopts an install from before named profiles: its config.json becomes the Default profile.
        """
        name = self.active_name()
        if not self.profile_file(name).is_file():
            save_profile(self.profile_file(name), dict(profile))
        return name

    def load(self, name: str) -> dict[str, Any]:
        """Normalized profile for name. A missing file means a blank profile."""
        path = self.profile_file(name)
        return read_profile(path) if path.is_file() else blank_profile()

    def write(self, name: str, profile: dict[str, Any]) -> None:
        """Save one named profile, the active config copy and the active pointer."""
        save_profile(self.profile_file(name), profile)
        save_profile(self.config_path, profile)
        self.pointer_file.write_text(name + "\n", encoding="utf-8")

    def rename(self, old: str, new: str) -> str:
        """Rename a profile and retarget every key that switches to it. Returns the new name."""
        if old == DEFAULT_NAME:
            raise ValueError("The Default profile cannot be renamed.")
        new = clean_new_name(new, self.names())
        was_active = self._pointer_text() == old
        source = self.profile_file(old)
        if source.is_file():
            _replace_file(source, self.profile_file(new))
        for path in self._profile_paths():
            try:
                profile = read_profile(path)
            except ValueError:
                continue
            if _retarget(profile, old, new):
                save_profile(path, profile)
        if was_active:
            self.pointer_file.write_text(new + "\n", encoding="utf-8")
        return new

    def delete(self, name: str) -> None:
        """Remove one profile file. Images stay in icons/ and keys that switch to it keep their target."""
        if name == DEFAULT_NAME:
            raise ValueError("The Default profile cannot be deleted.")
        try:
            self.profile_file(name).unlink()
        except FileNotFoundError:
            pass

    def _pointer_text(self) -> str:
        try:
            return self.pointer_file.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _profile_paths(self) -> list[Path]:
        return [self.profile_file(name) for name in self.names() if self.profile_file(name).is_file()] + (
            [self.config_path] if self.config_path.is_file() else [])


def _retarget(profile: dict[str, Any], old: str, new: str) -> bool:
    changed = False
    for entry in profile["keys"].values():
        if entry.get("switch_profile") == old:
            entry["switch_profile"] = new
            changed = True
    return changed


def _image_source(path: Path, image: str) -> Path:
    source = Path(image).expanduser()
    return source if source.is_absolute() else path.parent / source


def _store_image(path: Path, position: str, source: Path) -> str:
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    destination = path.parent / "icons" / f"key-{position}-{digest}{source.suffix.lower()}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() != destination.resolve():
        shutil.copy2(source, destination)
    return destination.relative_to(path.parent).as_posix()


REPLACE_ATTEMPTS = 20
REPLACE_DELAY_SECONDS = 0.05


def _replace_file(source: Path, target: Path) -> None:
    """os.replace with a short retry. On Windows a scanner or sync client can hold either file for a moment."""
    for attempt in range(1, REPLACE_ATTEMPTS + 1):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS:
                raise
            time.sleep(REPLACE_DELAY_SECONDS)


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
        try:
            json.dump(data, temporary, indent=2)
            temporary.write("\n")
        except Exception:
            temporary_path.unlink(missing_ok=True)
            raise
    try:
        _replace_file(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
