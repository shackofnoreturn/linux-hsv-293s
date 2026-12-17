"""Tests for gui_profiles.ProfileManager: opening, saving, switching, switch requests, creating and duplicating."""

from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from mbox_streamdeck.gui.profiles import ProfileManager
from mbox_streamdeck.gui.storage import ProfileStore, blank_profile, read_profile, save_profile


class FakeFeed:
    def __init__(self) -> None:
        self.items: list[tuple[str, str]] = []

    def add(self, message: str, *, level: str = "info") -> None:
        self.items.append((message, level))

    def messages(self) -> list[str]:
        return [message for message, _level in self.items]


class FakeDialogs:
    def __init__(self) -> None:
        self.texts: list[str | None] = []
        self.asked: list[tuple[str, str, str]] = []
        self.errors: list[tuple[str, str]] = []
        self.confirm_answer = True
        self.confirms: list[str] = []
        self.open_answer: str | None = None
        self.save_answer: str | None = None
        self.saves: list[tuple[str, str]] = []

    def ask_text(self, title, prompt, initial=""):
        self.asked.append((title, prompt, initial))
        return self.texts.pop(0) if self.texts else None

    def confirm(self, title, message, ok="OK", cancel="Cancel"):
        self.confirms.append(title)
        return self.confirm_answer

    def open_file(self, title, types):
        return self.open_answer

    def save_file(self, title, types, extension, initial):
        self.saves.append((title, initial))
        return self.save_answer

    def error(self, title, message):
        self.errors.append((title, message))


def make_profile(**settings) -> dict:
    profile = blank_profile()
    profile.update(settings)
    return profile


class ManagerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "config.json"
        self.store = ProfileStore(self.config)
        self.feed = FakeFeed()
        self.dialogs = FakeDialogs()
        self.changes = 0
        self.manager = ProfileManager(self.store, self.dialogs, feed=self.feed, on_change=self.count_change)

    def count_change(self) -> None:
        self.changes += 1

    def save_named(self, name: str, **settings) -> None:
        """Create another profile file without touching config.json or the active pointer."""
        save_profile(self.store.profile_file(name), make_profile(**settings))

    def start(self, *, active: str = "Default", brightness: int = 100) -> None:
        """Open the manager as if the editor had started with active as the saved active profile."""
        if active != "Default":
            self.store.write(active, make_profile(brightness=brightness))
        self.manager.start(make_profile(brightness=brightness))


class StartTests(ManagerTestCase):
    def test_first_run_adopts_the_initial_profile_as_default(self) -> None:
        self.start(brightness=30)
        self.assertEqual(self.manager.active, "Default")
        self.assertEqual(self.manager.document.brightness, 30)
        self.assertTrue(self.store.profile_file("Default").is_file())
        self.assertFalse(self.manager.document.dirty)

    def test_start_opens_the_profile_named_by_the_pointer(self) -> None:
        self.start(active="Work", brightness=40)
        self.assertEqual(self.manager.active, "Work")
        self.assertEqual(self.manager.document.brightness, 40)


class FlushTests(ManagerTestCase):
    def test_flush_saves_edits_to_the_profile_config_and_pointer(self) -> None:
        self.start()
        self.manager.document.set_brightness(20)
        self.assertTrue(self.manager.flush())
        self.assertEqual(read_profile(self.store.profile_file("Default"))["brightness"], 20)
        self.assertEqual(read_profile(self.config)["brightness"], 20)
        self.assertFalse(self.manager.document.dirty)

    def test_flush_with_nothing_pending_succeeds_without_writing(self) -> None:
        self.start()
        with patch.object(self.store, "write") as write:
            self.assertTrue(self.manager.flush())
        write.assert_not_called()

    def test_failed_save_keeps_edits_pending_and_reports(self) -> None:
        self.start()
        self.manager.document.set_brightness(20)
        with patch.object(self.store, "write", side_effect=OSError("disk full")):
            self.assertFalse(self.manager.flush())
        self.assertTrue(self.manager.document.dirty)
        self.assertEqual(self.feed.items[-1], ("Could not save profile: disk full", "error"))
        self.assertEqual(self.dialogs.errors, [("Could not save profile", "disk full")])

    def test_quiet_failed_save_reports_only_to_the_feed(self) -> None:
        self.start()
        self.manager.document.set_brightness(20)
        with patch.object(self.store, "write", side_effect=OSError("disk full")):
            self.assertFalse(self.manager.flush(quiet=True))
        self.assertEqual(self.dialogs.errors, [])
        self.assertIn("Could not save profile: disk full", self.feed.messages())


class SwitchTests(ManagerTestCase):
    def test_switch_saves_the_open_profile_then_opens_the_new_one(self) -> None:
        self.save_named("Work", brightness=55)
        self.start()
        self.manager.document.set_brightness(20)
        self.assertTrue(self.manager.switch("Work"))
        self.assertEqual(self.manager.active, "Work")
        self.assertEqual(self.manager.document.brightness, 55)
        self.assertEqual(read_profile(self.store.profile_file("Default"))["brightness"], 20)
        self.assertEqual(self.store.active_name(), "Work")
        self.assertEqual(self.feed.messages()[-1], "Switched to profile Work")
        self.assertEqual(self.changes, 1)

    def test_switching_to_the_open_profile_does_nothing(self) -> None:
        self.start()
        self.assertTrue(self.manager.switch("Default"))
        self.assertEqual(self.changes, 0)
        self.assertEqual(self.feed.items, [])

    def test_failed_save_keeps_the_old_profile_open(self) -> None:
        self.save_named("Work")
        self.start()
        self.manager.document.set_brightness(20)
        with patch.object(self.store, "write", side_effect=OSError("disk full")):
            self.assertFalse(self.manager.switch("Work"))
        self.assertEqual(self.manager.active, "Default")
        self.assertEqual(self.manager.document.brightness, 20)
        self.assertEqual(self.changes, 1)  # switch() refreshes the top bar even when the flush fails

    def test_unreadable_target_keeps_the_old_profile_open_and_says_why(self) -> None:
        self.store.profile_file("Broken").write_text("{not json", encoding="utf-8")
        self.start()
        self.assertFalse(self.manager.switch("Broken"))
        self.assertEqual(self.manager.active, "Default")
        self.assertEqual(self.dialogs.errors[0][0], "Could not load profile")

    def test_quiet_switch_reports_only_to_the_feed(self) -> None:
        self.store.profile_file("Broken").write_text("{not json", encoding="utf-8")
        self.start()
        self.assertFalse(self.manager.switch("Broken", quiet=True))
        self.assertEqual(self.dialogs.errors, [])
        self.assertTrue(self.feed.messages()[-1].startswith("Could not load profile: "))


class SwitchRequestTests(ManagerTestCase):
    def test_request_for_a_saved_profile_switches_quietly(self) -> None:
        self.save_named("Work", brightness=55)
        self.start()
        self.manager.on_switch_request("Work")
        self.assertEqual(self.manager.active, "Work")
        self.assertEqual(self.dialogs.errors, [])

    def test_request_for_the_open_profile_is_ignored(self) -> None:
        self.start()
        self.manager.on_switch_request("Default")
        self.assertEqual(self.feed.items, [])
        self.assertEqual(self.changes, 0)

    def test_request_for_a_missing_profile_warns_and_creates_nothing(self) -> None:
        self.start()
        self.manager.on_switch_request("Ghost")
        self.assertEqual(self.manager.active, "Default")
        self.assertEqual(self.feed.items[-1], ("Profile not found: Ghost", "warn"))
        self.assertFalse(self.store.profile_file("Ghost").exists())


class CreateTests(ManagerTestCase):
    def test_new_profile_is_blank_becomes_active_and_saves_the_open_edits_first(self) -> None:
        self.start(brightness=30)
        self.manager.document.set_brightness(20)
        self.dialogs.texts = ["Work"]
        self.assertTrue(self.manager.new_profile())
        self.assertEqual(self.manager.active, "Work")
        self.assertEqual(self.manager.document.brightness, 100)
        self.assertEqual(self.manager.document.keys(), {})
        self.assertEqual(self.store.active_name(), "Work")
        self.assertEqual(read_profile(self.store.profile_file("Default"))["brightness"], 20)
        self.assertEqual(self.feed.messages()[-1], "Created profile Work")

    def test_cancelled_or_blank_names_change_nothing(self) -> None:
        self.start()
        for answer in (None, "   "):
            with self.subTest(answer=answer):
                self.dialogs.texts = [answer]
                self.assertFalse(self.manager.new_profile())
        self.assertEqual(self.manager.active, "Default")
        self.assertEqual(self.dialogs.errors, [])

    def test_reserved_or_taken_names_are_refused_with_a_message(self) -> None:
        self.save_named("Work")
        self.start()
        for answer in ("Default", "Work"):
            with self.subTest(answer=answer):
                self.dialogs.texts = [answer]
                self.assertFalse(self.manager.new_profile())
        self.assertEqual(self.dialogs.errors, [("Invalid profile", "Choose a unique profile name.")] * 2)
        self.assertEqual(self.manager.active, "Default")


class DuplicateTests(ManagerTestCase):
    def test_copy_includes_unsaved_edits_and_becomes_active(self) -> None:
        self.start()
        self.manager.document.set_brightness(33)
        self.dialogs.texts = ["Lab"]
        self.assertTrue(self.manager.duplicate_profile())
        self.assertEqual(self.manager.active, "Lab")
        self.assertEqual(self.manager.document.brightness, 33)
        self.assertEqual(read_profile(self.store.profile_file("Lab"))["brightness"], 33)
        self.assertEqual(self.feed.messages()[-1], "Duplicated Default as Lab")

    def test_suggested_name_skips_taken_copies(self) -> None:
        self.save_named("Default copy")
        self.start()
        self.dialogs.texts = [None]
        self.assertFalse(self.manager.duplicate_profile())
        self.assertEqual(self.dialogs.asked[-1], ("Duplicate profile", "Name for the copy:", "Default copy 2"))

    def test_suggested_name_stays_within_the_name_limit(self) -> None:
        long_name = "x" * 64
        self.start(active=long_name)
        self.dialogs.texts = [None]
        self.manager.duplicate_profile()
        self.assertEqual(self.dialogs.asked[-1][2], "x" * 52 + " copy")


class RenameTests(ManagerTestCase):
    def test_default_cannot_be_renamed(self) -> None:
        self.start()
        self.assertFalse(self.manager.rename_profile())
        self.assertEqual(self.dialogs.errors, [("Rename profile", "The Default profile cannot be renamed.")])
        self.assertEqual(self.dialogs.asked, [])

    def test_blank_cancelled_or_unchanged_names_are_a_silent_no_op(self) -> None:
        self.start(active="Work")
        for answer in (None, "   ", "Work"):
            with self.subTest(answer=answer):
                self.dialogs.texts = [answer]
                self.assertFalse(self.manager.rename_profile())
        self.assertEqual(self.dialogs.errors, [])
        self.assertEqual(self.feed.items, [])
        self.assertEqual(self.changes, 0)
        self.assertEqual(self.manager.active, "Work")

    def test_rename_saves_pending_edits_then_moves_the_file(self) -> None:
        self.start(active="Work", brightness=40)
        self.manager.document.set_brightness(25)
        self.dialogs.texts = ["  Office  "]
        self.assertTrue(self.manager.rename_profile())
        self.assertEqual(self.manager.active, "Office")
        self.assertEqual(self.manager.document.brightness, 25)
        self.assertFalse(self.store.profile_file("Work").exists())
        self.assertEqual(read_profile(self.store.profile_file("Office"))["brightness"], 25)
        self.assertEqual(self.store.active_name(), "Office")
        self.assertEqual(self.feed.messages()[-1], "Renamed profile Work to Office")
        self.assertEqual(self.changes, 1)

    def test_invalid_or_taken_names_are_refused_and_nothing_moves(self) -> None:
        self.save_named("Lab")
        self.start(active="Work")
        for answer in ("Default", "Lab", "a/b"):
            with self.subTest(answer=answer):
                self.dialogs.texts = [answer]
                self.assertFalse(self.manager.rename_profile())
                self.assertEqual(self.dialogs.errors[-1][0], "Invalid profile")
        self.assertEqual(self.manager.active, "Work")
        self.assertTrue(self.store.profile_file("Work").is_file())
        self.assertTrue(self.store.profile_file("Lab").is_file())
        self.assertEqual(self.changes, 0)

    def test_a_failed_rename_is_reported_and_the_old_name_stays(self) -> None:
        self.start(active="Work")
        self.dialogs.texts = ["Office"]
        with patch.object(self.store, "rename", side_effect=OSError("busy")):
            self.assertFalse(self.manager.rename_profile())
        self.assertEqual(self.manager.active, "Work")
        self.assertEqual(self.feed.items[-1], ("Could not rename profile: busy", "error"))
        self.assertEqual(self.dialogs.errors[-1], ("Could not rename profile", "busy"))
        self.assertEqual(self.changes, 1)


class DeleteTests(ManagerTestCase):
    def test_default_cannot_be_deleted(self) -> None:
        self.start()
        self.assertFalse(self.manager.delete_profile())
        self.assertEqual(self.dialogs.errors, [("Delete profile", "The Default profile cannot be deleted.")])
        self.assertEqual(self.dialogs.confirms, [])

    def test_declined_confirmation_keeps_the_profile_open(self) -> None:
        self.start(active="Work", brightness=55)
        self.dialogs.confirm_answer = False
        self.assertFalse(self.manager.delete_profile())
        self.assertEqual(self.manager.active, "Work")
        self.assertTrue(self.store.profile_file("Work").is_file())
        self.assertEqual(self.dialogs.confirms, ["Delete profile"])
        self.assertEqual(self.changes, 0)

    def test_confirmed_delete_switches_to_default_and_removes_the_file(self) -> None:
        self.start(active="Work", brightness=55)
        self.assertTrue(self.manager.delete_profile())
        self.assertEqual(self.manager.active, "Default")
        self.assertFalse(self.store.profile_file("Work").exists())
        self.assertEqual(self.store.active_name(), "Default")
        self.assertEqual(self.feed.messages()[-1], "Deleted profile Work")
        self.assertEqual(self.changes, 2)

    def test_a_file_that_cannot_be_removed_is_reported_and_stays_on_disk(self) -> None:
        self.start(active="Work", brightness=55)
        with patch.object(self.store, "delete", side_effect=OSError("locked")):
            self.assertFalse(self.manager.delete_profile())
        self.assertEqual(self.manager.active, "Default")
        self.assertTrue(self.store.profile_file("Work").is_file())
        self.assertEqual(self.dialogs.errors[-1], ("Could not delete profile", "locked"))
        self.assertEqual(self.changes, 2)


class ImportExportTests(ManagerTestCase):
    def export_to(self, archive: Path) -> None:
        self.dialogs.save_answer = str(archive)
        self.assertTrue(self.manager.export_profile())

    def test_export_saves_pending_edits_into_the_archive(self) -> None:
        self.start(active="Work", brightness=55)
        self.manager.document.set_brightness(20)
        archive = self.root / "Work.zip"
        self.export_to(archive)
        self.assertEqual(self.dialogs.saves, [("Export profile", "Work.zip")])
        with zipfile.ZipFile(archive) as bundle:
            self.assertEqual(json.loads(bundle.read("profile.json"))["brightness"], 20)
        self.assertEqual(self.feed.messages()[-1], "Exported profile Work to Work.zip")

    def test_cancelled_export_writes_nothing(self) -> None:
        self.start(active="Work")
        self.dialogs.save_answer = None
        self.assertFalse(self.manager.export_profile())
        self.assertEqual(self.feed.items, [])

    def test_import_asks_for_a_name_confirms_trust_then_opens_the_profile(self) -> None:
        self.start(active="Work", brightness=55)
        archive = self.root / "Work.zip"
        self.export_to(archive)
        self.dialogs.open_answer = str(archive)
        self.dialogs.texts = ["Shared"]
        self.assertTrue(self.manager.import_profile())
        self.assertEqual(self.dialogs.asked[-1], ("Import profile", "New profile name:", "Work"))
        self.assertEqual(self.dialogs.confirms, ["Import profile"])
        self.assertEqual(self.manager.active, "Shared")
        self.assertEqual(self.manager.document.brightness, 55)
        self.assertTrue(self.store.profile_file("Shared").is_file())
        self.assertEqual(
            self.feed.messages()[-2:], ["Imported profile Shared from Work.zip", "Switched to profile Shared"]
        )
        self.assertEqual(self.changes, 1)

    def test_cancelled_picker_or_declined_trust_imports_nothing(self) -> None:
        self.start(active="Work")
        archive = self.root / "Work.zip"
        self.export_to(archive)
        self.dialogs.open_answer = None
        self.assertFalse(self.manager.import_profile())
        self.assertEqual(self.dialogs.asked, [])
        self.dialogs.open_answer = str(archive)
        self.dialogs.texts = ["Shared"]
        self.dialogs.confirm_answer = False
        self.assertFalse(self.manager.import_profile())
        self.assertFalse(self.store.profile_file("Shared").exists())
        self.assertEqual(self.manager.active, "Work")

    def test_import_with_a_taken_name_is_refused(self) -> None:
        self.start(active="Work")
        archive = self.root / "Work.zip"
        self.export_to(archive)
        self.dialogs.open_answer = str(archive)
        self.dialogs.texts = ["Work"]
        self.assertFalse(self.manager.import_profile())
        self.assertEqual(self.dialogs.errors[-1], ("Invalid profile", "Choose a unique profile name."))
        self.assertEqual(self.dialogs.confirms, [])

    def test_a_damaged_archive_is_reported_and_creates_nothing(self) -> None:
        self.start(active="Work")
        broken = self.root / "broken.zip"
        broken.write_bytes(b"not a zip")
        self.dialogs.open_answer = str(broken)
        self.dialogs.texts = ["Bogus"]
        self.assertFalse(self.manager.import_profile())
        self.assertEqual(self.dialogs.errors[-1][0], "Import failed")
        self.assertFalse(self.store.profile_file("Bogus").exists())
        self.assertEqual(self.manager.active, "Work")


class ChangeTests(ManagerTestCase):
    def test_saving_edits_alone_does_not_notify_the_top_bar(self) -> None:
        self.start()
        self.manager.document.set_brightness(30)
        self.assertTrue(self.manager.flush())
        self.assertEqual(self.changes, 0)

    def test_creating_and_duplicating_each_notify_once(self) -> None:
        self.start()
        self.dialogs.texts = ["Work"]
        self.assertTrue(self.manager.new_profile())
        self.dialogs.texts = ["Lab"]
        self.assertTrue(self.manager.duplicate_profile())
        self.assertEqual(self.changes, 2)
        self.assertEqual(self.manager.active, "Lab")


if __name__ == "__main__":
    unittest.main()
