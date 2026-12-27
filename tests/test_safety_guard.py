"""Tests for the T0.0 test safety guard (AC0a-AC0f)."""

import os
import socket
import subprocess
import sys
import unittest
from unittest.mock import patch

import tests
import src.config as config


class TestSafetyGuardTests(unittest.TestCase):
    def test_ac0a_app_dir_is_inside_temp_folder(self):
        self.assertEqual(config.APP_DIR, tests.assert_safe_app_dir(config.APP_DIR))
        real_local = os.path.join(tests.REAL_HOME, "AppData", "Local", "AutoRewarder")
        self.assertNotEqual(
            os.path.normcase(os.path.abspath(config.APP_DIR)),
            os.path.normcase(os.path.abspath(real_local)),
        )

    def test_ac0b_wrong_app_dir_aborts_session(self):
        env = os.environ.copy()
        env.pop("AR_TEST_HOME", None)
        code = (
            "import sys, types; "
            "m = types.ModuleType('src.config'); "
            "m.APP_DIR = r'C:\\Users\\nobody\\AppData\\Local\\AutoRewarder'; "
            "sys.modules['src.config'] = m; "
            "import pytest; "
            "raise SystemExit(pytest.main(['-q', 'tests/test_safety_guard.py']))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertNotEqual(proc.returncode, 0)
        combined = proc.stdout + proc.stderr
        self.assertIn("unsafe APP_DIR", combined)

    def test_ac0c_schtasks_and_systemctl_raise(self):
        with self.assertRaises(tests.TestSafetyViolation):
            subprocess.run(["schtasks", "/Query"])
        with self.assertRaises(tests.TestSafetyViolation):
            subprocess.run("schtasks.exe /Query", shell=True)
        with self.assertRaises(tests.TestSafetyViolation):
            subprocess.run(["systemctl", "status"])
        with self.assertRaises(tests.TestSafetyViolation):
            os.system("schtasks /Query")

    @unittest.skipUnless(sys.platform == "win32", "Windows registry guard only")
    def test_ac0d_winreg_write_delete_blocked_and_app_start_safe(self):
        import winreg

        with self.assertRaises(tests.TestSafetyViolation):
            winreg.SetValueEx(winreg.HKEY_CURRENT_USER, "x", 0, winreg.REG_SZ, "v")
        with self.assertRaises(tests.TestSafetyViolation):
            winreg.DeleteValue(winreg.HKEY_CURRENT_USER, "x")
        with self.assertRaises(tests.TestSafetyViolation):
            winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER,
                r"Software\AutoRewarderTestBlocked",
                0,
                winreg.KEY_SET_VALUE,
            )
        with self.assertRaises(tests.TestSafetyViolation):
            winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE,
            )
        # Python itself does this read; it must stay possible.
        key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        with winreg.OpenKeyEx(winreg.HKEY_LOCAL_MACHINE, key):
            pass
        with self.assertRaises(tests.TestSafetyViolation):
            winreg.OpenKeyEx(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_SET_VALUE)

        # App startup runs _cleanup_legacy_autostart; guard prevents touching real registry.
        from src.api import AutoRewarderAPI

        real_open = winreg.OpenKey
        blocked_hits = []

        def _spy_open(*args, **kwargs):
            try:
                return real_open(*args, **kwargs)
            except tests.TestSafetyViolation:
                blocked_hits.append("OpenKey")
                raise

        with patch.object(winreg, "OpenKey", side_effect=_spy_open):
            AutoRewarderAPI()
        self.assertIn("OpenKey", blocked_hits)

    def test_ac0e_non_local_connection_raises_localhost_works(self):
        with self.assertRaises(tests.TestSafetyViolation):
            socket.create_connection(("example.com", 80), timeout=1)

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            with self.assertRaises(tests.TestSafetyViolation):
                sock.connect(("93.184.216.34", 80))
            with self.assertRaises(tests.TestSafetyViolation):
                sock.connect_ex(("example.com", 443))
        finally:
            sock.close()

        # Localhost TCP round-trip must still work (needed by selenium/Edge).
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        try:
            client = socket.create_connection(("127.0.0.1", port), timeout=2)
            conn, _ = server.accept()
            client.sendall(b"ok")
            self.assertEqual(conn.recv(2), b"ok")
            conn.close()
            client.close()
        finally:
            server.close()

    def test_browser_start_blocked_outside_offline_gui_harness(self):
        # Raw browser/driver spawn must raise TestSafetyViolation in tests.
        with self.assertRaises(tests.TestSafetyViolation):
            subprocess.Popen(["msedge.exe", "https://rewards.bing.com"])
        with self.assertRaises(tests.TestSafetyViolation):
            subprocess.Popen(["msedgedriver.exe", "--port=9515"])

        # Real DriverManager.setup_driver() must also be blocked before touching Edge.
        from src.emulator.driver import DriverManager

        dm = DriverManager(profile_path=os.path.join(tests.TEST_HOME, "prof"))
        with self.assertRaises(tests.TestSafetyViolation):
            dm.setup_driver(headless=True)

        # switch_account() background balance refresh and refresh_balance() must never
        # spawn a real browser or connect externally.
        from src.api import AutoRewarderAPI

        api = AutoRewarderAPI()
        acc = api.account_manager.create("GuardTest")
        api.account_manager.select(acc["id"])
        api._rebuild_account_context(account_id=acc["id"])
        api.account_meta.mark_up_as_done()
        res = api.refresh_balance()
        self.assertFalse(res.get("ok"))
        self.assertEqual("driver", res.get("error"))
        # Calling switch_account triggers background balance refresh, which must also stay blocked.
        acc2 = api.account_manager.create("GuardTest2")
        from src.accounts.meta import AccountMetaManager

        AccountMetaManager(acc2["id"]).mark_up_as_done()
        self.assertTrue(api.switch_account(acc2["id"]))
        import time

        time.sleep(0.15)
        self.assertIsNone(api._driver)

    def test_ac0f_pytest_gui_alone_has_redirect(self):
        code = (
            "import tests.gui, tests, src.config as c; "
            "tests.assert_safe_app_dir(c.APP_DIR); "
            "print('OK:' + c.APP_DIR)"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK:", proc.stdout)
        self.assertIn("ar_test_home_", proc.stdout)


if __name__ == "__main__":
    unittest.main()
