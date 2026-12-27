"""Only one AutoRewarder window per data folder; a second launch shows the first."""

import os
import pathlib
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest import mock

import tests  # noqa: F401  (safety guard)
from src import single_instance as si

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

# Runs the real AutoRewarder.py with a fake window library and a fake API.
_LAUNCHER = """
import runpy, sys, threading, types
import tests

def say(text):
    print(text, flush=True)

class Closed(list):
    def __iadd__(self, handler):
        self.append(handler)
        return self

class Window:
    def __init__(self):
        self.events = types.SimpleNamespace(shown=threading.Event(), closed=Closed())
    def show(self): say("SHOW")
    def restore(self): say("RESTORE")

window = Window()

class SlowHistoryWindow:
    def destroy(self):
        say("CLOSING HISTORY")
        sys.stdin.readline()

webview = types.ModuleType("webview")
webview.windows = [window, *([SlowHistoryWindow()] if WITH_HISTORY else [])]

def create_window(**_kwargs):
    say("WINDOW")
    return window

def start(**_kwargs):
    window.events.shown.set()
    say("OPEN")
    sys.stdin.readline()
    for handler in window.events.closed:
        handler()
    say("CLOSED")
    sys.stdin.readline()

webview.create_window, webview.start = create_window, start

class AutoRewarderAPI:
    def __init__(self): say("API")
    def set_window(self, _window): pass
    def get_close_to_tray(self): return False
    def shut_down(self): say("STOP")

api = types.ModuleType("src.api")
api.AutoRewarderAPI = AutoRewarderAPI
headless = types.ModuleType("AutoRewarder_CLI")
headless.main = lambda: say("HEADLESS")
sys.modules.update({"webview": webview, "src.api": api, "AutoRewarder_CLI": headless})
sys.argv = ["AutoRewarder.py", *sys.argv[1:]]
runpy.run_path("AutoRewarder.py", run_name="__main__")
"""


class _App:
    def __init__(self, case, *args, with_history=False):
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                f"WITH_HISTORY = {with_history}\n{_LAUNCHER}",
                *args,
            ],
            cwd=REPO_ROOT,
            env=os.environ.copy(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.lines = []
        self._queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()
        case.addCleanup(self._end)

    def _read(self):
        for line in self.process.stdout:
            self._queue.put(line.strip())
        self._queue.put(None)

    def _end(self):
        self.process.kill()
        self.process.wait(10)
        self.process.stdin.close()
        self.process.stdout.close()

    def wait_for(self, text, timeout=30):
        deadline = time.monotonic() + timeout
        while text not in self.lines:
            line = self._queue.get(timeout=max(0.1, deadline - time.monotonic()))
            if line is None:
                raise AssertionError(f"ended before {text}: {self.lines}")
            self.lines.append(line)

    def finish(self, timeout=30):
        code = self.process.wait(timeout)
        while (line := self._queue.get(timeout=5)) is not None:
            self.lines.append(line)
        return code

    def send_line(self):
        self.process.stdin.write("\n")
        self.process.stdin.flush()


class RealLaunchTests(unittest.TestCase):
    def test_second_launch_shows_the_first_window_and_exits(self):
        first = _App(self)
        first.wait_for("OPEN")

        second = _App(self)
        self.assertEqual(0, second.finish())
        self.assertEqual([], second.lines, "nothing may be loaded or opened")
        first.wait_for("SHOW")
        self.assertIn("RESTORE", first.lines)

        # Scheduled runs are separate programs and must still start.
        scheduled = _App(self, "--headless")
        self.assertEqual(0, scheduled.finish())
        self.assertEqual(["HEADLESS"], scheduled.lines)

    def test_quitting_app_stops_its_run_and_the_next_launch_waits_for_it(self):
        first = _App(self)
        first.wait_for("OPEN")
        first.send_line()
        first.wait_for("CLOSED")
        first.wait_for("STOP")

        second = _App(self)
        with self.assertRaises(queue.Empty):
            second.wait_for("WINDOW", timeout=4)
        self.assertNotIn("SHOW", first.lines)
        first.send_line()
        first.finish()
        second.wait_for("OPEN")

    def test_launch_while_the_other_windows_still_close_waits_too(self):
        first = _App(self, with_history=True)
        first.wait_for("OPEN")
        first.send_line()
        first.wait_for("CLOSING HISTORY")

        second = _App(self)
        with self.assertRaises(queue.Empty):
            second.wait_for("WINDOW", timeout=4)
        self.assertNotIn("SHOW", first.lines)
        self.assertIsNone(second.process.poll(), "must wait, not give up")
        first.send_line()
        first.send_line()
        first.finish()
        second.wait_for("OPEN")

    def test_crashed_app_does_not_block_the_next_launch(self):
        first = _App(self)
        first.wait_for("OPEN")
        first.process.kill()
        second = _App(self)
        second.wait_for("OPEN")


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.address = si.channel_address(uuid.uuid4().hex)
        for name, value in (("_ANSWER_SECONDS", 0.4), ("_RETRY_SECONDS", 0.05)):
            patcher = mock.patch.object(si, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(si, "_allow_foreground")
        self.allow = patcher.start()
        self.addCleanup(patcher.stop)

    def _first(self):
        state, channel = si.claim_or_show_running(self.address)
        self.assertEqual(si.FIRST, state)
        self.addCleanup(channel.close)
        return channel

    def test_many_launches_in_a_row_all_show_the_first(self):
        channel = self._first()
        shown = []
        channel.show = lambda: shown.append(1)
        for _ in range(5):
            self.assertEqual(
                (si.SHOWN, None), si.claim_or_show_running(self.address, 5)
            )
        self.assertEqual(5, len(shown))
        self.allow.assert_called_with(os.getpid())

    def test_launches_at_the_same_moment_give_one_first(self):
        results = []
        gate = threading.Barrier(6)

        def launch():
            gate.wait()
            results.append(si.claim_or_show_running(self.address, 10))

        threads = [threading.Thread(target=launch) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        for _state, channel in results:
            if channel is not None:
                self.addCleanup(channel.close)
        states = sorted(state for state, _channel in results)
        self.assertEqual([si.FIRST] + [si.SHOWN] * 5, states)

    def test_window_that_does_not_react_never_gives_a_second_app(self):
        for show in (lambda: time.sleep(3), mock.Mock(side_effect=RuntimeError("x"))):
            with self.subTest(show=show):
                self.address = si.channel_address(uuid.uuid4().hex)
                self._first().show = show
                self.assertEqual(
                    (si.STUCK, None), si.claim_or_show_running(self.address, 1)
                )

    def test_connection_that_never_opens_ends_in_time(self):
        never = threading.Event()

        def connect(*_args):
            never.wait(30)
            raise OSError

        self.addCleanup(never.set)
        with mock.patch.object(
            si, "AppChannel", side_effect=OSError
        ), mock.patch.object(si, "Client", side_effect=connect):
            start = time.monotonic()
            self.assertEqual(
                (si.STUCK, None), si.claim_or_show_running(self.address, 1)
            )
        self.assertLess(time.monotonic() - start, 5)

    def test_app_of_another_user_right_is_reported_not_doubled(self):
        with mock.patch.object(
            si, "AppChannel", side_effect=PermissionError
        ), mock.patch.object(si, "Client", side_effect=PermissionError):
            self.assertEqual((si.STUCK, None), si.claim_or_show_running(self.address))

    def test_broken_channel_without_another_app_still_opens(self):
        with mock.patch.object(
            si, "AppChannel", side_effect=OSError
        ), mock.patch.object(si, "Client", side_effect=FileNotFoundError):
            self.assertEqual((si.FIRST, None), si.claim_or_show_running(self.address))

    def test_strange_caller_does_not_end_the_service(self):
        channel = self._first()
        shown = []
        channel.show = lambda: shown.append(1)
        with si.Client(self.address, si._family()):
            pass
        with si.Client(self.address, si._family()) as conn:
            conn.send_bytes(b"x" * 5000)
        with si.Client(self.address, si._family()) as conn:
            conn.send_bytes(b"other")
        self.assertEqual([], shown)
        self.assertEqual((si.SHOWN, None), si.claim_or_show_running(self.address, 10))

    def test_other_data_folder_is_another_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            one, two = os.path.join(tmp, "a"), os.path.join(tmp, "b")
            self.assertNotEqual(si.channel_address(one), si.channel_address(two))
            self.assertEqual(
                si.channel_address(one),
                si.channel_address(os.path.join(two, "..", "a")),
            )

    def test_window_still_starting_is_left_alone(self):
        window = mock.Mock()
        window.events.shown.is_set.return_value = False
        si.show_window(window)
        window.show.assert_not_called()
        window.events.shown.is_set.return_value = True
        si.show_window(window)
        window.show.assert_called_once_with()

    def test_stuck_app_message_is_plain(self):
        if sys.platform == "win32":
            with mock.patch("ctypes.windll") as windll:
                si.tell_stuck()
            text = windll.user32.MessageBoxW.call_args.args[1]
            self.assertIn("already running", text)

    def test_stuck_message_on_linux_is_a_window_or_at_least_printed(self):
        widgets = mock.Mock()
        modules = {"PySide6": mock.Mock(), "PySide6.QtWidgets": widgets}
        with mock.patch.object(si.sys, "platform", "linux"), mock.patch(
            "builtins.print"
        ) as printed:
            with mock.patch.dict(sys.modules, modules):
                si.tell_stuck()
            text = widgets.QMessageBox.information.call_args.args[2]
            self.assertIn("already running", text)
            self.assertIn("Edge sign-in window", text)
            printed.assert_not_called()
            with mock.patch.dict(sys.modules, {"PySide6.QtWidgets": None}):
                si.tell_stuck()
            printed.assert_called_once_with(text)


if __name__ == "__main__":
    unittest.main()
