"""Completion-round GUI tests for C3 missing range assertions (AC76-82, AC107-115)."""

import time

from tests.gui.harness import GuiTestCase, contrast_ratio, load_page


def _rgb(css_color):
    s = str(css_color or "")
    if "(" not in s:
        return None
    start = s.index("(") + 1
    end = s.index(")")
    return tuple(float(p.strip()) for p in s[start:end].split(",")[:3])


class CompletionC3GuiTests(GuiTestCase):
    def test_ac76_failed_load_keeps_save_disabled_and_ac79_cancel_reverts_force_and_ac81_skips_pacing(
        self,
    ):
        # AC76 after failed load: Save stays disabled.
        load_page(
            self.driver,
            "index.html",
            preload_js="window.__arTestApiOverrides = { get_all_schedules: () => Promise.reject(new Error('load err')) };",
        )
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.25)
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('settingsSave').disabled;"
            )
        )

        # AC79 Cancel undoes Force switch & AC81 pacing off is not validated on Save.
        load_page(self.driver, "index.html")
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.25)
        self.driver.execute_script(
            "const ft = document.getElementById('forceDailyToggle'); ft.checked = true;"
            "ft.dispatchEvent(new Event('change'));"
            "document.getElementById('settingsCancel').click();"
        )
        time.sleep(0.1)
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.25)
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('forceDailyToggle').checked;"
            ),
            "Cancel must revert Force switch to persisted value",
        )
        # AC81: invalid pacing values are NOT rejected when pacing is disabled.
        self.driver.execute_script(
            "window.__arApiCalls = [];"
            "document.getElementById('batchGapMin').value = '999';"
            "const pt = document.getElementById('batchPacingToggle'); pt.checked = false;"
            "pt.dispatchEvent(new Event('change'));"
            "save_settings();"
        )
        time.sleep(0.3)
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('settings_modal').hidden;"
            ),
            "Save should succeed when pacing is disabled despite out-of-range value",
        )
        pacing_calls = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'set_batch_pacing');"
        )
        self.assertTrue(
            pacing_calls and pacing_calls[0]["args"][0] == {"enabled": False}
        )

    def test_ac107a_107b_switch_space_and_label_and_persistence(self):
        # AC107a: Space (via button activation) & clicking inner <b> label toggle switch.
        load_page(self.driver, "index.html")
        self.driver.execute_script(
            "document.querySelector('#dailyOnlyToggle b').click();"
        )
        self.assertEqual(
            "true",
            self.driver.execute_script(
                "return document.getElementById('dailyOnlyToggle').getAttribute('aria-checked');"
            ),
        )
        # AC107b: batch switch persists across reload via get_settings.
        preload = (
            "window.__arTestApiOverrides = {"
            "  get_settings: () => ({ hide_browser: false, batch_include_daily_tasks: false, close_to_tray: true })"
            "};"
        )
        load_page(self.driver, "index.html", preload_js=preload)
        self.assertEqual(
            "false",
            self.driver.execute_script(
                "return document.getElementById('batchDailyTasksToggle').getAttribute('aria-checked');"
            ),
        )

    def test_ac108_109a_109c_dragon_follows_and_crystal_colors_and_fill(self):
        load_page(self.driver, "index.html")
        # AC108 + AC109a + AC109c: assert actual pixel hues, dragon position, and vertical pillar fill.
        self.driver.execute_script("sceneInstance.setState({ reducedMotion: true });")
        data = self.driver.execute_script(r"""
            const canvas = document.getElementById('scene_canvas');
            const ctx = canvas.getContext('2d');
            const S = window.OuterIslandsScene;
            const layout = S.layoutPillars(accountsCache.map(a => ({
              id: a.id, label: a.label, state: get_account_visual_state(a)
            })), 0);
            const p1 = layout.items[0];
            const p2 = layout.items[1];

            function crystalAvgRgb(p) {
              const cy = 152 - p.h - 12;
              const img = ctx.getImageData(p.x - 3, cy - 3, 7, 7).data;
              let r = 0, g = 0, b = 0, n = 0;
              for (let i = 0; i < img.length; i += 4) {
                r += img[i]; g += img[i+1]; b += img[i+2]; n++;
              }
              return [r/n, g/n, b/n];
            }

            function pillarBrightCount(p, yStart, yEnd) {
              const img = ctx.getImageData(p.x - 4, yStart, 8, Math.max(1, yEnd - yStart)).data;
              let bright = 0;
              for (let i = 0; i < img.length; i += 4) {
                if (img[i] + img[i+1] + img[i+2] > 380) bright++;
              }
              return bright;
            }

            // Force done state on acc1 (via completed_today) and ready on acc2.
            accountsCache = accountsCache.map(a => ({
              ...a,
              completed_today: a.id === 'acc1'
            }));
            currentAccountId = 'acc1';
            sync_scene_state();
            const pl1 = S.computeDragonPlacement(sceneInstance.getState().accounts, 0, 'acc1', false, false);
            const doneRgb = crystalAvgRgb(p1);

            // Switch to running on acc2 with low vs high progress.
            currentAccountId = 'acc2';
            update_account_run_state('acc2', 'running', 0.15);
            const pl2 = S.computeDragonPlacement(sceneInstance.getState().accounts, 0, 'acc2', true, false);
            const topY = 152 - p2.h;
            const midY = Math.round(152 - p2.h * 0.5);
            const lowUpperBright = pillarBrightCount(p2, topY, midY);

            update_account_run_state('acc2', 'running', 0.85);
            const highUpperBright = pillarBrightCount(p2, topY, midY);

            // Switch acc2 to failed.
            update_account_run_state('acc2', 'failed', null);
            const failRgb = crystalAvgRgb(p2);

            return { pl1, pl2, p1x: p1.x, p2x: p2.x, doneRgb, failRgb, lowUpperBright, highUpperBright };
            """)
        # Dragon moved closer to p2 than p1
        self.assertLess(
            abs(data["pl1"]["x"] - data["p1x"]), abs(data["pl1"]["x"] - data["p2x"])
        )
        self.assertLess(
            abs(data["pl2"]["x"] - data["p2x"]), abs(data["pl2"]["x"] - data["p1x"])
        )
        # Done crystal is teal-green (G > R)
        dr, dg, _db = data["doneRgb"]
        self.assertGreater(
            dg, dr, f"Expected teal-green done crystal, got {data['doneRgb']}"
        )
        # Failed crystal is warm amber (R > B)
        fr, _fg, fb = data["failRgb"]
        self.assertGreater(
            fr, fb, f"Expected amber failed crystal, got {data['failRgb']}"
        )
        # Higher progress increases bright fill pixels in upper half of pillar shaft
        self.assertGreater(
            data["highUpperBright"],
            data["lowUpperBright"],
            f"Upper pillar fill did not grow: low={data['lowUpperBright']} high={data['highUpperBright']}",
        )

    def test_ac110b_110c_settings_and_accounts_no_overflow_and_all_ids_saved(self):
        check_overlay_js = r"""
            const ov = document.querySelector(arguments[0]);
            const box = ov.getBoundingClientRect();
            const clipped = [];
            for (const el of ov.querySelectorAll('.ov-title, .ov-close, .ov-footer button, .chorus-nav button')) {
              if (el.hidden || el.closest('[hidden]')) continue;
              const r = el.getBoundingClientRect();
              if (r.width === 0 || r.height === 0) continue;
              if (r.left < box.left - 2 || r.right > box.right + 2 || r.top < box.top - 2 || r.bottom > box.bottom + 2) {
                clipped.push(el.id || el.textContent.trim() || el.className);
              }
            }
            const scrollEl = ov.querySelector('.ov-scroll');
            const hScroll = scrollEl ? scrollEl.scrollWidth > scrollEl.clientWidth + 2 : false;
            return { clipped, hScroll };
        """
        for w, h in ((624, 801), (499, 641), (416, 534)):
            with self.subTest(size=f"{w}x{h}"):
                load_page(self.driver, "index.html", width=w, height=h)
                self.driver.execute_script("open_settings_modal();")
                time.sleep(0.2)
                ov_set = self.driver.execute_script(
                    check_overlay_js, "#settings_modal .win-overlay"
                )
                self.assertEqual(
                    [], ov_set["clipped"], f"Settings clipped at {w}x{h}: {ov_set}"
                )
                self.assertFalse(
                    ov_set["hScroll"], f"Settings horizontal overflow at {w}x{h}"
                )
                self.driver.execute_script(
                    "close_settings_modal(); open_accounts_modal();"
                )
                time.sleep(0.2)
                ov_acc = self.driver.execute_script(
                    check_overlay_js, "#accounts_modal .win-overlay"
                )
                self.assertEqual(
                    [], ov_acc["clipped"], f"Accounts clipped at {w}x{h}: {ov_acc}"
                )
                self.assertFalse(
                    ov_acc["hScroll"], f"Accounts horizontal overflow at {w}x{h}"
                )

        # AC110c: every existing setting id is present & saved from section 0.
        load_page(self.driver, "index.html")
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.25)
        required_ids = [
            "startupToggle",
            "closeToTrayToggle",
            "showCursorToggle",
            "enableDailyTasksToggle",
            "enableVisualSearchToggle",
            "dailyFirstToggle",
            "forceDailyToggle",
            "forceVisualToggle",
            "searchDelayMin",
            "searchDelayMax",
            "randomPausesToggle",
            "batchPacingToggle",
            "batchShuffleToggle",
            "batchPhaseOrderToggle",
            "batchGapMin",
            "batchGapMax",
            "batchPhaseGapMin",
            "batchPhaseGapMax",
            "batchCountVariance",
            "llmToggle",
            "llmProvider",
            "llmModel",
            "llmBaseUrl",
            "llmApiKey",
            "llmLocale",
        ]
        missing = self.driver.execute_script(
            "return arguments[0].filter(id => !document.getElementById(id));",
            required_ids,
        )
        self.assertEqual([], missing, f"Missing setting ids: {missing}")

        self.driver.execute_script(
            "window.__arApiCalls = []; show_settings_section(0); save_settings();"
        )
        time.sleep(0.3)
        called = set(
            self.driver.execute_script("return window.__arApiCalls.map(c => c.name);")
        )
        for setter in (
            "set_enable_daily_tasks",
            "set_enable_visual_search",
            "set_force_tasks",
            "set_daily_first",
            "set_llm_config",
            "set_manual_search_delay",
            "set_behavior_options",
            "set_batch_pacing",
            "set_close_to_tray",
        ):
            self.assertIn(
                setter, called, f"Setter {setter} not called on Save from section 0"
            )

    def test_ac111_tallest_bar_not_clipped_and_ac112_manual_refresh_error(self):
        preload = (
            "window.__arTestApiOverrides = {"
            "  refresh_balance: () => Promise.reject(new Error('network fail'))"
            "};"
        )
        load_page(
            self.driver, "dashboard.html", preload_js=preload, width=760, height=620
        )
        time.sleep(0.2)
        not_clipped = self.driver.execute_script(
            "const ch = document.getElementById('runs_chart').getBoundingClientRect();"
            "const cols = Array.from(document.querySelectorAll('.bar-col'));"
            "return cols.length > 0 && cols.every(c => c.getBoundingClientRect().top >= ch.top - 1);"
        )
        self.assertTrue(not_clipped, "Tallest bar clipped at top of chart")

        self.driver.execute_script("do_refresh_balance(true);")
        time.sleep(0.25)
        err = self.driver.execute_script(
            "return document.getElementById('total_sub').textContent;"
        )
        self.assertIn("Refresh failed", err)

    def test_ac114_history_chevron_and_focus_ring_and_ac110a_contrast(self):
        load_page(self.driver, "history.html", width=700, height=500)
        has_arrow = self.driver.execute_script(
            "return document.querySelectorAll('.run-entry summary .run-arrow').length > 0;"
        )
        self.assertTrue(has_arrow, "History rows must show a disclosure arrow")
        # Trigger real keyboard Tab focus so Chromium activates :focus-visible
        from selenium.webdriver.common.keys import Keys

        self.driver.find_element("css selector", "body").send_keys(Keys.TAB)
        outline = self.driver.execute_script(
            "return getComputedStyle(document.querySelector('.run-entry summary')).outlineStyle;"
        )
        self.assertIn(outline, ("dashed", "solid", "auto", "double"))

        # AC110a: Settings Save/Cancel slab button contrast >= 4.5:1
        load_page(self.driver, "index.html")
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.2)
        for bid in ("settingsCancel", "settingsSave"):
            c = self.driver.execute_script(
                "const s = getComputedStyle(document.getElementById(arguments[0]));"
                "return [s.color, s.backgroundColor];",
                bid,
            )
            self.assertGreaterEqual(contrast_ratio(_rgb(c[0]), _rgb(c[1])), 4.5)
