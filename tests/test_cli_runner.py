import unittest
from unittest.mock import patch

import AutoRewarder_CLI as cli


class _Meta:
    schedule = {
        "enabled": True,
        "advancedScheduling": False,
        "runDuration": 1,
        "queriesPerHour": 60,
        "queries_pc": 11,
        "queries_mobile": 0,
        "last_triggered_date": "",
    }

    def __init__(self, _account_id):
        pass

    def get_schedule(self):
        return dict(self.schedule)

    def set_schedule(self, schedule):
        type(self).schedule = dict(schedule)


class _Accounts:
    def current_id(self):
        return "ready-a"


class _Coordinator:
    def active_run(self):
        return None


class _Api:
    def __init__(self, outcome):
        self.account_manager = _Accounts()
        self.run_coordinator = _Coordinator()
        self.outcome = outcome
        self.calls = []
        self.run_contexts = []
        self.history = None
        self.daily_set = None
        self.search_engine = None
        self.stats = None
        self.driver_manager = None

    def _rebuild_account_context(self, account_id=None):
        pass

    def main(self, pc, mobile, run_context="manual"):
        self.calls.append((pc, mobile))
        self.run_contexts.append(run_context)
        return self.outcome


class CliRunnerTests(unittest.TestCase):
    account = {"id": "ready-a", "label": "Ready A", "first_setup_done": True}

    def setUp(self):
        _Meta.schedule = {
            "enabled": True,
            "advancedScheduling": False,
            "runDuration": 1,
            "queriesPerHour": 60,
            "queries_pc": 11,
            "queries_mobile": 0,
            "last_triggered_date": "",
        }

    def test_incomplete_cli_run_does_not_write_today_marker(self):
        api = _Api({"completed": False, "stopped": False, "error": "phase_failed"})

        with patch.object(cli, "AccountMetaManager", _Meta), patch.object(
            cli, "console_log"
        ):
            did_run = cli._run_account(api, self.account)

        self.assertTrue(did_run)
        self.assertEqual("", _Meta.schedule["last_triggered_date"])

    def test_advanced_schedule_is_delegated_once_to_the_api_pipeline(self):
        _Meta.schedule["advancedScheduling"] = True
        api = _Api({"completed": True, "stopped": False, "error": None})

        with patch.object(cli, "AccountMetaManager", _Meta), patch.object(
            cli, "console_log"
        ):
            cli._run_account(api, self.account)

        self.assertEqual([(11, 0)], api.calls)
        self.assertEqual(["scheduled"], api.run_contexts)


if __name__ == "__main__":
    unittest.main()
