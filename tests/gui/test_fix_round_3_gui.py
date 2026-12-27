"""Fix round 3 tests (page): HR1, HR4, HR5, HR6, HR9."""

import time

from tests.gui.harness import GuiTestCase, load_page

_TWO_ACCOUNTS = """
    window.__arTestApiOverrides = {
      list_accounts: () => [
        { id: 'acc1', label: 'One', first_setup_done: true, is_current: true, completed_today: false },
        { id: 'acc2', label: 'Two', first_setup_done: true, is_current: false, completed_today: false }
      ]
    };
"""

# Records every state the scene is given for acc1, in order.
_RECORD_STATES = """
    window.__states = [];
    const original = sceneInstance.setState;
    sceneInstance.setState = (next) => {
      const acc = (next.accounts || []).find(a => a.id === 'acc1');
      const last = window.__states[window.__states.length - 1];
      if (acc && acc.state !== last) window.__states.push(acc.state);
      return original.call(sceneInstance, next);
    };
"""


class FixRound3GuiTests(GuiTestCase):
    def test_ah1_finished_account_goes_straight_from_running_to_done(self):
        load_page(self.driver, "index.html", preload_js=_TWO_ACCOUNTS)
        states = self.driver.execute_script(
            _RECORD_STATES + "update_account_run_state('acc1', 'running', 0);"
            "update_account_run_state('acc1', 'done', 1);"
            # Batch pause before the next account: nothing reloads the list.
            "update_batch_run_ui('waiting', 'Two', 1, 2, 0, 600);"
            "sync_scene_state();"
            "return window.__states;"
        )
        self.assertEqual(["running", "done"], states)

    def test_ah1_daily_tasks_only_stays_ready(self):
        load_page(self.driver, "index.html", preload_js=_TWO_ACCOUNTS)
        states = self.driver.execute_script(
            _RECORD_STATES + "update_account_run_state('acc1', 'running', null);"
            "update_account_run_state('acc1', 'done', null);"
            "return window.__states;"
        )
        self.assertEqual(["running", "ready"], states)

    def _batch_message(self, result_js):
        load_page(
            self.driver,
            "index.html",
            preload_js=_TWO_ACCOUNTS.replace(
                "list_accounts:", f"run_all_accounts: () => ({result_js}), list_accounts:"
            ),
        )
        self.driver.execute_script("start_all_accounts();")
        time.sleep(0.4)
        return self.driver.execute_script(
            "return document.getElementById('toast_container').textContent;"
        )

    def test_ah4b_locked_account_list_is_named_in_plain_words(self):
        text = self._batch_message(
            "{ status: 'failed', error: 'account_unreadable', completed_account_ids: [],"
            " skipped_account_ids: [], failed_accounts: [] }"
        )
        self.assertIn("Could not read the account list", text)
        self.assertNotIn("account_unreadable", text)
        self.assertNotIn("at an account", text)

    def test_ah5_crash_is_named_with_the_missing_searches(self):
        text = self._batch_message(
            "{ status: 'completed', completed_account_ids: [], skipped_account_ids: [],"
            " failed_accounts: [{ id: 'acc1', label: 'One', error: 'browser_crashed',"
            " missing: { pc: 12, mobile: 0, daily: false, visual: false } }] }"
        )
        self.assertIn("12 PC missing", text)
        self.assertIn("Microsoft Edge", text)

    def test_missing_internet_is_named_with_the_missing_searches(self):
        text = self._batch_message(
            "{ status: 'completed', completed_account_ids: [], skipped_account_ids: [],"
            " failed_accounts: [{ id: 'acc1', label: 'One', error: 'no_internet',"
            " missing: { pc: 12, mobile: 0, daily: false, visual: false } }] }"
        )
        self.assertIn("12 PC missing, no internet connection", text)

    def test_ag7_day_change_is_noticed_without_calling_the_check_by_hand(self):
        # The page's own clock says it is one day later than when it loaded.
        for trigger in ("listener", "timer"):
            with self.subTest(trigger=trigger):
                load_page(
                    self.driver,
                    "index.html",
                    preload_js=_TWO_ACCOUNTS.replace(
                        "list_accounts: () => [",
                        "list_accounts: () => { window.__lists = (window.__lists || 0) + 1;"
                        " return window.__rows; }, unused: () => [",
                    )
                    + """
                    window.__rows = [{ id: 'acc1', label: 'One', first_setup_done: true,
                      is_current: true, completed_today: true }];
                    window.__minuteTimers = [];
                    const realSetInterval = window.setInterval;
                    window.setInterval = (fn, ms, ...rest) => {
                      if (ms === 60000) window.__minuteTimers.push(fn);
                      return realSetInterval(fn, ms, ...rest);
                    };
                    """,
                )
                self.driver.execute_script("""
                    window.__rows[0] = { ...window.__rows[0], completed_today: false };
                    window.__lists = 0;
                    const RealDate = Date;
                    window.Date = class extends RealDate {
                      constructor(...a) { a.length ? super(...a) : super(RealDate.now() + 86400000); }
                    };
                    """)
                self.driver.execute_script(
                    "document.dispatchEvent(new Event('visibilitychange'));"
                    if trigger == "listener"
                    else "window.__minuteTimers.forEach(fn => fn());"
                )
                time.sleep(0.3)
                self.assertGreater(
                    self.driver.execute_script("return window.__lists;"), 0
                )
                self.assertEqual(
                    "ready",
                    self.driver.execute_script(
                        "return get_account_visual_state(accountsCache[0]);"
                    ),
                )

    def test_ah9_time_left_is_never_cut_off(self):
        for width, height in ((416, 534), (499, 641), (624, 801)):
            for state, wait in (("running", 0), ("waiting", 895)):
                for seconds in (55 * 60, 11 * 3600 + 25 * 60):
                    with self.subTest(width=width, state=state, seconds=seconds):
                        load_page(
                            self.driver,
                            "index.html",
                            preload_js=_TWO_ACCOUNTS,
                            width=width,
                            height=height,
                        )
                        box = self.driver.execute_script(
                            """
                            update_batch_run_ui(arguments[0], 'Grandmother at home', 1, 12, 10, arguments[1]);
                            update_batch_eta(arguments[2]);
                            const box = (sel) => {
                              const r = document.querySelector(sel).getBoundingClientRect();
                              return { left: r.left, right: r.right, width: r.width };
                            };
                            return {
                              text: document.getElementById('batch_eta').textContent,
                              row: box('.scene-status'), main: box('.batch-progress-main'),
                              eta: box('#batch_eta'), pause: box('#coffee_break_indicator'),
                            };
                            """,
                            state,
                            wait,
                            seconds,
                        )
                        self.assertIn("left", box["text"])
                        self.assertGreater(box["eta"]["width"], 20, box)
                        self.assertGreater(box["main"]["width"], 20, box)
                        self.assertLessEqual(
                            box["main"]["right"], box["eta"]["left"] + 1, box
                        )
                        last = "eta"
                        if state == "waiting":
                            last = "pause"
                            self.assertLessEqual(
                                box["eta"]["right"], box["pause"]["left"] + 1, box
                            )
                        self.assertLessEqual(
                            box[last]["right"], box["row"]["right"] + 1, box
                        )
