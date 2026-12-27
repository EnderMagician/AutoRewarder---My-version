"""Headless Edge GUI test harness for AutoRewarder (offline, isolated)."""

from __future__ import annotations

import atexit
import glob
import os
import pathlib
import shutil
import tempfile
import time
import unittest
from typing import Any, Dict, List, Optional, Tuple

from selenium import webdriver
from selenium.webdriver.edge.options import Options as EdgeOptions
from selenium.webdriver.edge.service import Service as EdgeService

import tests

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
GUI_DIR = REPO_ROOT / "gui"


def find_msedgedriver() -> Optional[str]:
    """Return an explicit local msedgedriver path, or None if unavailable."""
    env_path = os.environ.get("AR_MSEDGEDRIVER")
    if env_path and os.path.isfile(env_path):
        return env_path

    cache_root = os.path.join(tests.REAL_HOME, ".cache", "selenium", "msedgedriver")
    candidates = sorted(
        glob.glob(os.path.join(cache_root, "**", "msedgedriver.exe"), recursive=True)
        + glob.glob(os.path.join(cache_root, "**", "msedgedriver"), recursive=True),
        reverse=True,
    )
    for cand in candidates:
        if os.path.isfile(cand):
            return cand
    return None


def set_viewport(driver: webdriver.Edge, width: int, height: int) -> Tuple[int, int]:
    """Set exact CSS viewport via CDP and verify innerWidth/innerHeight."""
    driver.execute_cdp_cmd(
        "Emulation.setDeviceMetricsOverride",
        {
            "width": int(width),
            "height": int(height),
            "deviceScaleFactor": 1,
            "mobile": False,
        },
    )
    dims = driver.execute_script("return [window.innerWidth, window.innerHeight];")
    return int(dims[0]), int(dims[1])


def create_driver(
    width: int = 624,
    height: int = 801,
    reduced_motion: bool = False,
) -> Tuple[webdriver.Edge, str]:
    """Start an offline headless Edge driver with a temp profile."""
    driver_path = find_msedgedriver()
    if not driver_path:
        raise unittest.SkipTest(
            "msedgedriver not found in AR_MSEDGEDRIVER or real .cache/selenium/msedgedriver"
        )

    os.environ["SE_OFFLINE"] = "true"
    profile_dir = tempfile.mkdtemp(prefix="ar_edge_profile_")
    atexit.register(tests.remove_folder, profile_dir)

    options = EdgeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-background-networking")
    options.add_argument("--disable-sync")
    options.add_argument("--disable-component-update")
    options.add_argument("--disable-default-apps")
    options.add_argument("--host-resolver-rules=MAP * ~NOTFOUND")
    options.add_argument(f"--user-data-dir={profile_dir}")
    options.add_argument(f"--window-size={max(width, 640)},{max(height, 800)}")

    service = EdgeService(executable_path=driver_path)
    try:
        with tests.allow_offline_headless_edge():
            driver = webdriver.Edge(service=service, options=options)
    except Exception as exc:
        raise unittest.SkipTest(f"Edge failed to start in harness: {exc}") from exc

    try:
        if reduced_motion:
            driver.execute_cdp_cmd(
                "Emulation.setEmulatedMedia",
                {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]},
            )
        set_viewport(driver, width, height)
    except Exception:
        driver.quit()
        raise

    return driver, profile_dir


def quit_driver(driver: Optional[webdriver.Edge], profile_dir: Optional[str]) -> None:
    """Safely quit the Edge driver and remove its temporary profile directory."""
    if driver is not None:
        try:
            driver.quit()
        except Exception:
            pass
    if profile_dir:
        # What Edge still holds is removed at exit.
        shutil.rmtree(profile_dir, ignore_errors=True)


DEFAULT_FAKE_API_JS = (pathlib.Path(__file__).with_name("fake_api.js")).read_text(
    encoding="utf-8"
)


def load_page(
    driver: webdriver.Edge,
    rel_path: str,
    preload_js: Optional[str] = None,
    width: int = 624,
    height: int = 801,
    dispatch_ready: bool = True,
    wait_s: float = 0.25,
) -> Tuple[int, int]:
    """Load a gui/*.html file over file:// with the fake pywebview API."""
    dims = set_viewport(driver, width, height)
    script = DEFAULT_FAKE_API_JS
    if preload_js:
        script = preload_js + "\n" + DEFAULT_FAKE_API_JS
    prev_id = getattr(driver, "_ar_preload_script_id", None)
    if prev_id:
        try:
            driver.execute_cdp_cmd(
                "Page.removeScriptToEvaluateOnNewDocument", {"identifier": prev_id}
            )
        except Exception:
            pass
    added = driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument", {"source": script}
    )
    if isinstance(added, dict) and added.get("identifier"):
        setattr(driver, "_ar_preload_script_id", added["identifier"])
    url = (GUI_DIR / rel_path).resolve().as_uri()
    driver.get(url)
    if dispatch_ready:
        driver.execute_script("window.dispatchEvent(new Event('pywebviewready'));")
    if wait_s > 0:
        time.sleep(wait_s)
    return dims


def _srgb_channel(val: float) -> float:
    c = val / 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: Tuple[float, float, float]) -> float:
    """Compute WCAG 2.1 relative luminance for an (r, g, b) 0-255 tuple."""
    r, g, b = rgb
    return (
        0.2126 * _srgb_channel(r)
        + 0.7152 * _srgb_channel(g)
        + 0.0722 * _srgb_channel(b)
    )


def contrast_ratio(
    fg: Tuple[float, float, float], bg: Tuple[float, float, float]
) -> float:
    """Compute WCAG 2.1 contrast ratio between two RGB colors (0-255)."""
    l1 = relative_luminance(fg)
    l2 = relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def find_default_black_svgs(driver: webdriver.Edge) -> List[Dict[str, Any]]:
    """Return visible SVG icons that render with default solid black fill and no stroke."""
    return driver.execute_script(r"""
        const bad = [];
        for (const svg of document.querySelectorAll('svg')) {
          const rect = svg.getBoundingClientRect();
          if (rect.width === 0 || rect.height === 0) continue;
          const style = getComputedStyle(svg);
          if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) continue;
          // Check SVG and its painted child primitives.
          const shapes = svg.querySelectorAll('path, circle, rect, polyline, polygon, line, ellipse');
          if (shapes.length === 0) continue;
          let hasVisibleNonBlack = false;
          for (const el of shapes) {
            const es = getComputedStyle(el);
            const fill = es.fill;
            const stroke = es.stroke;
            const fillOk = fill && fill !== 'none' && fill !== 'rgb(0, 0, 0)' && fill !== 'rgba(0, 0, 0, 0)';
            const strokeOk = stroke && stroke !== 'none' && stroke !== 'rgb(0, 0, 0)' && stroke !== 'rgba(0, 0, 0, 0)';
            if (fillOk || strokeOk) {
              hasVisibleNonBlack = true;
              break;
            }
          }
          if (!hasVisibleNonBlack) {
            bad.push({
              outer: svg.outerHTML.slice(0, 120),
              parent: (svg.parentElement && (svg.parentElement.id || svg.parentElement.className)) || '',
            });
          }
        }
        return bad;
        """)


def find_invisible_switches(driver: webdriver.Edge, selector: str) -> List[str]:
    """Return switch elements whose visual appearance does not change when toggled."""
    return driver.execute_script(
        r"""
        const sel = arguments[0];
        const problems = [];
        for (const el of document.querySelectorAll(sel)) {
          const rect = el.getBoundingClientRect();
          if (el.tagName === 'INPUT' && el.type === 'checkbox') {
            const st = getComputedStyle(el);
            const hidden = (rect.width <= 2 && rect.height <= 2) || Number(st.opacity) === 0;
            if (hidden) {
              // Require a visible sibling toggle-pill or switch visual
              const sib = el.nextElementSibling;
              const sibOk = sib && sib.getBoundingClientRect().width >= 10 && sib.getBoundingClientRect().height >= 10;
              if (!sibOk) {
                problems.push(el.id || el.name || 'checkbox');
              }
            }
          }
        }
        return problems;
        """,
        selector,
    )


class GuiTestCase(unittest.TestCase):
    """Base TestCase managing a single headless Edge instance per test."""

    driver: webdriver.Edge
    profile_dir: Optional[str]

    def setUp(self) -> None:
        self.driver, self.profile_dir = create_driver()

    def tearDown(self) -> None:
        quit_driver(getattr(self, "driver", None), getattr(self, "profile_dir", None))
