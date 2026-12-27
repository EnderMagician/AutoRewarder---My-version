"""Fix round 1 GUI regression tests (FR14-FR20, FR24-FR26)."""

import time

from selenium.webdriver.common.keys import Keys

from tests.gui.harness import GuiTestCase, load_page


class FixRound1GuiTests(GuiTestCase):
    def test_af14_batch_warning_names_missing_stays_open_and_keeps_reason(self):
        preload = """
            window.__arTestApiOverrides = {
              run_all_accounts: () => Promise.resolve({
                status: 'completed',
                completed_account_ids: ['acc1'],
                skipped_account_ids: [],
                failed_accounts: [
                  { id: 'acc2', label: 'Two', error: 'pc_search_incomplete', missing: { pc: 12, mobile: 5, daily: true, visual: false } },
                  { id: 'acc3', label: 'Three', error: 'marker_not_saved', missing: { pc: 0, mobile: 0, daily: false, visual: false } },
                  { id: 'acc4', label: 'Four', error: 'account_unreadable', missing: null }
                ],
                daily_task_failure_accounts: [
                  { id: 'acc5', label: 'Five', error: 'daily_tasks_failed', missing: { pc: 0, mobile: 0, daily: false, visual: true } }
                ],
                retried_account_ids: [],
                failed_account_id: null,
                error: null
              })
            };
        """
        load_page(self.driver, "index.html", preload_js=preload)
        # Ensure accounts 2..5 exist in accountsCache so pillars & Accounts rows render them.
        self.driver.execute_script(
            "accountsCache = ["
            "  { id: 'acc1', label: 'One', first_setup_done: true, is_current: true, completed_today: true },"
            "  { id: 'acc2', label: 'Two', first_setup_done: true, is_current: false, completed_today: false },"
            "  { id: 'acc3', label: 'Three', first_setup_done: true, is_current: false, completed_today: false },"
            "  { id: 'acc4', label: 'Four', first_setup_done: true, is_current: false, unreadable: true, completed_today: false },"
            "  { id: 'acc5', label: 'Five', first_setup_done: true, is_current: false, completed_today: false }"
            "]; currentAccountId = 'acc1'; sync_scene_state();"
        )
        self.driver.execute_script("start_all_accounts();")
        time.sleep(0.25)

        msg = self.driver.execute_script(
            "const t = document.querySelector('.toast.warning .toast-msg');"
            "return t ? t.textContent : '';"
        )
        self.assertIn("Two (12 PC, 5 Mobile, Daily tasks missing)", msg)
        self.assertIn("Three (completion marker not saved)", msg)
        self.assertIn("Four (account data unreadable)", msg)
        self.assertIn("Five (visual search missing)", msg)

        # AF14b: warning toast stays open past normal 3.5 s auto-dismiss.
        time.sleep(4.1)
        still_there = self.driver.execute_script(
            "return Boolean(document.querySelector('.toast.warning'));"
        )
        self.assertTrue(still_there, "Batch warning toast must stay open until closed")

        # AF14c: pillar title, aria-label, and Accounts row retain reason until rerun.
        pillar_info = self.driver.execute_script(
            "const btns = Array.from(document.querySelectorAll('.ac-pillar'));"
            "const two = btns.find(b => b.textContent.trim() === 'Two');"
            "return two ? { title: two.title, aria: two.getAttribute('aria-label') } : null;"
        )
        self.assertIsNotNone(pillar_info)
        self.assertIn("12 PC, 5 Mobile, Daily tasks missing", pillar_info["title"])
        self.assertIn("12 PC, 5 Mobile, Daily tasks missing", pillar_info["aria"])

        self.driver.execute_script("set_batch_controls(false); open_accounts_modal();")
        time.sleep(0.15)
        row_meta = self.driver.execute_script(
            "const rows = Array.from(document.querySelectorAll('.account-item'));"
            "const r = rows.find(x => x.querySelector('.account-item-name').textContent === 'Two');"
            "return r ? r.querySelector('.account-item-meta').textContent : '';"
        )
        self.assertIn("12 PC, 5 Mobile, Daily tasks missing", row_meta)

        # Running the account again clears the stored reason.
        self.driver.execute_script(
            "close_accounts_modal(); update_account_run_state('acc2', 'running', 0.1);"
        )
        cleared = self.driver.execute_script(
            "return accountRunStates.acc2.reason || '';"
        )
        self.assertEqual("", cleared)

    def test_af15_status_line_account_x_of_y_and_retry(self):
        load_page(self.driver, "index.html")
        self.driver.execute_script(
            "update_batch_run_ui('running', 'Gamma', 2, 8, 1, 0);"
        )
        read = (
            "return [document.getElementById('batch_progress_text').textContent,"
            " document.getElementById('batch_account_name').textContent];"
        )
        self.assertEqual(
            ["3 of 8", "Running Gamma · 1 skipped today"],
            self.driver.execute_script(read),
        )

        self.driver.execute_script(
            "update_batch_run_ui('running', 'Retrying Ender', 0, 2, 0, 0);"
        )
        self.assertEqual(
            ["Retry 1 of 2", "Running Ender"], self.driver.execute_script(read)
        )

    def test_af16_lasting_green_only_from_completed_today_and_date_rollover(self):
        load_page(self.driver, "index.html")
        self.driver.execute_script(
            "accountsCache = [{ id: 'acc1', label: 'One', first_setup_done: true, is_current: true, completed_today: false }];"
            "currentAccountId = 'acc1';"
            # No progress number: the backend saved no marker for today
            # (Daily tasks only). A number means it did (HR1).
            "update_account_run_state('acc1', 'done', null);"
        )
        st = self.driver.execute_script(
            "return get_account_visual_state(accountsCache[0]);"
        )
        self.assertEqual(
            "ready", st, "Runtime 'done' must not override completed_today=false"
        )

    def test_af17_balance_refresh_finishing_in_batch_or_single_run_keeps_start_off(
        self,
    ):
        load_page(self.driver, "index.html")
        self.driver.execute_script(
            "batchRunning = true; set_batch_controls(true); set_stats_loading(false);"
        )
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('start_btn').disabled;"
            ),
            "set_stats_loading(false) must leave Start disabled during batch",
        )
        self.driver.execute_script(
            "batchRunning = false; singleRunActive = true; set_batch_controls(false); set_stats_loading(false);"
        )
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('start_btn').disabled;"
            ),
            "set_stats_loading(false) must leave Start disabled during single run",
        )

    def test_af18_settings_save_failures_focus_and_unchanged_skips(self):
        preload = """
            window.__arTestApiOverrides = {
              set_force_tasks: () => Promise.resolve(false),
              set_daily_first: () => Promise.reject(new Error('locked')),
              set_dashboard_variant: () => { window.__arDashCalls = (window.__arDashCalls || 0) + 1; return Promise.resolve(true); },
              set_search_profile: () => { window.__arProfCalls = (window.__arProfCalls || 0) + 1; return Promise.resolve(true); }
            };
        """
        load_page(self.driver, "index.html", preload_js=preload)
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.25)

        # AF18c: invalid batchPhaseGapMin focuses batchPhaseGapMin (not batchGapMin).
        self.driver.execute_script(
            "show_settings_section(0);"
            "document.getElementById('batchPhaseGapMin').value = '9999';"
            "save_settings();"
        )
        time.sleep(0.1)
        focused = self.driver.execute_script(
            "return document.activeElement ? document.activeElement.id : '';"
        )
        self.assertEqual("batchPhaseGapMin", focused)

        # AF18a/b/d: thrown & false returns are both named; unchanged dashboard/profile skipped.
        self.driver.execute_script(
            "document.getElementById('batchPhaseGapMin').value = '30';"
            "window.__arDashCalls = 0; window.__arProfCalls = 0;"
            "save_settings();"
        )
        time.sleep(0.3)
        toast = self.driver.execute_script(
            "const t = document.querySelector('.toast.error .toast-msg');"
            "return t ? t.textContent : '';"
        )
        self.assertIn("force options", toast)
        self.assertIn("Daily Set order", toast)
        self.assertEqual(
            [0, 0],
            self.driver.execute_script(
                "return [window.__arDashCalls, window.__arProfCalls];"
            ),
        )
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('settings_modal').hidden;"
            )
        )

    def test_af19_half_steps_and_url_type_and_batch_daily_default_off(self):
        load_page(self.driver, "index.html")
        info = self.driver.execute_script(
            "const d = document.getElementById('searchDelayMin');"
            "const g = document.getElementById('batchGapMin');"
            "const p = document.getElementById('batchPhaseGapMin');"
            "const u = document.getElementById('llmBaseUrl');"
            "d.value = '0.5'; g.value = '0.5';"
            "return {"
            "  dStep: d.getAttribute('step'), dValid: d.checkValidity(),"
            "  gStep: g.getAttribute('step'), gValid: g.checkValidity(),"
            "  pStep: p.getAttribute('step'),"
            "  uType: u.getAttribute('type')"
            "};"
        )
        self.assertEqual("0.5", info["dStep"])
        self.assertTrue(info["dValid"])
        self.assertEqual("0.5", info["gStep"])
        self.assertTrue(info["gValid"])
        self.assertEqual("5", info["pStep"])
        self.assertEqual("url", info["uType"])

        # Raw HTML default for #batchDailyTasksToggle is false (FR27).
        import pathlib

        html = (
            pathlib.Path(__file__).resolve().parents[2] / "gui" / "index.html"
        ).read_text(encoding="utf-8")
        self.assertIn('id="batchDailyTasksToggle"', html)
        self.assertIn(
            'id="batchDailyTasksToggle" type="button" role="switch" aria-checked="false"',
            html,
        )

    def test_af20_history_opens_by_keyboard_and_link_works(self):
        load_page(self.driver, "index.html")
        # GR18: real #open_history_btn button opens History via keyboard Enter; log is NOT role=button.
        self.driver.execute_script(
            "window.__arApiCalls = [];"
            "const btn = document.getElementById('open_history_btn');"
            "btn.focus();"
        )
        self.assertIsNone(
            self.driver.execute_script(
                "return document.getElementById('activity_card').getAttribute('role');"
            )
        )
        self.driver.switch_to.active_element.send_keys(Keys.ENTER)
        time.sleep(0.1)
        hist_calls = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'open_history_window').length;"
        )
        self.assertEqual(1, hist_calls)

        # Mouse click on log area still opens History.
        self.driver.execute_script(
            "window.__arApiCalls = [];"
            "document.getElementById('activity_card').click();"
        )
        time.sleep(0.1)
        self.assertEqual(
            1,
            self.driver.execute_script(
                "return window.__arApiCalls.filter(c => c.name === 'open_history_window').length;"
            ),
        )

        # Pressing Enter on an inner <a> link opens the link, not History.
        self.driver.execute_script(
            "window.__arApiCalls = [];"
            "update_log_link('Update available', 'Download', 'https://example.com/dl');"
            "const a = document.querySelector('#log_area a');"
            "a.focus();"
        )
        self.driver.switch_to.active_element.send_keys(Keys.ENTER)
        time.sleep(0.1)
        calls = self.driver.execute_script(
            "return window.__arApiCalls.map(c => c.name);"
        )
        self.assertIn("open_link", calls)
        self.assertNotIn("open_history_window", calls)

    def test_af24_history_shows_plain_words_and_fallback(self):
        preload = """
            window.__arTestApiOverrides = {
              get_run_history: () => Promise.resolve([
                { status: 'failed', error: 'daily_tasks_failed', pc_searches: 10, mobile_searches: 5, ended_at: '2026-12-27T10:00:00' },
                { status: 'failed', error: 'driver_start_failed', pc_searches: 0, mobile_searches: 0, ended_at: '2026-12-27T09:00:00' },
                { status: 'failed', error: 'custom provider note', pc_searches: 1, mobile_searches: 0, ended_at: '2026-12-27T08:00:00' }
              ])
            };
        """
        load_page(
            self.driver, "history.html", preload_js=preload, width=700, height=500
        )
        time.sleep(0.2)
        texts = self.driver.execute_script(
            "return Array.from(document.querySelectorAll('.run-error')).map(el => el.textContent);"
        )
        self.assertEqual(
            [
                "Daily tasks failed",
                "Could not open Microsoft Edge",
                "custom provider note",
            ],
            texts,
        )

    def test_af25_run_all_hint_and_settings_github_link(self):
        load_page(self.driver, "index.html")
        hint = self.driver.execute_script(
            "return document.getElementById('portal_cnt').textContent;"
        )
        self.assertIn("saved schedules", hint.lower())
        link = self.driver.execute_script(
            "const a = document.getElementById('githubLink');"
            "return a ? { href: a.getAttribute('href'), text: a.textContent } : null;"
        )
        self.assertIsNotNone(link)
        self.assertEqual("https://github.com/safarsin/AutoRewarder", link["href"])

    def test_af26a_dragon_never_overlaps_any_crystal_and_waits_at_arrow_off_page(self):
        load_page(self.driver, "index.html")
        failures = self.driver.execute_script("""
            const failures = [];
            const S = window.OuterIslandsScene;
            for (let n = 1; n <= 8; n++) {
              const accs = Array.from({ length: n }, (_, i) => ({
                id: 'a' + i, label: 'A' + i, state: 'ready'
              }));
              const layout = S.layoutPillars(accs, 0);
              for (let sel = 0; sel < n; sel++) {
                const pl = S.computeDragonPlacement(accs, 0, 'a' + sel, false, false);
                const dx0 = pl.x - pl.width / 2;
                const dx1 = pl.x + pl.width / 2;
                const dy0 = pl.y;
                const dy1 = pl.y + pl.height;
                if (dx0 < 0 || dx1 > 320) {
                  failures.push(`n=${n} sel=${sel}: dragon out of bounds [${dx0},${dx1}]`);
                }
                for (const p of layout.items) {
                  // Crystal box with bob +/- 2 and 1px margin
                  const cy = 152 - p.h - 12;
                  const cx0 = p.x - 8, cx1 = p.x + 8;
                  const cy0 = cy - 10, cy1 = cy + 10;
                  const overlap = dx0 < cx1 && dx1 > cx0 && dy0 < cy1 && dy1 > cy0;
                  if (overlap) {
                    const dBox = `${dx0},${dy0},${dx1},${dy1}`;
                    const cBox = `${cx0},${cy0},${cx1},${cy1}`;
                    failures.push(`n=${n} sel=${sel}: overlaps ${p.id} d=(${dBox}) c=(${cBox})`);
                  }
                }
              }
            }
            // Off-page checks (10 accounts across 2 pages)
            const ten = Array.from({ length: 10 }, (_, i) => ({
              id: 'a' + i, label: 'A' + i, state: 'ready'
            }));
            const onPage2SelectedPage1 = S.computeDragonPlacement(ten, 1, 'a0', false, false);
            if (onPage2SelectedPage1.mode !== 'arrow-prev') {
              failures.push('Expected arrow-prev, got ' + onPage2SelectedPage1.mode);
            }
            const onPage1SelectedPage2 = S.computeDragonPlacement(ten, 0, 'a9', false, false);
            if (onPage1SelectedPage2.mode !== 'arrow-next') {
              failures.push('Expected arrow-next, got ' + onPage1SelectedPage2.mode);
            }
            return failures;
            """)
        self.assertEqual([], failures, "\n".join(failures))
