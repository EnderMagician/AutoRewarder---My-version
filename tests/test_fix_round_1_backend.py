"""Fix round 1 failing-first tests for backend & lock findings (FR1-FR13, FR23, FR27)."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import date
from unittest import mock

import urllib3.exceptions
from selenium.common.exceptions import TimeoutException, WebDriverException

import AutoRewarder_CLI as cli
from src.accounts.manager import AccountManager
from src.accounts.settings import GlobalSettingsManager
from src.api import AutoRewarderAPI
from src.dailytasks.runner import DailySet
from src.errors import is_browser_dead, short_error
from src.run_coordinator import (
    RUN_ORIGIN_BATCH,
    RUN_ORIGIN_INTERACTIVE,
    RUN_ORIGIN_SCHEDULED,
    RunCoordinator,
)
from src.search.engine import SearchEngine
from src.search.llm import _log_http_error
from src.stats.manager import StatsManager
from tests.test_batch_resilience import _make_batch_api

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_SUBPROC_SCHEDULED_SCRIPT = r"""
import json, os, sys, time
from datetime import date
from unittest import mock

home = sys.argv[1]
account_id = sys.argv[2]
repo = sys.argv[3]
event_log = sys.argv[4]
sleep_s = float(sys.argv[5])

os.environ["USERPROFILE"] = home
os.environ["HOME"] = home
os.environ["LOCALAPPDATA"] = os.path.join(home, "AppData", "Local")
os.environ["APPDATA"] = os.path.join(home, "AppData", "Roaming")
sys.path.insert(0, repo)

import AutoRewarder_CLI as cli
from src.api import AutoRewarderAPI
from src.run_coordinator import RUN_ORIGIN_SCHEDULED

cli._WAIT_POLL_SECONDS = 0.05

def rec(msg):
    with open(event_log, "a", encoding="utf-8") as f:
        f.write(f"{account_id}:{msg}\n")

api = AutoRewarderAPI()
api.run_origin = RUN_ORIGIN_SCHEDULED

def fake_run_current(pc, mobile, include_daily_tasks=True, run_context="scheduled", **kw):
    aid = api._active_account_id or api.account_manager.current_id()
    profile = getattr(api.driver_manager, "profile_path", "")
    rec(f"START:{aid}:{os.path.basename(os.path.dirname(profile))}")
    time.sleep(sleep_s)
    rec(f"END:{aid}")
    return {
        "completed": True,
        "stopped": False,
        "error": None,
        "pc_completed": pc,
        "mobile_completed": mobile,
        "daily_success": True,
    }

api._run_current_account = fake_run_current
accs = api.account_manager.list()
acc = next(a for a in accs if a["id"] == account_id)
cli._run_account(api, acc, force=False)
"""


def _seed_app_dir(home, account_ids, current_id=None, pc=2, mobile=1):
    app_dir = os.path.join(home, "AppData", "Local", "AutoRewarder")
    if sys.platform != "win32":
        app_dir = os.path.join(home, ".local", "share", "AutoRewarder")
    os.makedirs(app_dir, exist_ok=True)
    if current_id is None:
        current_id = account_ids[0]
    with open(os.path.join(app_dir, "settings.json"), "w", encoding="utf-8") as f:
        json.dump(
            {
                "current_account_id": current_id,
                "hide_browser": True,
                "autoStartUp": False,
            },
            f,
        )
    idx = []
    for aid in account_ids:
        idx.append(
            {
                "id": aid,
                "label": aid.upper(),
                "created_at": "2026-01-01T00:00:00",
            }
        )
        adir = os.path.join(app_dir, "accounts", aid)
        os.makedirs(os.path.join(adir, "EdgeProfile"), exist_ok=True)
        with open(os.path.join(adir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(
                {
                    "first_setup_done": True,
                    "dashboard_variant": "auto",
                    "search_profile": "random",
                    "schedule": {
                        "enabled": True,
                        "advancedScheduling": False,
                        "runDuration": 3,
                        "queriesPerHour": 10,
                        "queries_pc": pc,
                        "queries_mobile": mobile,
                        "run_time": "09:00",
                        "last_triggered_date": None,
                    },
                },
                f,
            )
    with open(os.path.join(app_dir, "accounts.json"), "w", encoding="utf-8") as f:
        json.dump(idx, f)
    return app_dir


class FixRound1BackendTests(unittest.TestCase):
    # ---- FR1: Real multi-process scheduled runs keep own account id ----
    def test_af1a_1b_1c_two_and_three_real_scheduled_processes_via_run_account(self):
        for aids, start_gap in (
            (["acc1", "acc2"], 0.4),
            (["acc1", "acc2", "acc3"], 0.25),
        ):
            with self.subTest(
                accounts=len(aids)
            ), tempfile.TemporaryDirectory() as home:
                app_dir = _seed_app_dir(home, aids, current_id=aids[0])
                event_log = os.path.join(home, "events.log")
                procs = []
                for i, aid in enumerate(aids):
                    p = subprocess.Popen(
                        [
                            sys.executable,
                            "-c",
                            _SUBPROC_SCHEDULED_SCRIPT,
                            home,
                            aid,
                            REPO_ROOT,
                            event_log,
                            "0.8",
                        ],
                        creationflags=_CREATE_NO_WINDOW,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )
                    procs.append(p)
                    if i < len(aids) - 1:
                        time.sleep(start_gap)
                for p in procs:
                    out, err = p.communicate(timeout=20)
                    self.assertEqual(
                        0,
                        p.returncode,
                        f"subprocess failed: {err.decode('utf-8', 'replace')}",
                    )

                with open(event_log, "r", encoding="utf-8") as f:
                    lines = [ln.strip() for ln in f if ln.strip()]
                starts = [ln for ln in lines if ":START:" in ln]
                self.assertEqual(
                    len(aids),
                    len(starts),
                    f"Expected {len(aids)} runs, got: {lines}",
                )
                today = date.today().isoformat()
                for aid in aids:
                    self.assertIn(f"{aid}:START:{aid}:{aid}", starts)
                    meta_path = os.path.join(app_dir, "accounts", aid, "meta.json")
                    with open(meta_path, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    self.assertEqual(
                        today,
                        meta["schedule"]["last_triggered_date"],
                        f"Marker missing for {aid}: {meta}",
                    )
                # AF1c: shared current_account_id in settings.json untouched
                with open(
                    os.path.join(app_dir, "settings.json"), "r", encoding="utf-8"
                ) as f:
                    settings = json.load(f)
                self.assertEqual(aids[0], settings["current_account_id"])

    def test_af1d_switching_selection_during_run_does_not_change_marker(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
            ]
        )
        api.account_manager.current = "a1"
        api.account_meta = mock.Mock()
        api.account_meta.is_first_setup_done.return_value = True
        api.run_origin = RUN_ORIGIN_INTERACTIVE
        api.global_settings.get_star_prompt_state = lambda: {
            "star_prompt_status": "dismissed"
        }
        api.stats = mock.Mock()
        marked = []
        api._mark_account_completed_today = marked.append
        api._active_account_id = "a1"

        def run_and_switch(*_a, **_kw):
            # Simulate another process or UI changing global current_id mid-run
            api.account_manager.current = "a2"
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": 5,
                "mobile_completed": 2,
                "daily_success": True,
            }

        api._run_current_account = run_and_switch
        out = api.main(5, 2, daily_only=False)
        self.assertTrue(out["completed"])
        self.assertEqual(["a1"], marked)

    # ---- FR2: Stop during retry/main sorts every unfinished item ----
    def test_af2a_2b_stop_in_retry_and_main_keeps_earlier_failures_and_daily_only_in_right_list(
        self,
    ):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
                {"id": "a3", "label": "Three", "first_setup_done": True},
                {"id": "a4", "label": "Four", "first_setup_done": True},
            ],
            daily_enabled=True,
            visual_enabled=False,
        )
        seen_retry = set()

        def run_current(pc, mob, include_daily_tasks, **kw):
            aid = api.account_manager.current_id()
            if aid in seen_retry:
                api._stop_event.set()
                return {
                    "completed": False,
                    "stopped": True,
                    "error": "stopped",
                    "pc_completed": 0,
                    "mobile_completed": 0,
                    "daily_success": None,
                }
            if aid == "a1":
                seen_retry.add(aid)
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "pc_search_incomplete",
                    "pc_completed": 2,
                    "mobile_completed": mob,
                    "daily_success": True,
                }
            if aid == "a2":
                # Searches done, only Daily tasks failed!
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "daily_tasks_failed",
                    "pc_completed": pc,
                    "mobile_completed": mob,
                    "daily_success": False,
                }
            return {
                "completed": False,
                "stopped": False,
                "error": "driver_start_failed",
                "pc_completed": 0,
                "mobile_completed": 0,
                "daily_success": None,
            }

        api._run_current_account = run_current
        res = api.run_all_accounts(include_daily_tasks=True)
        self.assertEqual("stopped", res["status"])
        self.assertEqual("a1", res["failed_account_id"])
        # a2 had searches done + Daily failed -> completed + daily_task_failure_accounts
        self.assertIn("a2", res["completed_account_ids"])
        self.assertIn("a2", [d["id"] for d in res["daily_task_failure_accounts"]])
        # a3, a4 stayed in failed_accounts with what is missing
        fail_ids = {f["id"] for f in res["failed_accounts"]}
        self.assertEqual({"a3", "a4"}, fail_ids)
        self.assertNotIn("a1", fail_ids)

    # ---- FR3: No unguarded per-account read in ETA / planning ----
    def test_af3a_third_schedule_read_failing_does_not_end_batch(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
                {"id": "a3", "label": "Three", "first_setup_done": True},
            ],
            daily_enabled=False,
            visual_enabled=False,
        )
        reads = {"a2": 0}

        def sched(aid):
            if aid == "a2":
                reads["a2"] += 1
                if reads["a2"] >= 2:
                    raise OSError("locked on ETA read")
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
        self.assertIn("a1", res["completed_account_ids"])
        self.assertIn("a3", res["completed_account_ids"])

    # ---- FR4: Phase preparation inside _run_phase try ----
    def test_af4a_4b_phase_prep_exception_runs_mobile_and_keeps_advanced_counts(self):
        api = _make_batch_api()
        api._session_counts = {
            "pc": 0,
            "mobile": 0,
            "cards": 0,
            "earn": 0,
            "quests": 0,
        }
        api.driver_manager = mock.Mock()
        api.search_engine = mock.Mock()
        api.daily_set = mock.Mock()
        api._build_queries = mock.Mock(side_effect=OSError("locked meta"))
        phase = api._run_phase(
            mobile=False, count=5, do_daily_set=False, search_delay_range=(0, 0)
        )
        self.assertEqual("phase_failed", phase["error"])
        self.assertEqual(0, phase["completed"])

        # AF4b: Advanced Scheduling keeps finished counts from earlier batches
        calls = {"n": 0}

        def fake_phase(mobile, count, do_daily_set, search_delay_range):
            calls["n"] += 1
            if calls["n"] == 1:
                return {
                    "expected": count,
                    "completed": 2,
                    "daily_success": None,
                    "error": None,
                }
            raise OSError("boom on batch 2")

        api._run_phase = fake_phase
        with mock.patch("src.api.time.sleep"):
            out = api._run_advanced_schedule(4, 0, 1, 10, False, (0, 0))
        self.assertEqual(2, out["pc_completed"])

    # ---- FR5: Batch waits up to 60 s stopping every scheduled run & honoring Stop ----
    def test_af5a_5b_5c_batch_wait_loop_stops_second_scheduled_and_honors_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "active_run.json")
            coord = RunCoordinator(state_path=state_path)

            # AF5c: interactive run -> busy immediately
            inter = coord.acquire(RUN_ORIGIN_INTERACTIVE)
            api = _make_batch_api()
            api.run_coordinator = coord
            t0 = time.monotonic()
            res = api.run_all_accounts(include_daily_tasks=False)
            self.assertEqual("busy", res["status"])
            self.assertLess(time.monotonic() - t0, 1.0)
            inter.release()

            # AF5b: Stop while waiting for scheduled run -> stopped within 1 s
            sched1 = coord.acquire(RUN_ORIGIN_SCHEDULED)

            def trigger_stop():
                time.sleep(0.15)
                api._stop_event.set()

            threading.Thread(target=trigger_stop, daemon=True).start()
            t0 = time.monotonic()
            res = api.run_all_accounts(include_daily_tasks=False)
            self.assertEqual("stopped", res["status"])
            self.assertLess(time.monotonic() - t0, 1.5)
            sched1.release()

            # AF5a: scheduled 1 releases and scheduled 2 takes lock -> batch asks 2 to stop and wins
            sched_a = coord.acquire(RUN_ORIGIN_SCHEDULED)
            sched_b_holder = {"lease": None}

            def handoff():
                deadline = time.monotonic() + 4.0
                while time.monotonic() < deadline:
                    if sched_a.stop_requested():
                        sched_a.release()
                        sched_b_holder["lease"] = coord.acquire(RUN_ORIGIN_SCHEDULED)
                        break
                    time.sleep(0.02)
                b = sched_b_holder["lease"]
                if b is not None:
                    while time.monotonic() < deadline:
                        if b.stop_requested():
                            b.release()
                            return
                        time.sleep(0.02)

            t = threading.Thread(target=handoff, daemon=True)
            t.start()
            res = api.run_all_accounts(include_daily_tasks=False)
            t.join(timeout=2.0)
            self.assertEqual("completed", res["status"])

    # ---- FR6: Release retries delete; leftover own lock without lease is stale ----
    def test_af6a_6b_release_retries_and_own_orphan_lock_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "active_run.json")
            coord = RunCoordinator(state_path=state_path)
            lease = coord.acquire(RUN_ORIGIN_BATCH)
            attempts = {"n": 0}
            real_remove = os.remove

            def flaky_remove(path):
                if path == state_path and attempts["n"] < 2:
                    attempts["n"] += 1
                    raise PermissionError("held by reader")
                return real_remove(path)

            with mock.patch("src.run_coordinator.os.remove", side_effect=flaky_remove):
                lease.release()
            self.assertFalse(os.path.exists(state_path))

            # AF6b: leftover own PID lock with no live lease in this process
            with open(state_path, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "origin": RUN_ORIGIN_BATCH,
                        "pid": os.getpid(),
                        "process_start_time": coord._process_start_time(os.getpid()),
                        "session_id": "orphan-session",
                        "started_at": "2026-12-27T09:00:00",
                    },
                    f,
                )
            coord2 = RunCoordinator(state_path=state_path)
            new_lease = coord2.acquire(RUN_ORIGIN_BATCH)
            self.assertIsNotNone(new_lease)
            new_lease.release()

    # ---- FR7: Missing accounts.json with folders rebuilds; failed write raises ----
    def test_af7a_7b_missing_accounts_json_rebuilds_from_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            idx_path = os.path.join(tmp, "accounts.json")
            accs_dir = os.path.join(tmp, "accounts")
            os.makedirs(os.path.join(accs_dir, "acc_one"), exist_ok=True)
            os.makedirs(os.path.join(accs_dir, "acc_two"), exist_ok=True)
            with mock.patch(
                "src.accounts.manager.ACCOUNTS_INDEX_PATH", idx_path
            ), mock.patch("src.accounts.manager.ACCOUNTS_DIR", accs_dir):
                mgr = AccountManager(mock.Mock(), logger=lambda _m: None)
                items = mgr._read_index()
                self.assertEqual(2, len(items))
                self.assertEqual(["acc_one", "acc_two"], [x["id"] for x in items])

    # ---- FR8: One locked meta.json affects only its account ----
    def test_af8b_get_all_schedules_marks_locked_row_unreadable(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
            ]
        )

        class FakeMeta:
            def __init__(self, aid):
                self.aid = aid

            def get_schedule(self):
                if self.aid == "a2":
                    raise OSError("locked")
                return {"enabled": True}

            def get_dashboard_variant(self):
                return "auto"

            def get_search_profile(self):
                return "auto"

        with mock.patch("src.api.AccountMetaManager", FakeMeta):
            rows = api.get_all_schedules()
        self.assertEqual(2, len(rows))
        by_id = {r["id"]: r for r in rows}
        self.assertFalse(by_id["a1"].get("unreadable", False))
        self.assertTrue(by_id["a2"].get("unreadable", False))

    # ---- FR9: Unreadable account retried in batch; CLI never says First Setup ----
    def test_af9a_9c_unreadable_account_retried_and_cli_reports_true_reason(self):
        api = _make_batch_api(
            entries=[
                {
                    "id": "a1",
                    "label": "One",
                    "first_setup_done": False,
                    "unreadable": True,
                },
                {"id": "a2", "label": "Two", "first_setup_done": True},
            ],
            daily_enabled=False,
            visual_enabled=False,
        )
        api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
            "completed": True,
            "stopped": False,
            "error": None,
            "pc_completed": pc,
            "mobile_completed": mob,
            "daily_success": True,
        }
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertIn("a1", res["retried_account_ids"])
        self.assertIn("a2", res["completed_account_ids"])

        # AF9c: CLI never logs "First Setup not completed" for an unreadable account
        cli_logs = []
        with mock.patch.object(
            cli, "make_account_logger", return_value=cli_logs.append
        ):
            ran = cli._run_account(
                mock.MagicMock(),
                {
                    "id": "a1",
                    "label": "One",
                    "first_setup_done": False,
                    "unreadable": True,
                },
            )
        self.assertFalse(ran)
        joined = "\n".join(cli_logs)
        self.assertNotIn("First Setup not completed", joined)
        self.assertIn("unreadable", joined.lower())

    # ---- FR10: Daily retry recorded in real StatsManager with final outcome ----
    def test_af10a_10b_daily_retry_merges_into_real_stats_manager(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = StatsManager(os.path.join(tmp, "stats.json"))
            api = _make_batch_api(
                entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
                daily_enabled=True,
                visual_enabled=False,
            )
            api.stats = mgr

            def run_current(pc, mob, include_daily_tasks, **kw):
                api._session_counts = {
                    "pc": pc,
                    "mobile": mob,
                    "cards": 0,
                    "earn": 0,
                    "quests": 0,
                }
                if include_daily_tasks:
                    out = {
                        "completed": False,
                        "stopped": False,
                        "error": "daily_tasks_failed",
                        "pc_completed": pc,
                        "mobile_completed": mob,
                        "daily_success": False,
                    }
                    api._record_session_stats(outcome=out)
                    return out
                return {
                    "completed": True,
                    "stopped": False,
                    "error": None,
                    "pc_completed": pc,
                    "mobile_completed": mob,
                    "daily_success": None,
                }

            api._record_session_stats = lambda outcome=None: mgr.record_session(
                pc_searches=api._session_counts.get("pc", 0),
                mobile_searches=api._session_counts.get("mobile", 0),
                daily_cards=api._session_counts.get("cards", 0),
                earn_cards=api._session_counts.get("earn", 0),
                quest_tasks=api._session_counts.get("quests", 0),
                outcome=outcome,
                merge_key=getattr(api, "_current_batch_merge_key", None),
            )

            def run_daily(run_daily=True, run_visual=True):
                api._session_counts["cards"] += 3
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
            stats = mgr.get_stats()
            last = stats["recent_runs"][-1]
            self.assertEqual("completed", last["status"])
            self.assertEqual(3, last["daily_cards"])

    # ---- FR11: urllib3 HTTPError / ConnectionError are dead browser ----
    def test_af11a_max_retry_error_is_browser_dead(self):
        exc = urllib3.exceptions.MaxRetryError(
            None, "/session/x", ConnectionRefusedError("[WinError 10061] refused")
        )
        self.assertTrue(is_browser_dead(exc))
        self.assertFalse(is_browser_dead(TimeoutException("slow page")))

    # ---- FR13: already-done-today visual search is not a failure ----
    def test_af13_daily_off_visual_already_done_today_completes(self):
        api = _make_batch_api(
            entries=[{"id": "a1", "label": "One", "first_setup_done": True}]
        )
        api._driver = mock.Mock()
        api.driver_manager = mock.Mock()
        api.driver_manager.setup_driver.return_value = mock.Mock()
        api.daily_set = mock.Mock()
        api.daily_set.should_perform_visual_search.return_value = False
        api.global_settings.get_enable_daily_tasks = lambda: False
        api.global_settings.get_enable_visual_search = lambda: True
        api.global_settings.get_force_tasks = lambda: {
            "force_daily_tasks": False,
            "force_visual_search": False,
        }
        api.search_engine = mock.Mock()
        api._try_scrape_balance = mock.Mock()
        out = api._run_daily_only()
        self.assertTrue(out["completed"])
        self.assertIsNone(out["error"])

    # ---- FR23: redact before slice, non-dict settings backup, reset last_search_url, empty Message: ----
    def test_af23a_redact_before_slicing(self):
        logs = []
        resp = mock.Mock()
        resp.status_code = 500
        secret = "sk-super-secret-value-12345"
        resp.text = ("x" * 195) + secret + " tail"
        _log_http_error(logs.append, "openai", resp, api_key=secret)
        self.assertTrue(logs)
        self.assertNotIn("sk-su", logs[0])

    def test_af23b_non_dict_settings_creates_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "settings.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("[1, 2, 3]")
            mgr = GlobalSettingsManager()
            mgr.path = path
            mgr.get_settings()
            self.assertTrue(os.path.exists(path + ".backup"))

    def test_af23c_last_search_url_reset_on_perform_visual_search(self):
        engine = SearchEngine()
        engine.last_search_url = "https://www.bing.com/images"
        stop = threading.Event()
        stop.set()
        engine.perform_visual_search(mock.Mock(), "x.jpg", stop_event=stop)
        self.assertIsNone(engine.last_search_url)

    def test_af23e_empty_webdriver_message_returns_class_name(self):
        exc = WebDriverException("", stacktrace=["frame1", "frame2"])
        self.assertEqual("WebDriverException", short_error(exc))

    def test_fr27_detect_variant_reraises_dead_browser(self):
        ds = DailySet(os.path.join(tempfile.gettempdir(), "fr27_status.json"))
        driver = mock.Mock()
        driver.get.side_effect = WebDriverException("invalid session id")
        with self.assertRaises(WebDriverException):
            ds._detect_variant(driver)

    # ---- Additional Fix round 1 coverage (AF7b, AF8a, AF8c, AF9b, AF10b, AF10c, AF12, AF23d) ----
    def test_af7b_failed_rebuild_write_raises_for_mutating_caller(self):
        with tempfile.TemporaryDirectory() as tmp:
            acc_root = os.path.join(tmp, "accounts")
            os.makedirs(os.path.join(acc_root, "accA"), exist_ok=True)
            idx = os.path.join(tmp, "accounts.json")
            gs = GlobalSettingsManager()
            gs.path = os.path.join(tmp, "settings.json")
            from src.accounts import manager as manager_module

            with mock.patch.object(manager_module, "APP_DIR", tmp), mock.patch.object(
                manager_module, "ACCOUNTS_DIR", acc_root
            ), mock.patch.object(
                manager_module, "ACCOUNTS_INDEX_PATH", idx
            ), mock.patch.object(
                manager_module, "write_json", side_effect=PermissionError("ro")
            ):
                mgr = AccountManager(gs)
                with self.assertRaises(OSError):
                    mgr.create("New")

    def test_af8a_api_starts_when_selected_account_meta_locked(self):
        with tempfile.TemporaryDirectory() as home:
            app_dir = _seed_app_dir(home, ["acc1", "acc2"], current_id="acc1")
            meta1 = os.path.join(app_dir, "accounts", "acc1", "meta.json")
            real_open = open

            def lock_meta1(path, mode="r", *args, **kwargs):
                if os.path.abspath(str(path)) == os.path.abspath(meta1) and "r" in str(
                    mode
                ):
                    raise PermissionError("locked meta1")
                return real_open(path, mode, *args, **kwargs)

            with mock.patch(
                "src.accounts.meta.account_meta_path"
            ) as m_path, mock.patch(
                "src.accounts.manager.account_meta_path"
            ) as m2_path, mock.patch(
                "src.accounts.settings.APP_DIR", app_dir
            ), mock.patch(
                "src.accounts.manager.APP_DIR", app_dir
            ), mock.patch(
                "src.accounts.manager.ACCOUNTS_DIR", os.path.join(app_dir, "accounts")
            ), mock.patch(
                "src.accounts.manager.ACCOUNTS_INDEX_PATH",
                os.path.join(app_dir, "accounts.json"),
            ), mock.patch(
                "src.api.APP_DIR", app_dir
            ):
                m_path.side_effect = lambda aid: os.path.join(
                    app_dir, "accounts", aid, "meta.json"
                )
                m2_path.side_effect = lambda aid: os.path.join(
                    app_dir, "accounts", aid, "meta.json"
                )
                with mock.patch("builtins.open", side_effect=lock_meta1), mock.patch(
                    "time.sleep"
                ):
                    api = AutoRewarderAPI()
            self.assertIsNotNone(api)

    def test_af8c_locked_peer_meta_does_not_fail_healthy_run(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
            ]
        )
        api._active_account_id = "a1"

        class _PeerLockedMeta:
            def __init__(self, aid):
                self.aid = aid

            def get_search_profile(self):
                if self.aid == "a2":
                    raise PermissionError("peer locked")
                return "random"

        with mock.patch("src.api.AccountMetaManager", _PeerLockedMeta):
            profile = api._resolve_search_profile()
        self.assertIsNone(profile)

    def test_af10b_10c_retry_daily_fails_sets_failed_and_no_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = StatsManager(os.path.join(tmp, "stats.json"))
            api = _make_batch_api(
                entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
                daily_enabled=True,
                visual_enabled=False,
            )
            api.stats = mgr
            api._session_counts = {
                "pc": 99,
                "mobile": 88,
                "cards": 77,
                "earn": 66,
                "quests": 55,
            }

            def run_current(pc, mob, include_daily_tasks, **kw):
                api._session_counts = {
                    "pc": pc,
                    "mobile": mob,
                    "cards": 0,
                    "earn": 0,
                    "quests": 0,
                }
                out = {
                    "completed": False,
                    "stopped": False,
                    "error": "daily_tasks_failed",
                    "pc_completed": pc,
                    "mobile_completed": mob,
                    "daily_success": False,
                }
                api._record_session_stats(outcome=out)
                return out

            api._record_session_stats = lambda outcome=None: mgr.record_session(
                pc_searches=api._session_counts.get("pc", 0),
                mobile_searches=api._session_counts.get("mobile", 0),
                daily_cards=api._session_counts.get("cards", 0),
                earn_cards=api._session_counts.get("earn", 0),
                quest_tasks=api._session_counts.get("quests", 0),
                outcome=outcome,
                merge_key=getattr(api, "_current_batch_merge_key", None),
            )
            api._run_current_account = run_current
            api._run_daily_only = lambda **_kw: {
                "completed": False,
                "stopped": False,
                "error": "daily_tasks_failed",
                "daily_success": False,
            }
            api.run_all_accounts(include_daily_tasks=True)
            last = mgr.get_stats()["recent_runs"][-1]
            self.assertEqual("failed", last["status"])
            self.assertEqual(0, last["daily_cards"])
            self.assertEqual(10, last["pc_searches"])

    def test_af12_waiting_run_logs_only_start_and_end_across_20_polls(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "active_run.json")
            coord = RunCoordinator(state_path=state_path)
            api = mock.MagicMock()
            api.run_coordinator = coord
            api._active_account_id = None
            logs = []
            polls = {"n": 0}

            def fake_active():
                polls["n"] += 1
                if polls["n"] <= 20:
                    return {
                        "origin": "batch",
                        "session_id": "other",
                        "pid": os.getpid(),
                    }
                return None

            coord.active_run = fake_active

            class _Meta:
                def __init__(self, _aid):
                    pass

                def get_schedule(self):
                    return {
                        "enabled": True,
                        "queries_pc": 2,
                        "queries_mobile": 1,
                        "last_triggered_date": None,
                    }

            with mock.patch.object(cli, "AccountMetaManager", _Meta), mock.patch.object(
                cli,
                "_run_once",
                return_value={"completed": True, "stopped": False, "error": None},
            ), mock.patch.object(
                cli, "make_account_logger", return_value=logs.append
            ), mock.patch.object(
                cli, "_WAIT_POLL_SECONDS", 0.001
            ):
                ran = cli._run_account(
                    api, {"id": "a1", "label": "One", "first_setup_done": True}
                )
            self.assertTrue(ran)
            wait_lines = [ln for ln in logs if "wait" in ln.lower()]
            self.assertEqual(2, len(wait_lines), f"Expected 2 wait lines, got: {logs}")

    def test_af23d_api_and_cli_pass_logger_to_driver_manager(self):
        with tempfile.TemporaryDirectory() as home:
            app_dir = _seed_app_dir(home, ["acc1"], current_id="acc1")
            with mock.patch("src.accounts.settings.APP_DIR", app_dir), mock.patch(
                "src.accounts.manager.APP_DIR", app_dir
            ), mock.patch(
                "src.accounts.manager.ACCOUNTS_DIR", os.path.join(app_dir, "accounts")
            ), mock.patch(
                "src.accounts.manager.ACCOUNTS_INDEX_PATH",
                os.path.join(app_dir, "accounts.json"),
            ), mock.patch(
                "src.api.APP_DIR", app_dir
            ), mock.patch(
                "src.accounts.meta.account_meta_path",
                side_effect=lambda aid: os.path.join(
                    app_dir, "accounts", aid, "meta.json"
                ),
            ), mock.patch(
                "src.accounts.manager.account_meta_path",
                side_effect=lambda aid: os.path.join(
                    app_dir, "accounts", aid, "meta.json"
                ),
            ):
                api = AutoRewarderAPI()
                self.assertEqual(api.driver_manager.logger, api.log)

                custom_logs = []

                class _Meta:
                    def __init__(self, _aid):
                        pass

                    def get_schedule(self):
                        return {
                            "enabled": True,
                            "queries_pc": 2,
                            "queries_mobile": 1,
                            "last_triggered_date": None,
                        }

                with mock.patch.object(
                    cli, "AccountMetaManager", _Meta
                ), mock.patch.object(
                    cli,
                    "_run_once",
                    return_value={"completed": True, "stopped": False, "error": None},
                ), mock.patch.object(
                    cli, "make_account_logger", return_value=custom_logs.append
                ):
                    cli._run_account(
                        api, {"id": "acc1", "label": "One", "first_setup_done": True}
                    )
                self.assertEqual(api.driver_manager.logger, custom_logs.append)

    def test_af9b_cli_main_guards_account_lookup(self):
        logs = []
        fake_api = mock.MagicMock()
        fake_api.account_manager.list.return_value = [
            {"id": "acc1", "label": "One", "first_setup_done": True}
        ]
        with mock.patch("sys.argv", ["cli", "--account", "acc1"]), mock.patch.object(
            cli, "_create_headless_api", return_value=fake_api
        ), mock.patch.object(
            cli, "_run_account", side_effect=PermissionError("locked index")
        ), mock.patch.object(
            cli, "console_log", side_effect=logs.append
        ):
            cli.main()
        self.assertTrue(any("unexpected error" in ln.lower() for ln in logs), logs)
