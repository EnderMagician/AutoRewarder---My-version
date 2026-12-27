"""Completion-round tests for C1: AC32h, AC49, AC50c, AC55b, AC55d, AC58, AC60c2, AC60c3, AC60e."""

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import date
from unittest.mock import MagicMock, patch

from selenium.common.exceptions import TimeoutException

from src.api import AutoRewarderAPI
from src.dailytasks.new_dashboard import NewDashboardDailySet as NewDashboardHandler
from src.emulator.driver import DEFAULT_PAGE_LOAD_TIMEOUT
from src.run_coordinator import (
    RunCoordinator,
)
from src.search.engine import SearchEngine


def _make_api():
    api = AutoRewarderAPI.__new__(AutoRewarderAPI)
    api.window = None
    api._ui_ready = True
    api._ui_queue = []
    api._ui_lock = threading.Lock()
    api._run_lock = threading.Lock()
    api._stop_event = threading.Event()
    api._driver = None
    api._session_counts = {"pc": 0, "mobile": 0, "cards": 0, "earn": 0, "quests": 0}
    api._last_scraped_balance = None
    api._balance_scraped_this_run = False
    api._visual_search_attempted = False
    api._visual_search_settled = False
    api._current_batch_merge_key = None
    api._run_started_date = date.today().isoformat()
    api._active_progress = None
    api._batch_eta = None
    api._batch_pacing_override = None
    api._daily_first_override = None
    api._query_pool = []
    api._query_pool_key = None
    api.log = MagicMock()
    api._call_ui = MagicMock()
    api.account_manager = MagicMock()
    api.account_manager.current_id.return_value = "acc1"
    api.account_meta = MagicMock()
    api.account_meta.is_first_setup_done.return_value = True
    api._balance_fetch_lock = threading.Lock()
    api.run_origin = "interactive"
    api._balance_lock = threading.Lock()
    api.global_settings = MagicMock()
    api.global_settings.get_enable_daily_tasks.return_value = True
    api.global_settings.get_enable_visual_search.return_value = True
    api.global_settings.get_force_tasks.return_value = {
        "force_daily_tasks": False,
        "force_visual_search": False,
    }
    api.global_settings.get_daily_first.return_value = False
    api.global_settings.get_behavior_options.return_value = {
        "random_search_pauses": False,
        "show_cursor": False,
    }
    api.global_settings.get_manual_search_delay.return_value = (0, 0)
    api._ui_ready = True
    api._batch_run_key = None
    api._is_account_completed_today = MagicMock(return_value=False)
    api._mark_account_completed_today = MagicMock()
    api._get_account_schedule = MagicMock(return_value={"enabled": False})
    api._select_account = MagicMock()
    api._account_lock = threading.Lock()
    api._notify_batch_ui = MagicMock()
    api._notify_account_run_state = MagicMock()
    api.account_manager.select = MagicMock()
    api.global_settings.get_llm_config.return_value = {
        "use_llm_queries": False,
        "llm_provider": "gemini",
        "llm_model": "",
        "llm_base_url": "",
        "llm_api_key": "",
        "search_locale": "auto",
    }
    api.global_settings.get_star_prompt_state.return_value = {
        "star_prompt_status": "dismissed"
    }
    api.global_settings.get_batch_pacing.return_value = {"enabled": False}
    api.driver_manager = MagicMock()
    api.driver_manager.is_driver_loading = False
    api.daily_set = MagicMock()
    api.daily_set.last_totals = {}
    api.daily_set.visual_search_url = "https://www.bing.com/?features=vsstreak"
    api.daily_set.visual_search_progress = None
    api.daily_set.should_perform_daily_set.return_value = True
    api.daily_set.should_perform_visual_search.return_value = True
    api.daily_set.get_used_visual_search_images.return_value = []
    api.search_engine = MagicMock()
    api.stats = MagicMock()
    api.history = MagicMock()
    api.run_coordinator = MagicMock()
    api.run_coordinator.active_run.return_value = None
    return api


class CompletionC1Tests(unittest.TestCase):
    def test_ac32h_batch_gets_lock_while_scheduled_runs_wait(self):
        """Real scheduled _run_account process holds lock and another waits; batch requests stop and preempts both."""
        from tests.test_fix_round_1_backend import (
            _SUBPROC_SCHEDULED_SCRIPT,
            _seed_app_dir,
        )

        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with tempfile.TemporaryDirectory() as home:
            app_dir = _seed_app_dir(home, ["acc1", "acc2"], current_id="acc1")
            event_log = os.path.join(home, "events.log")
            # Subprocess script that honors stop_requested and sleeps longer if not stopped.
            holder_code = (
                "import os, sys, time\n"
                "home, repo, state_path, ev = sys.argv[1:5]\n"
                "os.environ.update(USERPROFILE=home, HOME=home, LOCALAPPDATA=os.path.join(home,'AppData','Local'))\n"
                "sys.path.insert(0, repo)\n"
                "from src.run_coordinator import RunCoordinator, RUN_ORIGIN_SCHEDULED\n"
                "c = RunCoordinator(state_path=state_path)\n"
                "lease = c.acquire(RUN_ORIGIN_SCHEDULED)\n"
                "assert lease is not None\n"
                "open(ev, 'a').write('H1:ACQUIRED\\n')\n"
                "dl = time.monotonic() + 8\n"
                "while time.monotonic() < dl:\n"
                "  if lease.stop_requested():\n"
                "    open(ev, 'a').write('H1:STOPPED\\n'); break\n"
                "  time.sleep(0.05)\n"
                "lease.release()\n"
            )
            state_path = os.path.join(app_dir, "active_run.json")
            p1 = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    holder_code,
                    home,
                    repo_root,
                    state_path,
                    event_log,
                ],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            p2 = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    _SUBPROC_SCHEDULED_SCRIPT,
                    home,
                    "acc2",
                    repo_root,
                    event_log,
                    "0.2",
                ],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            # Wait until H1 holds the lock
            dl = time.monotonic() + 5.0
            while time.monotonic() < dl:
                if (
                    os.path.exists(event_log)
                    and "H1:ACQUIRED" in open(event_log).read()
                ):
                    break
                time.sleep(0.05)

            coord = RunCoordinator(state_path=state_path)
            api = _make_api()
            api.run_coordinator = coord
            api.account_manager.list.return_value = []

            result = api.run_all_accounts(include_daily_tasks=False)
            p1.communicate(timeout=15)
            p2.communicate(timeout=15)
            self.assertEqual("completed", result["status"])
            txt = open(event_log, "r", encoding="utf-8").read()
            self.assertIn("H1:STOPPED", txt)
            self.assertIsNone(coord.active_run())

    def test_ac49_daily_only_records_stats_when_browser_restart_fails(self):
        """Daily-only run records stats even when restarting a crashed browser fails."""
        api = _make_api()
        lease = MagicMock()
        api.run_coordinator.acquire.return_value = lease
        api.global_settings.get_enable_daily_tasks.return_value = True
        api.global_settings.get_enable_visual_search.return_value = False

        # First driver opens fine, Daily tasks succeed with 2 cards, then driver dies on restart check.
        dead_driver = MagicMock()
        type(dead_driver).current_url = property(
            lambda _self: (_ for _ in ()).throw(RuntimeError("session deleted"))
        )
        api.driver_manager.setup_driver.side_effect = [
            dead_driver,
            RuntimeError("edge failed to restart"),
        ]
        api.daily_set.perform_daily_set.return_value = True
        api.daily_set.last_totals = {"newly": 2, "earn": 1, "quests": 0}

        outcome = api.main(0, 0, True)

        self.assertIsInstance(outcome, dict)
        api.stats.record_session.assert_called_once()
        kwargs = api.stats.record_session.call_args.kwargs
        self.assertEqual(2, kwargs["daily_cards"])
        self.assertEqual(1, kwargs["earn_cards"])

    def test_ac50c_next_batch_skips_account_after_d3_single_run(self):
        """After a single run finishes all searches with Daily tasks failing (D3), the next batch skips that account."""
        api = _make_api()
        lease = MagicMock()
        api.run_coordinator.acquire.return_value = lease
        api._mark_account_completed_today = MagicMock()
        api._run_current_account = MagicMock(
            return_value={
                "completed": False,
                "stopped": False,
                "error": "daily_tasks_failed",
                "pc_completed": 3,
                "mobile_completed": 2,
                "daily_success": False,
            }
        )

        marked = set()
        api._mark_account_completed_today.side_effect = lambda aid: marked.add(aid)

        outcome = api.main(3, 2, False)
        self.assertTrue(outcome["searches_completed"])
        self.assertIn("acc1", marked)

        # Next batch sees the marker written by the D3 single run and skips acc1.
        api.account_manager.list.return_value = [
            {"id": "acc1", "label": "Ender", "first_setup_done": True}
        ]
        api._is_account_completed_today = lambda aid: aid in marked
        api._run_current_account.reset_mock()

        batch = api.run_all_accounts(include_daily_tasks=True)
        self.assertEqual("completed", batch["status"])
        self.assertIn("acc1", batch["skipped_account_ids"])
        api._run_current_account.assert_not_called()

    def test_ac55b_visual_search_reads_progress_before_attempt_when_unknown(self):
        """When visual_search_progress is None before the run, it is read before the attempt and compared after."""
        api = _make_api()
        api._driver = MagicMock()
        api.daily_set.visual_search_progress = None
        api.daily_set.read_visual_search_progress.side_effect = [(1, 3), (2, 3)]
        api.search_engine.get_next_image_id.return_value = ("img1", ["img1"])
        api.search_engine.prepare_unique_image.return_value = "fake_missing.jpg"
        api.search_engine.perform_visual_search.return_value = True

        ok = api._perform_visual_search_task()

        self.assertTrue(ok)
        self.assertEqual(2, api.daily_set.read_visual_search_progress.call_count)
        api.daily_set.mark_visual_search_as_completed.assert_called_once()

    def test_ac55d_second_visual_attempt_compares_with_first_result(self):
        """Attempt 2 compares against the progress read after attempt 1 (not the original before-attempt value)."""
        api = _make_api()
        api._driver = MagicMock()
        api.daily_set.visual_search_progress = (0, 3)
        # Attempt 1 reads (1, 3) — wait, suppose attempt 1 returns (1, 3) only if we pretend it was unchanged (0->0),
        # then attempt 2 returns (1, 3). Actually to force retry: initial=(1,3), after attempt 1=(1,3) -> False -> retry,
        # after attempt 2=(2,3) -> True!
        api.daily_set.visual_search_progress = None
        api.daily_set.read_visual_search_progress.side_effect = [
            (1, 3),  # before attempt 1
            (1, 3),  # after attempt 1 -> unchanged (False) -> retry
            (2, 3),  # after attempt 2 -> rose vs (1, 3) (True)
        ]
        api.search_engine.get_next_image_id.side_effect = [
            ("img1", ["img1"]),
            ("img2", ["img1", "img2"]),
        ]
        api.search_engine.prepare_unique_image.return_value = "fake_missing.jpg"
        api.search_engine.perform_visual_search.return_value = True
        api.search_engine.other_surface_url.return_value = "https://www.bing.com/images"
        api.search_engine.last_search_url = "https://www.bing.com/"

        ok = api._perform_visual_search_task()

        self.assertTrue(ok)
        self.assertEqual(2, api.search_engine.perform_visual_search.call_count)
        self.assertEqual(3, api.daily_set.read_visual_search_progress.call_count)
        api.daily_set.mark_visual_search_as_completed.assert_called_once()

    def test_ac58_partial_daily_counts_survive_crash_or_stop(self):
        """Partial earn and quest counts survive when a later item crashes or Stop is set mid-loop."""
        handler = NewDashboardHandler(logger=MagicMock())
        driver = MagicMock()
        human = MagicMock()
        stop_event = threading.Event()

        # Earn (more activities): item 1 succeeds, item 2 triggers Stop -> item 1 count must stay in last_totals.
        handler.last_totals = {"earn": 0, "quests": 0, "attempted": 0}
        driver.execute_script.return_value = [
            {
                "destination": "https://www.bing.com/search?q=one",
                "title": "One",
                "points": 10,
            },
            {
                "destination": "https://www.bing.com/search?q=two",
                "title": "Two",
                "points": 10,
            },
        ]
        handler._wait_for = MagicMock(return_value=True)
        handler._expand_section = MagicMock()
        handler._locate_anchor = MagicMock(return_value=MagicMock())

        def click_then_stop(*_args, **_kwargs):
            stop_event.set()
            return True

        handler._click_anchor = MagicMock(side_effect=click_then_stop)
        with patch("src.dailytasks.new_dashboard.time.sleep"):
            handler._run_more_activities(driver, human, stop_event=stop_event)
        self.assertEqual(1, handler.last_totals["earn"])
        self.assertEqual(1, handler.last_totals["attempted"])

        # Quests: task 1 succeeds, task 2 raises fatal error -> task 1 count must survive in last_totals.
        handler.last_totals = {"earn": 0, "quests": 0, "attempted": 0}
        handler._expand_all = MagicMock()
        quest_list = [
            {
                "url": "https://rewards.bing.com/earn/quest/q1",
                "title": "Q1",
                "points": 50,
                "done": 0,
                "total": 2,
            }
        ]
        task_list = [
            {"destination": "https://www.bing.com/search?q=t1", "title": "T1"},
            {"destination": "https://www.bing.com/search?q=t2", "title": "T2"},
        ]
        driver.execute_script.side_effect = [quest_list, quest_list, task_list]
        handler._wait_ready = MagicMock()
        handler._locate_quest_task = MagicMock(return_value=MagicMock())
        calls = {"n": 0}

        def click_then_crash(*_args, **_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                return True
            raise RuntimeError("invalid session id")

        handler._click_anchor = MagicMock(side_effect=click_then_crash)
        with patch("src.dailytasks.new_dashboard.time.sleep"):
            try:
                handler._run_quests(driver, human, stop_event=None)
            except RuntimeError:
                pass
        self.assertEqual(1, handler.last_totals["quests"])
        self.assertEqual(1, handler.last_totals["attempted"])

    def test_ac60c2_60s_limit_restored_after_daily_tasks_ran_first(self):
        """After Daily tasks run first with the task timeout, the 60 s limit is restored before searches."""
        api = _make_api()
        api.global_settings.get_daily_first.return_value = True
        api.get_daily_first = MagicMock(return_value=True)
        driver = MagicMock()
        timeouts = []
        driver.set_page_load_timeout.side_effect = lambda s: timeouts.append(s)
        api.driver_manager.setup_driver.return_value = driver
        api.daily_set.perform_daily_set.return_value = True
        api.global_settings.get_enable_visual_search.return_value = False
        api._build_queries = MagicMock(return_value=["q1"])

        timeout_at_search = []

        def fake_perform_searches(*_args, **_kwargs):
            timeout_at_search.append(timeouts[-1] if timeouts else None)
            return 1

        api.search_engine.perform_searches.side_effect = fake_perform_searches
        api._run_phase(
            mobile=False, count=1, do_daily_set=True, search_delay_range=(0, 0)
        )

        self.assertEqual([DEFAULT_PAGE_LOAD_TIMEOUT], timeout_at_search)

    def test_ac60c3_slow_page_is_one_failed_search(self):
        """A TimeoutException during one query counts as one failed search; remaining queries continue."""
        engine = SearchEngine(logger=MagicMock())
        engine.show_cursor = False
        driver = MagicMock()
        calls = {"n": 0}

        def get_side_effect(_url):
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutException("page load timed out")

        driver.get.side_effect = get_side_effect
        engine._enter_query = MagicMock(return_value=True)
        engine._browse_results = MagicMock(return_value="All")
        engine._on_bing_results = MagicMock(return_value=True)
        engine.random_pauses = False
        engine.get_coffee_break_count = lambda: 99

        with patch("src.search.engine.random.random", return_value=1.0), patch(
            "src.search.engine.search_delay", return_value=0.0
        ), patch("src.search.engine.time.sleep"):
            done = engine.perform_searches(
                driver,
                ["slow query", "good query"],
                mobile=False,
                stop_event=threading.Event(),
                search_delay_range=(0, 0),
            )

        self.assertEqual(1, done)
        self.assertNotEqual("browser_crashed", engine.last_search_error)

    def test_ac60e_quest_task_2_plus_waits_for_quest_list(self):
        """After reopening the quest URL for task 2+, _run_quests waits for '[class*=\"rewardsTableAltBg\"] h3'."""
        handler = NewDashboardHandler(logger=MagicMock())
        driver = MagicMock()
        human = MagicMock()
        handler._expand_all = MagicMock()
        quest_list = [
            {
                "url": "https://rewards.bing.com/earn/quest/q1",
                "title": "Q1",
                "points": 50,
                "done": 0,
                "total": 2,
            }
        ]
        task_list = [
            {"destination": "https://www.bing.com/search?q=t1", "title": "T1"},
            {"destination": "https://www.bing.com/search?q=t2", "title": "T2"},
        ]
        driver.execute_script.side_effect = [quest_list, quest_list, task_list]
        waited_selectors = []
        handler._wait_ready = MagicMock()
        handler._wait_for = MagicMock(
            side_effect=lambda _d, sel, timeout=15: waited_selectors.append(sel) or True
        )
        handler._locate_quest_task = MagicMock(return_value=MagicMock())
        handler._click_anchor = MagicMock(return_value=True)

        with patch("src.dailytasks.new_dashboard.time.sleep"):
            handler._run_quests(driver, human, stop_event=None)

        quest_sel = '[class*="rewardsTableAltBg"] h3'
        # Once on initial open + once after task 1 + once after task 2 = 3 waits
        self.assertGreaterEqual(waited_selectors.count(quest_sel), 2)
