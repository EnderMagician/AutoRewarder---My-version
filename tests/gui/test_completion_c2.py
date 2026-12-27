"""Completion-round GUI tests for C2: AC73, AC74, AC84, AC88, AC90."""

import time

from tests.gui.harness import GuiTestCase, load_page


class CompletionC2Tests(GuiTestCase):
    def test_ac73_every_account_call_shows_error_on_rejection(self):
        """switch, create, rename, rerun_setup, delete each show an error toast on rejection."""
        cases = [
            (
                "switch_account",
                "acc2",
                "Could not switch account",
                "document.querySelectorAll('#pillars_layer .ac-pillar')[1].click();",
            ),
            (
                "create_account",
                None,
                "Could not create account",
                "prompt_and_create_account(); setTimeout(() => document.getElementById('modal_confirm').click(), 20);",
            ),
            (
                "rename_account",
                None,
                "Rename failed",
                "open_accounts_modal(); setTimeout(() => {"
                " document.querySelector('#accounts_list .icon-btn[title=\"Rename\"]').click();"
                " setTimeout(() => document.getElementById('modal_confirm').click(), 20); }, 20);",
            ),
            (
                "rerun_setup",
                None,
                "Setup could not be started",
                "open_accounts_modal(); setTimeout(() =>"
                " document.querySelector('#accounts_list .icon-btn[title*=\"setup\" i]').click(), 20);",
            ),
            (
                "delete_account",
                None,
                "Delete failed",
                "open_accounts_modal(); setTimeout(() => {"
                " document.querySelector('#accounts_list .icon-btn.danger').click();"
                " setTimeout(() => document.getElementById('modal_confirm').click(), 20); }, 20);",
            ),
        ]
        for api_name, _arg, expected_msg, trigger_js in cases:
            with self.subTest(api_name=api_name):
                preload = (
                    "window.__arTestApiOverrides = {"
                    f"  {api_name}: () => Promise.reject(new Error('boom'))"
                    "};"
                )
                load_page(self.driver, "index.html", preload_js=preload)
                self.driver.execute_script(trigger_js)
                time.sleep(0.35)
                toasts = self.driver.execute_script(
                    "return document.getElementById('toast_container').textContent;"
                )
                self.assertIn(
                    expected_msg, toasts, f"{api_name} rejection missing error toast"
                )

    def test_ac74_no_account_action_after_batch_starts_and_button_disabled_during_call(
        self,
    ):
        """Starting a batch while a confirm dialog is open blocks the action; row button stays disabled during the call."""
        preload = (
            "window.__arTestApiOverrides = {"
            "  rename_account: () => new Promise(r => { window.__resolveRename = () => r(true); })"
            "};"
        )
        load_page(self.driver, "index.html", preload_js=preload)

        # 1) Button is disabled while rename IPC call is in flight.
        self.driver.execute_script(
            "open_accounts_modal();"
            "document.querySelector('#accounts_list .icon-btn[title=\"Rename\"]').click();"
        )
        time.sleep(0.1)
        self.driver.execute_script("document.getElementById('modal_confirm').click();")
        time.sleep(0.15)
        disabled_during = self.driver.execute_script(
            "return document.querySelector('#accounts_list .icon-btn[title=\"Rename\"]').disabled;"
        )
        self.assertTrue(
            disabled_during, "Row button must stay disabled during in-flight call"
        )
        self.driver.execute_script("window.__resolveRename();")
        time.sleep(0.15)
        disabled_after = self.driver.execute_script(
            "return document.querySelector('#accounts_list .icon-btn[title=\"Rename\"]').disabled;"
        )
        self.assertFalse(
            disabled_after, "Row button should re-enable after call completes"
        )

        # 2) Batch starting while delete confirm is open cancels the pending account action.
        self.driver.execute_script(
            "window.__arApiCalls = [];"
            "document.querySelector('#accounts_list .icon-btn.danger').click();"
        )
        time.sleep(0.1)
        self.driver.execute_script("batchRunning = true;")
        self.driver.execute_script("document.getElementById('modal_confirm').click();")
        time.sleep(0.2)
        del_calls = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'delete_account');"
        )
        self.assertEqual(
            [], del_calls, "delete_account must not fire after batch starts"
        )

    def test_ac84_log_scrolls_only_when_at_bottom(self):
        """Appending log lines scrolls down when at bottom, but leaves scrollTop alone when user scrolled up."""
        load_page(self.driver, "index.html")
        self.driver.execute_script(
            "for (let i = 0; i < 60; i++) update_log('seed line ' + i);"
        )
        time.sleep(0.1)
        at_bottom_after_seed = self.driver.execute_script(
            "const el = document.getElementById('log_area');"
            "return (el.scrollHeight - el.scrollTop - el.clientHeight) <= 24;"
        )
        self.assertTrue(at_bottom_after_seed)

        # Scroll up and append more lines -> scrollTop must stay near 0 (not jump to bottom).
        self.driver.execute_script(
            "const el = document.getElementById('log_area');"
            "el.scrollTop = 0;"
            "update_log('new background line');"
        )
        time.sleep(0.1)
        scroll_top_after = self.driver.execute_script(
            "return document.getElementById('log_area').scrollTop;"
        )
        self.assertLessEqual(
            scroll_top_after, 24, "Log jumped to bottom despite user scrolling up"
        )

    def test_ac88_modal_focus_goes_in_stays_in_and_returns(self):
        """Opening Accounts/Settings moves focus in, Tab wraps inside, closing restores focus to trigger."""
        load_page(self.driver, "index.html")
        for btn_id, modal_id, close_id in (
            ("settingsBtn", "settings_modal", "settingsModalClose"),
            ("manageBtn", "accounts_modal", "accountsModalClose"),
        ):
            with self.subTest(modal=modal_id):
                self.driver.execute_script(
                    "const b = document.getElementById(arguments[0]); b.focus(); b.click();",
                    btn_id,
                )
                time.sleep(0.15)
                in_modal = self.driver.execute_script(
                    "return document.getElementById(arguments[0]).contains(document.activeElement);",
                    modal_id,
                )
                self.assertTrue(in_modal, f"Focus did not enter {modal_id}")

                # Press Shift+Tab on first focusable element -> wraps to last focusable inside modal.
                self.driver.execute_script(
                    "const m = document.getElementById(arguments[0]);"
                    "const focusables = Array.from(m.querySelectorAll("
                    "'button:not(:disabled), input:not(:disabled), select:not(:disabled)'))"
                    ".filter(el => el.offsetParent !== null);"
                    "focusables[0].focus();"
                    "focusables[0].dispatchEvent(new KeyboardEvent('keydown',"
                    " { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true }));",
                    modal_id,
                )
                still_in_modal = self.driver.execute_script(
                    "return document.getElementById(arguments[0]).contains(document.activeElement);",
                    modal_id,
                )
                self.assertTrue(still_in_modal, f"Shift+Tab escaped {modal_id}")

                # Close returns focus to the button that opened the modal.
                self.driver.execute_script(
                    "document.getElementById(arguments[0]).click();", close_id
                )
                time.sleep(0.1)
                active_id = self.driver.execute_script(
                    "return document.activeElement ? document.activeElement.id : '';"
                )
                self.assertEqual(btn_id, active_id, f"Focus did not return to {btn_id}")

    def test_ac90_account_choice_by_keyboard_announces_state(self):
        """Pillar buttons are keyboard-reachable buttons whose accessible name announces account name and state."""
        load_page(self.driver, "index.html")
        info = self.driver.execute_script(
            "const btns = Array.from(document.querySelectorAll('#pillars_layer .ac-pillar'));"
            "return btns.map(b => ({ tag: b.tagName, name: b.getAttribute('aria-label') || '', current: b.getAttribute('aria-current') }));"
        )
        self.assertEqual(3, len(info))
        self.assertTrue(all(x["tag"] == "BUTTON" for x in info))
        self.assertIn("Done today", info[0]["name"])
        self.assertEqual("true", info[0]["current"])
        self.assertIn("Ready", info[1]["name"])
        self.assertIn("Setup pending", info[2]["name"])

        # Keyboard activation (Enter via native button click event / focus) switches account.
        self.driver.execute_script(
            "window.__arApiCalls = [];"
            "const b = document.querySelectorAll('#pillars_layer .ac-pillar')[1];"
            "b.focus();"
            "b.click();"
        )
        time.sleep(0.15)
        switches = self.driver.execute_script(
            "return window.__arApiCalls.filter(c => c.name === 'switch_account');"
        )
        self.assertTrue(switches and switches[0]["args"][0] == "acc2")
