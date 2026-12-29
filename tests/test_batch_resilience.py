"""Phase 1 TDD tests: batch resilience, retry pass, ETA, pacing, busy, marker date."""

import math
import os
import random
import tempfile
import threading
import unittest
from datetime import date
from unittest import mock

import AutoRewarder_CLI as cli
from src.api import AutoRewarderAPI
from src.batch_eta import DAILY_TASKS_SECONDS, BatchEta
from src.batch_pacing import (
    AccountPlan,
    default_batch_pacing,
    normalize_batch_pacing,
    validate_batch_pacing,
)
from src.stats.manager import StatsManager


def _pacing(enabled=False):
    p = default_batch_pacing()
    p["enabled"] = enabled
    return p


class _Lease:
    def __init__(self):
        self.released = False

    def release(self):
        self.released = True

    def stop_requested(self):
        return False


class _Coordinator:
    def __init__(self, active=None, wait_fn=None):
        self.lease = _Lease()
        self._active = active
        self._wait_fn = wait_fn

    def active_run(self):
        return self._active() if callable(self._active) else self._active

    def request_stop_for_scheduled(self):
        return True

    def wait_for_release(self, timeout, interval=0.2, stop_event=None):
        if self._wait_fn:
            return self._wait_fn(timeout)
        return True

    def acquire(self, origin):
        return self.lease


class _Accounts:
    def __init__(self, entries=None, current="orig"):
        self.current = current
        self.selected = []
        self.entries = entries or [
            {"id": "orig", "label": "Orig", "first_setup_done": True},
            {"id": "a1", "label": "One", "first_setup_done": True},
            {"id": "a2", "label": "Two", "first_setup_done": True},
            {"id": "a3", "label": "Three", "first_setup_done": True},
        ]

    def list(self):
        return [dict(e) for e in self.entries]

    def get(self, account_id):
        return next((a for a in self.list() if a["id"] == account_id), None)

    def current_id(self):
        return self.current

    def select(self, account_id):
        self.current = account_id
        self.selected.append(account_id)


class _Settings:
    def __init__(self, pacing=None, daily_enabled=True, visual_enabled=False):
        self.pacing = pacing or _pacing(False)
        self.daily_enabled = daily_enabled
        self.visual_enabled = visual_enabled
        self.force_daily = False
        self.force_visual = False

    def get_batch_pacing(self):
        return dict(self.pacing)

    def get_manual_search_delay(self):
        return (2.0, 5.0)

    def get_queries_pc(self):
        return 10

    def get_queries_mobile(self):
        return 5

    def get_enable_daily_tasks(self):
        return self.daily_enabled

    def get_enable_visual_search(self):
        return self.visual_enabled

    def get_force_tasks(self):
        return {
            "force_daily_tasks": self.force_daily,
            "force_visual_search": self.force_visual,
        }


def _make_batch_api(
    entries=None,
    schedules=None,
    pacing=None,
    daily_enabled=True,
    visual_enabled=False,
    completed_today=None,
):
    api = AutoRewarderAPI.__new__(AutoRewarderAPI)
    api._run_lock = threading.Lock()
    api._stop_event = threading.Event()
    api._webview_window = None
    api.logs = []
    api.log = api.logs.append
    api.global_settings = _Settings(
        pacing=pacing, daily_enabled=daily_enabled, visual_enabled=visual_enabled
    )
    api._batch_rng = random.Random(7)
    api.sleeps = []
    api._sleep_with_stop = lambda s: api.sleeps.append(s) or False
    api.account_manager = _Accounts(entries=entries)
    api.run_coordinator = _Coordinator()
    api._rebuild_account_context = lambda _account_id=None: None
    api._broadcast_account_ui = lambda: None
    api.batch_ui_events = []
    api._notify_batch_ui = lambda state, *a, **kw: api.batch_ui_events.append(
        (state, a, kw)
    )
    api.account_states = []
    api._notify_account_run_state = (
        lambda account_id, state, progress=None: api.account_states.append(
            (account_id, state, progress)
        )
    )
    completed_today = set(completed_today or ["orig"])
    schedules = schedules or {}
    api._get_account_schedule = lambda aid: dict(
        schedules.get(aid, {"queries_pc": 10, "queries_mobile": 5})
    )
    api._is_account_completed_today = lambda aid: aid in completed_today
    api.marked = []
    api._mark_account_completed_today = lambda aid: api.marked.append(aid)
    api._visual_search_attempted = False
    api._visual_search_settled = False
    api._batch_eta = None
    api._run_started_date = None
    api._session_counts = {"pc": 0, "mobile": 0, "cards": 0, "earn": 0, "quests": 0}
    api.stats = None
    api.daily_set = None
    return api


class BatchContinueTests(unittest.TestCase):
    def test_ac10_account_1_short_2_and_3_still_run(self):
        api = _make_batch_api()
        calls = []

        def run_current(pc, mobile, include_daily_tasks, **kw):
            aid = api.account_manager.current_id()
            calls.append((aid, pc, mobile, include_daily_tasks))
            if aid == "a1" and len([c for c in calls if c[0] == "a1"]) == 1:
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "mobile_search_incomplete",
                    "pc_completed": pc,
                    "mobile_completed": mobile - 2,
                    "daily_success": True,
                }
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mobile,
                "daily_success": True,
            }

        api._run_current_account = run_current
        result = api.run_all_accounts(include_daily_tasks=True)
        self.assertEqual("completed", result["status"])
        self.assertEqual(["a1", "a2", "a3"], sorted(result["completed_account_ids"]))
        self.assertEqual([], result["failed_accounts"])
        self.assertIn("a1", result["retried_account_ids"])

    def test_ac11a_exception_in_select_continues(self):
        api = _make_batch_api()
        orig_select = api.account_manager.select

        def flaky_select(aid):
            if aid == "a1":
                raise RuntimeError("select boom")
            return orig_select(aid)

        api.account_manager.select = flaky_select
        api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
            "completed": True,
            "stopped": False,
            "error": None,
            "pc_completed": pc,
            "mobile_completed": mob,
            "daily_success": True,
        }
        result = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", result["status"])
        self.assertEqual(["a2", "a3"], sorted(result["completed_account_ids"]))
        self.assertEqual(["a1"], [f["id"] for f in result["failed_accounts"]])

    def test_ac11b_exception_in_run_continues(self):
        api = _make_batch_api()

        def run_current(pc, mob, include_daily_tasks, **kw):
            if api.account_manager.current_id() == "a1":
                raise RuntimeError("run boom")
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": True,
            }

        api._run_current_account = run_current
        result = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", result["status"])
        self.assertEqual(["a2", "a3"], sorted(result["completed_account_ids"]))
        self.assertEqual(["a1"], [f["id"] for f in result["failed_accounts"]])

    def test_ac11c_unreadable_meta_before_first_run_continues(self):
        api = _make_batch_api()

        def flaky_sched(aid):
            if aid == "a1":
                raise OSError("locked meta.json")
            return {"queries_pc": 5, "queries_mobile": 3}

        api._get_account_schedule = flaky_sched
        api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
            "completed": True,
            "stopped": False,
            "error": None,
            "pc_completed": pc,
            "mobile_completed": mob,
            "daily_success": True,
        }
        result = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", result["status"])
        self.assertEqual(["a2", "a3"], sorted(result["completed_account_ids"]))
        failed = {f["id"]: f for f in result["failed_accounts"]}
        self.assertIn("a1", failed)
        self.assertIsNone(failed["a1"]["missing"])

    def test_ac11d_marker_write_failure_retries_only_marker(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
            ]
        )
        run_calls = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            run_calls.append(api.account_manager.current_id())
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": True,
            }

        api._run_current_account = run_current
        mark_attempts = []

        def bad_mark(aid):
            mark_attempts.append(aid)
            if aid == "a1":
                raise OSError("marker locked")
            api.marked.append(aid)

        api._mark_account_completed_today = bad_mark
        result = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", result["status"])
        self.assertEqual(["a2"], result["completed_account_ids"])
        self.assertEqual(["a1"], [f["id"] for f in result["failed_accounts"]])
        self.assertEqual("marker_not_saved", result["failed_accounts"][0]["error"])
        # Retry did NOT re-run searches for a1
        self.assertEqual(["a1", "a2"], run_calls)
        self.assertEqual(2, mark_attempts.count("a1"))

    def test_ac11e_unreadable_account_is_failed_not_skipped(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {
                    "id": "bad",
                    "label": "Locked Acc",
                    "first_setup_done": False,
                    "unreadable": True,
                },
                {"id": "a2", "label": "Two", "first_setup_done": True},
            ]
        )
        api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
            "completed": True,
            "stopped": False,
            "error": None,
            "pc_completed": pc,
            "mobile_completed": mob,
            "daily_success": True,
        }
        result = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", result["status"])
        self.assertEqual(["a2"], result["completed_account_ids"])
        self.assertNotIn("bad", result["skipped_account_ids"])
        self.assertEqual(["bad"], [f["id"] for f in result["failed_accounts"]])
        self.assertIsNone(result["failed_accounts"][0]["missing"])

    def test_ac11f_scheduled_runner_continues_after_account_exception(self):
        fake_api = mock.MagicMock()
        fake_api.account_manager.list.return_value = [
            {"id": "a1", "label": "One", "first_setup_done": True},
            {"id": "a2", "label": "Two", "first_setup_done": True},
        ]
        seen = []

        def fake_run_account(_api, acc, **_kw):
            seen.append(acc["id"])
            if acc["id"] == "a1":
                raise RuntimeError("boom")
            return True

        with mock.patch.object(
            cli, "_create_headless_api", return_value=fake_api
        ), mock.patch.object(
            cli, "_run_account", side_effect=fake_run_account
        ), mock.patch(
            "sys.argv", ["AutoRewarder_CLI.py"]
        ):
            cli.main()
        self.assertEqual(["a1", "a2"], seen)

    def _single_api(self, phase_fn, schedule=None):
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
        api._visual_search_attempted = False
        api._visual_search_settled = False
        api.log = lambda _m: None
        api._record_session_stats = lambda *_a, **_kw: None
        api._get_account_schedule = lambda _aid: dict(
            schedule or {"enabled": False, "advancedScheduling": False}
        )
        api.account_manager = _Accounts()
        api.global_settings = _Settings()
        api._batch_rng = random.Random(1)
        api._sleep_with_stop = lambda _s: False
        api._run_phase = phase_fn
        return api

    def test_ac12a_pc_short_mobile_still_runs(self):
        seen = []

        def phase(mobile, count, do_daily_set, search_delay_range):
            seen.append((mobile, count))
            return {
                "expected": count,
                "completed": 1 if not mobile else count,
                "daily_success": True if not mobile else None,
                "error": "pc_search_incomplete" if not mobile else None,
            }

        api = self._single_api(phase)
        out = api._run_current_account(5, 3, include_daily_tasks=True)
        self.assertEqual([(False, 5), (True, 3)], seen)
        self.assertEqual(1, out["pc_completed"])
        self.assertEqual(3, out["mobile_completed"])
        self.assertFalse(out["completed"])

    def test_ac12b_mobile_first_failed_pc_and_daily_still_run(self):
        seen = []

        def phase(mobile, count, do_daily_set, search_delay_range):
            seen.append((mobile, count, do_daily_set))
            if mobile:
                return {
                    "expected": count,
                    "completed": 0,
                    "daily_success": None,
                    "error": "driver_start_failed",
                }
            return {
                "expected": count,
                "completed": count,
                "daily_success": True,
                "error": None,
            }

        api = self._single_api(phase)
        out = api._run_current_account(
            5, 3, include_daily_tasks=True, mobile_first=True
        )
        self.assertEqual([(True, 3, False), (False, 5, True)], seen)
        self.assertEqual(5, out["pc_completed"])
        self.assertEqual(0, out["mobile_completed"])
        self.assertTrue(out["daily_success"])

    def test_ac12c_advanced_scheduling_continues_after_short_batch(self):
        calls = []

        def phase(mobile, count, do_daily_set, search_delay_range):
            calls.append((mobile, count))
            # First batch short by 1, rest succeed
            short = 1 if len(calls) == 1 else 0
            return {
                "expected": count,
                "completed": count - short,
                "daily_success": True if do_daily_set else None,
                "error": "pc_search_incomplete" if short else None,
            }

        api = self._single_api(
            phase,
            schedule={
                "enabled": True,
                "advancedScheduling": True,
                "runDuration": 1,
                "queriesPerHour": 30,
            },
        )
        out = api._run_current_account(5, 5, include_daily_tasks=True)
        self.assertEqual(5, sum(c for m, c in calls if not m))
        self.assertEqual(5, sum(c for m, c in calls if m))
        self.assertEqual(4, out["pc_completed"])
        self.assertEqual(5, out["mobile_completed"])
        self.assertFalse(out["completed"])

    def test_ac12d_pc_driver_start_failed_mobile_still_runs(self):
        seen = []

        def phase(mobile, count, do_daily_set, search_delay_range):
            seen.append(mobile)
            if not mobile:
                return {
                    "expected": count,
                    "completed": 0,
                    "daily_success": None,
                    "error": "driver_start_failed",
                }
            return {
                "expected": count,
                "completed": count,
                "daily_success": None,
                "error": None,
            }

        api = self._single_api(phase)
        out = api._run_current_account(4, 2, include_daily_tasks=True)
        self.assertEqual([False, True], seen)
        self.assertEqual(0, out["pc_completed"])
        self.assertEqual(2, out["mobile_completed"])

    def test_ac12e_advanced_scheduling_stops_after_two_empty_batches(self):
        calls = []

        def phase(mobile, count, do_daily_set, search_delay_range):
            calls.append((mobile, count))
            return {
                "expected": count,
                "completed": 0,
                "daily_success": None,
                "error": "driver_start_failed",
            }

        api = self._single_api(
            phase,
            schedule={
                "enabled": True,
                "advancedScheduling": True,
                "runDuration": 8,
                "queriesPerHour": 10,
            },
        )
        out = api._run_current_account(30, 20, include_daily_tasks=True)
        self.assertEqual(2, len(calls))
        self.assertFalse(out["completed"])
        self.assertEqual("driver_start_failed", out["error"])


class RetryPassAndResultTests(unittest.TestCase):
    def test_ac13a_13b_only_missing_counts_and_daily_run(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ],
            daily_enabled=True,
            visual_enabled=False,
        )
        search_calls = []
        daily_calls = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            search_calls.append((pc, mob, include_daily_tasks, kw))
            if len(search_calls) == 1:
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "daily_tasks_failed",
                    "pc_completed": pc,
                    "mobile_completed": mob - 3,
                    "daily_success": False,
                }
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": None,
            }

        def run_daily(run_daily=True, run_visual=True):
            daily_calls.append((run_daily, run_visual))
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "daily_success": True,
            }

        api._run_current_account = run_current
        api._run_daily_only = run_daily
        res = api.run_all_accounts(include_daily_tasks=True)
        self.assertEqual("completed", res["status"])
        self.assertEqual((0, 3, False), search_calls[1][:3])
        self.assertEqual([(True, False)], daily_calls)
        self.assertEqual(["a1"], res["completed_account_ids"])
        self.assertEqual([], res["daily_task_failure_accounts"])

    def test_ac13c_pc_short_again_at_retry_mobile_runs(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ],
            daily_enabled=False,
            visual_enabled=False,
        )
        calls = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            calls.append((pc, mob))
            if len(calls) == 1:
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "pc_search_incomplete",
                    "pc_completed": 5,
                    "mobile_completed": 1,
                    "daily_success": None,
                }
            return {
                "completed": False,
                "stopped": False,
                "error": "pc_search_incomplete",
                "pc_completed": 2,
                "mobile_completed": mob,
                "daily_success": None,
            }

        api._run_current_account = run_current
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual([(10, 5), (5, 4)], calls)
        self.assertEqual(3, res["failed_accounts"][0]["missing"]["pc"])
        self.assertEqual(0, res["failed_accounts"][0]["missing"]["mobile"])

    def test_ac13d_planning_failure_replanned_at_retry(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ]
        )
        sched_calls = []

        def sched(aid):
            sched_calls.append(aid)
            if len(sched_calls) == 1:
                raise OSError("temp lock")
            return {"queries_pc": 4, "queries_mobile": 2}

        api._get_account_schedule = sched
        api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
            "completed": True,
            "stopped": False,
            "error": None,
            "pc_completed": pc,
            "mobile_completed": mob,
            "daily_success": True,
        }
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", res["status"])
        self.assertEqual(["a1"], res["completed_account_ids"])
        self.assertEqual(["a1"], res["retried_account_ids"])

    def test_ac14a_daily_only_missing_runs_no_searches(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ],
            daily_enabled=True,
            visual_enabled=False,
        )
        search_calls = []
        daily_calls = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            search_calls.append((pc, mob))
            return {
                "completed": False,
                "stopped": False,
                "error": "daily_tasks_failed",
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": False,
            }

        def run_daily(run_daily=True, run_visual=True):
            daily_calls.append((run_daily, run_visual))
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "daily_success": True,
            }

        api._run_current_account = run_current
        api._run_daily_only = run_daily
        res = api.run_all_accounts(include_daily_tasks=True)
        self.assertEqual(1, len(search_calls))
        self.assertEqual([(True, False)], daily_calls)
        self.assertEqual(["a1"], res["completed_account_ids"])
        self.assertEqual([], res["daily_task_failure_accounts"])

    def test_ac14b_14c_14d_14e_visual_and_daily_missing_work_rules(self):
        from src.api import missing_work

        plan = AccountPlan(
            account={"id": "a1", "label": "One"},
            pc_count=10,
            mobile_count=5,
            gap_before=0.0,
            mobile_first=False,
        )
        # AC14b: visual attempted -> not missing even if failed
        self.assertFalse(
            missing_work(
                plan,
                {"pc_completed": 10, "mobile_completed": 5, "daily_success": True},
                {
                    "include": True,
                    "daily_enabled": True,
                    "visual_enabled": True,
                    "visual_settled": True,
                },
            )["visual"]
        )
        # AC14c: daily already done -> not missing
        self.assertFalse(
            missing_work(
                plan,
                {"pc_completed": 10, "mobile_completed": 5, "daily_success": True},
                {
                    "include": True,
                    "daily_enabled": True,
                    "visual_enabled": False,
                    "visual_settled": False,
                },
            )["daily"]
        )
        # AC14d: visual never reached -> missing
        self.assertTrue(
            missing_work(
                plan,
                {"pc_completed": 0, "mobile_completed": 5, "daily_success": None},
                {
                    "include": True,
                    "daily_enabled": True,
                    "visual_enabled": True,
                    "visual_settled": False,
                },
            )["visual"]
        )
        # AC14e: visual already done today -> settled -> no retry
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ],
            daily_enabled=True,
            visual_enabled=True,
        )

        def run_current(pc, mob, include_daily_tasks, **kw):
            api._visual_search_settled = True
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": True,
            }

        api._run_current_account = run_current
        res = api.run_all_accounts(include_daily_tasks=True)
        self.assertEqual([], res["retried_account_ids"])

    def test_ac15_ac19_at_most_one_retry_no_loop_on_dead_browser(self):
        api = _make_batch_api()
        calls = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            calls.append(api.account_manager.current_id())
            return {
                "completed": False,
                "stopped": False,
                "error": "driver_start_failed",
                "pc_completed": 0,
                "mobile_completed": 0,
                "daily_success": None,
            }

        api._run_current_account = run_current
        res = api.run_all_accounts(include_daily_tasks=False)
        for aid in ("a1", "a2", "a3"):
            self.assertEqual(2, calls.count(aid))
            self.assertEqual(1, res["retried_account_ids"].count(aid))
        self.assertEqual(
            ["a1", "a2", "a3"], sorted(f["id"] for f in res["failed_accounts"])
        )

    def test_ac16b_16c_16d_stats_merge_and_points_delta(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = StatsManager("acc1")
            mgr.stats_file = os.path.join(tmp, "stats.json")
            # Seed older run
            mgr.record_session(pc_searches=5, balance=100, outcome={"completed": True})
            # Main pass fails short
            mgr.record_session(
                pc_searches=6,
                mobile_searches=2,
                balance=140,
                outcome={"completed": False, "error": "pc_search_incomplete"},
                merge_key="batch-1:a1",
            )
            # Retry finishes missing searches
            mgr.record_session(
                pc_searches=4,
                mobile_searches=3,
                balance=190,
                outcome={"completed": True},
                merge_key="batch-1:a1",
            )
            stats = mgr.get_stats()
            self.assertEqual(2, stats["lifetime"]["runs"])
            self.assertEqual(2, len(stats["recent_runs"]))
            last = stats["recent_runs"][-1]
            self.assertEqual("completed", last["status"])
            self.assertEqual(10, last["pc_searches"])
            self.assertEqual(5, last["mobile_searches"])
            self.assertEqual(90, last["points_delta"])  # 40 + 50
            # AC16c: no record from main pass -> creates a new one, older run unchanged
            mgr.record_session(
                pc_searches=3,
                balance=205,
                outcome={"completed": True},
                merge_key="batch-1:a2",
            )
            stats2 = mgr.get_stats()
            self.assertEqual(3, stats2["lifetime"]["runs"])
            self.assertEqual(10, stats2["recent_runs"][1]["pc_searches"])

    def test_ac17a_stop_in_run_no_retry(self):
        api = _make_batch_api()
        calls = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            aid = api.account_manager.current_id()
            calls.append(aid)
            if aid == "a2":
                api._stop_event.set()
                return {
                    "completed": False,
                    "stopped": True,
                    "error": None,
                    "pc_completed": 1,
                    "mobile_completed": 0,
                    "daily_success": None,
                }
            return {
                "completed": False,
                "stopped": False,
                "error": "pc_search_incomplete",
                "pc_completed": 1,
                "mobile_completed": 0,
                "daily_success": None,
            }

        api._run_current_account = run_current
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("stopped", res["status"])
        self.assertEqual("a2", res["failed_account_id"])
        self.assertEqual(["a1"], [f["id"] for f in res["failed_accounts"]])
        self.assertEqual([], res["retried_account_ids"])
        self.assertEqual(["a1", "a2"], calls)

    def test_ac17b_stop_in_pause(self):
        api = _make_batch_api(pacing=_pacing(True))
        api._sleep_with_stop = lambda _s: True
        api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
            "completed": True,
            "stopped": False,
            "error": None,
            "pc_completed": pc,
            "mobile_completed": mob,
            "daily_success": True,
        }
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("stopped", res["status"])
        self.assertIsNone(res["failed_account_id"])

    def test_ac17c_stop_in_retry(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
            ]
        )
        calls = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            aid = api.account_manager.current_id()
            calls.append(aid)
            if len(calls) == 3:
                api._stop_event.set()
                return {
                    "completed": False,
                    "stopped": True,
                    "error": None,
                    "pc_completed": 0,
                    "mobile_completed": 0,
                    "daily_success": None,
                }
            return {
                "completed": False,
                "stopped": False,
                "error": "pc_search_incomplete",
                "pc_completed": 1,
                "mobile_completed": 0,
                "daily_success": None,
            }

        api._run_current_account = run_current
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("stopped", res["status"])
        self.assertEqual(3, len(calls))

    def test_stop_in_retry_exact_answer_shape(self):
        """Pin the exact dict run_all_accounts returns when stopped mid-retry."""
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ]
        )
        calls = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            aid = api.account_manager.current_id()
            calls.append(aid)
            if len(calls) == 2:
                api._stop_event.set()
                return {
                    "completed": False,
                    "stopped": True,
                    "error": None,
                    "pc_completed": 0,
                    "mobile_completed": 0,
                    "daily_success": None,
                }
            return {
                "completed": False,
                "stopped": False,
                "error": "pc_search_incomplete",
                "pc_completed": 1,
                "mobile_completed": 0,
                "daily_success": None,
            }

        api._run_current_account = run_current
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual(
            {
                "status": "stopped",
                "completed_account_ids": [],
                "skipped_account_ids": ["orig"],
                "failed_accounts": [],
                "daily_task_failure_accounts": [],
                "retried_account_ids": ["a1"],
                "failed_account_id": "a1",
                "error": None,
            },
            res,
        )

    def test_ac17d_stop_while_waiting_for_scheduled_run(self):
        api = _make_batch_api()

        def wait_and_stop(_timeout):
            api._stop_event.set()
            return True

        api.run_coordinator = _Coordinator(
            active={"origin": "scheduled"}, wait_fn=wait_and_stop
        )
        api._run_current_account = mock.MagicMock()
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("stopped", res["status"])
        api._run_current_account.assert_not_called()

    def test_ac18_retry_bypasses_advanced_scheduling(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ],
            schedules={
                "a1": {
                    "enabled": True,
                    "advancedScheduling": True,
                    "queries_pc": 10,
                    "queries_mobile": 5,
                }
            },
        )
        seen_kw = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            seen_kw.append(dict(kw))
            if len(seen_kw) == 1:
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "pc_search_incomplete",
                    "pc_completed": 5,
                    "mobile_completed": 5,
                    "daily_success": True,
                }
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": None,
            }

        api._run_current_account = run_current
        api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual(2, len(seen_kw))
        self.assertFalse(seen_kw[1].get("allow_advanced", True))

    def test_ac20c_ac21a_ac21b_ac21c_ac22_summary_and_membership(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ],
            daily_enabled=True,
            visual_enabled=True,
        )

        calls = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            calls.append((pc, mob))
            return {
                "completed": False,
                "stopped": False,
                "error": "daily_tasks_failed",
                "pc_completed": pc,
                "mobile_completed": mob - 1 if len(calls) == 1 else mob,
                "daily_success": False,
            }

        api._run_current_account = run_current
        api._run_daily_only = lambda run_daily=True, run_visual=True: {
            "completed": True,
            "stopped": False,
            "error": None,
            "daily_success": True,
        }
        res = api.run_all_accounts(include_daily_tasks=True)
        # Visual was never reached twice -> warning in daily_task_failure_accounts
        self.assertEqual("completed", res["status"])
        self.assertEqual(["a1"], res["completed_account_ids"])
        self.assertEqual(["orig"], res["skipped_account_ids"])
        self.assertEqual(["a1"], [d["id"] for d in res["daily_task_failure_accounts"]])
        self.assertIn("a1", res["daily_task_failure_accounts"][0]["id"])
        joined = "\n".join(api.logs)
        self.assertIn("One", joined)
        self.assertIn("visual", joined.lower())

    def test_ac22_search_shortfall_named_even_with_daily_failure(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ],
            daily_enabled=True,
            visual_enabled=False,
        )
        api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
            "completed": False,
            "stopped": False,
            "error": "daily_tasks_failed",
            "pc_completed": 5 if pc == 10 else 0,
            "mobile_completed": mob if mob == 5 else 0,
            "daily_success": False,
        }
        api._run_daily_only = lambda **_kw: {
            "completed": False,
            "stopped": False,
            "error": "daily_tasks_failed",
            "daily_success": False,
        }
        res = api.run_all_accounts(include_daily_tasks=True)
        self.assertEqual("a1", res["failed_accounts"][0]["id"])
        self.assertEqual(5, res["failed_accounts"][0]["missing"]["pc"])
        self.assertIn("5 PC", "\n".join(api.logs))

    def test_ac23a_23b_account_states_and_progress(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ]
        )
        calls = 0

        def run_current(pc, mob, include_daily_tasks, **kw):
            nonlocal calls
            calls += 1
            for _ in range(3):
                api._on_search_done(True)
            if calls == 1:
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "pc_search_incomplete",
                    "pc_completed": 3,
                    "mobile_completed": 0,
                    "daily_success": None,
                }
            for _ in range(12):
                api._on_search_done(True)
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": True,
            }

        api._run_current_account = run_current
        api.run_all_accounts(include_daily_tasks=False)
        a1_states = [s for s in api.account_states if s[0] == "a1"]
        self.assertEqual("running", a1_states[0][1])
        self.assertIn("failed", [s[1] for s in a1_states])
        self.assertEqual("done", a1_states[-1][1])
        progs = [s[2] for s in a1_states if s[2] is not None]
        self.assertTrue(all(0.0 <= p <= 1.0 for p in progs))
        self.assertGreater(progs[-1], progs[0])


class EtaPacingBusyAndDateTests(unittest.TestCase):
    def test_ac25_daily_seconds_leave_eta_when_daily_tasks_end(self):
        plan = AccountPlan({"id": "a1", "label": "One"}, 10, 5, 0.0, False)
        eta = BatchEta([plan], 30.0, include_daily_tasks=True)
        before = eta.seconds_left()
        eta.start_account("a1")
        eta.finish_daily_tasks()
        after = eta.seconds_left()
        self.assertAlmostEqual(before - DAILY_TASKS_SECONDS, after, delta=1.0)

    def test_ac26_retries_in_eta_completed_never_above_total(self):
        plan = AccountPlan({"id": "a1", "label": "One"}, 4, 2, 0.0, False)
        eta = BatchEta([plan], 30.0)
        eta.start_account("a1")
        eta.finish_account("a1")
        eta.add_retry("a1", 2, 1, include_daily=False, gap_before=0.0)
        self.assertEqual(3, eta.remaining_searches())
        eta.start_account("a1")
        for _ in range(5):
            eta.search_done()
        self.assertEqual(0, eta.remaining_searches())

    def test_ac27a_27b_27c_pacing_validation_edge_cases(self):
        # AC27a: 'false' string
        self.assertIsNone(
            validate_batch_pacing({**default_batch_pacing(), "enabled": "false"})
        )
        self.assertTrue(normalize_batch_pacing({"enabled": "false"})["enabled"])
        # AC27b: True as a number
        self.assertIsNone(
            validate_batch_pacing({**default_batch_pacing(), "account_gap_min": True})
        )
        self.assertEqual(
            default_batch_pacing()["account_gap_min"],
            normalize_batch_pacing({"account_gap_min": True})["account_gap_min"],
        )
        # AC27c: inf raises nothing
        self.assertIsNone(
            validate_batch_pacing(
                {**default_batch_pacing(), "count_variance": math.inf}
            )
        )
        self.assertEqual(
            default_batch_pacing()["count_variance"],
            normalize_batch_pacing({"count_variance": math.inf})["count_variance"],
        )

    def test_ac28a_busy_batch_sends_no_idle(self):
        api = _make_batch_api()
        api._run_lock.acquire()
        try:
            res = api.run_all_accounts()
        finally:
            api._run_lock.release()
        self.assertEqual("busy", res["status"])
        self.assertEqual([], api.batch_ui_events)

    def test_ac29a_marker_holds_first_date_across_midnight(self):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api._run_started_date = "2026-12-27"
        saved = {}

        class _FakeMeta:
            def __init__(self, _aid):
                pass

            def get_schedule(self):
                return {"enabled": True, "last_triggered_date": None}

            def set_schedule(self, sched):
                saved.update(sched)

        with mock.patch("src.api.AccountMetaManager", _FakeMeta), mock.patch(
            "src.api.date"
        ) as mock_date:
            mock_date.today.return_value = date(2026, 12, 28)
            api._mark_account_completed_today("a1")
        self.assertEqual("2026-12-27", saved["last_triggered_date"])

    def test_ac23c_single_run_and_daily_only_states(self):
        api = _make_batch_api()
        api.account_meta = mock.Mock()
        api.account_meta.is_first_setup_done.return_value = True
        api.account_manager.current = "a1"
        api.run_origin = "interactive"
        api._watch_scheduled_stop_request = lambda _l: threading.Event()
        api._reset_session_state = lambda: None
        api._record_session_stats = lambda **_kw: None

        def fake_run(pc, mob, include_daily_tasks, run_context="manual"):
            api._on_search_done(True)
            api._on_search_done(True)
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": True,
            }

        api._run_current_account = fake_run
        api.main(2, 2, daily_only=False)
        states = [s for s in api.account_states if s[0] == "a1"]
        self.assertEqual("running", states[0][1])
        self.assertEqual(0.0, states[0][2])
        self.assertEqual(0.5, states[2][2])
        self.assertEqual("done", states[-1][1])

        api.account_states.clear()
        api._run_daily_only = lambda: {
            "completed": True,
            "stopped": False,
            "error": None,
            "daily_success": True,
        }
        api.main(0, 0, daily_only=True)
        d_states = [s for s in api.account_states if s[0] == "a1"]
        self.assertEqual("running", d_states[0][1])
        self.assertIsNone(d_states[0][2])
        self.assertEqual("done", d_states[-1][1])

    def test_ac24_list_accounts_includes_completed_today_and_unreadable(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "Done", "first_setup_done": True},
                {"id": "a2", "label": "Locked", "first_setup_done": True},
            ],
            completed_today=["a1"],
        )

        def flaky_done(aid):
            if aid == "a2":
                raise OSError("locked")
            return aid == "a1"

        api._is_account_completed_today = flaky_done
        rows = {r["id"]: r for r in api.list_accounts()}
        self.assertTrue(rows["a1"]["completed_today"])
        self.assertFalse(rows["a1"]["unreadable"])
        self.assertFalse(rows["a2"]["completed_today"])
        self.assertTrue(rows["a2"]["unreadable"])

    def test_ac29b_single_run_holds_start_date_across_midnight(self):
        api = _make_batch_api()
        api.account_meta = mock.Mock()
        api.account_meta.is_first_setup_done.return_value = True
        api.account_manager.current = "a1"
        api.run_origin = "interactive"
        api._watch_scheduled_stop_request = lambda _l: threading.Event()
        api._reset_session_state = lambda: None
        api._record_session_stats = lambda **_kw: None
        seen_dates = []

        def fake_mark(aid):
            seen_dates.append((aid, api._run_started_date))

        api._mark_account_completed_today = fake_mark

        with mock.patch("src.api.date") as mock_date:
            mock_date.today.return_value = date(2026, 12, 27)

            def run_crossing_midnight(
                pc, mob, include_daily_tasks, run_context="manual"
            ):
                mock_date.today.return_value = date(2026, 12, 28)
                return {
                    "completed": True,
                    "stopped": False,
                    "error": None,
                    "pc_completed": pc,
                    "mobile_completed": mob,
                    "daily_success": True,
                }

            api._run_current_account = run_crossing_midnight
            api.main(2, 0, daily_only=False)

        self.assertEqual([("a1", "2026-12-27")], seen_dates)


if __name__ == "__main__":
    unittest.main()
