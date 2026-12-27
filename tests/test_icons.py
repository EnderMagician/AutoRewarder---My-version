"""Unit tests for dragon-head icon assets and tray icon selection (AC116a-b)."""

import os
import unittest

from PIL import Image

import AutoRewarder

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(REPO_ROOT, "assets")


class IconAssetTests(unittest.TestCase):
    def test_ac116a_icon_ico_and_png_sizes(self):
        ico_path = os.path.join(ASSETS_DIR, "icon.ico")
        png_path = os.path.join(ASSETS_DIR, "icon.png")
        self.assertTrue(os.path.isfile(ico_path), "assets/icon.ico missing")
        self.assertTrue(os.path.isfile(png_path), "assets/icon.png missing")

        with Image.open(ico_path) as ico:
            sizes = set(ico.info.get("sizes") or [])
        expected = {
            (16, 16),
            (24, 24),
            (32, 32),
            (48, 48),
            (64, 64),
            (128, 128),
            (256, 256),
        }
        self.assertTrue(
            expected.issubset(sizes),
            f"icon.ico missing expected sizes: {sorted(expected - sizes)}; got {sorted(sizes)}",
        )

        with Image.open(png_path) as png:
            self.assertEqual((256, 256), png.size)

        old_avatar = os.path.join(REPO_ROOT, "gui", "assets", "chibi-avatar.png")
        self.assertFalse(
            os.path.exists(old_avatar), "gui/assets/chibi-avatar.png must be removed"
        )

    def test_ac116b_tray_icon_path_per_platform(self):
        win_path = AutoRewarder.tray_icon_path(ASSETS_DIR, platform_name="win32")
        linux_path = AutoRewarder.tray_icon_path(ASSETS_DIR, platform_name="linux")
        self.assertEqual(os.path.join(ASSETS_DIR, "icon.ico"), win_path)
        self.assertEqual(os.path.join(ASSETS_DIR, "icon.png"), linux_path)
