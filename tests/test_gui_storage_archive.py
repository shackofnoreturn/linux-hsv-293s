"""Tests for gui_storage export_profile and import_profile: archive layout, round trips and rejected archives."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from mbox_streamdeck.gui.storage import MAX_ARCHIVE_MEMBERS, blank_profile, export_profile, import_profile, read_profile, save_profile


def make_png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 4), (30, 160, 60)).save(path, "PNG")
    return path


def profile_bytes(data: dict) -> bytes:
    return json.dumps(data).encode("utf-8")


def valid_profile(keys: dict | None = None) -> bytes:
    return profile_bytes({**blank_profile(), "keys": keys or {}})


def key_with_image(position: str, image: str) -> dict:
    return {position: {"label": "Art", "image": image, "command": "notify-send Deck"}}


def write_archive(path: Path, members) -> Path:
    """Write (name, bytes) pairs. Duplicate names are allowed here, so zipfile's warning is silenced."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in members:
                archive.writestr(name, data)
    return path


class ArchiveTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / "deck.zip"
        self.destination = self.root / "imported" / "config.json"

    def saved_profile_with_picture(self) -> Path:
        source = self.root / "source" / "config.json"
        profile = blank_profile()
        profile["brightness"] = 55
        profile["font_size"] = "Big"
        profile["side_widgets"] = ["Clock", "Off", "Date"]
        picture = make_png(self.root / "art.png")
        profile["keys"] = {"2-3": {"label": "Art", "image": str(picture), "command": "notify-send Deck"}}
        save_profile(source, profile)
        return source

    def assert_import_rejected(self, members, message: str) -> None:
        write_archive(self.archive, members)
        with self.assertRaisesRegex(ValueError, re.escape(message)):
            import_profile(self.archive, self.destination)
        self.assertFalse(self.destination.exists())


class ExportTests(ArchiveTestCase):
    def test_archive_holds_profile_json_and_the_picture_under_images(self) -> None:
        source = self.saved_profile_with_picture()
        export_profile(self.archive, source)
        with zipfile.ZipFile(self.archive) as archive:
            self.assertEqual(sorted(archive.namelist()), ["images/2-3.png", "profile.json"])
            exported = json.loads(archive.read("profile.json").decode("utf-8"))
        self.assertEqual(exported["keys"]["2-3"]["image"], "images/2-3.png")
        self.assertEqual(exported["brightness"], 55)

    def test_exporting_a_missing_profile_fails(self) -> None:
        with self.assertRaisesRegex(ValueError, "Could not read profile"):
            export_profile(self.archive, self.root / "absent.json")

    def test_exporting_a_missing_picture_fails(self) -> None:
        config = self.root / "config.json"
        profile = {**blank_profile(), "keys": key_with_image("2-3", "icons/gone.png")}
        config.write_text(json.dumps(profile), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid or oversized image for 2-3"):
            export_profile(self.archive, config)

    def test_exporting_a_picture_over_the_size_limit_fails(self) -> None:
        source = self.saved_profile_with_picture()
        with patch("mbox_streamdeck.gui.storage.MAX_IMAGE_BYTES", 4):
            with self.assertRaisesRegex(ValueError, "Invalid or oversized image for 2-3"):
                export_profile(self.archive, source)


class ImportTests(ArchiveTestCase):
    def test_round_trip_keeps_settings_and_the_picture(self) -> None:
        source = self.saved_profile_with_picture()
        original = read_profile(source)["keys"]["2-3"]["image"]
        export_profile(self.archive, source)
        imported = import_profile(self.archive, self.destination)
        self.assertEqual((imported["brightness"], imported["font_size"]), (55, "Big"))
        self.assertEqual(imported["side_widgets"], ["Clock", "Off", "Date"])
        self.assertEqual(imported["keys"]["2-3"]["image"], original)
        self.assertTrue((self.destination.parent / original).is_file())
        self.assertEqual(read_profile(self.destination), imported)

    def test_image_entries_must_match_their_key_and_stay_inside_the_archive(self) -> None:
        images = (
            "images/2-3.png/../../evil.png",
            "images/2-3.png\\..\\evil.png",
            "images/../2-3.png",
            "images/3-3.png",
            "/etc/passwd",
            "images/2-3.png",
        )
        for image in images:
            with self.subTest(image=image):
                members = [("profile.json", valid_profile(key_with_image("2-3", image)))]
                self.assert_import_rejected(members, "Invalid image entry for 2-3")

    def test_a_member_that_is_not_a_picture_is_rejected(self) -> None:
        members = [
            ("profile.json", valid_profile(key_with_image("2-3", "images/2-3.png"))),
            ("images/2-3.png", b"not a picture"),
        ]
        self.assert_import_rejected(members, "Image for 2-3 is not a valid picture")

    def test_a_picture_over_the_size_limit_is_rejected(self) -> None:
        members = [
            ("profile.json", valid_profile(key_with_image("2-3", "images/2-3.png"))),
            ("images/2-3.png", b"0123456789"),
        ]
        with patch("mbox_streamdeck.gui.storage.MAX_IMAGE_BYTES", 4):
            self.assert_import_rejected(members, "Image too large for 2-3")

    def test_archive_needs_a_profile_json_member(self) -> None:
        self.assert_import_rejected([("notes.txt", b"hello")], "Archive must contain a profile.json file")

    def test_profile_json_must_be_utf8_json(self) -> None:
        for body in (b"{not json", b"\xff\xfe\x00"):
            with self.subTest(body=body):
                self.assert_import_rejected([("profile.json", body)], "profile.json is not valid JSON")

    def test_profile_json_must_pass_profile_validation(self) -> None:
        members = [("profile.json", profile_bytes({"version": 2}))]
        self.assert_import_rejected(members, "profile must be a JSON object with version 1")

    def test_too_many_members_are_rejected(self) -> None:
        members = [("profile.json", valid_profile())]
        members += [(f"extra{number}.txt", b"x") for number in range(MAX_ARCHIVE_MEMBERS)]
        self.assert_import_rejected(members, "Invalid or oversized profile archive")

    def test_duplicate_member_names_are_rejected(self) -> None:
        members = [("profile.json", valid_profile()), ("profile.json", valid_profile())]
        self.assert_import_rejected(members, "Invalid or oversized profile archive")

    def test_archives_over_the_total_size_limit_are_rejected(self) -> None:
        with patch("mbox_streamdeck.gui.storage.MAX_ARCHIVE_BYTES", 10):
            self.assert_import_rejected([("profile.json", valid_profile())], "Invalid or oversized profile archive")


if __name__ == "__main__":
    unittest.main()
