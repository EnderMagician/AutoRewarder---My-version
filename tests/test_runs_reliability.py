"""Phase 3 TDD tests: errors, dead browser, Daily tasks & D3, Stop, visual search, cleanup, driver."""

import os
import tempfile
import threading
import unittest
from unittest import mock

from selenium.common.exceptions import (
    InvalidSessionIdException,
    NoSuchWindowException,
    TimeoutException,
    WebDriverException,
)

import AutoRewarder_CLI as cli
from src.api import DEFAULT_PAGE_LOAD_TIMEOUT, AutoRewarderAPI
from src.dailytasks.card import RewardsCard
from src.dailytasks.new_dashboard import NewDashboardDailySet
from src.dailytasks.runner import DailySet
from src.emulator.driver import DriverManager
from src.emulator.human import HumanBehavior
from src.errors import is_browser_dead, short_error
from src.search.engine import (
    REWARDS_VISUAL_SEARCH_URL,
    SearchEngine,
)


def _crash_exc():
    return WebDriverException(
        "Message: unknown error: session deleted because of page crash\n"
        "  (Session info: MicrosoftEdge=159.0)\n"
        "Stacktrace:\n\t(No symbol) [0x7ff8123456]\n\t(No symbol) [0x7ff8654321]"
    )


class ErrorFormattingTests(unittest.TestCase):
    def test_ac40_short_error_one_line_bounded_and_class_fallback(self):
        err = _crash_exc()
        text = short_error(err)
        self.assertNotIn("\n", text)
        self.assertNotIn("(No symbol)", text)
        self.assertNotIn("Stacktrace", text)
        self.assertLessEqual(len(text), 160)

        long_err = RuntimeError("x" * 400)
        self.assertLessEqual(len(short_error(long_err)), 160)

        empty_err = ValueError("")
        self.assertEqual("ValueError", short_error(empty_err))

    def test_ac45b_timeout_is_not_dead_browser(self):
        self.assertFalse(is_browser_dead(TimeoutException("timed out")))
        self.assertTrue(is_browser_dead(InvalidSessionIdException("gone")))
        self.assertTrue(is_browser_dead(NoSuchWindowException("closed")))
        self.assertTrue(is_browser_dead(_crash_exc()))


class DeadBrowserAndDailyTests(unittest.TestCase):
    def test_ac42a_dead_driver_stops_searches_immediately_and_keeps_count(self):
        engine = SearchEngine()
        engine.random_pauses = False
        engine.get_coffee_break_count = lambda: 99
        calls = []

        def fake_enter(*_a):
            calls.append(1)
            raise _crash_exc()

        engine._enter_query = fake_enter
        driver = mock.MagicMock()
        driver.current_url = "https://www.bing.com/search?q=x"
        with mock.patch("src.search.engine.HumanBehavior"):
            done = engine.perform_searches(
                driver,
                ["q1", "q2", "q3", "q4", "q5"],
                stop_event=threading.Event(),
                search_delay_range=(0, 0),
            )
        self.assertEqual(0, done)
        self.assertEqual(1, len(calls))
        self.assertEqual("browser_crashed", engine.last_search_error)

    def test_ac45a_ordinary_failed_search_continues(self):
        engine = SearchEngine()
        engine.random_pauses = False
        engine.get_coffee_break_count = lambda: 99
        calls = []

        def fake_enter(*_a):
            calls.append(1)
            if len(calls) == 1:
                raise TimeoutException("slow page")

        engine._enter_query = fake_enter
        engine._browse_results = lambda *_a: "All"
        engine._on_bing_results = lambda *_a: True
        driver = mock.MagicMock()
        with mock.patch("src.search.engine.time.sleep"), mock.patch(
            "src.search.engine.HumanBehavior"
        ):
            done = engine.perform_searches(
                driver, ["q1", "q2", "q3"], search_delay_range=(0, 0)
            )
        self.assertEqual(2, done)
        self.assertEqual(3, len(calls))

    def test_ac43_daily_polling_stops_on_first_fatal_error(self):
        logs = []
        ds = NewDashboardDailySet(logger=logs.append)
        driver = mock.MagicMock()
        driver.execute_script.side_effect = _crash_exc()
        with mock.patch("src.dailytasks.new_dashboard.time.sleep") as mock_sleep:
            items = ds._read_items_polling(driver, attempts=8, delay=1.5)
        self.assertEqual([], items)
        self.assertEqual(1, driver.execute_script.call_count)
        self.assertEqual(0, mock_sleep.call_count)
        self.assertFalse(any("(No symbol)" in m for m in logs))

    def test_ac44_cards_do_not_become_incomplete_on_dead_session(self):
        driver = mock.MagicMock()
        driver.execute_script.side_effect = _crash_exc()
        card = RewardsCard(driver)
        with self.assertRaises(WebDriverException):
            card.is_visible(object())
        with self.assertRaises(WebDriverException):
            card.is_completed(object())
        with self.assertRaises(WebDriverException):
            card.is_locked(object())

    def test_ac41a_42b_46_47_crash_in_pc_searches_and_daily_restart_once(self):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api._stop_event = threading.Event()
        api._session_counts = {
            "pc": 0,
            "mobile": 0,
            "cards": 0,
            "earn": 0,
            "quests": 0,
        }
        api._last_scraped_balance = None
        api._balance_scraped_this_run = False
        api._visual_search_attempted = False
        api._visual_search_settled = False
        api._batch_eta = None
        api._active_progress = None
        api.logs = []
        api.log = api.logs.append
        api.history = None
        api.global_settings = mock.Mock()
        api.global_settings.get_enable_daily_tasks.return_value = True
        api.global_settings.get_enable_visual_search.return_value = True
        api.global_settings.get_force_tasks.return_value = {
            "force_daily_tasks": False,
            "force_visual_search": False,
        }
        api.get_daily_first = lambda: False
        api._behavior_options = lambda: {"show_cursor": False}
        api._build_queries = lambda count, mobile=False: ["q"] * count
        api.daily_set = mock.Mock()
        api.daily_set.should_perform_daily_set.return_value = True
        api.daily_set.last_totals = {"newly": 0, "earn": 0, "quests": 0}
        api.search_engine = mock.Mock()

        def crashed_searches(*_a, **_kw):
            api.search_engine.last_search_error = "browser_crashed"
            return 1 if api.search_engine.perform_searches.call_count == 1 else 0

        api.search_engine.perform_searches.side_effect = crashed_searches
        restarts = []
        dead_driver = mock.MagicMock()
        type(dead_driver).current_url = mock.PropertyMock(side_effect=_crash_exc())
        fresh_driver = mock.MagicMock()
        type(fresh_driver).current_url = mock.PropertyMock(
            return_value="https://rewards.bing.com"
        )

        def setup_driver(mobile=False):
            if not restarts:
                restarts.append("initial")
                return dead_driver
            restarts.append("restart")
            return fresh_driver

        api.driver_manager = mock.Mock()
        api.driver_manager.setup_driver.side_effect = setup_driver

        daily_calls = []

        def attempt_daily(mobile=False):
            daily_calls.append(api._driver is fresh_driver)
            return len(daily_calls) >= 1

        api._attempt_daily_set = attempt_daily
        visual_calls = []
        api._run_visual_search_if_needed = lambda: visual_calls.append(
            api._driver is fresh_driver
        )
        scrape_calls = []

        def fake_scrape():
            scrape_calls.append(api._driver is fresh_driver)
            api._balance_scraped_this_run = True

        api._try_scrape_balance = fake_scrape
        api._sleep_with_stop = lambda _s: False
        with mock.patch("src.api.time.sleep"):
            out = api._run_phase(
                mobile=False, count=3, do_daily_set=True, search_delay_range=(0, 0)
            )
        self.assertEqual(1, out["completed"])
        self.assertEqual([True], daily_calls)
        self.assertEqual([True], visual_calls)
        self.assertFalse(any("(No symbol)" in m for m in api.logs))

    def test_ac48_daily_only_reports_visual_failure_when_only_visual_enabled(self):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api._stop_event = threading.Event()
        api.log = lambda _m: None
        api.daily_set = mock.Mock()
        api.global_settings = mock.Mock()
        api.global_settings.get_enable_daily_tasks.return_value = False
        api.global_settings.get_enable_visual_search.return_value = True
        api.driver_manager = mock.Mock()
        api.driver_manager.setup_driver.return_value = mock.MagicMock()
        api._try_scrape_balance = lambda: None
        api._run_visual_search_if_needed = lambda: False
        with mock.patch("src.api.time.sleep"):
            out = api._run_daily_only()
        self.assertFalse(out["completed"])
        self.assertEqual("visual_search_failed", out["error"])

    def test_ac50a_50b_50d_d3_single_and_cli_outcome(self):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api._run_lock = threading.Lock()
        api._stop_event = threading.Event()
        api._webview_window = None
        api._session_counts = {"pc": 5, "mobile": 3, "cards": 0, "earn": 0, "quests": 0}
        api._active_progress = None
        api.logs = []
        api.log = api.logs.append
        api.account_manager = mock.Mock()
        api.account_manager.current_id.return_value = "a1"
        api.account_meta = mock.Mock()
        api.account_meta.is_first_setup_done.return_value = True
        api.run_coordinator = mock.Mock()
        api.run_coordinator.active_run.return_value = None
        lease = mock.Mock()
        api.run_coordinator.acquire.return_value = lease
        api.run_origin = "interactive"
        api._watch_scheduled_stop_request = lambda _l: threading.Event()
        api._notify_account_run_state = lambda *_a: None
        marked = []
        api._mark_account_completed_today = marked.append
        api._run_current_account = lambda *_a, **_kw: {
            "completed": False,
            "stopped": False,
            "error": "daily_tasks_failed",
            "pc_completed": 5,
            "mobile_completed": 3,
            "daily_success": False,
        }
        out = api.main(5, 3, daily_only=False)
        self.assertFalse(out["completed"])
        self.assertTrue(out.get("searches_completed"))
        self.assertEqual(["a1"], marked)
        self.assertTrue(any("[WARNING]" in m for m in api.logs))
        self.assertFalse(any("[ERROR]" in m for m in api.logs))

        # AC50d: searches short -> NOT marked
        marked.clear()
        api._run_current_account = lambda *_a, **_kw: {
            "completed": False,
            "stopped": False,
            "error": "daily_tasks_failed",
            "pc_completed": 3,
            "mobile_completed": 3,
            "daily_success": False,
        }
        out2 = api.main(5, 3, daily_only=False)
        self.assertFalse(out2.get("searches_completed"))
        self.assertEqual([], marked)

        # AC50b: CLI logs WARNING instead of ERROR
        cli_logs = []
        cli_api = mock.MagicMock()
        cli_api.run_coordinator.active_run.return_value = None
        with mock.patch.object(
            cli,
            "AccountMetaManager",
            return_value=mock.Mock(
                get_schedule=lambda: {
                    "enabled": True,
                    "queries_pc": 5,
                    "queries_mobile": 3,
                    "last_triggered_date": None,
                }
            ),
        ), mock.patch.object(cli, "_run_once", return_value=out), mock.patch.object(
            cli, "make_account_logger", return_value=cli_logs.append
        ):
            cli._run_account(
                cli_api,
                {"id": "a1", "label": "One", "first_setup_done": True},
            )
        self.assertTrue(any("[WARNING]" in m for m in cli_logs))
        self.assertFalse(any("[ERROR]" in m for m in cli_logs))


class StopVisualCleanupAndDriverTests(unittest.TestCase):
    def test_ac51_search_delay_interruptible_by_stop(self):
        engine = SearchEngine()
        engine.random_pauses = False
        engine.get_coffee_break_count = lambda: 99
        stop = threading.Event()
        stop.set()
        driver = mock.MagicMock()
        import time

        t0 = time.monotonic()
        done = engine.perform_searches(
            driver, ["q1"], stop_event=stop, search_delay_range=(1800, 1800)
        )
        self.assertEqual(0, done)
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_ac52a_52b_no_direct_get_after_stop_in_daily_and_more_activities(self):
        ds = NewDashboardDailySet()
        stop = threading.Event()
        driver = mock.MagicMock()
        driver.current_window_handle = "main"

        def click_and_stop(*_a, **_kw):
            stop.set()
            return False

        ds._locate_anchor = lambda *_a, **_kw: object()
        ds._click_anchor = click_and_stop
        ds._open_daily_set_activities(
            driver,
            mock.MagicMock(),
            [{"destination": "https://www.bing.com/search?q=1", "title": "t"}],
            "main",
            stop_event=stop,
        )
        driver.get.assert_not_called()

        stop.clear()
        driver.get.reset_mock()
        ds._read_more_activities = lambda _d: [
            {
                "destination": "https://www.bing.com/search?q=2",
                "title": "t2",
                "isCompleted": False,
            }
        ]
        ds._wait_for = lambda *_a, **_kw: True
        ds._expand_section = lambda *_a, **_kw: None
        ds._run_more_activities(driver, mock.MagicMock(), stop_event=stop)
        # Only EARN_URL allowed at start of _run_more_activities, never dest URL after stop.
        called_urls = [c.args[0] for c in driver.get.call_args_list]
        self.assertNotIn("https://www.bing.com/search?q=2", called_urls)

    def test_ac53_54_55a_55c_visual_search_credit(self):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api._driver = mock.MagicMock()
        api.log = lambda _m: None
        api.daily_set = mock.Mock()

        # AC53: (1,3) -> (1,3) is False
        api.daily_set.visual_search_progress = (1, 3)
        api.daily_set.read_visual_search_progress.return_value = (1, 3)
        self.assertFalse(api._check_visual_search_credited())

        # AC54: (1,3) -> (2,3) is True
        api.daily_set.visual_search_progress = (1, 3)
        api.daily_set.read_visual_search_progress.return_value = (2, 3)
        self.assertTrue(api._check_visual_search_credited())

        # AC55a: (1,1) -> (1,1) is True
        api.daily_set.visual_search_progress = (1, 1)
        api.daily_set.read_visual_search_progress.return_value = (1, 1)
        self.assertTrue(api._check_visual_search_credited())

        # AC55c: unreadable -> None
        api.daily_set.read_visual_search_progress.side_effect = _crash_exc()
        self.assertIsNone(api._check_visual_search_credited())

    def test_ac56_other_surface_url_prefers_mission_link(self):
        engine = SearchEngine()
        engine.last_search_url = "https://www.bing.com/images/search?q=cats"
        engine.entry_url = "https://www.bing.com/?features=vsstreak&form=CUSTOM"
        self.assertEqual(engine.entry_url, engine.other_surface_url())
        engine.entry_url = None
        self.assertEqual(REWARDS_VISUAL_SEARCH_URL, engine.other_surface_url())

    def test_ac57_extra_tabs_closed_even_when_first_fails(self):
        driver = mock.MagicMock()
        driver.window_handles = ["main", "tab1", "tab2"]
        closed = []

        def switch_to_win(h):
            driver._cur = h

        def close_win():
            if driver._cur == "tab1":
                raise NoSuchWindowException("already closed")
            closed.append(driver._cur)

        driver.switch_to.window.side_effect = switch_to_win
        driver.close.side_effect = close_win
        card = RewardsCard(driver)
        human = mock.MagicMock()
        human.click_element.side_effect = RuntimeError("boom")
        with mock.patch("src.dailytasks.card.time.sleep"):
            card.click(mock.MagicMock(), human, "main")
        self.assertIn("tab2", closed)

    def test_ac59_daily_set_resets_per_run_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            ds = DailySet(status_file=os.path.join(tmp, "status.json"))
            ds.visual_search_url = "https://stale"
            ds.visual_search_progress = (1, 3)
            ds._new_handler = object()
            ds._detect_new_dashboard = lambda _d: False
            ds._perform_legacy = lambda *_a, **_kw: True
            ds.perform_daily_set(mock.MagicMock(), mock.MagicMock())
            self.assertIsNone(ds.visual_search_url)
            self.assertIsNone(ds.visual_search_progress)
            self.assertIsNone(ds._new_handler)

    def test_ac60a_debug_cursor_error_does_not_fail_move(self):
        driver = mock.MagicMock()
        driver.execute_script.side_effect = WebDriverException("js failed")
        hb = HumanBehavior(driver, show_cursor=True)
        # Must not raise
        hb._draw_debug_cursor(10, 20)

    def test_ac60b_try_scrape_balance_returns_none_without_driver(self):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api._driver = None
        self.assertIsNone(api._try_scrape_balance())

    def test_ac60c1_page_load_timeout_is_60s(self):
        self.assertEqual(60, DEFAULT_PAGE_LOAD_TIMEOUT)

    def test_ac60d_driver_sets_timeout_and_logs_cdp_failure(self):
        logs = []
        dm = DriverManager(profile_path="C:\\fake\\profile", hide_browser=True)
        fake_driver = mock.MagicMock()
        fake_driver.execute_cdp_cmd.side_effect = WebDriverException("cdp boom")
        with mock.patch("src.emulator.driver.webdriver.Edge", return_value=fake_driver):
            dm.logger = logs.append
            dm.setup_driver(mobile=True)
        fake_driver.set_page_load_timeout.assert_called_with(60)
        self.assertTrue(any("mobile" in m.lower() or "cdp" in m.lower() for m in logs))


if __name__ == "__main__":
    unittest.main()
