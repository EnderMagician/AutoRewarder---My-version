"""Baseline regression checks for K-1 (switches) and K-2 (black icons)."""

import time

from tests.gui.harness import (
    GuiTestCase,
    find_default_black_svgs,
    find_invisible_switches,
    load_page,
)


class BaselineGuiBugTests(GuiTestCase):
    def test_ac1_no_icon_paints_default_black(self):
        load_page(self.driver, "index.html")
        # Open the accounts modal so its icons render visibly.
        self.driver.execute_script(
            "if (typeof open_accounts_modal === 'function') open_accounts_modal();"
            "else { const b = document.getElementById('manageBtn'); if (b) b.click(); }"
        )
        time.sleep(0.25)
        bad = find_default_black_svgs(self.driver)
        self.assertEqual([], bad, f"Default-black SVG icons found: {bad}")

    def test_ac2_each_switch_shows_its_state(self):
        load_page(self.driver, "index.html")
        problems = find_invisible_switches(
            self.driver,
            "#dailyOnlyToggle, #batchDailyTasksToggle, #browser_visibility_btn",
        )
        self.assertEqual([], problems, f"Switches without visible UI: {problems}")
        for sel in (
            "#dailyOnlyToggle",
            "#batchDailyTasksToggle",
            "#browser_visibility_btn",
        ):
            before = self.driver.execute_script(
                "const el = document.querySelector(arguments[0]);"
                "return [el.getAttribute('role'), el.getAttribute('aria-checked'),"
                " document.getElementById('scene_canvas').toDataURL()];",
                sel,
            )
            self.assertEqual("switch", before[0], f"{sel} must have role=switch")
            self.assertIn(before[1], ("true", "false"), f"{sel} needs aria-checked")
            self.driver.execute_script(
                "document.querySelector(arguments[0]).click();", sel
            )
            time.sleep(0.1)
            after = self.driver.execute_script(
                "const el = document.querySelector(arguments[0]);"
                "return [el.getAttribute('aria-checked'),"
                " document.getElementById('scene_canvas').toDataURL()];",
                sel,
            )
            self.assertNotEqual(
                before[1], after[0], f"{sel} aria-checked did not toggle"
            )
            self.assertNotEqual(
                before[2], after[1], f"{sel} scene visual did not change on toggle"
            )
