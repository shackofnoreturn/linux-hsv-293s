"""Tests for gui_theme.dark_mode: which OS probe is asked, how each answer is read, and the dark fallback."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from mbox_streamdeck.gui.theme import _linux_dark_mode, _macos_dark_style, _windows_uses_light_theme, dark_mode

PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def fake_run(*replies):
    """A subprocess.run stand-in that answers each call in turn. An exception instance is raised instead."""
    pending = list(replies)

    def run(*args, **kwargs):
        reply = pending.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return SimpleNamespace(stdout=reply, returncode=0)

    return run


def fake_winreg(value=None, error=None):
    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

    opened = []

    def open_key(hive, path):
        opened.append(path)
        if error is not None:
            raise error
        return Key()

    def query(key, name):
        opened.append(name)
        return value, 4

    module = SimpleNamespace(HKEY_CURRENT_USER=object(), OpenKey=open_key, QueryValueEx=query)
    module.opened = opened
    return module


class DarkModeChoiceTests(unittest.TestCase):
    def test_windows_light_setting_means_light(self) -> None:
        with patch("mbox_streamdeck.gui.theme._windows_uses_light_theme", return_value=True):
            self.assertIs(dark_mode("Windows"), False)

    def test_windows_dark_setting_means_dark(self) -> None:
        with patch("mbox_streamdeck.gui.theme._windows_uses_light_theme", return_value=False):
            self.assertIs(dark_mode("Windows"), True)

    def test_unknown_windows_setting_falls_back_to_dark(self) -> None:
        with patch("mbox_streamdeck.gui.theme._windows_uses_light_theme", return_value=None):
            self.assertIs(dark_mode("Windows"), True)

    def test_macos_answer_is_used_when_known(self) -> None:
        for answer, expected in ((True, True), (False, False)):
            with self.subTest(answer=answer), patch("mbox_streamdeck.gui.theme._macos_dark_style", return_value=answer):
                self.assertIs(dark_mode("Darwin"), expected)

    def test_unknown_macos_setting_falls_back_to_dark(self) -> None:
        with patch("mbox_streamdeck.gui.theme._macos_dark_style", return_value=None):
            self.assertIs(dark_mode("Darwin"), True)

    def test_linux_answer_is_used_when_known(self) -> None:
        with patch("mbox_streamdeck.gui.theme._linux_dark_mode", return_value=False):
            self.assertIs(dark_mode("Linux"), False)
        with patch("mbox_streamdeck.gui.theme._linux_dark_mode", return_value=None):
            self.assertIs(dark_mode("Linux"), True)

    def test_only_the_probe_for_the_named_system_is_asked(self) -> None:
        windows, mac, linux = Mock(return_value=None), Mock(return_value=None), Mock(return_value=False)
        with patch("mbox_streamdeck.gui.theme._windows_uses_light_theme", windows), \
                patch("mbox_streamdeck.gui.theme._macos_dark_style", mac), patch("mbox_streamdeck.gui.theme._linux_dark_mode", linux):
            self.assertIs(dark_mode("Linux"), False)
        windows.assert_not_called()
        mac.assert_not_called()
        linux.assert_called_once_with()

    def test_without_a_name_the_running_platform_is_used(self) -> None:
        with patch("mbox_streamdeck.gui.theme.platform.system", return_value="Windows"), \
                patch("mbox_streamdeck.gui.theme._windows_uses_light_theme", return_value=True) as windows:
            self.assertIs(dark_mode(), False)
        windows.assert_called_once_with()


class WindowsProbeTests(unittest.TestCase):
    def test_reads_the_apps_use_light_theme_value(self) -> None:
        fake = fake_winreg(value=0)
        with patch.dict(sys.modules, {"winreg": fake}):
            self.assertIs(_windows_uses_light_theme(), False)
        self.assertEqual(fake.opened, [PERSONALIZE, "AppsUseLightTheme"])

    def test_a_light_value_is_reported_as_light(self) -> None:
        with patch.dict(sys.modules, {"winreg": fake_winreg(value=1)}):
            self.assertIs(_windows_uses_light_theme(), True)

    def test_a_missing_registry_value_is_unknown(self) -> None:
        with patch.dict(sys.modules, {"winreg": fake_winreg(error=OSError("missing"))}):
            self.assertIsNone(_windows_uses_light_theme())

    def test_a_platform_without_winreg_is_unknown(self) -> None:
        with patch.dict(sys.modules, {"winreg": None}):
            self.assertIsNone(_windows_uses_light_theme())


class MacosProbeTests(unittest.TestCase):
    def test_dark_style_answer_is_dark(self) -> None:
        run = Mock(return_value=SimpleNamespace(returncode=0, stdout="Dark\n"))
        with patch("mbox_streamdeck.gui.theme.subprocess.run", run):
            self.assertIs(_macos_dark_style(), True)
        run.assert_called_once()
        self.assertEqual(run.call_args[0][0], ["defaults", "read", "-g", "AppleInterfaceStyle"])

    def test_missing_key_means_the_light_style(self) -> None:
        run = Mock(return_value=SimpleNamespace(returncode=1, stdout=""))
        with patch("mbox_streamdeck.gui.theme.subprocess.run", run):
            self.assertIs(_macos_dark_style(), False)

    def test_a_missing_defaults_command_is_unknown(self) -> None:
        with patch("mbox_streamdeck.gui.theme.subprocess.run", side_effect=OSError("no defaults")):
            self.assertIsNone(_macos_dark_style())


class LinuxProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("GTK_THEME", None)

    def test_portal_dark_scheme_is_used_first(self) -> None:
        run = Mock(side_effect=fake_run("(<<uint32 1>>,)"))
        with patch("mbox_streamdeck.gui.theme.subprocess.run", run):
            self.assertIs(_linux_dark_mode(), True)
        self.assertEqual(run.call_count, 1)
        self.assertIn("org.freedesktop.appearance", run.call_args[0][0])

    def test_portal_light_scheme_is_used_first(self) -> None:
        with patch("mbox_streamdeck.gui.theme.subprocess.run", side_effect=fake_run("(<<uint32 2>>,)")):
            self.assertIs(_linux_dark_mode(), False)

    def test_gtk_theme_variable_naming_dark_means_dark(self) -> None:
        os.environ["GTK_THEME"] = "Adwaita:dark"
        run = Mock(side_effect=fake_run(""))
        with patch("mbox_streamdeck.gui.theme.subprocess.run", run):
            self.assertIs(_linux_dark_mode(), True)
        self.assertEqual(run.call_count, 1)

    def test_gsettings_prefer_light_means_light(self) -> None:
        with patch("mbox_streamdeck.gui.theme.subprocess.run", side_effect=fake_run("", "'prefer-light'\n")):
            self.assertIs(_linux_dark_mode(), False)

    def test_gsettings_prefer_dark_means_dark(self) -> None:
        with patch("mbox_streamdeck.gui.theme.subprocess.run", side_effect=fake_run("", "'prefer-dark'\n")):
            self.assertIs(_linux_dark_mode(), True)

    def test_gtk_theme_name_decides_when_the_scheme_is_default(self) -> None:
        with patch("mbox_streamdeck.gui.theme.subprocess.run", side_effect=fake_run("", "'default'\n", "'Yaru-dark'\n")):
            self.assertIs(_linux_dark_mode(), True)
        with patch("mbox_streamdeck.gui.theme.subprocess.run", side_effect=fake_run("", "'default'\n", "'Yaru'\n")):
            self.assertIs(_linux_dark_mode(), False)

    def test_no_probe_answering_is_unknown(self) -> None:
        with patch("mbox_streamdeck.gui.theme.subprocess.run", side_effect=fake_run(OSError("no gdbus"), OSError("no gsettings"))):
            self.assertIsNone(_linux_dark_mode())

    def test_a_failing_gsettings_call_is_unknown(self) -> None:
        failure = subprocess.CalledProcessError(1, "gsettings")
        with patch("mbox_streamdeck.gui.theme.subprocess.run", side_effect=fake_run("", failure)):
            self.assertIsNone(_linux_dark_mode())


if __name__ == "__main__":
    unittest.main()
