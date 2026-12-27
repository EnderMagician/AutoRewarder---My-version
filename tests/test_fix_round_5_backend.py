"""Fix round 5 tests (backend): closing during First Setup, late settings."""

import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

from selenium.common.exceptions import InvalidSessionIdException, WebDriverException

from src import keep_awake
from src.emulator.driver import DriverManager
from tests import test_fix_round_3_backend as r3


class _Edge:
    """The visible sign-in window. It stays open until someone closes it."""

    def __init__(self, blocked_page=False, blocked_handles=False):
        self.blocked_page = blocked_page
        self.blocked_handles = blocked_handles
        self.waiting = threading.Event()
        self.closed = threading.Event()

    def execute_cdp_cmd(self, *_args):
        pass

    def get(self, _url):
        if self.blocked_page:
            self.waiting.set()
            self.closed.wait(30)
        if self.closed.is_set():
            raise InvalidSessionIdException("closed")

    @property
    def window_handles(self):
        self.waiting.set()
        if self.blocked_handles:
            self.closed.wait(30)
            raise WebDriverException("disconnected: not connected to DevTools")
        return [] if self.closed.is_set() else ["w"]

    def quit(self):
        self.closed.set()


class CloseDuringFirstSetupTests(unittest.TestCase):
    setUp = r3.LockedStartTests.setUp

    def _start(self, edge):
        manager = mock.patch("src.api.DriverManager").start()
        manager.return_value.setup_driver.side_effect = lambda **_k: edge
        api = r3.AutoRewarderAPI()
        api.logs = []
        api.log = api.logs.append
        policy = mock.patch("src.api.edge_policy").start()
        self.addCleanup(mock.patch.stopall)
        policy.get_current_value.return_value = 1
        policy.is_supported.return_value = True
        policy.set_browser_signin_disabled.return_value = True
        real_sleep = time.sleep
        mock.patch(
            "src.api.time.sleep", side_effect=lambda s: real_sleep(min(s, 0.05))
        ).start()
        self.addCleanup(edge.closed.set)
        return api, policy

    def _in_setup(self, call, edge):
        results = []
        thread = threading.Thread(target=lambda: results.append(call()), daemon=True)
        thread.start()
        self.assertTrue(edge.waiting.wait(10))
        return thread, results

    def _assert_rolled_back(self, api, policy):
        policy.restore_value.assert_called_once_with(1)
        self.assertEqual(["a1", "a2"], [a["id"] for a in api.account_manager.list()])
        self.assertEqual("a1", api.account_manager.current_id())
        self.assertFalse(any("First Setup completed" in m for m in api.logs))

    def test_quitting_ends_the_setup_and_undoes_it(self):
        edge = _Edge()
        api, policy = self._start(edge)
        thread, results = self._in_setup(lambda: api.create_account("New"), edge)
        self.assertEqual(3, len(api.account_manager.list()))
        api.shut_down()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertTrue(edge.closed.is_set())
        self.assertEqual("setup_failed", results[0]["error"])
        self._assert_rolled_back(api, policy)

    def test_quitting_breaks_off_a_page_that_does_not_load(self):
        self._check_break_off(_Edge(blocked_page=True))

    def test_edge_closed_by_us_is_not_a_finished_sign_in(self):
        self._check_break_off(_Edge(blocked_handles=True))

    def _check_break_off(self, edge):
        api, policy = self._start(edge)
        thread, results = self._in_setup(lambda: api.create_account("New"), edge)
        api.shut_down(grace=0.2)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertFalse(results[0]["ok"])
        self._assert_rolled_back(api, policy)

    def test_quitting_while_edge_starts_cancels_too(self):
        edge = _Edge()
        api, policy = self._start(edge)
        api.driver_manager.setup_driver.side_effect = lambda **_k: (
            api.shut_down(grace=0) or edge
        )
        self.assertFalse(api.rerun_setup("a2"))
        self.assertTrue(edge.closed.is_set())
        self._assert_rolled_back(api, policy)

    def test_closing_only_edge_still_finishes_the_setup(self):
        edge = _Edge()
        api, policy = self._start(edge)
        thread, results = self._in_setup(lambda: api.create_account("New"), edge)
        edge.closed.set()
        thread.join(5)
        self.assertTrue(results[0]["ok"], api.logs)
        policy.restore_value.assert_called_once_with(1)
        self.assertIsNone(api._setup_driver)

    def test_run_that_starts_while_closing_is_stopped(self):
        api, _policy = self._start(_Edge())
        api._webview_window = mock.Mock()
        api._ui_ready = True
        api.shut_down()
        stopped = []
        api._run_current_account = lambda *_a, **_k: stopped.append(
            api._stop_event.is_set()
        ) or {**api._new_run_outcome(), "stopped": True}
        api.main(2, 0)
        self.assertEqual([True], stopped)
        self.assertEqual("stopped", api.run_all_accounts()["status"])
        api._webview_window.evaluate_js.assert_not_called()


class ClosedBrowserTests(unittest.TestCase):
    def test_calls_to_a_closed_browser_fail_at_once(self):
        # A real, harmless process in place of the driver program.
        process = subprocess.Popen(
            [sys.executable, "-c", "input()"], stdin=subprocess.PIPE
        )
        self.addCleanup(process.stdin.close)
        self.addCleanup(process.wait, 10)
        self.addCleanup(process.kill)
        fake = mock.Mock()
        fake.service.process = process
        send = fake.execute
        with mock.patch("src.emulator.driver.webdriver.Edge", return_value=fake):
            driver = DriverManager(profile_path="p").setup_driver()
        driver.execute("get", {"url": "x"})
        send.assert_called_once_with("get", {"url": "x"})
        process.kill()
        process.wait(10)
        with self.assertRaises(InvalidSessionIdException):
            driver.execute("get", {"url": "y"})
        send.assert_called_once()


class LateSettingsTests(unittest.TestCase):
    setUp = r3.LockedStartTests.setUp
    _start_locked = r3.LockedStartTests._start_locked

    def test_first_click_never_uses_the_default_values(self):
        for name, args in (("main", (30, 20)), ("run_all_accounts", (False,))):
            with self.subTest(name):
                self.doCleanups()
                self.setUp()
                api = self._start_locked()
                ui = []
                api._call_ui = lambda fn, *_a: ui.append(fn)
                api._sleep_with_stop = lambda _s: False
                ran = []

                def run_current(pc, mobile, **_kw):
                    ran.append(pc)
                    return {**api._new_run_outcome(), "error": "pc_search_incomplete"}

                api._run_current_account = run_current
                out = getattr(api, name)(*args)
                self.assertEqual("settings_unreadable", out["error"])
                self.assertEqual([], ran)
                self.assertIn("load_saved_choices", ui)
                self.assertTrue(any("start again" in m for m in api.logs), api.logs)
                getattr(api, name)(*args)
                self.assertTrue(ran, "the next click must run")

    def test_scheduled_run_does_not_wait_for_a_second_try(self):
        api = self._start_locked()
        api.run_origin = r3.cli.RUN_ORIGIN_SCHEDULED
        api._run_current_account = mock.Mock(
            return_value={**api._new_run_outcome(), "error": "pc_search_incomplete"}
        )
        api.main(2, 0, run_context="scheduled")
        api._run_current_account.assert_called_once()


class BrowserDiesDuringSearchesTests(unittest.TestCase):
    """The PC slept, so Edge was gone: "invalid session id" for every search."""

    def _run(self, crashes, count=5, mobile=False, daily_first=False, daily_due=True):
        """Real run code and search loop; *crashes* = search numbers that die."""
        api = r3.BrowserCrashReasonTests._api(self, True, daily_first, crash=False)
        del api.search_engine.perform_searches
        engine = api.search_engine
        dead, starts, searched = [], [], []

        def enter(driver, _human, query, _mobile):
            if driver in dead or (crashes and len(searched) == crashes[0]):
                if driver not in dead:
                    crashes.pop(0)
                    dead.append(driver)
                raise InvalidSessionIdException("invalid session id")
            searched.append(query)

        def start(mobile=False):
            starts.append(mobile)
            return mock.Mock(name=f"driver{len(starts)}")

        def alive(mobile=False):
            if api._driver not in dead:
                return False
            api._driver = start(mobile)
            return True

        api.driver_manager.setup_driver.side_effect = start
        api._ensure_driver_alive = alive
        api._attempt_daily_set = lambda mobile=False: api._driver not in dead
        api.daily_set.should_perform_daily_set.return_value = daily_due
        api.global_settings.get_force_tasks.return_value = {"force_daily_tasks": False}
        api.visual_alive = []
        api._run_visual_search_if_needed = lambda: api.visual_alive.append(
            api._driver not in dead
        )
        engine._enter_query = enter
        engine._browse_results = lambda *_a: "News"
        engine._random_pause = lambda _e: False
        engine._add_to_history = mock.Mock()
        with mock.patch("src.search.engine.time.sleep"), mock.patch(
            "src.search.engine.HumanBehavior"
        ), mock.patch("src.search.engine.search_delay", return_value=0), mock.patch(
            "src.api.time.sleep"
        ):
            pc, mob = (0, count) if mobile else (count, 0)
            out = api._run_current_account(pc, mob, include_daily_tasks=not mobile)
        return api, out, searched, starts

    def test_remaining_searches_run_in_a_new_browser(self):
        for mobile, daily_first in ((False, False), (False, True), (True, False)):
            with self.subTest(mobile=mobile, daily_first=daily_first):
                api, out, searched, starts = self._run(
                    [2], mobile=mobile, daily_first=daily_first
                )
                self.assertEqual(["q0", "q1", "q2", "q3", "q4"], searched)
                self.assertEqual([mobile, mobile], starts)
                self.assertTrue(out["completed"], api.logs)
                self.assertIsNone(out["error"])
                bucket = "mobile" if mobile else "pc"
                self.assertEqual(5, out[f"{bucket}_completed"])
                self.assertEqual(5, api._session_counts[bucket])

    def test_browser_that_keeps_dying_ends_the_searches(self):
        api, out, searched, starts = self._run([0, 1, 2, 3])
        self.assertEqual(["q0", "q1"], searched)
        # Two restarts for the searches, one more for the Daily tasks.
        self.assertEqual(4, len(starts))
        self.assertEqual("browser_crashed", out["error"])
        self.assertEqual(2, out["pc_completed"])
        self.assertTrue(out["daily_success"], api.logs)

    def test_visual_search_gets_a_living_browser_without_daily_tasks(self):
        api, _out, _searched, _starts = self._run([0, 1, 2, 3], daily_due=False)
        self.assertEqual([True], api.visual_alive)


class KeepAwakeTests(unittest.TestCase):
    setUp = r3.LockedStartTests.setUp

    def test_windows_is_asked_and_released(self):
        kernel = mock.Mock()
        with mock.patch.object(keep_awake.sys, "platform", "win32"), mock.patch(
            "ctypes.windll", mock.Mock(kernel32=kernel), create=True
        ):
            keep_awake.keep_awake(True)
            keep_awake.keep_awake(False)
        states = [c.args[0].value for c in kernel.SetThreadExecutionState.mock_calls]
        self.assertEqual([0x80000001, 0x80000000], states)

    def test_runs_keep_the_pc_awake_from_start_to_end(self):
        for name, args in (("main", (2, 0)), ("run_all_accounts", ())):
            with self.subTest(name):
                api = r3.AutoRewarderAPI()
                api.log = lambda _m: None
                api._sleep_with_stop = lambda _s: False
                events = []
                api._run_current_account = lambda *_a, **_k: events.append("run") or {
                    **api._new_run_outcome(),
                    "error": "pc_search_incomplete",
                }
                with mock.patch("src.api.keep_awake", side_effect=events.append):
                    getattr(api, name)(*args)
                self.assertEqual([True, "run"], events[:2])
                self.assertIs(False, events[-1])


if __name__ == "__main__":
    unittest.main()
