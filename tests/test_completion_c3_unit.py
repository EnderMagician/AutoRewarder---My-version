"""Completion-round unit tests for C3 missing range assertions: AC16a, AC20a, AC20b, AC20d, AC21b."""

import unittest

from tests.test_batch_resilience import _make_batch_api


class CompletionC3UnitTests(unittest.TestCase):
    def test_ac16a_retry_success_marks_account_and_clears_failed(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ],
            daily_enabled=False,
            visual_enabled=False,
        )
        marked = []
        api._mark_account_completed_today = marked.append
        calls = {"n": 0}

        def run_current(pc, mob, include_daily_tasks, **kw):
            calls["n"] += 1
            if calls["n"] == 1:
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "pc_search_incomplete",
                    "pc_completed": 5,
                    "mobile_completed": 5,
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
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", res["status"])
        self.assertEqual(["a1"], marked)
        self.assertEqual([], res["failed_accounts"])
        self.assertEqual(["a1"], res["completed_account_ids"])
        self.assertEqual(["a1"], res["retried_account_ids"])

    def test_ac20a_exact_result_fields_and_membership(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
                {"id": "a3", "label": "Three", "first_setup_done": False},
            ],
            daily_enabled=False,
            visual_enabled=False,
        )

        def run_current(pc, mob, include_daily_tasks, **kw):
            aid = api.account_manager.current_id()
            if aid == "a2":
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "driver_start_failed",
                    "pc_completed": 0,
                    "mobile_completed": 0,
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
        res = api.run_all_accounts(include_daily_tasks=False)
        expected_keys = {
            "status",
            "completed_account_ids",
            "skipped_account_ids",
            "failed_accounts",
            "daily_task_failure_accounts",
            "retried_account_ids",
            "failed_account_id",
        }
        self.assertTrue(expected_keys.issubset(set(res.keys())))
        self.assertEqual("completed", res["status"])
        self.assertEqual("a2", res["failed_account_id"])
        # Every ready account is in exactly one of completed, skipped, failed.
        comp = set(res["completed_account_ids"])
        skip = set(res["skipped_account_ids"])
        fail = {f["id"] for f in res["failed_accounts"]}
        self.assertEqual({"orig", "a1", "a2"}, comp | skip | fail)
        self.assertEqual(set(), (comp & skip) | (comp & fail) | (skip & fail))

    def test_ac20b_stopped_batch_membership(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
                {"id": "a3", "label": "Three", "first_setup_done": True},
            ],
            daily_enabled=False,
            visual_enabled=False,
        )

        def run_current(pc, mob, include_daily_tasks, **kw):
            aid = api.account_manager.current_id()
            if aid == "a1":
                return {
                    "completed": False,
                    "stopped": False,
                    "error": "driver_start_failed",
                    "pc_completed": 0,
                    "mobile_completed": 0,
                    "daily_success": None,
                }
            if aid == "a2":
                api._stop_event.set()
                return {
                    "completed": False,
                    "stopped": True,
                    "error": "stopped",
                    "pc_completed": 1,
                    "mobile_completed": 0,
                    "daily_success": None,
                }
            raise AssertionError("a3 must not start after Stop")

        api._run_current_account = run_current
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("stopped", res["status"])
        self.assertEqual("a2", res["failed_account_id"])
        self.assertEqual(["a1"], [f["id"] for f in res["failed_accounts"]])
        all_listed = (
            set(res["completed_account_ids"])
            | set(res["skipped_account_ids"])
            | {f["id"] for f in res["failed_accounts"]}
        )
        self.assertNotIn("a2", all_listed)
        self.assertNotIn("a3", all_listed)

    def test_ac20d_planning_failed_twice_missing_is_null(self):
        api = _make_batch_api(
            entries=[
                {"id": "orig", "label": "Orig", "first_setup_done": True},
                {"id": "a1", "label": "One", "first_setup_done": True},
            ]
        )

        def bad_sched(_aid):
            raise OSError("locked")

        api._get_account_schedule = bad_sched
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", res["status"])
        self.assertEqual(1, len(res["failed_accounts"]))
        self.assertEqual("a1", res["failed_accounts"][0]["id"])
        self.assertIsNone(res["failed_accounts"][0]["missing"])

    def test_ac21b_all_accounts_failed_logs_warning_not_success(self):
        api = _make_batch_api(
            entries=[
                {"id": "a1", "label": "One", "first_setup_done": True},
                {"id": "a2", "label": "Two", "first_setup_done": True},
            ],
            daily_enabled=False,
            visual_enabled=False,
        )
        api._run_current_account = lambda *_a, **_kw: {
            "completed": False,
            "stopped": False,
            "error": "driver_start_failed",
            "pc_completed": 0,
            "mobile_completed": 0,
            "daily_success": None,
        }
        res = api.run_all_accounts(include_daily_tasks=False)
        self.assertEqual("completed", res["status"])
        self.assertEqual([], res["completed_account_ids"])
        self.assertEqual(2, len(res["failed_accounts"]))
        joined = "\n".join(api.logs)
        self.assertIn("[WARNING]", joined)
        self.assertIn("One", joined)
        self.assertIn("Two", joined)
