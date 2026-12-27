"""Phase 2 TDD tests: RunCoordinator lock (T2.1), shared JSON store (T2.2), set_schedule (T2.3)."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date, datetime
from unittest import mock

import AutoRewarder_CLI as cli
from src.accounts import manager as manager_module
from src.accounts import meta as meta_module
from src.accounts import settings as settings_module
from src.api import AutoRewarderAPI
from src.dailytasks.runner import DailySet
from src.run_coordinator import (
    RUN_ORIGIN_BATCH,
    RUN_ORIGIN_SCHEDULED,
    RunCoordinator,
    get_process_start_time,
)
from src.search.history import HistoryManager
from src.stats.manager import StatsManager


class RunLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state_path = os.path.join(self.tmp.name, "active_run.json")

    def test_ac30_malformed_old_lock_is_removed_and_acquired(self):
        with open(self.state_path, "w", encoding="utf-8") as f:
            f.write("{broken json")
        old = time.time() - 20
        os.utime(self.state_path, (old, old))
        coord = RunCoordinator(state_path=self.state_path)
        self.assertIsNone(coord.active_run())
        self.assertFalse(os.path.exists(self.state_path))
        lease = coord.acquire(RUN_ORIGIN_BATCH)
        self.assertIsNotNone(lease)
        lease.release()

    def test_ac31_empty_old_lock_is_removed_and_acquired(self):
        with open(self.state_path, "w", encoding="utf-8") as f:
            f.write("")
        old = time.time() - 20
        os.utime(self.state_path, (old, old))
        coord = RunCoordinator(state_path=self.state_path)
        self.assertIsNone(coord.active_run())
        lease = coord.acquire(RUN_ORIGIN_SCHEDULED)
        self.assertIsNotNone(lease)
        lease.release()

    def test_ac33a_fresh_empty_lock_is_not_stolen(self):
        with open(self.state_path, "w", encoding="utf-8") as f:
            f.write("")
        coord = RunCoordinator(state_path=self.state_path)
        self.assertIsNotNone(coord.active_run())
        self.assertIsNone(coord.acquire(RUN_ORIGIN_BATCH))
        self.assertTrue(os.path.exists(self.state_path))

    def test_ac33b_permission_error_on_read_never_deletes_lock(self):
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump({"origin": "batch", "pid": 1, "session_id": "s"}, f)
        coord = RunCoordinator(state_path=self.state_path)
        with mock.patch("builtins.open", side_effect=PermissionError("locked")):
            self.assertIsNotNone(coord.active_run())
            self.assertIsNone(coord.acquire(RUN_ORIGIN_BATCH))
        self.assertTrue(os.path.exists(self.state_path))

    def test_ac32c_reused_pid_with_different_start_time_is_stale(self):
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "origin": "batch",
                    "pid": os.getpid(),
                    "session_id": "old",
                    "started_at": "2026-12-27T00:00:00",
                    "process_start_time": 123456,
                },
                f,
            )
        coord = RunCoordinator(
            state_path=self.state_path,
            pid_alive=lambda _pid: True,
            process_start_time=lambda _pid: 999999,
        )
        self.assertIsNone(coord.active_run())
        lease = coord.acquire(RUN_ORIGIN_BATCH)
        self.assertIsNotNone(lease)
        lease.release()

    def test_ac32d_record_without_start_time_falls_back_to_pid(self):
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "origin": "batch",
                    # Any other process: our own id with an unknown session is stale.
                    "pid": os.getpid() + 1,
                    "session_id": "legacy",
                    "started_at": "2026-12-27T00:00:00",
                },
                f,
            )
        coord = RunCoordinator(
            state_path=self.state_path,
            pid_alive=lambda _pid: True,
            process_start_time=lambda _pid: 999999,
        )
        self.assertIsNotNone(coord.active_run())
        self.assertIsNone(coord.acquire(RUN_ORIGIN_BATCH))

    def test_lock_of_an_earlier_process_that_had_our_id_is_stale(self):
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(
                {"origin": "batch", "pid": os.getpid(), "session_id": "earlier"}, f
            )
        coord = RunCoordinator(
            state_path=self.state_path, pid_alive=lambda _pid: True
        )
        self.assertIsNone(coord.active_run())
        lease = coord.acquire(RUN_ORIGIN_BATCH)
        self.assertIsNotNone(lease)
        coord.release(lease)

    def test_ac32a_32b_real_second_process_sees_live_lock_then_acquires_after_exit(
        self,
    ):
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        child_code = (
            "import json, sys, time; "
            "from src.run_coordinator import RunCoordinator; "
            "c = RunCoordinator(state_path=sys.argv[1]); "
            "lease = c.acquire('scheduled'); "
            "print(json.dumps({'acquired': lease is not None}), flush=True); "
            "sys.stdin.readline(); "
            "lease and lease.release()"
        )
        env = os.environ.copy()
        holder = subprocess.Popen(
            [sys.executable, "-c", child_code, self.state_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=creationflags,
            env=env,
        )
        try:
            line = holder.stdout.readline()
            self.assertTrue(json.loads(line)["acquired"], line)

            probe_code = (
                "import json, sys; "
                "from src.run_coordinator import RunCoordinator; "
                "c = RunCoordinator(state_path=sys.argv[1]); "
                "lease = c.acquire('batch'); "
                "print(json.dumps({'acquired': lease is not None})); "
                "lease and lease.release()"
            )
            probe = subprocess.run(
                [sys.executable, "-c", probe_code, self.state_path],
                capture_output=True,
                text=True,
                creationflags=creationflags,
                env=env,
            )
            self.assertEqual(0, probe.returncode, probe.stderr)
            self.assertFalse(json.loads(probe.stdout)["acquired"])
        finally:
            holder.stdin.write("\n")
            holder.stdin.flush()
            holder.wait(timeout=5)

        after = RunCoordinator(state_path=self.state_path)
        lease = after.acquire(RUN_ORIGIN_BATCH)
        self.assertIsNotNone(lease)
        self.assertEqual(
            get_process_start_time(os.getpid()),
            after.active_run().get("process_start_time"),
        )
        lease.release()

    def test_ac32e_33c_two_scheduled_processes_and_batch_stop_request(self):
        # FR21: rewrite with TWO real _run_account processes sharing a temp home.
        from tests.test_fix_round_1_backend import (
            _SUBPROC_SCHEDULED_SCRIPT,
            _seed_app_dir,
        )

        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with tempfile.TemporaryDirectory() as home:
            app_dir = _seed_app_dir(home, ["acc1", "acc2"], current_id="acc1")
            event_log = os.path.join(home, "events.log")
            p1 = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    _SUBPROC_SCHEDULED_SCRIPT,
                    home,
                    "acc1",
                    repo_root,
                    event_log,
                    "0.8",
                ],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            time.sleep(0.35)
            p2 = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    _SUBPROC_SCHEDULED_SCRIPT,
                    home,
                    "acc2",
                    repo_root,
                    event_log,
                    "0.4",
                ],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            for p in (p1, p2):
                _, err = p.communicate(timeout=20)
                self.assertEqual(0, p.returncode, err.decode("utf-8", "replace"))
            with open(event_log, "r", encoding="utf-8") as f:
                lines = [ln.strip() for ln in f if ln.strip()]
            self.assertIn("acc1:START:acc1:acc1", lines)
            self.assertIn("acc2:START:acc2:acc2", lines)
            self.assertLess(
                lines.index("acc1:END:acc1"),
                lines.index("acc2:START:acc2:acc2"),
                f"Expected sequential runs, got {lines}",
            )
            for aid in ("acc1", "acc2"):
                with open(
                    os.path.join(app_dir, "accounts", aid, "meta.json"),
                    "r",
                    encoding="utf-8",
                ) as f:
                    meta = json.load(f)
                self.assertEqual(
                    date.today().isoformat(), meta["schedule"]["last_triggered_date"]
                )

        # AC33c: real scheduled process sees stop request from batch coordinator.
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        sched_code = (
            "import sys, time; "
            "from src.run_coordinator import RunCoordinator; "
            "c = RunCoordinator(state_path=sys.argv[1]); "
            "lease = c.acquire('scheduled'); "
            "assert lease is not None; "
            "print('READY', flush=True); "
            "deadline = time.monotonic() + 5; "
            "stopped = False\n"
            "while time.monotonic() < deadline:\n"
            "  if lease.stop_requested(): stopped = True; break\n"
            "  time.sleep(0.05)\n"
            "lease.release(); "
            "print('STOPPED' if stopped else 'TIMEOUT', flush=True)"
        )
        p_stop = subprocess.Popen(
            [sys.executable, "-c", sched_code, self.state_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=creationflags,
        )
        try:
            self.assertEqual("READY", p_stop.stdout.readline().strip())
            batch_coord = RunCoordinator(state_path=self.state_path)
            self.assertTrue(batch_coord.request_stop_for_scheduled())
            self.assertTrue(batch_coord.wait_for_release(timeout=3.0))
            self.assertEqual("STOPPED", p_stop.stdout.readline().strip())
        finally:
            p_stop.wait(timeout=5)

    def test_ac32f_32g_scheduled_wait_skips_if_done_and_ends_at_day_end(self):
        api = mock.MagicMock()
        api.account_manager.current_id.return_value = "a1"
        api.run_coordinator = RunCoordinator(state_path=self.state_path)
        logs = []
        done = {"date": None}

        class _Meta:
            def __init__(self, _aid):
                pass

            def get_schedule(self):
                return {
                    "enabled": True,
                    "queries_pc": 5,
                    "queries_mobile": 3,
                    "last_triggered_date": done["date"],
                }

        calls = []

        def fake_run_once(_api, pc, mob, _log):
            calls.append((pc, mob))
            if len(calls) == 1:
                # Simulate batch finishing a1 while scheduled run waited
                done["date"] = date.today().isoformat()
                return {"completed": False, "stopped": False, "error": "busy"}
            return {"completed": True, "stopped": False, "error": None}

        with mock.patch.object(cli, "AccountMetaManager", _Meta), mock.patch.object(
            cli, "_run_once", side_effect=fake_run_once
        ), mock.patch.object(
            cli, "make_account_logger", return_value=logs.append
        ), mock.patch.object(
            cli, "_WAIT_POLL_SECONDS", 0.01
        ):
            ran = cli._run_account(
                api, {"id": "a1", "label": "One", "first_setup_done": True}
            )
        self.assertFalse(ran)
        self.assertEqual(1, len(calls))
        self.assertTrue(
            any("already" in m.lower() or "completed" in m.lower() for m in logs)
        )

        # AC32g: wait ends at end of day
        logs.clear()
        now_seq = [
            datetime(2026, 12, 27, 23, 59, 59),
            datetime(2026, 12, 28, 0, 0, 1),
        ]
        with mock.patch.object(cli, "AccountMetaManager", _Meta), mock.patch.object(
            cli,
            "_run_once",
            return_value={"completed": False, "stopped": False, "error": "busy"},
        ), mock.patch.object(
            cli, "make_account_logger", return_value=logs.append
        ), mock.patch.object(
            cli, "_WAIT_POLL_SECONDS", 0.01
        ), mock.patch.object(
            cli, "datetime"
        ) as mock_dt:
            done["date"] = None
            mock_dt.now.side_effect = now_seq
            mock_dt.combine.side_effect = datetime.combine
            ran2 = cli._run_account(
                api, {"id": "a1", "label": "One", "first_setup_done": True}
            )
        self.assertFalse(ran2)
        self.assertTrue(any("end of day" in m.lower() for m in logs))


class JsonStoreSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_ac34_permission_error_keeps_meta_json(self):
        acc_dir = os.path.join(self.tmp.name, "accounts", "a1")
        os.makedirs(acc_dir, exist_ok=True)
        meta_path = os.path.join(acc_dir, "meta.json")
        original = {
            "first_setup_done": True,
            "schedule": {"enabled": True, "run_time": "10:00"},
        }
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(original, f)

        with mock.patch.object(
            meta_module, "account_dir", return_value=acc_dir
        ), mock.patch.object(
            meta_module, "account_meta_path", return_value=meta_path
        ), mock.patch(
            "builtins.open", side_effect=PermissionError("locked")
        ), mock.patch(
            "time.sleep"
        ):
            mgr = meta_module.AccountMetaManager("a1")
            with self.assertRaises(OSError):
                mgr.get_meta()

        with open(meta_path, "r", encoding="utf-8") as f:
            self.assertEqual(original, json.load(f))
        self.assertFalse(os.path.exists(meta_path + ".backup"))

    def test_ac36_malformed_meta_goes_to_backup(self):
        acc_dir = os.path.join(self.tmp.name, "accounts", "a1")
        os.makedirs(acc_dir, exist_ok=True)
        meta_path = os.path.join(acc_dir, "meta.json")
        with open(meta_path, "w", encoding="utf-8") as f:
            f.write("{corrupt")

        with mock.patch.object(
            meta_module, "account_dir", return_value=acc_dir
        ), mock.patch.object(meta_module, "account_meta_path", return_value=meta_path):
            mgr = meta_module.AccountMetaManager("a1")
            data = mgr.get_meta()
        self.assertFalse(data["first_setup_done"])
        self.assertTrue(os.path.exists(meta_path + ".backup"))

    def test_ac35a_create_never_drops_accounts_when_index_locked(self):
        idx = os.path.join(self.tmp.name, "accounts.json")
        raw_bytes = json.dumps(
            [{"id": "old1", "label": "Old", "created_at": "2026-01-01"}]
        ).encode("utf-8")
        with open(idx, "wb") as f:
            f.write(raw_bytes)
        gs = settings_module.GlobalSettingsManager()
        gs.path = os.path.join(self.tmp.name, "settings.json")
        real_open = open

        def fail_reads_only(path, mode="r", *args, **kwargs):
            if str(path) == idx and "r" in str(mode):
                raise PermissionError("locked read")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch.object(
            manager_module, "APP_DIR", self.tmp.name
        ), mock.patch.object(
            manager_module, "ACCOUNTS_DIR", os.path.join(self.tmp.name, "accounts")
        ), mock.patch.object(
            manager_module, "ACCOUNTS_INDEX_PATH", idx
        ):
            mgr = manager_module.AccountManager(gs)
            with mock.patch("builtins.open", side_effect=fail_reads_only), mock.patch(
                "time.sleep"
            ):
                with self.assertRaises(OSError):
                    mgr.create("New")
        with open(idx, "rb") as f:
            self.assertEqual(raw_bytes, f.read())

    def test_ac35b_35c_damaged_accounts_json_rebuilt_and_backup_preserved(self):
        acc_root = os.path.join(self.tmp.name, "accounts")
        os.makedirs(os.path.join(acc_root, "accA"), exist_ok=True)
        os.makedirs(os.path.join(acc_root, "accB"), exist_ok=True)
        idx = os.path.join(self.tmp.name, "accounts.json")
        with open(idx, "w", encoding="utf-8") as f:
            f.write("{broken")
        gs = settings_module.GlobalSettingsManager()
        gs.path = os.path.join(self.tmp.name, "settings.json")
        logs = []
        with mock.patch.object(
            manager_module, "APP_DIR", self.tmp.name
        ), mock.patch.object(
            manager_module, "ACCOUNTS_DIR", acc_root
        ), mock.patch.object(
            manager_module, "ACCOUNTS_INDEX_PATH", idx
        ):
            mgr = manager_module.AccountManager(gs, logger=logs.append)
            mgr.create("New")
            listed = [a["id"] for a in mgr.list()]
            self.assertIn("accA", listed)
            self.assertIn("accB", listed)
            backup_path = idx + ".backup"
            self.assertTrue(os.path.exists(backup_path))
            first_backup = open(backup_path, "r", encoding="utf-8").read()
            # AC35c: a second damage does NOT overwrite the existing backup
            with open(idx, "w", encoding="utf-8") as f:
                f.write("{broken again")
            mgr.list()
            self.assertEqual(
                first_backup, open(backup_path, "r", encoding="utf-8").read()
            )

    def test_ac37b_37d_locked_status_not_overwritten_and_corrupt_backed_up(self):
        status_file = os.path.join(self.tmp.name, "status.json")
        raw_bytes = json.dumps({"last_visual_search_date": "2026-12-27"}).encode(
            "utf-8"
        )
        with open(status_file, "wb") as f:
            f.write(raw_bytes)
        ds = DailySet(status_file=status_file)
        real_open = open

        def fail_reads_only(path, mode="r", *args, **kwargs):
            if str(path) == status_file and "r" in str(mode):
                raise PermissionError("locked read")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=fail_reads_only), mock.patch(
            "time.sleep"
        ):
            with self.assertRaises(OSError):
                ds.mark_as_completed()
        with open(status_file, "rb") as f:
            self.assertEqual(raw_bytes, f.read())

        # AC37d: corrupt status.json is backed up
        with open(status_file, "w", encoding="utf-8") as f:
            f.write("{bad")
        self.assertTrue(ds.should_perform_daily_set())
        self.assertTrue(os.path.exists(status_file + ".backup"))

    def test_af21c_21d_locked_history_and_stats_reads_keep_bytes_identical(self):
        # AF21c: history.json read fails while write is allowed -> file bytes untouched
        hist_file = os.path.join(self.tmp.name, "history.json")
        raw_hist = json.dumps(
            [{"query": "keep me", "timestamp": "2026-12-27T01:00:00"}]
        ).encode("utf-8")
        with open(hist_file, "wb") as f:
            f.write(raw_hist)
        hm = HistoryManager(hist_file)
        real_open = open

        def fail_hist_read(path, mode="r", *args, **kwargs):
            if str(path) == hist_file and "r" in str(mode):
                raise PermissionError("locked read")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=fail_hist_read), mock.patch(
            "time.sleep"
        ):
            with self.assertRaises(OSError):
                hm.add_to_history("new query", "Success")
        with open(hist_file, "rb") as f:
            self.assertEqual(raw_hist, f.read())

        # AF21d: stats.json read fails while write is allowed -> file bytes untouched
        stats_file = os.path.join(self.tmp.name, "stats.json")
        sm = StatsManager(stats_file)
        seed_stats = sm._default()
        seed_stats["lifetime"]["runs"] = 7
        sm.save_stats(seed_stats)
        with open(stats_file, "rb") as f:
            raw_stats = f.read()

        def fail_stats_read(path, mode="r", *args, **kwargs):
            if str(path) == stats_file and "r" in str(mode):
                raise PermissionError("locked read")
            return real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=fail_stats_read), mock.patch(
            "time.sleep"
        ):
            with self.assertRaises(OSError):
                sm.record_session(pc_searches=5, mobile_searches=2)
        with open(stats_file, "rb") as f:
            self.assertEqual(raw_stats, f.read())

    def test_af21e_retry_pauses_before_retrying_account(self):
        from tests.test_batch_resilience import _make_batch_api

        pacing = {
            "enabled": True,
            "shuffle_accounts": False,
            "randomize_phase_order": False,
            "account_gap_min": 1,
            "account_gap_max": 1,
            "phase_gap_min": 0,
            "phase_gap_max": 0,
            "count_variance": 0,
        }
        api = _make_batch_api(
            entries=[{"id": "a1", "label": "One", "first_setup_done": True}],
            pacing=pacing,
        )
        attempts = {"n": 0}
        sleeps = []

        def run_current(pc, mob, include_daily_tasks, **kw):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "pc_incomplete",
                    "pc_completed": 1,
                    "mobile_completed": mob,
                    "daily_success": True,
                }
            return {
                "completed": True,
                "stopped": False,
                "error": None,
                "pc_completed": pc,
                "mobile_completed": mob,
                "daily_success": True,
            }

        api._run_current_account = run_current
        api._sleep_with_stop = lambda s: (sleeps.append(s), False)[1]
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", res["status"])
        self.assertTrue(
            any(s > 0 for s in sleeps), f"Expected retry pause, got {sleeps}"
        )

    def test_af21f_finish_daily_tasks_called_in_real_phase(self):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api._stop_event = mock.Mock()
        api._stop_event.is_set.return_value = False
        api._batch_eta = mock.Mock()
        api._active_progress = None
        api._notify_account_progress = lambda *_a, **_kw: None
        api.log = lambda _m: None
        api.global_settings = mock.Mock()
        api.global_settings.get_enable_daily_tasks.return_value = True
        api.global_settings.get_enable_visual_search.return_value = False
        api.global_settings.get_daily_first.return_value = True
        api._run_daily_set_if_needed = lambda: True
        api._run_visual_search_if_needed = lambda: None
        api._build_queries = lambda *_a, **_kw: ["q1"]
        api._ensure_driver_ready = lambda *_a, **_kw: mock.Mock()
        api._run_search_list = lambda *_a, **_kw: 1
        api._driver = mock.Mock()
        api.search_engine = mock.Mock()
        api.history = mock.Mock()
        api.driver_manager = mock.Mock()
        api._session_counts = {
            "pc": 0,
            "mobile": 0,
            "cards": 0,
            "earn": 0,
            "quests": 0,
        }
        api.daily_set = mock.Mock()
        api.daily_set.should_perform_daily_set.return_value = True
        api.get_daily_first = lambda: True
        api._attempt_daily_set = lambda mobile=False: True
        api._ensure_driver_alive = lambda mobile=False: False
        api._close_driver = lambda: None
        api._try_scrape_balance = lambda: None
        api._run_visual_search_if_needed = lambda: None
        api.search_engine.perform_searches.return_value = 1
        api._run_phase(False, 1, True, (1.0, 2.0))
        api._batch_eta.finish_daily_tasks.assert_called_once()

    def test_ac37c_locked_stats_retried_and_no_tmp_left(self):
        stats_file = os.path.join(self.tmp.name, "stats.json")
        mgr = StatsManager(stats_file)
        real_replace = os.replace
        calls = {"n": 0}

        def flaky_replace(src, dst):
            calls["n"] += 1
            if calls["n"] == 1:
                raise PermissionError("busy")
            return real_replace(src, dst)

        with mock.patch("os.replace", side_effect=flaky_replace), mock.patch(
            "time.sleep"
        ):
            mgr.save_stats(mgr._default())
        self.assertTrue(os.path.exists(stats_file))
        self.assertFalse(os.path.exists(stats_file + ".tmp"))
        self.assertGreaterEqual(calls["n"], 2)

    def test_ac37e_37f_locked_meta_never_setup_pending(self):
        acc_root = os.path.join(self.tmp.name, "accounts")
        acc_dir = os.path.join(acc_root, "a1")
        os.makedirs(acc_dir, exist_ok=True)
        meta_path = os.path.join(acc_dir, "meta.json")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump({"first_setup_done": True}, f)
        idx = os.path.join(self.tmp.name, "accounts.json")
        with open(idx, "w", encoding="utf-8") as f:
            json.dump([{"id": "a1", "label": "One", "created_at": "2026-01-01"}], f)
        gs = settings_module.GlobalSettingsManager()
        gs.path = os.path.join(self.tmp.name, "settings.json")
        real_open = open

        def lock_meta(path, *args, **kwargs):
            if str(path) == meta_path:
                raise PermissionError("meta locked")
            return real_open(path, *args, **kwargs)

        with mock.patch.object(
            manager_module, "APP_DIR", self.tmp.name
        ), mock.patch.object(
            manager_module, "ACCOUNTS_DIR", acc_root
        ), mock.patch.object(
            manager_module, "ACCOUNTS_INDEX_PATH", idx
        ), mock.patch.object(
            manager_module, "account_meta_path", return_value=meta_path
        ), mock.patch(
            "builtins.open", side_effect=lock_meta
        ), mock.patch(
            "time.sleep"
        ):
            mgr = manager_module.AccountManager(gs)
            rows = mgr.list()
        self.assertEqual(1, len(rows))
        self.assertTrue(rows[0]["unreadable"])

    def test_ac37a_history_write_failure_retried_no_tmp(self):
        hist_file = os.path.join(self.tmp.name, "history.json")
        hm = HistoryManager(hist_file)
        real_replace = os.replace
        calls = {"n": 0}

        def flaky_replace(src, dst):
            calls["n"] += 1
            if calls["n"] == 1:
                raise PermissionError("busy")
            return real_replace(src, dst)

        with mock.patch("os.replace", side_effect=flaky_replace), mock.patch(
            "time.sleep"
        ):
            hm.add_to_history("hello", "Success")
        self.assertEqual(1, len(hm.get_history()))
        self.assertFalse(os.path.exists(hist_file + ".tmp"))


class SetScheduleTests(unittest.TestCase):
    def _api_with_schedule(self, initial):
        api = AutoRewarderAPI.__new__(AutoRewarderAPI)
        api.account_manager = mock.Mock()
        api.account_manager.exists.return_value = True
        api.account_manager.get.return_value = {"id": "a1", "label": "One"}
        api.log = lambda _m: None
        api._sync_account_autostart = lambda _aid: None
        saved = {}

        class _Meta:
            def __init__(self, _aid):
                pass

            def get_schedule(self):
                return dict(initial)

            def set_schedule(self, s):
                saved.clear()
                saved.update(s)

        return api, _Meta, saved

    def test_ac38_same_payload_keeps_marker(self):
        initial = {
            "enabled": True,
            "advancedScheduling": False,
            "runDuration": 3,
            "queriesPerHour": 10,
            "queries_pc": 30,
            "queries_mobile": 20,
            "run_time": "09:00",
            "last_triggered_date": "2026-12-27",
        }
        api, meta_cls, saved = self._api_with_schedule(initial)
        with mock.patch("src.api.AccountMetaManager", meta_cls):
            self.assertTrue(
                api.set_schedule(
                    "a1",
                    {k: v for k, v in initial.items() if k != "last_triggered_date"},
                )
            )
        self.assertEqual("2026-12-27", saved["last_triggered_date"])

    def test_ac39_changed_time_resets_marker(self):
        initial = {
            "enabled": True,
            "advancedScheduling": False,
            "runDuration": 3,
            "queriesPerHour": 10,
            "queries_pc": 30,
            "queries_mobile": 20,
            "run_time": "09:00",
            "last_triggered_date": "2026-12-27",
        }
        api, meta_cls, saved = self._api_with_schedule(initial)
        with mock.patch("src.api.AccountMetaManager", meta_cls):
            self.assertTrue(api.set_schedule("a1", {**initial, "run_time": "10:30"}))
        self.assertIsNone(saved["last_triggered_date"])


if __name__ == "__main__":
    unittest.main()
