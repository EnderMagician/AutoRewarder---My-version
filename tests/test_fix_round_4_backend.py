"""Fix round 4 tests (backend): settings.json locked at start, crash reason."""

import json
import threading
import time
import unittest
from unittest import mock

from tests import test_fix_round_3_backend as r3


def _saved(path):
    return json.loads(r3._read(path))


class LockEndsLaterTests(unittest.TestCase):
    setUp = r3.LockedStartTests.setUp
    _start_locked = r3.LockedStartTests._start_locked

    def _start(self, one_more_failed_read=False):
        api = self._start_locked()
        api.ui = []
        api._call_ui = lambda name, *args: api.ui.append(name)
        if one_more_failed_read:
            # The lock ends just after the first read of the next action.
            real = api.global_settings.is_readable
            answers = [False]
            api.global_settings.is_readable = lambda: (
                answers.pop() if answers else real()
            )
        return api

    def test_batch_refuses_until_the_settings_are_loaded(self):
        api = self._start(one_more_failed_read=True)
        api._run_current_account = mock.Mock()
        res = api.run_all_accounts()
        self.assertEqual("failed", res["status"])
        self.assertEqual("settings_unreadable", res["error"])
        api._run_current_account.assert_not_called()
        self.assertFalse(api._run_lock.locked())
        self.assertIn("update_batch_run_ui", api.ui, "the page must leave run mode")
        self.assertEqual("a1", _saved(self.settings_path)["current_account_id"])

    def test_second_batch_click_is_still_busy(self):
        api = self._start()
        with api._run_lock:
            self.assertEqual("busy", api.run_all_accounts()["status"])

    def test_adding_an_account_keeps_the_saved_selection(self):
        api = self._start(one_more_failed_read=True)
        api._run_first_setup_for_current = lambda: False
        self.assertEqual(
            {"ok": False, "error": "settings_unreadable"}, api.create_account("New")
        )
        self.assertEqual(2, len(api.account_manager.list()))
        self.assertEqual("setup_failed", api.create_account("New")["error"])
        self.assertEqual("a1", _saved(self.settings_path)["current_account_id"])
        self.assertEqual(2, len(api.account_manager.list()))

    def test_account_that_cannot_be_selected_is_removed_again(self):
        api = self._start()
        api.list_accounts()
        api.account_manager.select = mock.Mock(side_effect=PermissionError("locked"))
        self.assertEqual("settings_unreadable", api.create_account("New")["error"])
        self.assertEqual(["a1", "a2"], [a["id"] for a in api.account_manager.list()])

    def test_setup_again_keeps_the_saved_selection(self):
        api = self._start(one_more_failed_read=True)
        api._run_first_setup_for_current = mock.Mock(return_value=True)
        self.assertFalse(api.rerun_setup("a2"))
        api._run_first_setup_for_current.assert_not_called()
        self.assertTrue(api.rerun_setup("a2"))
        self.assertEqual("a1", _saved(self.settings_path)["current_account_id"])

    def test_start_never_blames_first_setup_when_the_lock_ends_between_reads(self):
        api = self._start(one_more_failed_read=True)
        self.assertEqual("settings_unreadable", api.main(2, 0)["error"])

    def test_start_during_the_loading_waits_for_it(self):
        api = self._start()
        ran = []
        api._run_current_account = lambda *_a, **_k: ran.append(1)
        real = api._rebuild_account_context
        loading = threading.Event()

        def slow_rebuild(*args):
            loading.set()
            time.sleep(0.4)
            real(*args)

        api._rebuild_account_context = slow_rebuild
        other = threading.Thread(target=api.list_accounts)
        other.start()
        self.assertTrue(loading.wait(5))
        out = api.main(2, 0)
        other.join(5)
        self.assertEqual("settings_unreadable", out["error"], api.logs)
        self.assertEqual("a1", api._active_account_id, "loaded, not half loaded")
        self.assertEqual([], ran)

    def test_page_reads_the_choices_again_and_cannot_save_defaults(self):
        api = self._start()
        before = r3._read(self.settings_path)
        self.assertFalse(api.set_queries_counts(30, 20))
        self.assertFalse(api.set_batch_include_daily_tasks(False))
        self.assertEqual(before, r3._read(self.settings_path))
        api.list_accounts()
        self.assertEqual(["load_saved_choices", "refresh_account_ui"], api.ui)
        self.assertTrue(api.set_queries_counts(40, 10))
        api.list_accounts()
        self.assertEqual(2, len(api.ui), "only once")

    def test_page_corrects_itself_without_a_click(self):
        api = self._start()
        with mock.patch("src.api.time.sleep"):
            api.mark_ui_ready()
            deadline = time.monotonic() + 5
            while "load_saved_choices" not in api.ui and time.monotonic() < deadline:
                threading.Event().wait(0.02)
        self.assertIn("load_saved_choices", api.ui)
        self.assertIsNotNone(api.account_meta)

    def test_nothing_is_swapped_during_a_run(self):
        api = self._start()
        with api._run_lock:
            api.list_accounts()
            self.assertIsNone(api.account_meta)
        api.list_accounts()
        self.assertIsNotNone(api.account_meta)

    def test_lock_that_ends_during_the_start_still_loads_the_browser_choice(self):
        # First check locked, then free: the account is loaded, the choice is not.
        with mock.patch(
            "src.accounts.settings.GlobalSettingsManager.is_readable",
            return_value=False,
        ):
            with r3._locked("settings.json"):
                manager = r3.GlobalSettingsManager()
                self.assertFalse(manager.get_settings()["hide_browser"])
            api = r3.AutoRewarderAPI()
        api.log = lambda _m: None
        api.hide_browser = api.driver_manager.hide_browser = False
        self.assertIsNotNone(api.account_meta)
        api.list_accounts()
        self.assertTrue(api.hide_browser)
        self.assertTrue(api.driver_manager.hide_browser)


class CrashWithoutRestartTests(unittest.TestCase):
    _api = r3.BrowserCrashReasonTests._api

    def test_failed_restart_keeps_the_crash_as_the_reason(self):
        api = self._api(True)
        api._ensure_driver_alive = mock.Mock(side_effect=RuntimeError("no Edge"))
        self.assertEqual("browser_crashed", api._run_current_account(3, 0)["error"])

    def test_other_phase_errors_stay_phase_failed(self):
        api = self._api(True, crash=False)
        api._run_visual_search_if_needed = mock.Mock(side_effect=RuntimeError("x"))
        self.assertEqual("phase_failed", api._run_current_account(3, 0)["error"])


if __name__ == "__main__":
    unittest.main()
