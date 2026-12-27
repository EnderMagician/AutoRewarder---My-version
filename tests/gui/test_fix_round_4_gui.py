"""Fix round 4 tests (page): saved choices, status line, midnight, messages."""

import time

from tests.gui.harness import GuiTestCase, load_page
from tests.gui.test_fix_round_3_gui import _TWO_ACCOUNTS


class FixRound4GuiTests(GuiTestCase):
    def test_saved_choices_replace_the_defaults_when_the_backend_asks(self):
        load_page(
            self.driver,
            "index.html",
            preload_js="""
            window.__counts = { queries_pc: 30, queries_mobile: 20 };
            window.__settings = { hide_browser: false, batch_include_daily_tasks: false };
            window.__arTestApiOverrides = {
              get_queries_counts: () => window.__counts,
              get_settings: () => window.__settings
            };
            """,
        )
        read = (
            "return [document.getElementById('count_pc').value,"
            " document.getElementById('count_mobile').value,"
            " document.getElementById('browser_visibility_label').textContent,"
            " is_switch_on(document.getElementById('batchDailyTasksToggle'))];"
        )
        self.assertEqual(
            ["30", "20", "Browser visible", False], self.driver.execute_script(read)
        )
        self.driver.execute_script(
            "window.__counts = { queries_pc: 77, queries_mobile: 5 };"
            "window.__settings = { hide_browser: true, batch_include_daily_tasks: true };"
            "load_saved_choices();"
        )
        time.sleep(0.2)
        self.assertEqual(
            ["77", "5", "Browser hidden", True], self.driver.execute_script(read)
        )

    def test_long_log_detail_does_not_hide_its_label(self):
        load_page(self.driver, "index.html")
        long_text = "Alex (PC 32, Mobile 21), " * 8
        widths = self.driver.execute_script(
            """
            return arguments[0].map(message => {
              update_log(message);
              const line = document.getElementById('log_area').lastElementChild;
              const [label, detail] = ['.log-message', '.log-result']
                .map(name => line.querySelector(name));
              return [label.clientWidth, label.scrollWidth, detail.clientWidth];
            });
            """,
            [f"Batch plan: {long_text}", f"{long_text}: failed"],
        )
        (label, label_text, detail), (_, _, short_detail) = widths
        self.assertGreaterEqual(label, label_text - 6, "label is cut")
        self.assertGreater(detail, 100)
        self.assertGreater(short_detail, 20, "detail is squeezed out")

    def test_position_is_visible_in_every_size_and_name_shown_once(self):
        cases = (
            ("running", "Grandmother at home", "11 of 12", "Running Grandmother"),
            ("waiting", "Grandmother at home", "11 of 12", "Up next: Grandmother"),
            ("running", "Retrying Grandmother", "Retry 11 of 12", "Running Grand"),
        )
        for width, height in ((416, 534), (499, 641), (624, 801)):
            for state, name, position, label in cases:
                with self.subTest(width=width, state=state, name=name):
                    load_page(
                        self.driver,
                        "index.html",
                        preload_js=_TWO_ACCOUNTS,
                        width=width,
                        height=height,
                    )
                    got = self.driver.execute_script(
                        """
                        update_batch_run_ui(arguments[0], arguments[1], 10, 12, 3, 800);
                        update_batch_eta(41000);
                        const main = document.querySelector('.batch-progress-main');
                        const pos = document.getElementById('batch_progress_text');
                        return {
                          text: main.textContent, position: pos.textContent,
                          visible: pos.getBoundingClientRect().right <= main.getBoundingClientRect().right + 0.5,
                        };
                        """,
                        state,
                        name,
                    )
                    self.assertEqual(position, got["position"])
                    self.assertTrue(got["visible"], got)
                    self.assertIn(label, got["text"])
                    self.assertIn("3 skipped today", got["text"])
                    self.assertEqual(1, got["text"].count("Grandmother"), got)
                    self.assertNotIn("Retrying", got["text"])

    def test_run_that_passes_midnight_is_not_done_today(self):
        # "again": failed before midnight, retried or started anew after it.
        cases = (
            (True, "", "ready"),
            (False, "", "done"),
            (True, "retry", "ready"),
            (True, "start_bot", "done"),
            (True, "start_all_accounts", "done"),
        )
        for started_yesterday, again, expected in cases:
            with self.subTest(started_yesterday=started_yesterday, again=again):
                load_page(self.driver, "index.html", preload_js=_TWO_ACCOUNTS)
                state = self.driver.execute_script(
                    """
                    update_account_run_state('acc1', 'running', 0);
                    if (arguments[0]) {
                      const RealDate = Date;
                      window.Date = class extends RealDate {
                        constructor(...a) { a.length ? super(...a) : super(RealDate.now() + 86400000); }
                      };
                    }
                    if (arguments[1]) {
                      update_account_run_state('acc1', 'failed', null, 'x');
                      if (arguments[1] !== 'retry') window[arguments[1]]();
                      update_account_run_state('acc1', 'running', 0);
                    }
                    update_account_run_state('acc1', 'running', 0.5);
                    update_account_run_state('acc1', 'done', 1);
                    return get_account_visual_state(accountsCache[0]);
                    """,
                    started_yesterday,
                    again,
                )
                self.assertEqual(expected, state)

    def test_locked_settings_are_named_in_plain_words(self):
        load_page(
            self.driver,
            "index.html",
            preload_js=_TWO_ACCOUNTS.replace(
                "list_accounts:",
                "run_all_accounts: () => { update_batch_run_ui('idle');"
                " return { status: 'failed', error: 'settings_unreadable' }; },"
                " create_account: () => ({ ok: false, error: 'settings_unreadable' }),"
                " list_accounts:",
            ),
        )
        self.driver.execute_script("start_all_accounts();")
        time.sleep(0.3)
        self.driver.execute_script(
            "prompt_modal = async () => 'New'; prompt_and_create_account();"
        )
        time.sleep(0.3)
        text = self.driver.execute_script(
            "return document.getElementById('toast_container').textContent;"
        )
        self.assertIn("Could not read your settings, so nothing was run", text)
        self.assertIn("Could not read your settings, so no account was added", text)
        self.assertNotIn("settings_unreadable", text)
