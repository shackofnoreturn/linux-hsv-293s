"""Named profiles in the editor: switch, create, duplicate, rename, delete, import and export.

One ProfileManager owns the open Document and the files behind it, so the document, the profile files, config.json and
the active pointer stay in step. Dialogs and the activity feed are injected, which keeps this module testable.
"""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from mbox_streamdeck.gui.model import Document
from mbox_streamdeck.gui.storage import (
    DEFAULT_NAME,
    MAX_NAME_LENGTH,
    ProfileStore,
    blank_profile,
    clean_new_name,
    export_profile as write_archive,
    import_profile as read_archive,
)

if TYPE_CHECKING:
    from mbox_streamdeck.gui.dialogs import Dialogs

ARCHIVE_TYPES = [("Profile archive", "*.zip")]
DELETE_TEXT = "Delete profile '{name}' and switch to Default? Keys that switch to this profile will no longer work."
IMPORT_TRUST_TEXT = "Profiles can contain commands that run when keys are pressed. Import only profiles you trust. Continue?"


class Feed(Protocol):
    def add(self, message: str, *, level: str = "info") -> None: ...


class ProfileManager:
    """Owns the open document and the profile files behind it. on_change runs after the active profile changes."""

    def __init__(self, store: ProfileStore, dialogs: Dialogs, *, feed: Feed, on_change: Callable[[], None]) -> None:
        self._store = store
        self._dialogs = dialogs
        self._feed = feed
        self._on_change = on_change
        self._active = DEFAULT_NAME
        self._document = Document()

    @property
    def document(self) -> Document:
        return self._document

    @property
    def active(self) -> str:
        return self._active

    def names(self) -> list[str]:
        return self._store.names()

    def start(self, initial: dict[str, Any]) -> None:
        """Open the active profile. initial is the config.json content, or the starter when there is none."""
        name = self._store.ensure_active(initial)
        profile = self._store.load(name)
        self._store.write(name, profile)
        self._active = name
        self._document.adopt(profile)

    def flush(self, *, quiet: bool = False) -> bool:
        """Save pending edits. A failure keeps the edits pending; quiet reports to the feed only."""
        if not self._document.dirty:
            return True
        try:
            self._store.write(self._active, self._document.profile())
        except (OSError, ValueError) as error:
            self._report("Could not save profile", error, quiet=quiet)
            return False
        self._document.mark_saved()
        return True

    def switch(self, name: str, *, quiet: bool = False) -> bool:
        """Make name the active profile. Pending edits are saved first; on failure the old profile stays open."""
        if name == self._active:
            return True
        if not self.flush(quiet=quiet):
            self._on_change()  # the top bar shows the active profile again
            return False
        try:
            profile = self._store.load(name)
        except ValueError as error:
            self._report("Could not load profile", error, quiet=quiet)
            self._on_change()
            return False
        try:
            self._store.write(name, profile)
        except (OSError, ValueError) as error:
            self._report("Could not switch profile", error, quiet=quiet)
            self._on_change()
            return False
        self._active = name
        self._document.adopt(profile)
        self._feed.add(f"Switched to profile {name}")
        self._on_change()
        return True

    def on_switch_request(self, target: str) -> None:
        """The deck asked for another profile. Problems go to the feed; nothing opens a dialog."""
        if target == self._active:
            return
        if target not in self._store.names():
            self._feed.add(f"Profile not found: {target}", level="warn")
            return
        self.switch(target, quiet=True)

    def new_profile(self) -> bool:
        """Create a blank profile and switch to it."""
        name = self._ask_name("New profile", "Profile name:")
        if name is None or not self.flush():
            return False
        return self._open_new(name, blank_profile(), f"Created profile {name}")

    def duplicate_profile(self) -> bool:
        """Copy the open profile under a new name and switch to the copy."""
        source = self._active
        name = self._ask_name("Duplicate profile", "Name for the copy:", self._copy_name())
        if name is None or not self.flush():
            return False
        return self._open_new(name, self._document.profile(), f"Duplicated {source} as {name}")

    def rename_profile(self) -> bool:
        """Rename the open profile. Keys that switch to it are retargeted; the document is reloaded from disk."""
        old = self._active
        if old == DEFAULT_NAME:
            self._dialogs.error("Rename profile", "The Default profile cannot be renamed.")
            return False
        answer = self._dialogs.ask_text("Rename profile", "New profile name:", old)
        if answer is None or not answer.strip() or answer.strip() == old:
            return False
        if not self.flush():
            return False
        try:
            new = self._store.rename(old, answer)
        except ValueError as error:
            self._dialogs.error("Invalid profile", str(error))
            return False
        except OSError as error:
            self._report("Could not rename profile", error)
            self._on_change()
            return False
        self._active = new
        self._document.adopt(self._store.load(new))
        self._feed.add(f"Renamed profile {old} to {new}")
        self._on_change()
        return True

    def delete_profile(self) -> bool:
        """Delete the open profile after switching to Default. If the file cannot be removed it stays on disk."""
        name = self._active
        if name == DEFAULT_NAME:
            self._dialogs.error("Delete profile", "The Default profile cannot be deleted.")
            return False
        if not self._dialogs.confirm("Delete profile", DELETE_TEXT.format(name=name)):
            return False
        if not self.switch(DEFAULT_NAME):
            return False
        try:
            self._store.delete(name)
        except OSError as error:
            self._report("Could not delete profile", error)
            self._on_change()
            return False
        self._feed.add(f"Deleted profile {name}")
        self._on_change()
        return True

    def import_profile(self) -> bool:
        """Import a profile archive under a new name. The user confirms that the profile is trusted first."""
        path = self._dialogs.open_file("Import profile", ARCHIVE_TYPES)
        if not path:
            return False
        source = Path(path)
        name = self._ask_name("Import profile", "New profile name:", source.stem)
        if name is None:
            return False
        if not self._dialogs.confirm("Import profile", IMPORT_TRUST_TEXT):
            return False
        if not self.flush():
            return False
        try:
            read_archive(source, self._store.profile_file(name))
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            self._report("Import failed", error)
            return False
        self._feed.add(f"Imported profile {name} from {source.name}")
        return self.switch(name)

    def export_profile(self) -> bool:
        """Write the open profile, with its pictures, to a .zip archive chosen by the user."""
        if not self.flush():
            return False
        name = self._active
        path = self._dialogs.save_file("Export profile", ARCHIVE_TYPES, ".zip", f"{name}.zip")
        if not path:
            return False
        try:
            write_archive(Path(path), self._store.profile_file(name))
        except (OSError, ValueError) as error:
            self._report("Export failed", error)
            return False
        self._feed.add(f"Exported profile {name} to {Path(path).name}")
        return True

    # Helpers

    def _open_new(self, name: str, profile: dict[str, Any], message: str) -> bool:
        try:
            self._store.write(name, profile)
        except (OSError, ValueError) as error:
            self._report("Could not create profile", error)
            return False
        self._active = name
        self._document.adopt(profile)
        self._feed.add(message)
        self._on_change()
        return True

    def _ask_name(self, title: str, prompt: str, initial: str = "") -> str | None:
        answer = self._dialogs.ask_text(title, prompt, initial)
        if answer is None or not answer.strip():
            return None
        try:
            return clean_new_name(answer, self._store.names())
        except ValueError as error:
            self._dialogs.error("Invalid profile", str(error))
            return None

    def _copy_name(self) -> str:
        taken = set(self._store.names())
        base = self._active[: MAX_NAME_LENGTH - 12].rstrip()
        candidates = [f"{base} copy"] + [f"{base} copy {number}" for number in range(2, 100)]
        return next((candidate for candidate in candidates if candidate not in taken), candidates[0])

    def _report(self, title: str, error: Exception, *, quiet: bool = False) -> None:
        self._feed.add(f"{title}: {error}", level="error")
        if not quiet:
            self._dialogs.error(title, str(error))
