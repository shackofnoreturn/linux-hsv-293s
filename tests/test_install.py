import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.name == "posix", "Installer requires a POSIX shell")
class InstallerTests(unittest.TestCase):
    def test_udev_rule_precedes_seat_acl_and_targets_vendor_interface(self):
        project = Path(__file__).resolve().parent.parent
        rule = project / "70-mbox-streamdeck.rules"
        contents = rule.read_text(encoding="utf-8")
        self.assertLess(rule.name, "73-seat-late.rules")
        self.assertIn('IMPORT{builtin}="usb_id"', contents)
        self.assertIn('ENV{ID_USB_INTERFACE_NUM}=="00", TAG+="uaccess"', contents)

    def test_installs_and_preserves_existing_profile(self):
        project = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "source"
            source.mkdir()
            for name in ("install.sh", "gui.py", "driver.py", "configure.py", "capture_input.py", "features.py", "70-mbox-streamdeck.rules"):
                shutil.copy2(project / name, source / name)
            (source / "config.json").write_text('{"old": true}', encoding="utf-8")
            (source / "icons").mkdir()
            (source / "icons" / "key.png").write_bytes(b"icon")
            commands = root / "bin"
            commands.mkdir()
            for name, body in {
                "id": "printf '1000\\n'",
                "pacman": "exit 0",
                "sudo": 'printf "%s\\n" "$*" >> "$HOME/sudo.log"',
            }.items():
                path = commands / name
                path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
                path.chmod(0o755)
            home = root / "home with spaces"
            home.mkdir()
            env = dict(os.environ, HOME=str(home), PATH=str(commands) + os.pathsep + os.environ["PATH"])
            env.pop("XDG_DATA_HOME", None)
            env.pop("XDG_CONFIG_HOME", None)
            subprocess.run(["bash", str(source / "install.sh"), "--no-launch"], env=env, check=True, capture_output=True, text=True)
            config = home / ".config/mbox-streamdeck/config.json"
            self.assertTrue((home / ".local/share/mbox-streamdeck/features.py").is_file())
            self.assertEqual(config.read_text(encoding="utf-8"), '{"old": true}')
            self.assertEqual((config.parent / "icons/key.png").read_bytes(), b"icon")
            desktop = (home / ".local/share/applications/mbox-streamdeck.desktop").read_text(encoding="utf-8")
            self.assertIn(f'Exec=/usr/bin/python3 "{home}/.local/share/mbox-streamdeck/gui.py"', desktop)
            privileged_calls = (home / "sudo.log").read_text(encoding="utf-8")
            self.assertIn("pacman -S --needed --noconfirm python python-pillow python-hidapi tk playerctl wireplumber xdg-utils xdg-terminal-exec", privileged_calls)
            self.assertIn("/etc/udev/rules.d/70-mbox-streamdeck.rules", privileged_calls)
            self.assertIn("--property-match=ID_VENDOR_ID=6603 --property-match=ID_MODEL_ID=1014", privileged_calls)
            config.write_text('{"new": true}', encoding="utf-8")
            subprocess.run(["bash", str(source / "install.sh"), "--no-launch"], env=env, check=True, capture_output=True, text=True)
            self.assertEqual(config.read_text(encoding="utf-8"), '{"new": true}')


if __name__ == "__main__":
    unittest.main()

