"""Phase 5 T5.5 tests: Python -> JS queue, mark_ui_ready, _dock_position direct, no alert(), no star prompt."""

import threading
import unittest
from unittest import mock

from src.api import AutoRewarderAPI


def _make_api():
    api = AutoRewarderAPI.__new__(AutoRewarderAPI)
    api._ui_ready = False
    api._ui_queue = []
    api._ui_queue_lock = threading.Lock()
    api._webview_window = mock.MagicMock()
    api.logs = []
    return api


class UiQueueTests(unittest.TestCase):
    def test_ac91a_calls_wait_until_mark_ui_ready_then_flush_in_order(self):
        api = _make_api()
        api._call_ui("update_log", "first")
        api._call_ui("stop_loader")
        api._call_ui("update_account_run_state", "acc1", "running", 0.5)
        api._webview_window.evaluate_js.assert_not_called()

        api.mark_ui_ready()
        calls = [c.args[0] for c in api._webview_window.evaluate_js.call_args_list]
        self.assertEqual(3, len(calls))
        self.assertIn("update_log", calls[0])
        self.assertIn("typeof update_log === 'function'", calls[0])
        self.assertIn("stop_loader", calls[1])
        self.assertIn("update_account_run_state", calls[2])

        # Subsequent calls go straight through.
        api._call_ui("enable_start_button")
        self.assertEqual(4, api._webview_window.evaluate_js.call_count)

    def test_ac91b_queue_caps_at_200_dropping_oldest_log_lines_first(self):
        api = _make_api()
        api._call_ui("stop_loader")
        for i in range(210):
            api._call_ui("update_log", f"line-{i}")
        self.assertEqual(200, len(api._ui_queue))
        names = [name for name, _ in api._ui_queue]
        self.assertIn("stop_loader", names)
        api.mark_ui_ready()
        calls = [c.args[0] for c in api._webview_window.evaluate_js.call_args_list]
        self.assertTrue(any("stop_loader" in c for c in calls))
        self.assertFalse(any('"line-0"' in c for c in calls))
        self.assertTrue(any('"line-209"' in c for c in calls))

    def test_ac91c_dock_position_reads_directly_not_queued(self):
        api = _make_api()
        api._webview_window.evaluate_js.return_value = (
            '{"x": 10, "y": 20, "w": 640, "sx": 0, "sy": 0, "sw": 1920, "sh": 1080}'
        )
        pos = api._dock_position(640, 840)
        self.assertTrue(api._webview_window.evaluate_js.called)
        self.assertEqual([], api._ui_queue)
        self.assertIsNotNone(pos)

    def test_ac92a_update_notice_uses_message_not_alert(self):
        api = _make_api()
        api._ui_ready = True
        api.log = lambda _m: None
        with mock.patch("src.api.check_for_updates", return_value=(True, "v9.9.9")):
            api.run_update_check()
        calls = [c.args[0] for c in api._webview_window.evaluate_js.call_args_list]
        self.assertFalse(any("alert(" in c for c in calls), calls)
        self.assertTrue(any("update_log_link" in c for c in calls), calls)
        self.assertTrue(any("show_toast" in c for c in calls), calls)

    def test_ac92b_dead_star_prompt_call_is_gone(self):
        self.assertFalse(hasattr(AutoRewarderAPI, "_notify_star_prompt"))


if __name__ == "__main__":
    unittest.main()
