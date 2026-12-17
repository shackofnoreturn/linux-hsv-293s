import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

PROJECT = Path(__file__).resolve().parent.parent
PACKAGE = "mbox_streamdeck"
LAUNCHERS = ("gui.py", "driver.py", "configure.py", "features.py")
NOT_INSTALLED = ("tests", "tools")


@unittest.skipUnless(os.name == "posix", "Installer requires a POSIX shell")
class InstallerTests(unittest.TestCase):
    def test_udev_rule_precedes_seat_acl_and_targets_vendor_interface(self):
        rule = PROJECT / "70-mbox-streamdeck.rules"
        contents = rule.read_text(encoding="utf-8")
        self.assertLess(rule.name, "73-seat-late.rules")
        self.assertIn('IMPORT{builtin}="usb_id"', contents)
        self.assertIn('ENV{ID_USB_INTERFACE_NUM}=="00", TAG+="uaccess"', contents)

    def test_installs_package_and_preserves_existing_profile(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "source"
            source.mkdir()
            for name in ("install.sh", "70-mbox-streamdeck.rules", *LAUNCHERS):
                shutil.copy2(PROJECT / name, source / name)
            shutil.copytree(PROJECT / PACKAGE, source / PACKAGE, ignore=shutil.ignore_patterns("__pycache__"))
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
            app = home / ".local/share/mbox-streamdeck"
            app.mkdir(parents=True)
            (app / "gui_app.py").write_text("flat module from an earlier install", encoding="utf-8")
            (app / "actions.py").write_text("flat module from an earlier install", encoding="utf-8")
            env = dict(os.environ, HOME=str(home), PATH=str(commands) + os.pathsep + os.environ["PATH"])
            env.pop("XDG_DATA_HOME", None)
            env.pop("XDG_CONFIG_HOME", None)
            install = ["bash", str(source / "install.sh"), "--no-launch"]
            subprocess.run(install, env=env, check=True, capture_output=True, text=True)
            self.assertFalse((app / "gui_app.py").exists())
            self.assertFalse((app / "actions.py").exists())
            self.assertTrue((app / PACKAGE / "gui" / "app.py").is_file())
            self.assertTrue((app / "features.py").is_file())
            subprocess.run([sys.executable, str(app / "features.py"), "--help"], check=True, capture_output=True)
            config = home / ".config/mbox-streamdeck/config.json"
            self.assertEqual(config.read_text(encoding="utf-8"), '{"old": true}')
            self.assertEqual((config.parent / "icons/key.png").read_bytes(), b"icon")
            desktop = (home / ".local/share/applications/mbox-streamdeck.desktop").read_text(encoding="utf-8")
            self.assertIn(f'Exec=/usr/bin/python3 "{home}/.local/share/mbox-streamdeck/gui.py"', desktop)
            privileged_calls = (home / "sudo.log").read_text(encoding="utf-8")
            self.assertIn("pacman -S --needed --noconfirm python python-pillow python-hidapi tk playerctl wireplumber xdg-utils xdg-terminal-exec", privileged_calls)
            self.assertIn("/etc/udev/rules.d/70-mbox-streamdeck.rules", privileged_calls)
            self.assertIn("--property-match=ID_VENDOR_ID=6603 --property-match=ID_MODEL_ID=1014", privileged_calls)
            config.write_text('{"new": true}', encoding="utf-8")
            retired = app / PACKAGE / "gui" / "retired.py"
            retired.write_text("module removed from the package", encoding="utf-8")
            subprocess.run(install, env=env, check=True, capture_output=True, text=True)
            self.assertEqual(config.read_text(encoding="utf-8"), '{"new": true}')
            self.assertFalse(retired.exists())


class InstallManifestTests(unittest.TestCase):
    def test_project_root_holds_only_launchers(self):
        root_modules = sorted(path.name for path in PROJECT.glob("*.py"))
        self.assertEqual(root_modules, sorted(LAUNCHERS))

    def test_package_imports_stay_inside_the_installed_tree(self):
        local_roots = {path.stem for path in PROJECT.glob("*.py")} | set(NOT_INSTALLED)
        files = [*sorted((PROJECT / PACKAGE).rglob("*.py")), *(PROJECT / name for name in LAUNCHERS)]
        problems = []
        for path in files:
            for module in _absolute_imports(path):
                top = module.split(".")[0]
                if top in local_roots:
                    problems.append(f"{path.relative_to(PROJECT)} imports {module}")
                elif top == PACKAGE and not _module_file(module).is_file():
                    problems.append(f"{path.relative_to(PROJECT)} imports missing {module}")
        self.assertEqual(problems, [])


def _absolute_imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module


def _module_file(dotted):
    base = PROJECT.joinpath(*dotted.split("."))
    module = base.with_suffix(".py")
    return module if module.is_file() else base / "__init__.py"


if __name__ == "__main__":
    unittest.main()
