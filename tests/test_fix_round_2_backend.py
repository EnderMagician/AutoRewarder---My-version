"""Fix round 2 TDD tests (backend): GR1-GR5, GR8-GR16, GR19."""

import json
import os
import tempfile
import unittest
from datetime import date
from unittest import mock

import urllib3.exceptions

from src.api import AutoRewarderAPI
from src.search.engine import SearchEngine
from src.stats.manager import StatsManager
from tests.test_batch_resilience import _make_batch_api


def _seed_app(home, accounts):
    app_dir = os.path.join(home, "AppData", "Local", "AutoRewarder")
    if os.name != "nt":
        app_dir = os.path.join(home, ".local", "share", "AutoRewarder")
    os.makedirs(app_dir, exist_ok=True)
    with open(os.path.join(app_dir, "settings.json"), "w", encoding="utf-8") as f:
        json.dump(
            {"current_account_id": accounts[0]["id"], "hide_browser": True},
            f,
        )
    idx = []
    for acc in accounts:
        aid = acc["id"]
        idx.append(
            {"id": aid, "label": acc["label"], "created_at": "2026-01-01T00:00:00"}
        )
        adir = os.path.join(app_dir, "accounts", aid)
        os.makedirs(os.path.join(adir, "EdgeProfile"), exist_ok=True)
        meta = {
            "first_setup_done": acc.get("first_setup_done", True),
            "dashboard_variant": acc.get("dashboard_variant", "auto"),
            "search_profile": acc.get("search_profile", "auto"),
            "schedule": acc.get(
                "schedule",
                {
                    "enabled": True,
                    "advancedScheduling": False,
                    "runDuration": 3,
                    "queriesPerHour": 10,
                    "queries_pc": 30,
                    "queries_mobile": 20,
                    "run_time": "09:00",
                    "last_triggered_date": None,
                },
            ),
        }
        with open(os.path.join(adir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f)
    with open(os.path.join(app_dir, "accounts.json"), "w", encoding="utf-8") as f:
        json.dump(idx, f)
    return app_dir


class FixRound2BackendTests(unittest.TestCase):
    def test_ag1b_locked_meta_in_get_all_schedules_keeps_real_schedule_intact(self):
        orig_sched = {
            "enabled": True,
            "advancedScheduling": True,
            "runDuration": 8,
            "queriesPerHour": 15,
            "queries_pc": 90,
            "queries_mobile": 60,
            "run_time": "21:15",
            "last_triggered_date": None,
        }
        with tempfile.TemporaryDirectory() as home:
            app_dir = _seed_app(
                home,
                [
                    {
                        "id": "a1",
                        "label": "Locked",
                        "schedule": orig_sched,
                        "dashboard_variant": "new",
                        "search_profile": "sci-fi",
                    },
                    {"id": "a2", "label": "Healthy"},
                ],
            )
            meta1 = os.path.join(app_dir, "accounts", "a1", "meta.json")
            real_open = open

            def lock_meta1(path, mode="r", *args, **kwargs):
                if os.path.abspath(str(path)) == os.path.abspath(meta1) and "r" in str(
                    mode
                ):
                    raise PermissionError("locked meta1")
                return real_open(path, mode, *args, **kwargs)

            def _meta_path(aid):
                return os.path.join(app_dir, "accounts", aid, "meta.json")

            with mock.patch("src.accounts.settings.APP_DIR", app_dir), mock.patch(
                "src.accounts.settings.GLOBAL_SETTINGS_PATH",
                os.path.join(app_dir, "settings.json"),
            ), mock.patch("src.accounts.manager.APP_DIR", app_dir), mock.patch(
                "src.accounts.manager.ACCOUNTS_DIR", os.path.join(app_dir, "accounts")
            ), mock.patch(
                "src.accounts.manager.ACCOUNTS_INDEX_PATH",
                os.path.join(app_dir, "accounts.json"),
            ), mock.patch(
                "src.api.APP_DIR", app_dir
            ), mock.patch(
                "src.accounts.meta.account_meta_path", side_effect=_meta_path
            ), mock.patch(
                "src.accounts.manager.account_meta_path", side_effect=_meta_path
            ), mock.patch(
                "time.sleep"
            ):
                api = AutoRewarderAPI()
                with mock.patch("builtins.open", side_effect=lock_meta1):
                    rows = api.get_all_schedules()
                by_id = {r["id"]: r for r in rows}
                self.assertTrue(by_id["a1"]["unreadable"])
                self.assertFalse(by_id["a2"]["unreadable"])
                self.assertIsNone(by_id["a1"]["schedule"])
                # File unlocked; confirm original schedule is completely intact.
                with open(meta1, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                self.assertEqual(orig_sched, saved["schedule"])

    # ---- GR2: Retried searches recorded ONCE using REAL _run_current_account + REAL StatsManager ----
    def test_ag2a_2b_real_run_current_account_retry_records_exact_count_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = StatsManager(os.path.join(tmp, "stats.json"))
            api = _make_batch_api(
                entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
                schedules={
                    "a1": {
                        "enabled": True,
                        "advancedScheduling": False,
                        "queries_pc": 4,
                        "queries_mobile": 0,
                        "last_triggered_date": None,
                    }
                },
                daily_enabled=False,
                visual_enabled=False,
            )
            api.stats = mgr
            api.daily_set = None
            api.global_settings.get_daily_first = lambda: False
            api.global_settings.get_behavior_options = lambda: {
                "random_search_pauses": False,
                "show_cursor": False,
            }
            api._record_session_stats = AutoRewarderAPI._record_session_stats.__get__(
                api, AutoRewarderAPI
            )
            api._run_current_account = AutoRewarderAPI._run_current_account.__get__(
                api, AutoRewarderAPI
            )
            phase_calls = []

            def fake_run_phase(mobile, count, do_daily_set, search_delay_range):
                phase_calls.append(count)
                # First attempt does 3 of 4, retry does remaining 1 of 1.
                done = 3 if len(phase_calls) == 1 else count
                api._session_counts["pc"] += done
                return {
                    "expected": count,
                    "completed": done,
                    "daily_success": None,
                    "error": None if done == count else "pc_search_incomplete",
                }

            api._run_phase = fake_run_phase
            res = api.run_all_accounts(include_daily_tasks=False)
            self.assertEqual("completed", res["status"])
            self.assertEqual([4, 1], phase_calls)
            stats = mgr.get_stats()
            self.assertEqual(4, stats["lifetime"]["pc_searches"])
            self.assertEqual(1, stats["lifetime"]["runs"])
            self.assertEqual(4, stats["recent_runs"][-1]["pc_searches"])

    def test_ag2b_plan_failed_first_records_once_on_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = StatsManager(os.path.join(tmp, "stats.json"))
            sched_calls = {"n": 0}
            api = _make_batch_api(
                entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
                daily_enabled=False,
                visual_enabled=False,
            )
            api.stats = mgr
            api.account_manager.get = lambda aid: {
                "id": "a1",
                "label": "One",
                "first_setup_done": True,
                "unreadable": False,
            }

            def flaky_sched(aid):
                sched_calls["n"] += 1
                if sched_calls["n"] == 1:
                    raise OSError("temporary lock")
                return {
                    "enabled": True,
                    "advancedScheduling": False,
                    "queries_pc": 4,
                    "queries_mobile": 0,
                    "last_triggered_date": None,
                }

            api._get_account_schedule = flaky_sched
            api._record_session_stats = AutoRewarderAPI._record_session_stats.__get__(
                api, AutoRewarderAPI
            )
            api._run_current_account = AutoRewarderAPI._run_current_account.__get__(
                api, AutoRewarderAPI
            )

            def fake_run_phase(mobile, count, do_daily_set, search_delay_range):
                api._session_counts["pc"] += count
                return {
                    "expected": count,
                    "completed": count,
                    "daily_success": None,
                    "error": None,
                }

            api._run_phase = fake_run_phase
            res = api.run_all_accounts(include_daily_tasks=False)
            self.assertEqual("completed", res["status"])
            stats = mgr.get_stats()
            self.assertEqual(4, stats["lifetime"]["pc_searches"])
            self.assertEqual(1, stats["lifetime"]["runs"])

    # ---- GR3: Failed initial read, already done today -> skipped, 0 searches ----
    def test_ag3_plan_failed_recovered_already_done_today_is_skipped(self):
        today = date.today().isoformat()
        api = _make_batch_api(
            entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
            daily_enabled=False,
            visual_enabled=False,
        )
        api.account_manager.get = lambda aid: {
            "id": "a1",
            "label": "One",
            "first_setup_done": True,
            "unreadable": False,
        }
        calls = {"sched": 0, "run": 0}

        def flaky_sched(aid):
            calls["sched"] += 1
            if calls["sched"] == 1:
                raise OSError("locked")
            return {
                "enabled": True,
                "advancedScheduling": False,
                "queries_pc": 4,
                "queries_mobile": 2,
                "last_triggered_date": today,
            }

        api._get_account_schedule = flaky_sched
        api._is_account_completed_today = lambda aid: calls["sched"] >= 2

        def fail_if_run(*_a, **_kw):
            calls["run"] += 1
            raise AssertionError("Already-done account must NOT be searched")

        api._run_current_account = fail_if_run
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", res["status"])
        self.assertEqual(0, calls["run"])
        self.assertIn("a1", res["skipped_account_ids"])
        self.assertEqual([], res["failed_accounts"])

    # ---- GR4: Stop in first pass still reports accounts that failed planning ----
    def test_ag4_stop_in_first_pass_keeps_plan_failed_accounts(self):
        api = _make_batch_api(
            entries=[
                {
                    "id": "bad",
                    "label": "Unreadable",
                    "first_setup_done": False,
                    "unreadable": True,
                },
                {"id": "a1", "label": "One", "first_setup_done": True},
            ],
            daily_enabled=False,
            visual_enabled=False,
        )

        def stop_during_a1(pc, mob, include_daily_tasks, **kw):
            api._stop_event.set()
            return {
                "completed": False,
                "stopped": True,
                "error": None,
                "pc_completed": 1,
                "mobile_completed": 0,
                "daily_success": None,
            }

        api._run_current_account = stop_during_a1
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("stopped", res["status"])
        self.assertEqual("a1", res["failed_account_id"])
        self.assertEqual(["bad"], [f["id"] for f in res["failed_accounts"]])

    # ---- GR5: REAL perform_searches stops immediately on MaxRetryError / ConnectionError ----
    def test_ag5_perform_searches_stops_on_max_retry_and_connection_error(self):
        for label, exc in (
            (
                "MaxRetryError",
                urllib3.exceptions.MaxRetryError(
                    None, "/session/x", ConnectionRefusedError("refused")
                ),
            ),
            ("ConnectionError", ConnectionResetError("connection reset")),
        ):
            with self.subTest(exc=label):
                engine = SearchEngine()
                driver = mock.Mock()
                driver.get.side_effect = exc
                driver.current_url = "https://www.bing.com/"
                done = engine.perform_searches(
                    driver,
                    [f"query {i}" for i in range(10)],
                    mobile=False,
                    search_delay_range=(0, 0),
                )
                self.assertEqual(0, done)
                self.assertEqual(1, driver.get.call_count)
                self.assertEqual("browser_crashed", engine.last_search_error)

    # ---- GR5b: Real _run_phase restarts browser after MaxRetryError ----
    def test_ag5b_real_run_phase_restarts_after_max_retry_error(self):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api._stop_event = __import__("threading").Event()
        api._session_counts = {"pc": 0, "mobile": 0, "cards": 0, "earn": 0, "quests": 0}
        api._active_progress = None
        api._batch_eta = None
        api._last_scraped_balance = None
        logs = []
        api.log = logs.append
        api._build_queries = lambda count, mobile=False: [f"q{i}" for i in range(count)]
        api._on_search_done = lambda _ok: None
        api._try_scrape_balance = lambda: None
        api._close_driver = lambda: None
        api.history = None
        api.daily_set = mock.Mock()
        api.daily_set.should_perform_daily_set.return_value = True
        api.get_daily_first = lambda: False
        api.global_settings = mock.Mock()
        api.global_settings.get_enable_daily_tasks.return_value = True
        api.global_settings.get_enable_visual_search.return_value = False
        api.global_settings.get_daily_first.return_value = False
        api.global_settings.get_force_tasks.return_value = {
            "force_daily_tasks": False,
            "force_visual_search": False,
        }
        api.global_settings.get_behavior_options.return_value = {
            "random_search_pauses": False,
            "show_cursor": False,
        }
        api.driver_manager = mock.Mock()
        api.driver_manager.setup_driver.return_value = mock.Mock()
        restarted = {"n": 0}

        def fake_restart(mobile=False):
            restarted["n"] += 1
            return True

        api._ensure_driver_alive = fake_restart
        api._attempt_daily_set = lambda mobile=False: True
        api._run_visual_search_if_needed = lambda: None
        api._maybe_reapply_page_load_timeout = lambda: None
        api._record_search_result = lambda *_a, **_kw: None
        engine = SearchEngine()
        engine._log = lambda _m: None
        engine._add_to_history = lambda *_a: None
        api.search_engine = engine
        driver = api.driver_manager.setup_driver.return_value
        driver.get.side_effect = urllib3.exceptions.MaxRetryError(
            None, "/session/x", ConnectionRefusedError("gone")
        )
        api._sleep_with_stop = lambda _s: False
        out = api._run_phase(False, 5, True, (0, 0))
        self.assertEqual(0, out["completed"], f"{out} logs={logs}")
        self.assertEqual(
            "browser_crashed",
            getattr(engine, "last_search_error", None),
            f"logs={logs}",
        )
        # One try per browser: the first and two new ones.
        self.assertEqual(3, driver.get.call_count)
        self.assertGreaterEqual(restarted["n"], 1)

    # ---- GR8: Missing undo-checked backend tests ----
    def test_gr8_stop_in_retry_pause_sorts_rest_fr2(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
            ],
            pacing={
                "enabled": True,
                "shuffle_accounts": False,
                "randomize_phase_order": False,
                "account_gap_min": 1,
                "account_gap_max": 1,
                "phase_gap_min": 0,
                "phase_gap_max": 0,
                "count_variance": 0,
            },
            daily_enabled=False,
            visual_enabled=False,
        )

        def short_run(pc, mob, include_daily_tasks, **kw):
            return {
                "completed": False,
                "stopped": False,
                "error": "pc_search_incomplete",
                "pc_completed": 1,
                "mobile_completed": mob,
                "daily_success": None,
            }

        sleeps = {"n": 0}

        def stop_on_retry_pause(seconds):
            sleeps["n"] += 1
            # First pause is between a1 and a2 in main pass; second pause is before retry of a1.
            if sleeps["n"] >= 2:
                api._stop_event.set()
                return True
            return False

        api._run_current_account = short_run
        api._sleep_with_stop = stop_on_retry_pause
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("stopped", res["status"])
        self.assertEqual({"a1", "a2"}, {f["id"] for f in res["failed_accounts"]})

    def test_gr8_unreadable_lock_waits_not_busy_fr5(self):
        from src.run_coordinator import RunCoordinator

        with tempfile.TemporaryDirectory() as tmp:
            coord = RunCoordinator(state_path=os.path.join(tmp, "active_run.json"))
            api = _make_batch_api(
                entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
                daily_enabled=False,
                visual_enabled=False,
            )
            api.run_coordinator = coord
            polls = {"n": 0}

            def fake_active():
                polls["n"] += 1
                if polls["n"] == 1:
                    return {"origin": "unknown", "unreadable": True}
                return None

            coord.active_run = fake_active
            api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": None,
            }
            res = api.run_all_accounts(include_daily_tasks=False)
            self.assertEqual("completed", res["status"])
            self.assertGreaterEqual(polls["n"], 2)

    def test_gr8_app_start_missing_accounts_json_rebuilds_not_empty_fr7(self):
        with tempfile.TemporaryDirectory() as home:
            app_dir = _seed_app(home, [{"id": "acc1", "label": "One"}])
            idx_path = os.path.join(app_dir, "accounts.json")
            os.remove(idx_path)

            def _meta_path(aid):
                return os.path.join(app_dir, "accounts", aid, "meta.json")

            with mock.patch("src.accounts.settings.APP_DIR", app_dir), mock.patch(
                "src.accounts.settings.GLOBAL_SETTINGS_PATH",
                os.path.join(app_dir, "settings.json"),
            ), mock.patch("src.accounts.manager.APP_DIR", app_dir), mock.patch(
                "src.accounts.manager.ACCOUNTS_DIR", os.path.join(app_dir, "accounts")
            ), mock.patch(
                "src.accounts.manager.ACCOUNTS_INDEX_PATH", idx_path
            ), mock.patch(
                "src.api.APP_DIR", app_dir
            ), mock.patch(
                "src.accounts.meta.account_meta_path", side_effect=_meta_path
            ), mock.patch(
                "src.accounts.manager.account_meta_path", side_effect=_meta_path
            ):
                api = AutoRewarderAPI()
                listed = api.account_manager.list()
            self.assertEqual(["acc1"], [a["id"] for a in listed])
            self.assertTrue(os.path.exists(idx_path))
            with open(idx_path, "r", encoding="utf-8") as f:
                self.assertEqual(["acc1"], [a["id"] for a in json.load(f)])

    def test_gr8_app_start_selected_account_locked_fr8(self):
        with tempfile.TemporaryDirectory() as home:
            app_dir = _seed_app(home, [{"id": "acc1", "label": "LockedSelected"}])
            meta1 = os.path.join(app_dir, "accounts", "acc1", "meta.json")
            real_open = open

            def lock_meta1(path, mode="r", *args, **kwargs):
                if os.path.abspath(str(path)) == os.path.abspath(meta1) and "r" in str(
                    mode
                ):
                    raise PermissionError("locked")
                return real_open(path, mode, *args, **kwargs)

            def _meta_path(aid):
                return os.path.join(app_dir, "accounts", aid, "meta.json")

            with mock.patch("src.accounts.settings.APP_DIR", app_dir), mock.patch(
                "src.accounts.settings.GLOBAL_SETTINGS_PATH",
                os.path.join(app_dir, "settings.json"),
            ), mock.patch("src.accounts.manager.APP_DIR", app_dir), mock.patch(
                "src.accounts.manager.ACCOUNTS_DIR", os.path.join(app_dir, "accounts")
            ), mock.patch(
                "src.accounts.manager.ACCOUNTS_INDEX_PATH",
                os.path.join(app_dir, "accounts.json"),
            ), mock.patch(
                "src.api.APP_DIR", app_dir
            ), mock.patch(
                "src.accounts.meta.account_meta_path", side_effect=_meta_path
            ), mock.patch(
                "src.accounts.manager.account_meta_path", side_effect=_meta_path
            ), mock.patch(
                "time.sleep"
            ), mock.patch(
                "builtins.open", side_effect=lock_meta1
            ):
                api = AutoRewarderAPI()
                self.assertEqual("acc1", api.account_manager.current_id())
                self.assertEqual("auto", api.daily_set.dashboard_variant)

    def test_gr8_peer_locked_with_auto_search_profile_fr8(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "PeerLocked", "first_setup_done": True},
            ]
        )
        api._active_account_id = "a1"
        saved_profiles = {}

        class _PeerLockedAutoMeta:
            def __init__(self, aid):
                self.aid = aid

            def get_search_profile(self):
                if self.aid == "a2":
                    raise PermissionError("peer locked")
                return "auto"

            def set_search_profile(self, pid):
                saved_profiles[self.aid] = pid

        with mock.patch("src.api.AccountMetaManager", _PeerLockedAutoMeta):
            profile = api._resolve_search_profile()
        self.assertIsNotNone(profile)
        self.assertIn("a1", saved_profiles)

    def test_gr8_backend_account_x_of_y_and_retry_positions_fr15(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
                {"id": "a3", "label": "Three", "first_setup_done": True},
            ],
            daily_enabled=False,
            visual_enabled=False,
        )
        events = []
        api._notify_batch_ui = lambda state, account=None, completed=0, total=0, skipped=0, wait_seconds=0: events.append(
            (state, account, completed, total)
        )
        seen = set()

        def run_current(pc, mob, include_daily_tasks, **kw):
            aid = api.account_manager.current_id()
            if aid in ("a1", "a2") and aid not in seen:
                seen.add(aid)
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "pc_search_incomplete",
                    "pc_completed": 1,
                    "mobile_completed": mob,
                    "daily_success": None,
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
        main_running = [
            e for e in events if e[0] == "running" and e[1] in ("One", "Two", "Three")
        ]
        self.assertEqual(
            [
                ("running", "One", 0, 3),
                ("running", "Two", 1, 3),
                ("running", "Three", 2, 3),
            ],
            main_running,
        )
        retry_running = [
            e
            for e in events
            if e[0] == "running" and e[1] and e[1].startswith("Retrying ")
        ]
        self.assertEqual(
            [("running", "Retrying One", 0, 2), ("running", "Retrying Two", 1, 2)],
            retry_running,
        )

    # ---- GR9: marker not saved + Stop -> failed with marker_not_saved ----
    def test_ag9_marker_not_saved_plus_stop_never_marked_completed(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
            ],
            daily_enabled=True,
            visual_enabled=False,
        )
        api._mark_account_completed_today = mock.Mock(
            side_effect=OSError("disk locked")
        )

        def run_accounts(pc, mob, include_daily_tasks, **kw):
            aid = api.account_manager.current_id()
            if aid == "a2":
                # Stop during a2 after a1 finished searches with failed Daily + failed marker.
                api._stop_event.set()
            return {
                "completed": False,
                "stopped": False,
                "error": "daily_tasks_failed",
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": False,
            }

        api._run_current_account = run_accounts
        res = api.run_all_accounts(include_daily_tasks=True)
        self.assertEqual("stopped", res["status"])
        self.assertNotIn("a1", res["completed_account_ids"])
        self.assertEqual("a2", res["failed_account_id"])
        self.assertEqual("marker_not_saved", res["failed_accounts"][0]["error"])

    # ---- GR10: One failed read in release() still removes lock within 2 s ----
    def test_ag10_release_retries_transient_read_failure(self):
        from src.run_coordinator import RUN_ORIGIN_BATCH, RunCoordinator

        with tempfile.TemporaryDirectory() as tmp:
            state_path = os.path.join(tmp, "active_run.json")
            coord = RunCoordinator(state_path=state_path)
            lease = coord.acquire(RUN_ORIGIN_BATCH)
            self.assertIsNotNone(lease)
            real_read_json = coord._read_json
            calls = {"n": 0}

            def flaky_read(path):
                calls["n"] += 1
                if calls["n"] == 1:
                    return None
                return real_read_json(path)

            with mock.patch.object(coord, "_read_json", side_effect=flaky_read):
                lease.release()
            self.assertFalse(os.path.exists(state_path))
            self.assertGreaterEqual(calls["n"], 2)

    # ---- GR11: Error asking scheduled run to stop logged; same run re-asked ----
    def test_ag11_stop_request_error_logged_and_same_run_reasked(self):
        from src.run_coordinator import RunCoordinator

        with tempfile.TemporaryDirectory() as tmp:
            coord = RunCoordinator(state_path=os.path.join(tmp, "active_run.json"))
            api = _make_batch_api(
                entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
                daily_enabled=False,
                visual_enabled=False,
            )
            api.run_coordinator = coord
            req_calls = {"n": 0}
            t = {"now": 0.0}

            def fake_active():
                if req_calls["n"] >= 2:
                    return None
                return {"origin": "scheduled", "session_id": "same-sid", "pid": 12345}

            def fake_req():
                req_calls["n"] += 1
                if req_calls["n"] == 1:
                    raise PermissionError("stop file locked")
                return True

            coord.active_run = fake_active
            coord.request_stop_for_scheduled = fake_req
            coord.wait_for_release = lambda timeout, interval=0.05, stop_event=None: (
                t.__setitem__("now", t["now"] + 4.0) or True
            )
            api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": None,
            }
            with mock.patch("src.api.time.monotonic", side_effect=lambda: t["now"]):
                res = api.run_all_accounts(include_daily_tasks=False)
            self.assertEqual("completed", res["status"])
            self.assertGreaterEqual(req_calls["n"], 2)
            self.assertTrue(any("stop" in ln.lower() for ln in api.logs), api.logs)

    # ---- GR12: create() with missing or damaged index lists new account ONCE ----
    def test_ag12_create_with_missing_or_damaged_index_no_duplicate(self):
        from src.accounts import manager as manager_module
        from src.accounts.settings import GlobalSettingsManager

        for case in ("missing", "damaged"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                acc_root = os.path.join(tmp, "accounts")
                os.makedirs(acc_root, exist_ok=True)
                idx = os.path.join(tmp, "accounts.json")
                if case == "damaged":
                    with open(idx, "w", encoding="utf-8") as f:
                        f.write("{broken")
                gs = GlobalSettingsManager()
                gs.path = os.path.join(tmp, "settings.json")
                with mock.patch.object(
                    manager_module, "APP_DIR", tmp
                ), mock.patch.object(
                    manager_module, "ACCOUNTS_DIR", acc_root
                ), mock.patch.object(
                    manager_module, "ACCOUNTS_INDEX_PATH", idx
                ), mock.patch.object(
                    manager_module,
                    "account_dir",
                    lambda aid, root=acc_root: os.path.join(root, aid),
                ), mock.patch.object(
                    manager_module,
                    "account_meta_path",
                    lambda aid, root=acc_root: os.path.join(root, aid, "meta.json"),
                ):
                    mgr = manager_module.AccountManager(gs)
                    created = mgr.create("New")
                    listed = mgr.list()
                self.assertEqual(
                    [created["id"]],
                    [a["id"] for a in listed],
                    f"Duplicate entry in {case} case: {listed}",
                )

    # ---- GR13: Locked accounts.json retried in CLI and Run all ----
    def test_ag13_locked_accounts_json_retried_and_logged(self):
        import AutoRewarder_CLI as cli

        api = _make_batch_api(
            entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
            daily_enabled=False,
            visual_enabled=False,
        )
        list_calls = {"n": 0}
        orig_list = api.account_manager.list

        def flaky_list():
            list_calls["n"] += 1
            if list_calls["n"] == 1:
                raise PermissionError("locked accounts.json")
            return orig_list()

        api.account_manager.list = flaky_list
        api._run_current_account = lambda pc, mob, include_daily_tasks, **kw: {
            "completed": True,
            "stopped": False,
            "error": None,
            "pc_completed": pc,
            "mobile_completed": mob,
            "daily_success": None,
        }
        with mock.patch("src.api.time.sleep"):
            res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", res["status"])
        self.assertGreaterEqual(list_calls["n"], 2)

        # CLI main() with permanently locked accounts.json logs true reason instead of crashing.
        cli_logs = []
        fake_api = mock.MagicMock()
        fake_api.account_manager.list.side_effect = PermissionError("locked index")
        t = {"now": 0.0}
        with mock.patch("sys.argv", ["cli"]), mock.patch.object(
            cli, "_create_headless_api", return_value=fake_api
        ), mock.patch.object(
            cli, "console_log", side_effect=cli_logs.append
        ), mock.patch.object(
            cli.time,
            "monotonic",
            side_effect=lambda: (t.__setitem__("now", t["now"] + 1.0) or t["now"]),
        ), mock.patch.object(
            cli.time, "sleep"
        ):
            cli.main()
        self.assertTrue(
            any("locked" in ln.lower() or "account" in ln.lower() for ln in cli_logs),
            cli_logs,
        )

    # ---- GR1 sweep: a settings.json locked since start is reported, not defaulted ----
    def test_ag1d_locked_settings_file_is_reported_until_really_read(self):
        from src.accounts.settings import GlobalSettingsManager

        real_open = open

        def locked_read(file, mode="r", *args, **kwargs):
            if str(file).endswith("settings.json") and "r" in mode:
                raise PermissionError("locked")
            return real_open(file, mode, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "settings.json")
            with real_open(path, "w", encoding="utf-8") as f:
                json.dump({"llm_api_key": "fake-key"}, f)
            manager = GlobalSettingsManager()
            manager.path = path
            manager._last_good = None
            api = AutoRewarderAPI.__new__(AutoRewarderAPI)
            api.global_settings = manager
            logs = []
            api.log = logs.append
            with mock.patch("builtins.open", side_effect=locked_read), mock.patch(
                "src.json_store.time.sleep"
            ):
                self.assertFalse(api.is_settings_readable())
            self.assertTrue(any("settings.json" in line for line in logs), logs)
            self.assertTrue(api.is_settings_readable())
            # Once really read, a later short lock still shows the real values.
            with mock.patch("builtins.open", side_effect=locked_read):
                self.assertEqual("fake-key", manager.get_llm_config()["llm_api_key"])

    # ---- GR14a: switching to an account whose meta.json is locked ----
    def test_ag14a_switch_to_locked_account_returns_true(self):
        api = _make_batch_api(
            entries=[{"id": "a1", "label": "One", "first_setup_done": True}]
        )
        api._run_lock = mock.Mock()
        api._run_lock.locked.return_value = False
        api.account_manager = mock.Mock()
        api.account_manager.exists.return_value = True
        api.account_manager.get_current.side_effect = PermissionError("locked")
        api.account_meta = mock.Mock()
        api.account_meta.is_first_setup_done.side_effect = PermissionError("locked")
        api._rebuild_account_context = mock.Mock()
        api._broadcast_account_ui = mock.Mock()
        api._refresh_balance_async = mock.Mock()
        self.assertTrue(api.switch_account("a1"))
        api._refresh_balance_async.assert_not_called()
        self.assertTrue(any("unreadable" in line for line in api.logs), api.logs)

    # ---- GR14: switch_account locked & single-run marker failure return clear result ----
    def test_ag14b_single_run_marker_failure_returns_marker_not_saved(self):
        from src.run_coordinator import RUN_ORIGIN_INTERACTIVE

        api = _make_batch_api(
            entries=[{"id": "a1", "label": "One", "first_setup_done": True}]
        )
        api.account_manager.current = "a1"
        api.account_meta = mock.Mock()
        api.account_meta.is_first_setup_done.return_value = True
        api.run_origin = RUN_ORIGIN_INTERACTIVE
        api.stats = mock.Mock()
        api._mark_account_completed_today = mock.Mock(
            side_effect=OSError("meta locked")
        )
        api._run_current_account = lambda *_a, **_kw: {
            "completed": True,
            "stopped": False,
            "error": None,
            "pc_completed": 2,
            "mobile_completed": 0,
            "daily_success": True,
        }
        out = api.main(2, 0, daily_only=False)
        self.assertFalse(out["completed"])
        self.assertEqual("marker_not_saved", out["error"])

    # ---- GR16: Every code in src/api.py has plain text in history.html & script.js ----
    def test_ag16_every_error_code_has_plain_text_in_pages(self):
        import pathlib
        import re

        root = pathlib.Path(__file__).resolve().parents[1]
        source = "".join(
            (root / "src" / name).read_text(encoding="utf-8")
            for name in ("api.py", os.path.join("search", "engine.py"))
        )
        # Every code a run can end with. A new one must be added here and to
        # both pages; an old one must still be in the source.
        known = {
            "account_unreadable",
            "browser_crashed",
            "browser_restart_failed",
            "busy",
            "daily_tasks_failed",
            "daily_tasks_unavailable",
            "driver_start_failed",
            "marker_not_saved",
            "mobile_search_incomplete",
            "no_account",
            "no_queries",
            "pc_search_incomplete",
            "phase_failed",
            "plan_failed",
            "retry_incomplete",
            "schedule_incomplete",
            "search_incomplete",
            "settings_unreadable",
            "setup_required",
            "stopped",
            "tasks_disabled",
            "visual_search_failed",
        }
        for code in sorted(known):
            self.assertIn(f'"{code}"', source, f"{code} is no longer used")
        codes = known | set(
            re.findall(
                r'(?:"error":\s*(?:\(\s*)?"|_error\s*=\s*"|\["error"\]\s*=\s*"|\bor\s+\(?\s*")'
                r'([a-z]+(?:_[a-z]+)+)"',
                source,
            )
        )
        # Drop non-run-history internal API error codes (refresh_balance / create_account)
        run_codes = codes - {"account_changed", "not_found", "driver", "bot_running"}

        hist_text = (root / "gui" / "history.html").read_text(encoding="utf-8")
        script_text = (root / "gui" / "script.js").read_text(encoding="utf-8")

        hist_map = set(
            re.findall(
                r"^\s+([a-z_]+):\s*'",
                hist_text.split("const REASON_TEXT = {")[1].split("};")[0],
                re.M,
            )
        )
        self.assertIn(
            "const REASON_TEXT = {",
            script_text,
            "script.js should share a REASON_TEXT map",
        )
        script_map = set(
            re.findall(
                r"^\s+([a-z_]+):\s*'",
                script_text.split("const REASON_TEXT = {")[1].split("};")[0],
                re.M,
            )
        )
        missing_hist = run_codes - hist_map
        missing_script = run_codes - script_map
        self.assertEqual(
            set(), missing_hist, f"Missing in history.html: {missing_hist}"
        )
        self.assertEqual(
            set(), missing_script, f"Missing in script.js: {missing_script}"
        )
        self.assertNotIn("planning_failed", hist_map)
        self.assertNotIn("browser_dead", hist_map)

    # ---- GR19: TypeError inside wait_for_release is NOT swallowed ----
    def test_ag19_typeerror_inside_wait_for_release_is_not_hidden(self):
        from src.run_coordinator import RunCoordinator

        with tempfile.TemporaryDirectory() as tmp:
            coord = RunCoordinator(state_path=os.path.join(tmp, "active_run.json"))
            api = _make_batch_api(
                entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
                daily_enabled=False,
                visual_enabled=False,
            )
            api.run_coordinator = coord
            coord.active_run = lambda: {
                "origin": "scheduled",
                "session_id": "s1",
                "pid": 12345,
            }
            coord.request_stop_for_scheduled = lambda: True
            coord.wait_for_release = mock.Mock(
                side_effect=TypeError("real bug inside wait")
            )
            with self.assertRaises(TypeError):
                api.run_all_accounts(include_daily_tasks=False)
            self.assertEqual(1, coord.wait_for_release.call_count)
