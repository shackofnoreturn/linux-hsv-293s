import os
import subprocess
import unittest
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from mbox_streamdeck.runtime import effects
from mbox_streamdeck.runtime.deck_types import Effect


class FakeStdin:
    def __init__(self):
        self.data = b""
        self.closed = False

    def write(self, data):
        self.data += data

    def close(self):
        self.closed = True


class FakeLauncher:
    def __init__(self, *, fail=False):
        self.calls = []
        self.fail = fail
        self.stdin = FakeStdin()

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        if self.fail:
            raise FileNotFoundError(argv[0])
        return SimpleNamespace(stdin=self.stdin)


def available(*names):
    return lambda name: f"/usr/bin/{name}" if name in names else None


class RunEffectTests(unittest.TestCase):
    def test_run_launches_argv_without_a_shell(self):
        launcher = FakeLauncher()
        started = effects.execute(Effect("run", ["playerctl", "play-pause"]), cwd="/profile", launch=launcher)
        self.assertEqual(started, "playerctl")
        argv, kwargs = launcher.calls[0]
        self.assertEqual(argv, ["playerctl", "play-pause"])
        self.assertEqual(kwargs["cwd"], "/profile")
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertNotIn("shell", kwargs)

    def test_missing_program_or_empty_argv_is_ignored(self):
        self.assertIsNone(effects.execute(Effect("run", ["nope"]), launch=FakeLauncher(fail=True)))
        launcher = FakeLauncher()
        self.assertIsNone(effects.execute(Effect("run", []), launch=launcher))
        self.assertEqual(launcher.calls, [])

    def test_switch_profile_is_left_to_the_driver(self):
        launcher = FakeLauncher()
        self.assertIsNone(effects.execute(Effect("switch_profile", "Work"), launch=launcher))
        self.assertEqual(launcher.calls, [])

    def test_unknown_effect_kind_is_an_error(self):
        with self.assertRaises(ValueError):
            effects.execute(Effect("teleport", None))


class DesktopEffectTests(unittest.TestCase):
    def test_clipboard_uses_first_available_tool_and_writes_text(self):
        launcher = FakeLauncher()
        started = effects.execute(Effect("clipboard", "héllo"), launch=launcher, find=available("xclip"))
        self.assertEqual(started, "xclip")
        argv, kwargs = launcher.calls[0]
        self.assertEqual(argv, ["xclip", "-selection", "clipboard"])
        self.assertEqual(kwargs["stdin"], subprocess.PIPE)
        self.assertEqual(launcher.stdin.data, "héllo".encode("utf-8"))
        self.assertTrue(launcher.stdin.closed)

    def test_clipboard_without_any_tool_does_nothing(self):
        launcher = FakeLauncher()
        self.assertIsNone(effects.execute(Effect("clipboard", "x"), launch=launcher, find=available()))
        self.assertEqual(launcher.calls, [])

    def test_typing_puts_text_after_option_terminator(self):
        launcher = FakeLauncher()
        effects.execute(Effect("type", "--help"), launch=launcher, find=available("wtype"))
        self.assertEqual(launcher.calls[0][0], ["wtype", "--", "--help"])

    def test_open_accepts_only_web_links(self):
        for url in ("file:///etc/passwd", "javascript:alert(1)", "https:///no-host"):
            with self.subTest(url=url):
                launcher = FakeLauncher()
                self.assertIsNone(effects.execute(Effect("open", url), launch=launcher, find=available("xdg-open")))
                self.assertEqual(launcher.calls, [])
        url = "https://example.com/?a=1&b=two%20words"
        launcher = FakeLauncher()
        effects.execute(Effect("open", url), launch=launcher, find=available("xdg-open"))
        self.assertEqual(launcher.calls[0][0], ["xdg-open", url])

    def test_sound_path_is_absolute_so_it_cannot_read_as_an_option(self):
        launcher = FakeLauncher()
        effects.execute(Effect("sound", "-chime.wav"), launch=launcher, find=available("pw-play"))
        argv = launcher.calls[0][0]
        self.assertTrue(os.path.isabs(argv[-1]))
        self.assertEqual(os.path.basename(argv[-1]), "-chime.wav")

    def test_notify_separates_text_from_options(self):
        launcher = FakeLauncher()
        effects.execute(Effect("notify", "-x"), launch=launcher, find=available("notify-send"))
        self.assertEqual(launcher.calls[0][0], ["notify-send", "--", "-x"])


class ProbeEffectTests(unittest.TestCase):
    def test_probe_reports_reachability_through_callback(self):
        results = []
        done = Event()

        def collect(result):
            results.append(result)
            done.set()

        with patch.object(effects, "reachable", return_value=True) as reachable:
            self.assertIsNone(effects.execute(Effect("probe", {"host": "example.com", "port": 443}), on_result=collect))
            self.assertTrue(done.wait(2))
        reachable.assert_called_once_with("example.com", 443)
        self.assertEqual(results, [{"host": "example.com", "port": 443, "ok": True}])

    def test_probe_without_callback_starts_nothing(self):
        with patch.object(effects, "reachable") as reachable:
            effects.execute(Effect("probe", {"host": "example.com", "port": 443}))
        reachable.assert_not_called()


if __name__ == "__main__":
    unittest.main()
