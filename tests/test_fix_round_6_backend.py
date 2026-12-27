"""Fix round 6 tests (backend): no internet, closing with the hidden browser open."""

import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from selenium.common.exceptions import InvalidSessionIdException, WebDriverException

from src.api import _describe_missing
from src.errors import is_browser_dead, is_network_error
from src.search import engine as engine_module
from tests import test_fix_round_3_backend as r3

_OFFLINE = (
    "unknown error: net::ERR_INTERNET_DISCONNECTED",
    "unknown error: net::ERR_NAME_NOT_RESOLVED",
)


class NoInternetTests(unittest.TestCase):
    """Real run code and search loop; the fake browser is offline for a while."""

    def _run(self, offline_from, tries, text, dies=False, daily_first=False, refine=False):
        api = r3.BrowserCrashReasonTests._api(self, True, daily_first, crash=False)
        del api.search_engine.perform_searches
        engine = api.search_engine
        api.global_settings.get_force_tasks.return_value = {"force_daily_tasks": False}
        api.searched, api.waits, api.dead, api.starts = [], [], [], 0
        api.daily_online, api.sent_offline = [], []
        left = [tries]

        def offline():
            return len(api.searched) >= offline_from and left[0] > 0

        def get(driver, _url):
            if driver in api.dead:
                raise InvalidSessionIdException("invalid session id")
            if offline():
                if dies and api.starts == 1:
                    api.dead.append(driver)
                    raise InvalidSessionIdException("invalid session id")
                left[0] -= 1
                raise WebDriverException(text)

        def enter(driver, _human, query, _mobile):
            driver.on_error_page = offline()
            if driver.on_error_page:
                left[0] -= 1
                api.sent_offline.append(query)
            else:
                api.searched.append(query)

        def start(mobile=False):
            api.starts += 1
            driver = mock.Mock(on_error_page=False)
            driver.current_url = "https://www.bing.com/search?q=x"
            driver.execute_script.side_effect = lambda _js: (
                "chrome-error://chromewebdata/"
                if driver.on_error_page
                else "https://www.bing.com/search?q=x"
            )
            driver.get.side_effect = lambda url: get(driver, url)
            return driver

        def alive(mobile=False):
            if api._driver not in api.dead:
                return False
            api._driver = start()
            return True

        def daily(mobile=False):
            api.daily_online.append(not offline())
            return True

        api.driver_manager.setup_driver.side_effect = start
        api._ensure_driver_alive = alive
        api._attempt_daily_set = daily
        engine._enter_query = enter
        engine._browse_results = lambda *_a: "All" if refine else "News"
        engine._read_a_result = lambda *_a: None
        engine._random_pause = lambda _e: False
        engine._add_to_history = mock.Mock()
        api._stop_event = mock.Mock()
        api._stop_event.is_set.return_value = False
        api._stop_event.wait.side_effect = lambda s: api.waits.append(s) and False
        with mock.patch("src.search.engine.time.sleep"), mock.patch(
            "src.search.engine.HumanBehavior"
        ), mock.patch("src.search.engine.search_delay", return_value=0), mock.patch(
            "src.api.time.sleep"
        ), mock.patch(
            "src.search.engine.REFINE_FROM_RESULTS", 2 if refine else 0
        ):
            return api, api._run_current_account(5, 0)

    def test_searches_wait_for_the_internet(self):
        for text in _OFFLINE:
            for dies in (False, True):
                with self.subTest(text=text, dies=dies):
                    api, out = self._run(2, 6, text, dies)
                    self.assertEqual(["q0", "q1", "q2", "q3", "q4"], api.searched)
                    self.assertTrue(out["completed"], api.logs)
                    self.assertEqual(2 if dies else 1, api.starts)
                    self.assertEqual(6, api.waits.count(10))
                    text_log = " ".join(api.logs)
                    self.assertEqual(1, text_log.count("No internet connection."))

    def test_search_typed_into_an_open_page_is_sent_again(self):
        api, out = self._run(2, 4, _OFFLINE[0], refine=True)
        self.assertEqual(["q2"], api.sent_offline)
        self.assertEqual(["q0", "q1", "q2", "q3", "q4"], api.searched)
        self.assertEqual(5, out["pc_completed"])
        self.assertTrue(out["completed"], api.logs)
        self.assertEqual(3, api.waits.count(10))

    def test_error_page_left_after_reading_is_not_typed_into(self):
        # current_url still names the results page there.
        engine = engine_module.SearchEngine()
        driver = mock.Mock(current_url="https://www.bing.com/search?q=x")
        driver.execute_script.return_value = "https://www.bing.com/search?q=x"
        self.assertTrue(engine._on_bing_results(driver))
        driver.execute_script.return_value = "chrome-error://chromewebdata/"
        self.assertFalse(engine._on_bing_results(driver))

    def test_results_that_never_load_are_not_counted(self):
        engine = engine_module.SearchEngine()
        engine._log = lambda _m: None
        engine._random_pause = lambda _e: False
        engine._add_to_history = mock.Mock()
        engine._enter_query = mock.Mock()
        driver = mock.Mock()
        driver.execute_script.return_value = "chrome-error://chromewebdata/"
        with mock.patch("src.search.engine.time.sleep"), mock.patch(
            "src.search.engine.HumanBehavior"
        ):
            self.assertEqual(0, engine.perform_searches(driver, ["q"]))
        self.assertEqual(3, engine._enter_query.call_count)

    def test_first_setup_ends_right_for_every_way_edge_goes(self):
        closed = (
            "invalid session id: session deleted as the browser has closed the "
            "connection\nfrom disconnected: not connected to DevTools\n"
            "  (Session info: MicrosoftEdge=159.0.0.0)"
        )
        cases = [(text, False) for text in _OFFLINE]
        cases += [(closed, True), ("disconnected: gone", True), ("other", False)]
        for text, finished in cases:
            with self.subTest(text=text):
                api = r3.AutoRewarderAPI.__new__(r3.AutoRewarderAPI)
                logs = []
                api.log = logs.append
                api.driver_manager = mock.Mock()
                driver = api.driver_manager.setup_driver.return_value
                if text in _OFFLINE:
                    driver.get.side_effect = WebDriverException(text)
                # The user closes Edge while the app looks at its windows.
                type(driver).window_handles = mock.PropertyMock(
                    side_effect=WebDriverException(text)
                )
                api.account_meta, api.history = mock.Mock(), mock.Mock()
                api.account_manager = mock.Mock()
                api.account_manager.get_current.return_value = {"label": "One"}
                with mock.patch("src.api.edge_policy"), mock.patch(
                    "src.api.time.sleep"
                ):
                    self.assertIs(finished, api._run_first_setup_for_current())
                self.assertEqual(finished, api.account_meta.mark_up_as_done.called)
                self.assertEqual(
                    text in _OFFLINE, "Check your internet connection" in " ".join(logs)
                )

    def test_long_outage_ends_the_phase_with_the_true_reason(self):
        api, out = self._run(2, 10**6, _OFFLINE[0])
        self.assertEqual(["q0", "q1"], api.searched)
        self.assertEqual("no_internet", out["error"], api.logs)
        self.assertEqual(2, out["pc_completed"])
        self.assertEqual(engine_module.OFFLINE_MAX_RETRIES, api.waits.count(10))
        self.assertEqual(
            "3 PC missing, no internet connection",
            _describe_missing({"pc": 3}, "no_internet"),
        )

    def test_daily_tasks_that_come_first_wait_too(self):
        api, out = self._run(0, 3, _OFFLINE[0], daily_first=True)
        self.assertEqual([True], api.daily_online)
        self.assertTrue(out["completed"], api.logs)

    def test_stop_ends_the_wait(self):
        engine = engine_module.SearchEngine()
        engine._log = lambda _m: None
        driver = mock.Mock()
        driver.get.side_effect = WebDriverException(_OFFLINE[0])
        stop = threading.Event()
        threading.Timer(0.2, stop.set).start()
        start = time.monotonic()
        self.assertFalse(engine.open_bing(driver, stop))
        self.assertLess(time.monotonic() - start, 5)
        self.assertIsNone(engine.last_search_error)

    def test_only_network_errors_count_as_such(self):
        for text in _OFFLINE:
            self.assertFalse(is_browser_dead(WebDriverException(text)))
            self.assertTrue(is_network_error(WebDriverException(text)))
        gone = WebDriverException("disconnected: not connected to DevTools")
        self.assertTrue(is_browser_dead(gone))
        self.assertFalse(is_network_error(gone))


class CloseWithHiddenBrowserTests(unittest.TestCase):
    setUp = r3.LockedStartTests.setUp

    def _api(self, start_seconds=0.0):
        api = r3.AutoRewarderAPI()
        api.log = lambda _m: None
        quit_done = threading.Event()
        opened = threading.Event()
        starting = threading.Event()
        driver = mock.Mock()
        driver.quit.side_effect = quit_done.set

        def start(**_kwargs):
            starting.set()
            time.sleep(start_seconds)
            opened.set()
            return driver

        def use(*_args):
            if quit_done.is_set():
                raise InvalidSessionIdException("closed")
            return mock.DEFAULT

        # The real reader runs on it; the points never appear.
        driver.get.side_effect = driver.execute_script.side_effect = use
        driver.execute_script.return_value = None

        api.driver_manager = mock.Mock()
        api.driver_manager.setup_driver.side_effect = start
        api._fetch_balance_with_driver = mock.Mock(
            side_effect=api._fetch_balance_with_driver
        )
        return api, starting, opened, quit_done

    def _check(self, name, args, start_seconds):
        api, starting, opened, quit_done = self._api(start_seconds)
        thread = threading.Thread(target=getattr(api, name), args=args, daemon=True)
        thread.start()
        self.assertTrue((starting if start_seconds else opened).wait(5))
        begin = time.monotonic()
        api.shut_down()
        self.assertLess(time.monotonic() - begin, 5, "must break the page off")
        # The process may end now, so the browser must be closed already.
        self.assertTrue(quit_done.is_set())
        self.assertFalse(api._background_browser_open)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        return api

    def test_browser_is_closed_before_the_app_ends(self):
        for name, args in (
            ("load_driver_in_background", ()),
            ("_refresh_balance_async", ("a1",)),
        ):
            for start_seconds in (0, 0.5):
                with self.subTest(name=name, start_seconds=start_seconds):
                    api = self._check(name, args, start_seconds)
                    if start_seconds:
                        api._fetch_balance_with_driver.assert_not_called()

    def test_no_browser_is_opened_once_the_app_closes(self):
        api, _starting, _opened, _quit = self._api()
        api.shut_down()
        api.load_driver_in_background()
        self.assertEqual("driver", api.refresh_balance()["error"])
        api.driver_manager.setup_driver.assert_not_called()
        self.assertFalse(api._balance_lock.locked())


class DamagedFileTests(unittest.TestCase):
    def test_damaged_settings_are_kept_as_a_backup(self):
        for damaged in (b'{"queries_pc": 37, "llm_api_key": "K", ', b"", b"\0" * 9):
            with self.subTest(damaged=damaged), tempfile.TemporaryDirectory() as tmp:
                manager = r3.GlobalSettingsManager()
                manager.path = os.path.join(tmp, "settings.json")
                for path, content in (
                    (manager.path, damaged),
                    (manager.path + ".backup", b"older"),
                ):
                    with open(path, "wb") as handle:
                        handle.write(content)
                self.assertEqual(30, manager.get_settings()["queries_pc"])
                manager.get_settings()
                with open(manager.path + ".backup", "rb") as handle:
                    self.assertEqual(damaged, handle.read())


if __name__ == "__main__":
    unittest.main()
