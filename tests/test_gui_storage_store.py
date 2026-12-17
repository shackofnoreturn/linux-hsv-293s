"""Tests for gui_storage.ProfileStore: saved profile names, the active pointer, writes, renames and deletes."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mbox_streamdeck.gui.storage import ProfileStore, blank_profile, read_profile, save_profile


def switch_key(target: str) -> dict:
    return {"label": target, "image": None, "command": None, "switch_profile": target}


class StoreTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "config.json"
        self.store = ProfileStore(self.config)

    def put(self, name: str, brightness: int = 100, keys: dict | None = None) -> None:
        profile = blank_profile()
        profile["brightness"] = brightness
        profile["keys"] = keys or {}
        save_profile(self.store.profile_file(name), profile)

    def point_at(self, name: str) -> None:
        self.store.pointer_file.write_text(name + "\n", encoding="utf-8")

    def pointer(self) -> str:
        return self.store.pointer_file.read_text(encoding="utf-8")


class NamesTests(StoreTestCase):
    def test_default_comes_first_then_saved_names_in_case_insensitive_order(self) -> None:
        for name in ("zeta", "Alpha", "beta"):
            self.put(name)
        self.assertEqual(self.store.names(), ["Default", "Alpha", "beta", "zeta"])

    def test_default_is_listed_without_a_file(self) -> None:
        self.assertEqual(self.store.names(), ["Default"])

    def test_files_with_invalid_names_are_ignored(self) -> None:
        (self.root / "profile-bad.name.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.store.names(), ["Default"])


class ActiveNameTests(StoreTestCase):
    def test_no_pointer_means_default(self) -> None:
        self.assertEqual(self.store.active_name(), "Default")

    def test_pointer_to_a_saved_profile_is_active(self) -> None:
        self.put("Work")
        self.point_at("Work")
        self.assertEqual(self.store.active_name(), "Work")

    def test_stale_or_invalid_pointers_fall_back_to_default(self) -> None:
        self.point_at("Gone")
        self.assertEqual(self.store.active_name(), "Default")
        self.point_at("../escape")
        self.assertEqual(self.store.active_name(), "Default")


class EnsureActiveTests(StoreTestCase):
    def test_config_copy_becomes_default_when_no_profile_files_exist(self) -> None:
        profile = blank_profile()
        profile["brightness"] = 30
        self.assertEqual(self.store.ensure_active(profile), "Default")
        self.assertEqual(read_profile(self.store.profile_file("Default"))["brightness"], 30)

    def test_stale_pointer_also_adopts_the_config_copy(self) -> None:
        self.point_at("Gone")
        profile = blank_profile()
        profile["brightness"] = 20
        self.assertEqual(self.store.ensure_active(profile), "Default")
        self.assertEqual(read_profile(self.store.profile_file("Default"))["brightness"], 20)

    def test_an_existing_active_profile_is_left_alone(self) -> None:
        self.put("Work", brightness=60)
        self.point_at("Work")
        profile = blank_profile()
        profile["brightness"] = 5
        self.assertEqual(self.store.ensure_active(profile), "Work")
        self.assertFalse(self.store.profile_file("Default").exists())


class LoadAndWriteTests(StoreTestCase):
    def test_loading_a_missing_profile_gives_a_blank_one(self) -> None:
        self.assertEqual(self.store.load("Work"), blank_profile())

    def test_loading_reads_the_saved_profile(self) -> None:
        self.put("Work", brightness=45)
        self.assertEqual(self.store.load("Work")["brightness"], 45)

    def test_write_saves_the_named_file_the_config_copy_and_the_pointer(self) -> None:
        profile = blank_profile()
        profile["brightness"] = 45
        self.store.write("Work", profile)
        self.assertEqual(read_profile(self.store.profile_file("Work"))["brightness"], 45)
        self.assertEqual(read_profile(self.config)["brightness"], 45)
        self.assertEqual(self.pointer(), "Work\n")
        self.assertEqual(self.store.active_name(), "Work")

    def test_write_leaves_other_profile_files_alone(self) -> None:
        self.put("Default", brightness=10)
        profile = blank_profile()
        profile["brightness"] = 45
        self.store.write("Work", profile)
        self.assertEqual(self.store.load("Default")["brightness"], 10)


class RenameTests(StoreTestCase):
    def test_default_cannot_be_renamed(self) -> None:
        with self.assertRaisesRegex(ValueError, "The Default profile cannot be renamed."):
            self.store.rename("Default", "Main")

    def test_new_names_must_be_valid_and_unused(self) -> None:
        self.put("Work")
        self.put("Office")
        with self.assertRaisesRegex(ValueError, "Choose a unique profile name."):
            self.store.rename("Work", "Office")
        with self.assertRaisesRegex(ValueError, "Choose a unique profile name."):
            self.store.rename("Work", "Default")
        with self.assertRaisesRegex(ValueError, "Use 1 to 64 letters"):
            self.store.rename("Work", "a/b")
        self.assertTrue(self.store.profile_file("Work").is_file())
        self.assertTrue(self.store.profile_file("Office").is_file())

    def test_rename_moves_the_file_and_returns_the_trimmed_name(self) -> None:
        self.put("Work")
        self.assertEqual(self.store.rename("Work", "  Office  "), "Office")
        self.assertTrue(self.store.profile_file("Office").is_file())
        self.assertFalse(self.store.profile_file("Work").exists())

    def test_pointer_follows_the_rename_only_when_that_profile_was_active(self) -> None:
        self.put("Work")
        self.put("Lab")
        self.point_at("Work")
        self.store.rename("Lab", "Lab 2")
        self.assertEqual(self.pointer(), "Work\n")
        self.store.rename("Work", "Office")
        self.assertEqual(self.pointer(), "Office\n")

    def test_keys_that_switch_to_the_profile_follow_the_rename(self) -> None:
        self.put("Work")
        default = blank_profile()
        default["keys"] = {
            "1-1": switch_key("Work"),
            "1-2": {"label": "Play", "image": None, "command": "playerctl play-pause"},
        }
        save_profile(self.store.profile_file("Default"), default)
        save_profile(self.config, default)
        self.store.rename("Work", "Office")
        for path in (self.store.profile_file("Default"), self.config):
            with self.subTest(path=path.name):
                keys = read_profile(path)["keys"]
                self.assertEqual(keys["1-1"]["switch_profile"], "Office")
                self.assertEqual(keys["1-2"]["command"], "playerctl play-pause")

    def test_unreadable_profile_files_are_skipped(self) -> None:
        self.put("Work")
        self.store.profile_file("Broken").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.store.rename("Work", "Office"), "Office")
        self.assertTrue(self.store.profile_file("Broken").is_file())


class DeleteTests(StoreTestCase):
    def test_default_cannot_be_deleted(self) -> None:
        with self.assertRaisesRegex(ValueError, "The Default profile cannot be deleted."):
            self.store.delete("Default")

    def test_delete_removes_the_file_and_ignores_missing_names(self) -> None:
        self.put("Work")
        self.store.delete("Work")
        self.assertFalse(self.store.profile_file("Work").exists())
        self.store.delete("Ghost")

    def test_deleting_the_active_profile_falls_back_to_default(self) -> None:
        self.put("Work")
        self.point_at("Work")
        self.store.delete("Work")
        self.assertEqual(self.store.active_name(), "Default")

    def test_keys_that_switch_to_a_deleted_profile_keep_their_target(self) -> None:
        self.put("Work")
        self.put("Default", keys={"1-1": switch_key("Work")})
        self.store.delete("Work")
        keys = read_profile(self.store.profile_file("Default"))["keys"]
        self.assertEqual(keys["1-1"]["switch_profile"], "Work")


if __name__ == "__main__":
    unittest.main()
