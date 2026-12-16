import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import configure


class ConfigureTests(unittest.TestCase):
    def test_configure_key_copies_icon_into_profile_directory(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "source.png"
            source.write_bytes(b"not-decoded-by-configurator")
            profile_path = root / "profile" / "config.json"
            profile = configure._default_profile()

            with patch(
                "builtins.input",
                side_effect=["1-1", "Microphone", str(source), "notify-send 'Mic on'"],
            ):
                configure.configure_key(profile, profile_path)

            saved_key = profile["keys"]["1-1"]
            copied_icon = profile_path.parent / saved_key["image"]
            self.assertEqual(saved_key["label"], "Microphone")
            self.assertEqual(saved_key["command"], "notify-send 'Mic on'")
            self.assertTrue(copied_icon.is_file())
            self.assertEqual(copied_icon.read_bytes(), source.read_bytes())


if __name__ == "__main__":
    unittest.main()

