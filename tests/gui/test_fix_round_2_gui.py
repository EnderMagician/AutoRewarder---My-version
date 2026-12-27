"""Fix round 2 TDD GUI tests: GR1, GR6, GR7, GR8 (page), GR15, GR16, GR18, GR20."""

import time

from tests.gui.harness import GuiTestCase, load_page


class FixRound2GuiTests(GuiTestCase):
    def test_ag1a_unreadable_settings_row_disabled_and_excluded_from_save(self):
        preload = """
            window.__arTestApiOverrides = {
              get_all_schedules: () => Promise.resolve([
                {
                  id: 'a1',
                  label: 'Locked Acc',
                  first_setup_done: false,
                  unreadable: true,
                  schedule: null,
                  dashboard_variant: 'auto',
                  search_profile: 'auto'
                },
                {
                  id: 'a2',
                  label: 'Healthy Acc',
                  first_setup_done: true,
                  unreadable: false,
                  schedule: {
                    enabled: true,
                    advancedScheduling: false,
                    runDuration: 3,
                    queriesPerHour: 10,
                    queries_pc: 30,
                    queries_mobile: 20,
                    run_time: '09:00'
                  },
                  dashboard_variant: 'auto',
                  search_profile: 'auto'
                }
              ])
            };
        """
        load_page(self.driver, "index.html", preload_js=preload)
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.25)

        card_info = self.driver.execute_script(
            "const card = document.querySelector('.schedule-card[data-id=\"a1\"]');"
            "const status = card.querySelector('.schedule-card-status').textContent;"
            "const enabledControls = Array.from(card.querySelectorAll('input, select, button'))"
            "  .filter(el => !el.disabled).map(el => el.className || el.tagName);"
            "return { status, enabledControls };"
        )
        self.assertIn("Account data could not be read", card_info["status"])
        self.assertNotIn("Setup pending", card_info["status"])
        self.assertEqual([], card_info["enabledControls"], card_info)

        # Save must send NO set_schedule, set_dashboard_variant, or set_search_profile for a1.
        self.driver.execute_script("window.__arApiCalls = []; save_settings();")
        time.sleep(0.3)
        bad_calls = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => "
            "  ['set_schedule', 'set_dashboard_variant', 'set_search_profile'].includes(c.name)"
            "  && c.args[0] === 'a1'"
            ");"
        )
        self.assertEqual(
            [], bad_calls, f"Unexpected save calls for unreadable a1: {bad_calls}"
        )

    def test_ag6_single_run_reloads_accounts_and_daily_only_stays_ready(self):
        preload = """
            window.__arListCalls = 0;
            window.__arAcc1Done = false;
            window.__arTestApiOverrides = {
              list_accounts: () => {
                window.__arListCalls += 1;
                return [
                  { id: 'acc1', label: 'One', first_setup_done: true, is_current: true, completed_today: window.__arAcc1Done }
                ];
              },
              main: () => {
                window.__arAcc1Done = true;
                update_account_run_state('acc1', 'running', 0);
                update_account_run_state('acc1', 'done', 1);
                enable_start_button();
                return Promise.resolve({ completed: true, stopped: false, error: null });
              }
            };
        """
        load_page(self.driver, "index.html", preload_js=preload)
        time.sleep(0.15)
        before_calls = self.driver.execute_script("return window.__arListCalls;")
        self.driver.execute_script("start_bot();")
        time.sleep(0.25)
        after = self.driver.execute_script(
            "return { calls: window.__arListCalls, state: get_account_visual_state(accountsCache[0]) };"
        )
        self.assertGreater(
            after["calls"], before_calls, "Single run end must reload account list"
        )
        self.assertEqual("done", after["state"])

        self.driver.execute_script(
            "window.__arAcc1Done = false;"
            "singleRunActive = true;"
            "update_account_run_state('acc1', 'running', null);"
            "update_account_run_state('acc1', 'done', null);"
            "enable_start_button();"
        )
        time.sleep(0.2)
        d_state = self.driver.execute_script(
            "return get_account_visual_state(accountsCache[0]);"
        )
        self.assertEqual("ready", d_state)

    def test_ag7_local_date_rollover_utc_plus_7_and_utc_minus_8_and_same_day(self):
        load_page(self.driver, "index.html")
        res = self.driver.execute_script("""
            if (typeof local_iso_date !== 'function') return { missing: true };
            const makeFakeDate = (y, m, d, utcIso) => ({
              getFullYear: () => y,
              getMonth: () => m - 1,
              getDate: () => d,
              toISOString: () => utcIso,
            });
            const d1_plus7 = makeFakeDate(2026, 12, 27, '2026-12-27T16:59:59.000Z');
            const d2_plus7 = makeFakeDate(2026, 12, 28, '2026-12-27T17:00:01.000Z');
            const d1_minus8 = makeFakeDate(2026, 12, 27, '2026-12-28T02:00:00.000Z');
            const d2_minus8 = makeFakeDate(2026, 12, 28, '2026-12-28T16:00:00.000Z');
            const d3_same = makeFakeDate(2026, 12, 28, '2026-12-28T20:00:00.000Z');
            return {
              missing: false,
              p7_1: local_iso_date(d1_plus7),
              p7_2: local_iso_date(d2_plus7),
              m8_1: local_iso_date(d1_minus8),
              m8_2: local_iso_date(d2_minus8),
              same: local_iso_date(d3_same),
            };
            """)
        self.assertFalse(res.get("missing"), "Missing local_iso_date() helper")
        self.assertEqual("2026-12-27", res["p7_1"])
        self.assertEqual("2026-12-28", res["p7_2"])
        self.assertEqual("2026-12-27", res["m8_1"])
        self.assertEqual("2026-12-28", res["m8_2"])
        self.assertEqual("2026-12-28", res["same"])

        rollover = self.driver.execute_script("""
            if (typeof check_date_rollover !== 'function') return { missing: true };
            let calls = 0;
            const origRefresh = refresh_account_ui;
            refresh_account_ui = () => { calls += 1; };
            _lastKnownDate = '2026-12-27';
            accountRunStates['acc1'] = { state: 'done', progress: 1 };
            check_date_rollover({ getFullYear: () => 2026, getMonth: () => 11, getDate: () => 27 });
            const callsSame = calls;
            check_date_rollover({ getFullYear: () => 2026, getMonth: () => 11, getDate: () => 28 });
            const callsDiff = calls;
            const clearedDone = !accountRunStates['acc1'];
            refresh_account_ui = origRefresh;
            return { missing: false, callsSame, callsDiff, clearedDone };
            """)
        self.assertFalse(rollover.get("missing"), "Missing check_date_rollover()")
        self.assertEqual(0, rollover["callsSame"])
        self.assertEqual(1, rollover["callsDiff"])
        self.assertTrue(rollover["clearedDone"])

    # ---- GR8 (page): half steps on max fields, GitHub link click, schedule arrow ----
    def test_gr8_half_steps_on_max_fields_and_github_click_and_schedule_arrow(self):
        load_page(self.driver, "index.html")
        max_info = self.driver.execute_script(
            "const dm = document.getElementById('searchDelayMax');"
            "const gm = document.getElementById('batchGapMax');"
            "dm.value = '1.5'; gm.value = '2.5';"
            "return { dmStep: dm.getAttribute('step'), dmOk: dm.checkValidity(), "
            "gmStep: gm.getAttribute('step'), gmOk: gm.checkValidity() };"
        )
        self.assertEqual("0.5", max_info["dmStep"])
        self.assertTrue(max_info["dmOk"])
        self.assertEqual("0.5", max_info["gmStep"])
        self.assertTrue(max_info["gmOk"])

        # Clicking GitHub link opens it via pywebview.api.open_link.
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.25)
        self.driver.execute_script(
            "window.__arApiCalls = []; document.getElementById('githubLink').click();"
        )
        time.sleep(0.1)
        link_calls = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'open_link').map(c => c.args[0]);"
        )
        self.assertEqual(["https://github.com/safarsin/AutoRewarder"], link_calls)

        # Schedule chevron rotates 180deg (matrix(-1, 0, 0, -1, 0, 0)) when expanded.
        self.driver.execute_script("show_settings_section(5);")
        time.sleep(0.15)
        t_closed = self.driver.execute_script(
            "return getComputedStyle(document.querySelector('.schedule-card-chev')).transform;"
        )
        self.driver.execute_script(
            "document.querySelector('.schedule-card-trigger').click();"
        )
        time.sleep(0.1)
        t_open = self.driver.execute_script(
            "return getComputedStyle(document.querySelector('.schedule-card-chev')).transform;"
        )
        self.assertNotEqual(t_closed, t_open)
        self.assertIn("matrix(-1", t_open)

    # ---- GR15: Failed single run shows reason on pillar, Accounts row, and toast ----
    def test_ag15_failed_single_run_shows_reason_until_rerun(self):
        preload = """
            window.__arTestApiOverrides = {
              main: () => Promise.resolve({ completed: false, stopped: false, error: 'marker_not_saved' })
            };
        """
        load_page(self.driver, "index.html", preload_js=preload)
        self.driver.execute_script("start_bot();")
        time.sleep(0.25)
        toast = self.driver.execute_script(
            "const t = document.querySelector('.toast .toast-msg'); return t ? t.textContent : '';"
        )
        self.assertIn("completion marker not saved", toast.lower())
        pillar_title = self.driver.execute_script(
            "const p = document.querySelector('.ac-pillar.selected'); return p ? p.title : '';"
        )
        self.assertIn("completion marker not saved", pillar_title.lower())

    # ---- GR18: Log area is NOT role=button; real Open run history button exists beside it ----
    def test_ag18_real_history_button_not_wrapping_log(self):
        load_page(self.driver, "index.html")
        info = self.driver.execute_script(
            "const card = document.getElementById('activity_card');"
            "const btn = document.getElementById('open_history_btn');"
            "return {"
            "  cardRole: card ? card.getAttribute('role') : null,"
            "  btnTag: btn ? btn.tagName : null,"
            "  btnLabel: btn ? (btn.getAttribute('aria-label') || btn.textContent).trim() : '',"
            "  btnInsideLog: card && btn ? card.contains(btn) : null"
            "};"
        )
        self.assertIsNone(info["cardRole"], "activity_card must not have role=button")
        self.assertEqual("BUTTON", info["btnTag"], "Missing real #open_history_btn")
        self.assertIn("history", info["btnLabel"].lower())
        self.assertFalse(info["btnInsideLog"])

    # ---- GR1 sweep: a locked settings.json must never let Save write defaults ----
    def test_ag1c_locked_global_settings_block_save(self):
        preload = """
            window.__arTestApiOverrides = {
              is_settings_readable: () => Promise.resolve(false)
            };
        """
        load_page(self.driver, "index.html", preload_js=preload)
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.3)
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('settingsSave').disabled;"
            )
        )
        self.driver.execute_script("window.__arApiCalls = []; save_settings();")
        time.sleep(0.2)
        writes = self.driver.execute_script(
            "return window.__arApiCalls.map(c => c.name)"
            ".filter(n => n.startsWith('set_'));"
        )
        self.assertEqual([], writes)
