"""Tests for the task toggles, the Daily Set order and the LLM query pool."""

import threading
import unittest
from unittest import mock

from src import api as api_module
from src.api import AutoRewarderAPI
from src.search import llm


class _Settings:
    def __init__(self, daily=True, visual=True, first=False, force=False):
        self.daily, self.visual, self.first, self.force = daily, visual, first, force

    def get_enable_daily_tasks(self):
        return self.daily

    def get_enable_visual_search(self):
        return self.visual

    def get_daily_first(self):
        return self.first

    def get_force_tasks(self):
        return {"force_daily_tasks": self.force, "force_visual_search": self.force}

    def get_settings(self):
        return {}

    def get_llm_config(self):
        return {
            "use_llm_queries": True,
            "llm_api_key": "key",
            "llm_provider": "openai",
            "llm_model": "",
            "llm_base_url": "",
        }


def _make_api(done=False, success=True, **settings):
    api = AutoRewarderAPI.__new__(AutoRewarderAPI)
    api.events = []
    api.log = lambda _message: None
    api._stop_event = threading.Event()
    api._reset_session_state()
    api.global_settings = _Settings(**settings)
    api.daily_first = None
    api.history = None
    api.driver_manager = mock.Mock()
    api._behavior_options = lambda: {"show_cursor": False}
    api._build_queries = lambda count, mobile=False: ["q"] * count
    api._try_scrape_balance = lambda: api.events.append("balance")
    api._on_search_done = lambda _ok: None

    api.search_engine = mock.Mock()
    api.search_engine.perform_searches.side_effect = (
        lambda _driver, queries, **_kw: api.events.append("search") or len(queries)
    )
    api.daily_set = mock.Mock()
    api.daily_set.should_perform_daily_set.return_value = not done
    api.daily_set.last_totals = {"newly": 3}
    api.daily_set.perform_daily_set.side_effect = (
        lambda *_a, **_kw: api.events.append("daily") or success
    )
    return api


class PhaseTests(unittest.TestCase):
    def setUp(self):
        for target in ("HumanBehavior", "time"):
            patcher = mock.patch.object(api_module, target)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _phase(self, api, mobile=False, daily=True):
        api._run_visual_search_if_needed = lambda: api.events.append("visual")
        return api._run_phase(mobile, 5, daily, (0, 0))

    def test_searches_run_before_the_daily_set_by_default(self):
        api = _make_api()
        result = self._phase(api)
        self.assertEqual(["search", "daily", "balance", "visual"], api.events)
        self.assertEqual((5, True, None), self._summary(result))

    def test_daily_first_swaps_the_order_and_rescrapes_the_balance(self):
        api = _make_api(first=True)
        result = self._phase(api)
        self.assertEqual(
            ["daily", "balance", "search", "visual", "balance"], api.events
        )
        self.assertEqual((5, True, None), self._summary(result))

    def test_runtime_override_wins_over_the_saved_order(self):
        api = _make_api(first=False)
        api.daily_first = True
        self._phase(api)
        self.assertEqual("daily", api.events[0])

    def test_failed_daily_first_still_runs_the_searches(self):
        api = _make_api(first=True, success=False)
        self.assertEqual(
            (5, False, "daily_tasks_failed"), self._summary(self._phase(api))
        )
        api.daily_set.mark_as_completed.assert_not_called()

    def test_disabled_daily_tasks_are_not_a_failure(self):
        api = _make_api(daily=False, force=True)
        self.assertEqual((5, None, None), self._summary(self._phase(api)))
        self.assertNotIn("daily", api.events)
        self.assertIn("visual", api.events)

    def test_mobile_phase_never_runs_daily_tasks(self):
        api = _make_api(first=True)
        self._phase(api, mobile=True, daily=False)
        self.assertEqual(["search", "balance"], api.events)

    def _summary(self, result):
        return result["completed"], result["daily_success"], result["error"]


class DailyOnlyTests(unittest.TestCase):
    setUp = PhaseTests.setUp

    def _daily_only(self, api):
        api._run_visual_search_if_needed = lambda: api.events.append("visual")
        return api._run_daily_only()

    def test_everything_disabled_opens_no_browser(self):
        api = _make_api(daily=False, visual=False)
        self.assertEqual("tasks_disabled", self._daily_only(api)["error"])
        api.driver_manager.setup_driver.assert_not_called()

    def test_only_visual_search_enabled(self):
        api = _make_api(daily=False)
        self.assertTrue(self._daily_only(api)["completed"])
        self.assertNotIn("daily", api.events)
        self.assertIn("visual", api.events)

    def test_missing_daily_set_returns_an_outcome(self):
        api = _make_api()
        api.daily_set = None
        self.assertEqual("daily_tasks_unavailable", self._daily_only(api)["error"])


class TaskFailureTests(unittest.TestCase):
    """A broken Daily Set or visual search never costs searches or a batch."""

    setUp = PhaseTests.setUp

    def _broken_api(self, **settings):
        api = _make_api(**settings)
        api.daily_set.perform_daily_set.side_effect = RuntimeError("page changed")
        api.daily_set.should_perform_visual_search.return_value = True
        api.search_engine.get_next_image_id.side_effect = OSError("no image")
        return api

    def test_errors_in_both_tasks_keep_the_finished_searches(self):
        for first in (False, True):
            with self.subTest(daily_first=first):
                api = self._broken_api(first=first)
                result = api._run_phase(False, 5, True, (0, 0))
                self.assertEqual(5, result["completed"])
                self.assertEqual("daily_tasks_failed", result["error"])
                api.daily_set.mark_as_completed.assert_not_called()

    def test_visual_search_error_alone_is_not_an_account_failure(self):
        api = self._broken_api(daily=False)
        result = api._run_phase(False, 5, True, (0, 0))
        self.assertEqual((5, None), (result["completed"], result["error"]))

    def test_dead_browser_is_restarted_before_the_searches(self):
        api = self._broken_api(first=True)
        dead, fresh = mock.Mock(), mock.Mock()
        type(dead).current_url = mock.PropertyMock(side_effect=RuntimeError("gone"))
        dead.set_page_load_timeout.side_effect = RuntimeError("gone")
        api.driver_manager.setup_driver.side_effect = [dead, fresh]
        result = api._run_phase(False, 5, True, (0, 0))
        self.assertEqual(5, result["completed"])
        self.assertIs(fresh, api.search_engine.perform_searches.call_args.args[0])
        dead.quit.assert_called_once()
        fresh.quit.assert_called_once()

    def test_daily_only_reports_the_failure_instead_of_raising(self):
        api = self._broken_api()
        self.assertEqual("daily_tasks_failed", api._run_daily_only()["error"])

    def test_batch_goes_on_to_the_next_account(self):
        api = self._broken_api(first=True)
        api._run_lock = threading.Lock()
        api._webview_window = None
        api.history = None
        api.account_manager = mock.Mock()
        api.account_manager.current_id.return_value = "a"
        api.account_manager.list.return_value = [
            {"id": i, "label": i, "first_setup_done": True} for i in ("a", "b")
        ]
        api.run_coordinator = mock.Mock()
        api.run_coordinator.active_run.return_value = None
        api.global_settings.get_batch_pacing = lambda: {"enabled": False}
        api.global_settings.get_manual_search_delay = lambda: (0, 0)
        api._behavior_options = lambda: {
            "show_cursor": False,
            "random_search_pauses": False,
        }
        api._get_account_schedule = lambda _id: {
            "queries_pc": 5,
            "queries_mobile": 3,
        }
        for name in (
            "_rebuild_account_context",
            "_broadcast_account_ui",
            "_notify_batch_ui",
            "_record_session_stats",
        ):
            setattr(api, name, lambda *_a, **_kw: None)
        api._select_account_for_batch = lambda _id: None
        api._is_account_completed_today = lambda _id: False
        marked = []
        api._mark_account_completed_today = marked.append
        result = api.run_all_accounts(include_daily_tasks=True)
        self.assertEqual("completed", result["status"])
        self.assertEqual(["a", "b"], result["completed_account_ids"])
        self.assertEqual(["a", "b"], marked)
        self.assertEqual(2, len(result["daily_task_failure_accounts"]))


class VisualSearchToggleTests(unittest.TestCase):
    def _run(self, **settings):
        api = _make_api(**settings)
        api.daily_set.should_perform_visual_search.return_value = False
        api.search_engine.get_next_image_id.return_value = (1, [1])
        api.search_engine.prepare_unique_image.return_value = None
        api._run_visual_search_if_needed()
        api._run_visual_search_if_needed()
        return api.search_engine.prepare_unique_image.call_count

    def test_disabled_wins_over_force(self):
        self.assertEqual(0, self._run(visual=False, force=True))

    def test_force_applies_once_per_account_run(self):
        self.assertEqual(1, self._run(force=True))


class AdvancedScheduleTests(unittest.TestCase):
    def test_disabled_daily_tasks_are_attempted_in_one_batch_only(self):
        api = _make_api(daily=False)
        api._sleep_with_stop = lambda _seconds: False
        asked = []

        def run_phase(mobile, count, do_daily_set, search_delay_range):
            asked.append(do_daily_set)
            return {"completed": count, "daily_success": None, "error": None}

        api._run_phase = run_phase
        outcome = api._run_advanced_schedule(3, 0, 1, 6, True)
        self.assertEqual([True, False, False], asked)
        self.assertTrue(outcome["completed"])


class QueryPoolTests(unittest.TestCase):
    def test_pool_is_reused_and_dropped_when_the_profile_changes(self):
        api = _make_api()
        del api._build_queries
        api._query_pool, api._query_pool_key = [], None
        api.account_manager = mock.Mock()
        api.account_manager.current_id.return_value = "a"
        api.history = mock.Mock()
        api.history.get_history.return_value = [{"query": "Old Query"}]
        profile = {"id": "one", "interests": [{"name": "games"}]}
        api._resolve_search_profile = lambda: profile
        calls = []

        def fake(count, _locale, **kwargs):
            calls.append(kwargs)
            return ["old query"] + [f"q{len(calls)}-{i}" for i in range(count - 1)]

        with mock.patch.object(
            api_module.llm, "generate_queries", fake
        ), mock.patch.object(api_module, "resolve_search_locale", lambda *_a: "en-US"):
            first = api._build_queries(1) + api._build_queries(1)
            self.assertEqual(["q1-0", "q1-1"], first)
            self.assertEqual(1, len(calls))
            profile["id"] = "two"
            self.assertEqual(["q2-0"], api._build_queries(1))

        self.assertEqual(["games"], calls[0]["interests"])
        self.assertEqual(["Old Query"], calls[0]["avoid"])

    def test_prompt_lists_recent_searches_with_and_without_interests(self):
        for interests in (None, ["chess"]):
            prompt = llm._build_prompt(5, "en-US", interests, ["old one", "old two"])
            self.assertIn("recent searches: old one; old two. Return ONLY", prompt)


if __name__ == "__main__":
    unittest.main()
