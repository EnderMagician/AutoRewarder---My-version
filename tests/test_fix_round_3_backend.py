"""Fix round 3 tests (backend): HR2-HR6, HR8, HR10, HR11."""

import contextlib
import json
import os
import shutil
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from unittest import mock

import requests
import urllib3.exceptions

import AutoRewarder_CLI as cli
from src import config, utils
from src.accounts.settings import GlobalSettingsManager
from src.api import AutoRewarderAPI
from src.search.engine import SearchEngine
from src.search import history as history_module
from src.search.history import HistoryManager
from tests import assert_safe_app_dir
from tests.test_batch_resilience import _make_batch_api
from tests.test_fix_round_2_backend import _seed_app

_REAL_OPEN = open
_CRASH = urllib3.exceptions.MaxRetryError(
    mock.Mock(), "/session/x", ConnectionRefusedError("gone")
)


@contextlib.contextmanager
def _locked(name, waits=("src.json_store.time.sleep",)):
    """Make every read of the file called *name* fail as if it were locked."""

    def locked_open(file, mode="r", *args, **kwargs):
        if os.path.basename(str(file)) == name and "r" in mode:
            raise PermissionError(13, "locked")
        return _REAL_OPEN(file, mode, *args, **kwargs)

    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch("builtins.open", side_effect=locked_open))
        for target in waits:
            stack.enter_context(mock.patch(target))
        yield


def _read(path):
    with _REAL_OPEN(path, "rb") as handle:
        return handle.read()


class StoredSettingsTests(unittest.TestCase):
    def test_ah2a_value_just_saved_survives_a_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = GlobalSettingsManager()
            manager.path = os.path.join(tmp, "settings.json")
            manager.get_settings()
            manager.get_settings()
            manager.set_close_to_tray(False)
            manager.set_current_account_id("a2")
            with _locked("settings.json"):
                self.assertFalse(manager.get_settings()["close_to_tray"])
                self.assertEqual("a2", manager.get_current_account_id())

    def test_ah2c_failed_save_does_not_change_the_remembered_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = GlobalSettingsManager()
            manager.path = os.path.join(tmp, "settings.json")
            manager.set_current_account_id("a1")
            with mock.patch(
                "src.accounts.settings._write_json", side_effect=PermissionError("x")
            ):
                with self.assertRaises(OSError):
                    manager.set_current_account_id("a2")
            with _locked("settings.json"):
                self.assertEqual("a1", manager.get_current_account_id())

    def test_ah2b_batch_context_is_the_account_it_was_given(self):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api.account_manager = mock.Mock()
        api.account_manager.current_id.return_value = "a1"  # stale answer
        api._rebuild_account_context = mock.Mock()
        api._broadcast_account_ui = mock.Mock()
        api._select_account_for_batch("a2")
        api.account_manager.select.assert_called_once_with("a2")
        api._rebuild_account_context.assert_called_once_with("a2")


class LockedStartTests(unittest.TestCase):
    """The real AutoRewarderAPI() on real files in the test home."""

    def setUp(self):
        self.app_dir = assert_safe_app_dir()
        shutil.rmtree(self.app_dir, ignore_errors=True)
        seeded = _seed_app(
            os.environ["AR_TEST_HOME"],
            [{"id": "a1", "label": "One"}, {"id": "a2", "label": "Two"}],
        )
        self.assertEqual(
            os.path.normcase(os.path.realpath(seeded)),
            os.path.normcase(os.path.realpath(self.app_dir)),
        )
        self.settings_path = config.GLOBAL_SETTINGS_PATH
        self.addCleanup(shutil.rmtree, self.app_dir, ignore_errors=True)
        patcher = mock.patch.object(
            AutoRewarderAPI, "_detect_legacy_autostart", return_value=False
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _start_locked(self):
        before = _read(self.settings_path)
        with _locked("settings.json"):
            api = AutoRewarderAPI()
            self.assertFalse(api.is_settings_readable())
        self.assertEqual(before, _read(self.settings_path))
        api.logs = []
        api.log = api.logs.append
        return api

    def test_ah3a_3b_list_after_unlock_loads_account_and_browser_choice(self):
        api = self._start_locked()
        self.assertIsNone(api.account_meta)
        rows = api.list_accounts()
        self.assertEqual(["a1"], [r["id"] for r in rows if r["is_current"]])
        self.assertIsNotNone(api.account_meta)
        self.assertTrue(api.account_meta.is_first_setup_done())
        self.assertTrue(api.hide_browser)
        self.assertTrue(api.driver_manager.hide_browser)
        self.assertTrue(api.is_settings_readable())

    def test_ah3b_start_after_unlock_runs_the_selected_account(self):
        api = self._start_locked()
        api.list_accounts()
        ran = []
        api._run_current_account = lambda pc, mob, **kw: ran.append(
            api._active_account_id
        ) or {**api._new_run_outcome(), "error": "pc_search_incomplete"}
        out = api.main(2, 0)
        self.assertEqual(["a1"], ran, f"{out} {api.logs}")

    def test_ah3b_batch_after_unlock_uses_the_saved_browser_choice(self):
        api = self._start_locked()
        api.list_accounts()
        hidden = []
        api._sleep_with_stop = lambda _s: False

        def run_current(pc, mob, **kw):
            hidden.append(api.driver_manager.hide_browser)
            return {
                **api._new_run_outcome(),
                "completed": True,
                "pc_completed": pc,
                "mobile_completed": mob,
            }

        api._run_current_account = run_current
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", res["status"], api.logs)
        self.assertEqual([True, True], hidden)
        self.assertEqual("a1", api.account_manager.current_id())

    def test_ah3c_still_locked_gives_the_true_reason(self):
        api = self._start_locked()
        with _locked("settings.json"):
            out = api.main(2, 0)
        self.assertEqual("settings_unreadable", out["error"])
        text = " ".join(api.logs)
        self.assertIn("settings.json", text)
        self.assertNotIn("First Setup", text)
        self.assertNotIn("No account selected", text)

    def test_ah3d_scheduled_run_keeps_its_own_browser_choice(self):
        with _locked("settings.json"), mock.patch.object(cli, "console_log"):
            api = cli._create_headless_api(visible=True)
        api.log = lambda _m: None
        api._rebuild_account_context(account_id="a2")
        api._run_current_account = lambda pc, mob, **kw: {
            **api._new_run_outcome(),
            "error": "pc_search_incomplete",
        }
        ids = []
        api._notify_account_run_state = lambda aid, *_a, **_k: ids.append(aid)
        api.main(2, 0, run_context="scheduled")
        self.assertFalse(api.hide_browser)
        self.assertFalse(api.driver_manager.hide_browser)
        self.assertEqual({"a2"}, set(ids))


class LockedAccountListTests(unittest.TestCase):
    def _api(self):
        api = _make_batch_api(
            entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
            daily_enabled=False,
        )
        api.account_manager.list = mock.Mock(side_effect=PermissionError("locked"))
        return api

    def test_ah4a_stop_during_the_wait_answers_stopped(self):
        api = self._api()
        timer = threading.Timer(0.3, api._stop_event.set)
        timer.start()
        self.addCleanup(timer.cancel)
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("stopped", res["status"])
        self.assertLess(api.account_manager.list.call_count, 5)
        self.assertEqual("idle", api.batch_ui_events[-1][0])
        self.assertFalse(api._run_lock.locked())

    def test_ah4a_long_lock_still_ends_with_the_reason(self):
        res = self._api().run_all_accounts(include_daily_tasks=False)
        self.assertEqual("failed", res["status"])
        self.assertEqual("account_unreadable", res["error"])


class BrowserCrashReasonTests(unittest.TestCase):
    """Real run code and the real search engine; only the driver is fake."""

    def _api(self, daily_result, daily_first=False, crash=True, advanced=False):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api._stop_event = threading.Event()
        api._session_counts = {
            k: 0 for k in ("pc", "mobile", "cards", "earn", "quests")
        }
        api._active_progress = None
        api._batch_eta = None
        api._active_account_id = "a1"
        api._last_scraped_balance = None
        api.stats = None
        api.logs = []
        api.log = api.logs.append
        api._build_queries = lambda count, mobile=False: [f"q{i}" for i in range(count)]
        api._try_scrape_balance = lambda: None
        api._get_account_schedule = lambda _aid: {
            "enabled": advanced,
            "advancedScheduling": advanced,
            "runDuration": 1,
            "queriesPerHour": 5,
        }
        api._sleep_with_stop = lambda _s: False
        api.history = None
        api.daily_set = mock.Mock()
        api.daily_set.should_perform_daily_set.return_value = True
        api.get_daily_first = lambda: daily_first
        api.global_settings = mock.Mock()
        api.global_settings.get_enable_daily_tasks.return_value = True
        api.global_settings.get_manual_search_delay.return_value = (0.0, 0.0)
        api.driver_manager = mock.Mock()
        api._ensure_driver_alive = lambda mobile=False: False
        api._attempt_daily_set = lambda mobile=False: daily_result
        api._run_visual_search_if_needed = lambda: None
        engine = SearchEngine()
        engine._log = api.logs.append
        api.search_engine = engine
        if crash:
            driver = api.driver_manager.setup_driver.return_value
            driver.get.side_effect = _CRASH
        else:
            engine.perform_searches = lambda _d, queries, **_kw: len(queries)
        return api

    def test_ah5_crash_is_the_reason_of_the_run(self):
        for daily_ok in (True, False):
            for daily_first in (False, True):
                with self.subTest(daily_ok=daily_ok, daily_first=daily_first):
                    api = self._api(daily_ok, daily_first)
                    out = api._run_current_account(3, 0)
                    self.assertFalse(out["completed"])
                    self.assertEqual("browser_crashed", out["error"], api.logs)
                    self.assertIs(daily_ok, out["daily_success"])

    def test_ah5_mobile_phase_and_advanced_schedule(self):
        out = self._api(True)._run_current_account(0, 3, include_daily_tasks=False)
        self.assertEqual("browser_crashed", out["error"])
        out = self._api(True, advanced=True)._run_current_account(3, 0)
        self.assertEqual("browser_crashed", out["error"])

    def test_ah5_other_reasons_stay_as_they_were(self):
        out = self._api(False, crash=False)._run_current_account(3, 0)
        self.assertEqual("daily_tasks_failed", out["error"])
        out = self._api(True, crash=False)._run_current_account(3, 0)
        self.assertTrue(out["completed"])
        self.assertIsNone(out["error"])


class MissingCaseTests(unittest.TestCase):
    """Round 3 finding 6: behaviour that no test protected."""

    def test_single_run_with_only_daily_tasks_failed_saves_the_day(self):
        api = _make_batch_api(
            entries=[{"id": "a1", "label": "One", "first_setup_done": True}]
        )
        api.account_manager.current = "a1"
        api.account_meta = mock.Mock()
        api.account_meta.is_first_setup_done.return_value = True
        api.run_origin = "interactive"
        api._run_current_account = lambda pc, mob, **kw: {
            **api._new_run_outcome(),
            "error": "daily_tasks_failed",
            "pc_completed": pc,
            "mobile_completed": mob,
            "daily_success": False,
        }
        out = api.main(2, 1)
        self.assertTrue(out["searches_completed"])
        self.assertEqual(["a1"], api.marked)

    def test_batch_total_counts_accounts_that_failed_planning(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {
                    "id": "a2",
                    "label": "Two",
                    "first_setup_done": False,
                    "unreadable": True,
                },
            ],
            daily_enabled=False,
        )
        api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
            **api._new_run_outcome(),
            "completed": True,
            "pc_completed": pc,
            "mobile_completed": mob,
        }
        api.run_all_accounts(include_daily_tasks=False)
        # The retry pass counts its own accounts ("Retrying Two, 1 of 1").
        totals = {
            kw["total"]
            for _state, args, kw in api.batch_ui_events
            if kw.get("total") and not str(args[:1]).count("Retrying")
        }
        self.assertEqual({2}, totals)

    def _cli_run(self, list_effect):
        logs = []
        fake_api = mock.MagicMock()
        fake_api.account_manager.list.side_effect = list_effect
        clock = {"now": 0.0}

        def tick(seconds):
            clock["now"] += seconds

        with mock.patch("sys.argv", ["cli"]), mock.patch.object(
            cli, "_create_headless_api", return_value=fake_api
        ), mock.patch.object(
            cli, "console_log", side_effect=logs.append
        ), mock.patch.object(
            cli.time, "monotonic", side_effect=lambda: clock["now"]
        ), mock.patch.object(
            cli.time, "sleep", side_effect=tick
        ), mock.patch.object(
            cli, "_run_account", return_value=True
        ) as run:
            cli.main()
        return logs, run, fake_api

    def test_scheduled_program_retries_a_short_lock(self):
        account = {"id": "a1", "label": "One", "first_setup_done": True}
        logs, run, _api = self._cli_run(
            [PermissionError("locked"), PermissionError("locked"), [account]]
        )
        run.assert_called_once()
        self.assertEqual([], logs)

    def test_scheduled_program_names_a_list_that_stays_locked(self):
        logs, run, fake_api = self._cli_run(PermissionError("locked"))
        run.assert_not_called()
        self.assertEqual(1, len(logs), logs)
        self.assertIn("Could not read accounts list", logs[0])
        self.assertGreater(fake_api.account_manager.list.call_count, 5)


class PlainErrorTests(unittest.TestCase):
    def test_ah10_update_check_without_network_is_plain(self):
        raw = (
            "HTTPSConnectionPool(host='api.github.com', port=443): Max retries "
            "exceeded with url: /repos/x (Caused by NameResolutionError(...))"
        )
        logs = []
        with mock.patch.object(
            utils.requests,
            "get",
            side_effect=requests.exceptions.ConnectionError(raw),
        ):
            self.assertEqual((False, None), utils.check_for_updates(logs.append))
        self.assertEqual(1, len(logs))
        self.assertIn("Could not reach GitHub", logs[0])
        self.assertNotIn("Pool", logs[0])


class SearchLogLimitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "history.json")

    @staticmethod
    def _entry(days_ago, query):
        day = datetime.now() - timedelta(days=days_ago)
        return {
            "date": day.strftime("%m-%d-%Y"),
            "time": "10:00:00",
            "query": query,
            "status": "Success",
        }

    def _write(self, entries):
        with _REAL_OPEN(self.path, "w", encoding="utf-8") as handle:
            json.dump(entries, handle)

    def test_ah11_keeps_90_days_and_unknown_dates(self):
        self.assertEqual(90, history_module.HISTORY_KEEP_DAYS)
        self._write(
            [
                self._entry(400, "year old"),
                self._entry(91, "day 91"),
                {"date": "??", "query": "bad date"},
                {"query": "no date"},
                self._entry(90, "day 90"),
                self._entry(1, "yesterday"),
            ]
        )
        HistoryManager(self.path).add_to_history("new", "Success")
        self.assertEqual(
            ["bad date", "no date", "day 90", "yesterday", "new"],
            [e["query"] for e in json.loads(_read(self.path))],
        )

    def test_ah11_reading_never_removes_anything(self):
        self._write([self._entry(400, "year old")])
        before = _read(self.path)
        self.assertEqual(1, len(HistoryManager(self.path).get_history()))
        self.assertEqual(before, _read(self.path))

    def test_ah11_locked_file_is_not_changed(self):
        self._write([self._entry(400, "year old")])
        before = _read(self.path)
        with _locked("history.json"):
            with self.assertRaises(OSError):
                HistoryManager(self.path).add_to_history("new", "Success")
        self.assertEqual(before, _read(self.path))


if __name__ == "__main__":
    unittest.main()
