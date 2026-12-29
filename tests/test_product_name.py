"""The product is MinecrosoftRewards; names that hold user data stay AutoRewarder."""

import os
import re
import unittest
from pathlib import Path

from src import api, config, single_instance

ROOT = Path(__file__).parents[1]
NAME = "MinecrosoftRewards"


class ProductNameTests(unittest.TestCase):
    def test_existing_data_and_schedules_are_still_found(self):
        source = (ROOT / "src" / "config.py").read_text(encoding="utf-8")
        self.assertIn('"AppData", "Local", "AutoRewarder"', source)
        self.assertIn("~/.local/share/AutoRewarder", source)
        self.assertEqual("AutoRewarder", api._AUTOSTART_TASK_NAME)
        self.assertEqual("autorewarder", api._SYSTEMD_UNIT_NAME)

    def test_an_older_version_shares_the_single_window_channel(self):
        address = single_instance.channel_address(os.getcwd())
        self.assertIn("AutoRewarder-", address)

    def test_saved_schedules_move_to_the_renamed_executable(self):
        self.assertEqual(3, api.AutoRewarderAPI._AUTOSTART_SCHEMA_VERSION)

    def test_builds_installer_and_release_agree_on_the_name(self):
        spec = (ROOT / "AutoRewarder.spec").read_text(encoding="utf-8")
        portable = (ROOT / "AutoRewarder_Portable.spec").read_text(encoding="utf-8")
        iss = (ROOT / "AutoRewarder.iss").read_text(encoding="utf-8")
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(
            encoding="utf-8"
        )
        self.assertEqual([NAME, NAME], re.findall(r"name='(\w+)'", spec))
        self.assertEqual([NAME], re.findall(r"name='(\w+)'", portable))
        self.assertIn(f'"dist\\{NAME}\\*"', iss)
        self.assertIn("\nAppId=AutoRewarder\n", iss)
        version = config.CURRENT_VERSION
        self.assertIn(f"OutputBaseFilename={NAME}-Setup-{version}\n", iss)
        self.assertIn(f"files: dist/{NAME}-Setup-v*.exe", release)
        self.assertEqual(f"EnderMagician/{NAME}", config.REPO)


if __name__ == "__main__":
    unittest.main()
