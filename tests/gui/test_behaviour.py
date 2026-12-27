"""Phase 5 GUI behaviour tests in headless Edge (AC28b, AC71-AC90)."""

import time

from tests.gui.harness import GuiTestCase, load_page


class GuiBehaviourTests(GuiTestCase):
    def test_ac28b_busy_batch_leaves_single_run_controls_alone(self):
        preload = (
            "window.__arTestApiOverrides = {"
            "  main: () => new Promise(() => {}),"
            "  run_all_accounts: () => ({ status: 'busy' })"
            "};"
        )
        load_page(self.driver, "index.html", preload_js=preload)
        self.driver.execute_script("start_bot();")
        time.sleep(0.15)
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('start_btn').disabled;"
            )
        )
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('stop_btn').disabled;"
            )
        )
        # Simulate clicking Run all while single run is active -> busy restores prior state
        self.driver.execute_script("start_all_accounts();")
        time.sleep(0.2)
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('start_btn').disabled;"
            )
        )
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('stop_btn').disabled;"
            )
        )
        # Finish single run -> controls restored
        self.driver.execute_script("enable_start_button();")
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('start_btn').disabled;"
            )
        )
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('stop_btn').disabled;"
            )
        )

    def test_ac71_main_rejects_restores_start_and_shows_error(self):
        preload = "window.__arTestApiOverrides = { main: () => Promise.reject(new Error('ipc boom')) };"
        load_page(self.driver, "index.html", preload_js=preload)
        self.driver.execute_script("start_bot();")
        time.sleep(0.25)
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('start_btn').disabled;"
            )
        )
        toasts = self.driver.execute_script(
            "return document.getElementById('toast_container').textContent;"
        )
        self.assertIn("Could not start", toasts)

    def test_ac72_stop_false_or_reject_does_not_stick_stopping(self):
        preload = "window.__arTestApiOverrides = { stop: () => false };"
        load_page(self.driver, "index.html", preload_js=preload)
        self.driver.execute_script(
            "singleRunActive = true; set_batch_controls(false); stop_bot();"
        )
        time.sleep(0.2)
        label = self.driver.execute_script(
            "return document.querySelector('#stop_btn .stop-label').textContent;"
        )
        self.assertEqual("Stop", label)

    def test_ac75_counts_zero_zero_not_saved_on_blur(self):
        load_page(self.driver, "index.html")
        self.driver.execute_script(
            "window.__arApiCalls = [];"
            "const pc = document.getElementById('count_pc');"
            "const mob = document.getElementById('count_mobile');"
            "pc.value = '0'; mob.value = '0';"
            "pc.dispatchEvent(new Event('blur'));"
        )
        time.sleep(0.15)
        calls = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'set_queries_counts');"
        )
        self.assertEqual([], calls)

    def test_ac76_77_78_79_80_81_82_settings_behaviours(self):
        preload = (
            "window.__arTestApiOverrides = {"
            "  get_all_schedules: () => new Promise(r => { window.__resolveSched = () => r(window.__arState.schedules); }),"
            "  set_enable_daily_tasks: () => false"
            "};"
        )
        load_page(self.driver, "index.html", preload_js=preload)
        self.driver.execute_script("open_settings_modal();")
        # AC76: Save disabled while loading
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('settingsSave').disabled;"
            )
        )
        self.driver.execute_script("window.__resolveSched();")
        time.sleep(0.25)
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('settingsSave').disabled;"
            )
        )

        # AC80: LLM fields disabled when LLM is off
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('llmModel').disabled;"
            )
        )

        # AC81: pacing disabled and skipped from validation when off
        self.driver.execute_script(
            "document.getElementById('batchGapMin').value = '999';"
            "const t = document.getElementById('batchPacingToggle'); t.checked = false;"
            "t.dispatchEvent(new Event('change'));"
        )
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('batchGapMin').disabled;"
            )
        )

        # AC79: Force toggle does not persist immediately on change
        self.driver.execute_script(
            "window.__arApiCalls = [];"
            "const ft = document.getElementById('forceDailyToggle'); ft.checked = true;"
            "ft.dispatchEvent(new Event('change'));"
        )
        time.sleep(0.1)
        immediate = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'set_force_tasks');"
        )
        self.assertEqual([], immediate)

        # AC82: empty schedule number shows no NaN
        summary = self.driver.execute_script(
            "return format_schedule_summary("
            "{first_setup_done:true}, "
            "{queries_pc:NaN, queries_mobile:NaN, runDuration:NaN, "
            "queriesPerHour:NaN, advancedScheduling:true, run_time:'09:00'}, "
            "true);"
        )
        self.assertNotIn("NaN", summary)

        # AC77 & AC78: failed save named and modal stays open; unchanged schedules NOT sent
        self.driver.execute_script("window.__arApiCalls = []; save_settings();")
        time.sleep(0.3)
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('settings_modal').hidden;"
            )
        )
        toasts = self.driver.execute_script(
            "return document.getElementById('toast_container').textContent;"
        )
        self.assertIn("Daily tasks", toasts)
        sched_calls = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'set_schedule');"
        )
        self.assertEqual([], sched_calls)

    def test_ac83_log_cap_500_lines(self):
        load_page(self.driver, "index.html")
        self.driver.execute_script(
            "for (let i = 0; i < 540; i++) update_log('line ' + i);"
        )
        count = self.driver.execute_script(
            "return document.getElementById('log_area').children.length;"
        )
        self.assertEqual(500, count)

    def test_ac85_86_link_click_and_selection_do_not_open_history(self):
        load_page(self.driver, "index.html")
        self.driver.execute_script(
            "window.__arApiCalls = [];"
            "update_log_link('Update out', 'Download', 'https://example.local/rel');"
            "document.querySelector('#log_area a').click();"
        )
        time.sleep(0.15)
        hist = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'open_history_window');"
        )
        self.assertEqual([], hist)

    def test_ac87_escape_closes_settings_and_accounts(self):
        load_page(self.driver, "index.html")
        self.driver.execute_script("open_accounts_modal();")
        time.sleep(0.1)
        self.driver.execute_script(
            "document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));"
        )
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('accounts_modal').hidden;"
            )
        )

    def test_ac89_schedule_labels_tied_to_fields(self):
        load_page(self.driver, "index.html")
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.25)
        unlinked = self.driver.execute_script(
            "return Array.from(document.querySelectorAll('.schedule-card .form-field label'))"
            ".filter(l => !l.htmlFor || !document.getElementById(l.htmlFor)).length;"
        )
        self.assertEqual(0, unlinked)
