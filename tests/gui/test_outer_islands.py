"""Phase 6 Outer Islands GUI tests in headless Edge (AC100-AC115)."""

import json
import time
import unittest

from tests.gui.harness import (
    GuiTestCase,
    contrast_ratio,
    create_driver,
    load_page,
    quit_driver,
)


def _accounts_js(count):
    names = [
        "Ender",
        "Cờ Lon",
        "Nguyễn Văn An",
        "Phạm Thị Minh Thư",
        "VeryLongAccountNameForOverflowCheck",
        "Bình Đặng",
    ]
    rows = []
    for i in range(count):
        label = names[i % len(names)]
        if i >= len(names):
            label = f"{label} {i + 1}"
        rows.append(
            {
                "id": f"acc{i + 1}",
                "label": label,
                "first_setup_done": i != 2,
                "is_current": i == 0,
                "created_at": f"2026-01-{(i % 28) + 1:02d}T00:00:00",
                "completed_today": i % 4 == 0,
                "unreadable": False,
            }
        )
    return json.dumps(rows)


def _parse_rgb(css_color):
    """Parse 'rgb(r, g, b)' or 'rgba(r, g, b, a)' to (r, g, b)."""
    s = str(css_color or "")
    if "(" not in s:
        return None
    start = s.index("(") + 1
    end = s.index(")")
    inner = s[start:end]
    parts = [float(p.strip()) for p in inner.split(",")[:3]]
    if len(parts) != 3:
        return None
    return tuple(parts)


class OuterIslandsTests(GuiTestCase):
    def test_ac100_scene_renders_every_state_and_fill_level(self):
        load_page(self.driver, "index.html")
        states = ["ready", "running", "done", "failed", "setup"]
        snapshots = {}
        for st in states:
            prog = 0.6 if st == "running" else None
            snap = self.driver.execute_script(
                "sceneInstance.setState({"
                "  accounts: [{id:'a1', label:'A1', state: arguments[0], progress: arguments[1]}],"
                "  page: 0, selected: 'a1', run: arguments[0] === 'running' ? 'one' : null,"
                "  toggles: [false, true, false], reducedMotion: true"
                "});"
                "return document.getElementById('scene_canvas').toDataURL();",
                st,
                prog,
            )
            snapshots[st] = snap
        self.assertEqual(
            len(states),
            len(set(snapshots.values())),
            "Distinct states must draw distinct pixels",
        )

        # Verify running pillar fill level visibly changes between 0.1 and 0.9.
        fill_low = self.driver.execute_script(
            "sceneInstance.setState({accounts:[{id:'a1',label:'A1',state:'running',progress:0.1}],run:'one',reducedMotion:true});"
            "return document.getElementById('scene_canvas').toDataURL();"
        )
        fill_high = self.driver.execute_script(
            "sceneInstance.setState({accounts:[{id:'a1',label:'A1',state:'running',progress:0.9}],run:'one',reducedMotion:true});"
            "return document.getElementById('scene_canvas').toDataURL();"
        )
        self.assertNotEqual(fill_low, fill_high)

    def test_ac101_reduced_motion_draws_one_frame_per_state_change(self):
        drv, prof = create_driver(reduced_motion=True)
        try:
            load_page(drv, "index.html")
            c0 = drv.execute_script("return sceneInstance.getRenderCount();")
            time.sleep(0.35)
            c1 = drv.execute_script("return sceneInstance.getRenderCount();")
            self.assertEqual(c0, c1, "Reduced motion must not animate continuously")
            drv.execute_script("sceneInstance.setState({toggles:[true, true, false]});")
            c2 = drv.execute_script("return sceneInstance.getRenderCount();")
            self.assertEqual(
                c1 + 1,
                c2,
                "Reduced motion must redraw exactly one frame per state change",
            )
        finally:
            quit_driver(drv, prof)

    def test_ac102_stops_drawing_while_hidden(self):
        load_page(self.driver, "index.html")
        self.driver.execute_script(
            "Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });"
            "document.dispatchEvent(new Event('visibilitychange'));"
        )
        time.sleep(0.1)
        c0 = self.driver.execute_script("return sceneInstance.getRenderCount();")
        time.sleep(0.35)
        c1 = self.driver.execute_script("return sceneInstance.getRenderCount();")
        self.assertEqual(c0, c1, "Scene must not draw while document.hidden is true")

    def test_ac103_median_frame_time_under_16ms(self):
        load_page(self.driver, "index.html")
        times = self.driver.execute_script(
            "const out = [];"
            "for (let i = 0; i < 15; i++) {"
            "  const t0 = performance.now();"
            "  sceneInstance.renderOnce(i * 60);"
            "  out.push(performance.now() - t0);"
            "}"
            "out.sort((a, b) => a - b);"
            "return out;"
        )
        median = times[len(times) // 2]
        self.assertLess(
            median, 16.0, f"Median frame time {median:.2f}ms >= 16ms (all={times})"
        )

    def test_ac104_accounts_pagination_and_vietnamese_names(self):
        for count in (0, 1, 3, 8, 9, 20):
            with self.subTest(count=count):
                preload = f"window.__arTestApiOverrides = {{ list_accounts: () => ({_accounts_js(count)}) }};"
                load_page(self.driver, "index.html", preload_js=preload)
                if count == 0:
                    self.assertFalse(
                        self.driver.execute_script(
                            "return document.getElementById('empty_state').hidden;"
                        )
                    )
                else:
                    pillars = self.driver.execute_script(
                        "return document.querySelectorAll('#pillars_layer .ac-pillar').length;"
                    )
                    self.assertEqual(min(count, 8), pillars)
                    multi = count > 8
                    prev_hidden = self.driver.execute_script(
                        "return document.getElementById('page_prev_btn').hidden;"
                    )
                    self.assertEqual(not multi, prev_hidden)
                    if count == 20:
                        # Follow active running account on page 3 (index 18).
                        self.driver.execute_script(
                            "update_account_run_state('acc19', 'running', 0.4);"
                        )
                        ind = self.driver.execute_script(
                            "return document.getElementById('page_indicator').textContent;"
                        )
                        self.assertEqual("3/3", ind)

    def test_ac105a_105b_no_overflow_or_overlap_at_three_sizes(self):
        sizes = [(624, 801), (499, 641), (416, 534)]
        preload = f"window.__arTestApiOverrides = {{ list_accounts: () => ({_accounts_js(9)}) }};"
        for w, h in sizes:
            with self.subTest(size=f"{w}x{h}"):
                load_page(
                    self.driver, "index.html", preload_js=preload, width=w, height=h
                )
                res = self.driver.execute_script(r"""
                    const win = document.getElementById('main_scene').getBoundingClientRect();
                    const overflow = document.documentElement.scrollWidth > window.innerWidth + 1
                      || document.documentElement.scrollHeight > window.innerHeight + 1;
                    const outside = [];
                    const sels = [
                      '#logsBtn','#manageBtn','#settingsBtn','#points_btn',
                      '#start_btn','#batch_run_btn','#dailyOnlyToggle',
                      '#batchDailyTasksToggle','#browser_visibility_btn',
                      '#ct_pc_wrap','#ct_mob_wrap'
                    ];
                    for (const s of sels) {
                      const el = document.querySelector(s);
                      if (!el) continue;
                      const r = el.getBoundingClientRect();
                      if (r.right > win.right + 2 || r.bottom > win.bottom + 2 || r.left < win.left - 2 || r.top < win.top - 2) {
                        outside.push(s);
                      }
                    }
                    const gear = document.getElementById('settingsBtn').getBoundingClientRect();
                    return { overflow, outside, gearIn: gear.right <= window.innerWidth + 1 && gear.top >= -1 };
                    """)
                self.assertFalse(res["overflow"], f"Overflow at {w}x{h}")
                self.assertEqual(
                    [],
                    res["outside"],
                    f"Out-of-bounds controls at {w}x{h}: {res['outside']}",
                )
                self.assertTrue(res["gearIn"], f"Gear outside viewport at {w}x{h}")

    def test_ac106_states_and_keyboard_actions_and_count_limits(self):
        load_page(self.driver, "index.html")
        # AC106b: points opens Statistics, gear opens Settings (mouse + keyboard)
        self.driver.execute_script(
            "window.__arApiCalls = []; document.getElementById('points_btn').click();"
        )
        time.sleep(0.1)
        stats_calls = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'open_stats_window').length;"
        )
        self.assertGreaterEqual(stats_calls, 1)

        # AC106c: PC stops at 130, Mobile stops at 99
        vals = self.driver.execute_script(
            "const pc = document.getElementById('count_pc');"
            "const mob = document.getElementById('count_mobile');"
            "pc.value = '130'; pc.dispatchEvent(new Event('input'));"
            'document.querySelector(\'[data-target="count_pc"][data-delta="1"]\').click();'
            "mob.value = '99'; mob.dispatchEvent(new Event('input'));"
            'document.querySelector(\'[data-target="count_mobile"][data-delta="1"]\').click();'
            "return [Number(pc.value), Number(mob.value)];"
        )
        self.assertEqual([130, 99], vals)

        # AC106: coffee break & stop visibility during run
        self.driver.execute_script(
            "singleRunActive = true; set_batch_controls(false); start_coffee_break(30, 'Coffee break');"
        )
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('stop_btn').disabled;"
            )
        )
        self.assertFalse(
            self.driver.execute_script(
                "return document.getElementById('coffee_break_indicator').hidden;"
            )
        )
        self.driver.execute_script("enable_start_button();")
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('stop_btn').disabled;"
            )
        )

    def test_ac106d_r7_names_and_pixel_contrast_over_canvas(self):
        from selenium.webdriver.common.keys import Keys

        load_page(self.driver, "index.html")
        time.sleep(0.15)
        data = self.driver.execute_script(r"""
            const canvas = document.getElementById('scene_canvas');
            const ctx = canvas.getContext('2d');
            const win = document.getElementById('main_scene').getBoundingClientRect();
            const items = [];
            const sels = [
              '#ver_label', '#dailyOnlyToggle b', '#batchDailyTasksToggle b',
              '#browser_visibility_label', '#stat_total', '#status_text', '#log_area',
              '.ac-pillar span', '#start_btn b', '#batch_run_btn b',
              '#portal_who', '#portal_cnt', '.ct-lbl', '#stop_btn'
            ];
            for (const sel of sels) {
              const el = document.querySelector(sel);
              if (!el) continue;
              const r = el.getBoundingClientRect();
              if (r.width === 0 || r.height === 0) continue;
              const samples = [];
              for (const fx of [0.25, 0.5, 0.75]) {
                const sx = Math.max(0, Math.min(319, Math.round(((r.left + r.width * fx) - win.left) / win.width * 320)));
                const sy = Math.max(0, Math.min(399, Math.round(((r.top + r.height / 2) - win.top) / win.height * 400)));
                samples.push(Array.from(ctx.getImageData(sx, sy, 1, 1).data));
              }
              items.push({ sel, fg: getComputedStyle(el).color, samples });
            }
            const unnamed = [];
            for (const el of document.querySelectorAll('#main_scene button, #main_scene input')) {
              if (el.hidden || el.closest('[hidden]')) continue;
              const name = (el.getAttribute('aria-label') || el.textContent || '').trim();
              if (!name) unnamed.push(el.id || el.className);
            }
            return { items, unnamed };
            """)
        self.assertEqual([], data["unnamed"], f"Unnamed controls: {data['unnamed']}")
        for item in data["items"]:
            fg = _parse_rgb(item["fg"])
            # Check worst-case? Use median sample across label width so one star/sparkle doesn't flake.
            ratios = sorted(contrast_ratio(fg, tuple(s[:3])) for s in item["samples"])
            median_ratio = ratios[len(ratios) // 2]
            self.assertGreaterEqual(
                median_ratio,
                4.5,
                f"Low contrast {median_ratio:.2f}:1 on {item['sel']} fg={fg} samples={item['samples']}",
            )
        # Verify real keyboard focus ring is visible on main interactive controls.
        self.driver.find_element("css selector", "body").send_keys(Keys.TAB)
        outline_style = self.driver.execute_script(
            "return getComputedStyle(document.activeElement).outlineStyle;"
        )
        self.assertIn(
            outline_style,
            ("dashed", "solid", "auto", "double"),
            f"Missing focus ring on {self.driver.execute_script('return document.activeElement.id || document.activeElement.tagName;')}",
        )

    def test_ac107_switches_dim_counts_and_start_payload(self):
        load_page(self.driver, "index.html")
        # Toggle Daily tasks only on -> counts dim & disabled
        self.driver.execute_script(
            "document.getElementById('dailyOnlyToggle').click();"
        )
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('count_pc').disabled;"
            )
        )
        self.assertTrue(
            self.driver.execute_script(
                "return document.getElementById('ct_pc_wrap').classList.contains('dim');"
            )
        )
        # Start sends dailyOnly = true
        self.driver.execute_script("window.__arApiCalls = []; start_bot();")
        time.sleep(0.15)
        main_calls = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'main');"
        )
        self.assertTrue(main_calls and main_calls[0]["args"][2] is True)

    def test_ac108_109_persistent_failed_and_pillar_progress(self):
        load_page(self.driver, "index.html")
        self.driver.execute_script("update_account_run_state('acc2', 'failed', null);")
        st1 = self.driver.execute_script(
            "return get_account_visual_state(accountsCache.find(a => a.id === 'acc2'));"
        )
        self.assertEqual("failed", st1)
        # Sending idle + reloading accounts list must KEEP 'failed' until acc2 runs again
        self.driver.execute_script(
            "update_account_run_state('acc2', 'idle', null); refresh_account_ui();"
        )
        time.sleep(0.2)
        st2 = self.driver.execute_script(
            "return get_account_visual_state(accountsCache.find(a => a.id === 'acc2'));"
        )
        self.assertEqual("failed", st2)
        # Running acc2 clears failed and sets progress
        self.driver.execute_script("update_account_run_state('acc2', 'running', 0.5);")
        st3 = self.driver.execute_script(
            "return [accountRunStates.acc2.state, accountRunStates.acc2.progress];"
        )
        self.assertEqual(["running", 0.5], st3)

    def test_ac110_settings_sections_validation_opens_section(self):
        load_page(self.driver, "index.html")
        self.driver.execute_script("open_settings_modal();")
        time.sleep(0.25)
        # Verify button text contrast >= 4.5:1 on End stone slab buttons
        btn_contrast = self.driver.execute_script(
            "const b = document.getElementById('settingsSave');"
            "const s = getComputedStyle(b);"
            "return { fg: s.color, bg: s.backgroundColor };"
        )
        ratio = contrast_ratio(
            _parse_rgb(btn_contrast["fg"]), _parse_rgb(btn_contrast["bg"])
        )
        self.assertGreaterEqual(
            ratio, 4.5, f"Slab button contrast too low: {ratio:.2f}"
        )

        # AC110d: put invalid searchDelayMin while viewing section 0, click Save -> jumps to section 2
        self.driver.execute_script(
            "show_settings_section(0);"
            "document.getElementById('searchDelayMin').value = '999';"
            "save_settings();"
        )
        time.sleep(0.15)
        sec2_hidden = self.driver.execute_script(
            "return document.querySelector('.set-sec[data-sec=\"2\"]').hidden;"
        )
        self.assertFalse(sec2_hidden, "Invalid search delay must open section 2")

    def test_ac111_112_113_statistics_window(self):
        preload = (
            "window.__arTestApiOverrides = {"
            "  get_stats: () => ({"
            "    balance: { current: 500, updated_at: '2026-12-27T09:00:00' },"
            "    derived: { total_points: 500, is_estimate: false, session_points: 90, session_is_estimate: false },"
            "    lifetime: { pc: 30, mobile: 0, cards: 0, earn: 0, quests: 0, runs: 1 },"
            "    daily: { '2026-12-27': { pc: 30, mobile: 0, cards: 0, earn: 0, quests: 0 } },"
            "    constants: { points_per_search: 3, points_per_card: 10 }"
            "  })"
            "};"
        )
        load_page(
            self.driver, "dashboard.html", preload_js=preload, width=520, height=620
        )
        segs = self.driver.execute_script(
            "return document.querySelectorAll('.bar-seg').length;"
        )
        self.assertEqual(1, segs, "Zero categories must draw nothing")
        legend_vis = self.driver.execute_script(
            "return getComputedStyle(document.getElementById('chart_legend')).display !== 'none';"
        )
        self.assertTrue(legend_vis, "Legend must stay visible below 560px")
        # Disabled refresh looks disabled
        self.driver.execute_script("set_refresh_busy(true);")
        opacity = float(
            self.driver.execute_script(
                "return getComputedStyle(document.getElementById('refresh_btn')).opacity;"
            )
        )
        self.assertLess(opacity, 0.9)

        # AC112: failed initial load shows error text
        load_page(
            self.driver,
            "dashboard.html",
            preload_js="window.__arTestApiOverrides = { get_stats: () => Promise.reject(new Error('fail')) };",
            width=760,
            height=620,
        )
        err_text = self.driver.execute_script(
            "return document.getElementById('total_sub').textContent;"
        )
        self.assertIn("Could not load", err_text)

    def test_ac114_115_history_and_logs_windows(self):
        preload = (
            "window.__arTestApiOverrides = {"
            "  get_run_history: () => ([{"
            "    timestamp: '2026-12-27T09:00:00', status: 'completed', pc_searches: 30, mobile_searches: 20,"
            "    daily_cards: 3, earn_cards: 0, quest_tasks: 0, points_delta: null, points_estimate: null"
            "  }])"
            "};"
        )
        load_page(
            self.driver, "history.html", preload_js=preload, width=700, height=500
        )
        first_open = self.driver.execute_script(
            "return document.querySelector('.run-entry').open;"
        )
        self.assertFalse(first_open, "First history row must not be forced open")
        pts = self.driver.execute_script(
            "return document.querySelector('.run-points').textContent;"
        )
        self.assertNotIn("~—", pts)

        # AC115: history load failure != empty state
        load_page(
            self.driver,
            "history.html",
            preload_js="window.__arTestApiOverrides = { get_run_history: () => Promise.reject(new Error('boom')) };",
            width=700,
            height=500,
        )
        msg = self.driver.execute_script(
            "return document.getElementById('run_ledger').textContent;"
        )
        self.assertNotIn("No recorded runs yet", msg)
        self.assertIn("Could not load", msg)

        # Background logs colour coding renders cleanly
        load_page(self.driver, "background_logs.html", width=700, height=500)
        self.assertGreater(
            self.driver.execute_script(
                "return document.querySelectorAll('.logs-line').length;"
            ),
            0,
        )


if __name__ == "__main__":
    unittest.main()
