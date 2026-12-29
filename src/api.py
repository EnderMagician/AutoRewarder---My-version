"""Core API for bridging the GUI and automation routines."""

import os
import re
import sys
import time
import json
import math
import random
import platform
import subprocess
import shutil
import threading
import uuid
import webbrowser
from contextlib import contextmanager
from datetime import date

# `webview` (pywebview) is imported lazily inside `open_history_window` — the
# only method that needs it — so AutoRewarder_CLI.py can import
# AutoRewarderAPI and run headless without dragging in pywebview or its
# display-layer requirements.

from .config import (
    APP_DIR,
    GUI_DIR,
    REPO,
    CURRENT_VERSION,
    JSON_FILE_PATH,
    LOG_FILE_PATH,
    SEARCH_PROFILES_PATH,
    BASE_DIR,
    edge_profile_path,
    history_path,
    status_path,
    stats_path,
)
from .utils import check_for_updates
from .accounts import (
    AccountManager,
    AccountMetaManager,
    GlobalSettingsManager,
)
from .keep_awake import keep_awake
from .emulator import DriverManager, HumanBehavior, edge_policy
from .emulator.driver import DEFAULT_PAGE_LOAD_TIMEOUT
from .errors import is_browser_closed, is_network_error, short_error
from .search import HistoryManager, SearchEngine, llm, resolve_search_locale
from .search.engine import expected_search_seconds
from .search.profiles import (
    AUTO_PROFILE,
    RANDOM_PROFILE,
    blend_general_queries,
    build_profile_streaks,
    choose_profile,
    describe_profiles,
    find_profile,
    general_mix_count,
    load_profiles,
    profile_summary,
)
from .dailytasks import DailySet
from .stats import (
    StatsManager,
    scrape_points_balance,
    scrape_points_balance_debug,
    POINTS_PER_SEARCH,
    POINTS_PER_CARD,
)
from .batch_eta import BatchEta, format_eta
from .batch_pacing import (
    AccountPlan,
    default_batch_pacing,
    format_duration,
    plan_batch,
    sample_pause,
)
from .run_coordinator import (
    RUN_ORIGIN_BATCH,
    RUN_ORIGIN_INTERACTIVE,
    RUN_ORIGIN_SCHEDULED,
    RunCoordinator,
)

# Default wall-clock fire time (24h "HH:MM") if an account schedule does
# not yet have a `run_time` value. Each account stores its own time in
# meta.json; this constant is only the fallback default for fresh accounts.
AUTOSTART_TIME = "09:00"

# Naming prefix for the OS-level scheduled task / systemd unit. Each
# account gets its own task: AutoRewarder.<account_id> on Windows,
# autorewarder-<account_id>.{service,timer} on Linux. The unsuffixed
# names (without account_id) are reserved as legacy markers from the
# previous single-task design and only cleaned up, never created.
# They keep the old product name, so existing tasks are found and replaced.
_AUTOSTART_TASK_NAME = "AutoRewarder"
_SYSTEMD_UNIT_NAME = "autorewarder"

# Default min/max delay for normal manual searches, in seconds.
DEFAULT_SEARCH_DELAY = (4.0, 10.0)

# HH:MM validator — accepts 00:00..23:59.
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# New browsers per phase when Edge dies during the searches.
MAX_SEARCH_RESTARTS = 2
_DAILY_TASK_FAILURE_ERRORS = {"daily_tasks_failed", "daily_tasks_unavailable"}

# Seconds a page may load during Daily tasks and visual search.
# Uses the single shared DEFAULT_PAGE_LOAD_TIMEOUT (60 s) from driver.py.
TASK_PAGE_LOAD_TIMEOUT = DEFAULT_PAGE_LOAD_TIMEOUT


_NON_SEARCH_MARKERS = {"n/a", "first setup completed", "first setup"}


def filter_history_for_avoid(records):
    """Return real search queries from history, dropping markers and failed rows.

    Rows without a ``status`` field are kept (older history format).
    """
    out = []
    for row in records or []:
        if not isinstance(row, dict):
            continue
        query = str(row.get("query") or "").strip()
        if not query or query.lower() in _NON_SEARCH_MARKERS:
            continue
        if "status" in row and row["status"] is not None:
            status = str(row["status"]).strip().lower()
            if status.startswith("[error]") or status.startswith("failed"):
                continue
        out.append(query)
    return out


def _normalize_run_time(value):
    """Return a valid HH:MM string, falling back to AUTOSTART_TIME."""
    if isinstance(value, str) and _TIME_RE.match(value.strip()):
        return value.strip()
    return AUTOSTART_TIME


def missing_work(plan, outcome, tasks):
    """Return remaining work for one batch account: pc, mobile, daily, visual."""
    outcome = outcome if isinstance(outcome, dict) else {}
    tasks = tasks if isinstance(tasks, dict) else {}
    pc_planned = max(0, int(getattr(plan, "pc_count", 0) or 0))
    mobile_planned = max(0, int(getattr(plan, "mobile_count", 0) or 0))
    pc_done = max(0, int(outcome.get("pc_completed") or 0))
    mobile_done = max(0, int(outcome.get("mobile_completed") or 0))
    include = bool(tasks.get("include"))
    daily_enabled = bool(tasks.get("daily_enabled"))
    visual_enabled = bool(tasks.get("visual_enabled"))
    visual_settled = bool(tasks.get("visual_settled"))
    return {
        "pc": max(0, pc_planned - pc_done),
        "mobile": max(0, mobile_planned - mobile_done),
        "daily": bool(
            include
            and pc_planned > 0
            and daily_enabled
            and outcome.get("daily_success") is not True
        ),
        "visual": bool(
            include and pc_planned > 0 and visual_enabled and not visual_settled
        ),
    }


def _describe_missing(missing, error=None):
    """Format a plain-English summary of what is missing for one account."""
    if error == "account_unreadable":
        return "account data unreadable"
    if error == "marker_not_saved":
        return "completion marker not saved"
    if missing is None:
        return "could not plan searches"
    parts = []
    if missing.get("pc", 0) > 0:
        parts.append(f"{missing['pc']} PC")
    if missing.get("mobile", 0) > 0:
        parts.append(f"{missing['mobile']} Mobile")
    if missing.get("daily"):
        parts.append("Daily tasks")
    if missing.get("visual"):
        parts.append("visual search")
    if parts:
        causes = {
            "browser_crashed": ", Microsoft Edge stopped working",
            "no_internet": ", no internet connection",
        }
        return ", ".join(parts) + " missing" + causes.get(error, "")
    return error or "needs attention"


class AutoRewarderAPI:
    """
    Core API class for MinecrosoftRewards.

    Bridges the pywebview GUI and the Selenium automation. Multi-account aware:
    the driver, history, daily-set, and meta managers are rebuilt whenever the
    currently-selected account changes.
    """

    _settings_pending = False
    # True once the main window is gone for good.
    _closing = False
    # The visible Edge window of a First Setup in progress.
    _setup_driver = None
    # The hidden Edge that reads the points at start or after a switch.
    _background_browser_open = False
    _background_driver = None

    def __init__(self):
        self._ui_ready = False
        self._ui_queue = []
        self._ui_queue_lock = threading.Lock()
        self._webview_window = None
        self._driver_loader_thread_started = False
        self._update_check_started = False
        # Single-instance secondary windows: reused (and reloaded) instead of
        # stacking a new window on every open, which can leave the webview
        # backend rendering a blank window after a few opens.
        self._stats_window = None
        self._history_window = None
        self._background_logs_window = None
        self._driver = None
        self.is_driver_loading = False
        self._run_lock = threading.Lock()
        self._settings_load_lock = threading.Lock()
        # Serializes ad-hoc balance scrapes so concurrent refreshes can't open
        # two drivers on the same Edge profile at once.
        self._balance_lock = threading.Lock()
        # Set when the user clicks Stop. Long loops in search_engine and
        # daily_set poll this between iterations and bail out cleanly.
        self._stop_event = threading.Event()
        # Time-left estimate while "Run all accounts" is running (batch_eta.py).
        self._batch_eta = None
        self.run_coordinator = RunCoordinator()
        self.run_origin = RUN_ORIGIN_INTERACTIVE
        # LLM query pool: one bigger LLM call feeds several small batches so
        # advanced scheduling (1 query per batch) doesn't ask for 1 query at a time.
        self._query_pool = []
        self._query_pool_key = None

        # Global (app-wide) settings. Per-account data is handled below.
        self.global_settings = GlobalSettingsManager()
        # True while settings.json was locked at every read so far, so the
        # selected account and hide_browser below are only defaults.
        self._settings_pending = not self.global_settings.is_readable()
        self.hide_browser = bool(
            self.global_settings.get_settings().get("hide_browser", False)
        )

        # Account layer: migration runs here. `account_manager` is the source of
        # truth for the dropdown.
        self.account_manager = AccountManager(
            self.global_settings, logger=self._safe_log
        )
        self.account_manager.migrate_legacy()

        # Per-account managers: rebuilt each time the active account changes.
        self.driver_manager = None
        self.history = None
        self.daily_set = None
        self.account_meta = None
        self.search_engine = None
        self.stats = None

        # Per-run stats accumulators, reset at the start of every main() call.
        self._session_counts = {
            "pc": 0,
            "mobile": 0,
            "cards": 0,
            "earn": 0,
            "quests": 0,
        }
        self._last_scraped_balance = None
        # Whether the visual search already ran in this account run. "Force
        # visual search" is persistent, so without this every PC batch of an
        # advanced schedule could redo it (and re-upload an image).
        self._visual_search_attempted = False
        # Runtime override for the "daily_first" setting; None = use the saved
        # value, True/False = force it for this process only.
        self.daily_first = None
        # Last balance-scrape diagnostic ({value, via, candidates, url, title}),
        # surfaced to the dashboard so a failed read can be debugged in place.
        self._last_balance_debug = {}

        self._rebuild_account_context()

        # One-shot migration: lift any pre-existing global schedule (v1 feature)
        # into the per-account meta.json it referenced.
        self._migrate_legacy_global_schedule()

        # One-shot migration: lift any pre-existing fire-on-login autostart
        # (HKCU Run / .desktop) into the new daily scheduled task / systemd
        # timer. Otherwise a previously-enabled autostart would keep opening
        # a visible GUI at every login until the user manually toggles.
        self._migrate_legacy_autostart()

        # Scheduled runs are driven by the OS autostart entry which launches
        # `AutoRewarder.py --headless` → `AutoRewarder_CLI.main()`. No in-app
        # daemon thread.

    # ------------------------------------------------------------------
    # Context lifecycle
    # ------------------------------------------------------------------

    def _load_pending_settings(self):
        """
        Load what a settings.json locked at start held back, once it opens.

        Returns:
            bool: True when the real settings and the selected account are loaded.
        """
        if not self._settings_pending:
            return True
        with self._settings_load_lock:
            if not self._settings_pending:
                return True
            if self._run_lock.locked() or not self.global_settings.is_readable():
                return False
            self._apply_loaded_settings()
            # Last, so that nobody sees "loaded" before it is.
            self._settings_pending = False
        # The page still shows the defaults it got at start.
        self._call_ui("load_saved_choices")
        self._call_ui("refresh_account_ui")
        return True

    def _apply_loaded_settings(self):
        """Use the saved browser choice and selected account."""
        if self.run_origin == RUN_ORIGIN_INTERACTIVE:
            # Scheduled runs choose this themselves and never use the saved value.
            self.hide_browser = bool(
                self.global_settings.get_settings().get("hide_browser", False)
            )
            self.driver_manager.hide_browser = self.hide_browser
        if self._active_account_id is None:
            self._rebuild_account_context()

    def _watch_pending_settings(self):
        """Keep trying until the settings are loaded, so the page corrects itself."""
        while not self._load_pending_settings():
            time.sleep(1.0)

    def _settings_ready(self):
        """Like _load_pending_settings(), and say in the log why not."""
        if self._load_pending_settings():
            return True
        self.log(
            "[ERROR] settings.json is locked by another program, so your settings "
            "are not loaded yet. Try again in a moment."
        )
        return False

    def _page_choices_current(self):
        """
        Return False if the page sent this click before it had the saved settings.

        Its counts and Daily tasks choice are only defaults then, so nothing may
        run with them. The page has the saved values for the next click.
        """
        if not self._settings_pending:
            return True
        if self._settings_ready():
            self.log(
                "[WARNING] Your saved settings were loaded only now, so nothing was "
                "started. Check the numbers and start again."
            )
        return False

    def _rebuild_account_context(self, account_id=None):
        """(Re)build the per-account managers for *account_id* or the currently-selected account."""
        current_id = (
            account_id if account_id is not None else self.account_manager.current_id()
        )
        self._active_account_id = current_id

        if current_id:
            profile = edge_profile_path(current_id)
            self.account_meta = AccountMetaManager(current_id)
            self.history = HistoryManager(history_path(current_id), logger=self.log)
            try:
                variant = self.account_meta.get_dashboard_variant()
            except OSError as e:
                self.log(
                    f"[WARNING] Could not read dashboard variant for '{current_id}': {short_error(e)}"
                )
                variant = "auto"
            self.daily_set = DailySet(
                status_path(current_id),
                logger=self.log,
                dashboard_variant=variant,
            )
            self.stats = StatsManager(stats_path(current_id), logger=self.log)
            self.driver_manager = DriverManager(
                profile_path=profile,
                hide_browser=self.hide_browser,
                logger=self.log,
            )
            self.search_engine = SearchEngine(logger=self.log, history=self.history)
        else:
            self.account_meta = None
            self.history = None
            self.daily_set = None
            self.stats = None
            self.driver_manager = DriverManager(
                profile_path=None,
                hide_browser=self.hide_browser,
                logger=self.log,
            )
            self.search_engine = SearchEngine(logger=self.log, history=None)
        self._apply_behavior_options()

    def _behavior_options(self):
        """The saved random-pause and debug-cursor switches (defaults if unreadable)."""
        try:
            return self.global_settings.get_behavior_options()
        except Exception:
            return {"random_search_pauses": True, "show_cursor": False}

    def _apply_behavior_options(self):
        """Push the behavior switches onto the live search engine."""
        options = self._behavior_options()
        if getattr(self, "search_engine", None) is not None:
            self.search_engine.random_pauses = options["random_search_pauses"]
            self.search_engine.show_cursor = options["show_cursor"]

    # ------------------------------------------------------------------
    # Webview plumbing
    # ------------------------------------------------------------------

    def set_window(self, window):
        """
        Attach the webview window and start background tasks.

        Args:
            window: The webview window to attach.
        """
        self._webview_window = window
        self.start_update_check()

        if not self._driver_loader_thread_started:
            self._driver_loader_thread_started = True
            threading.Thread(target=self.load_driver_in_background, daemon=True).start()

    def _safe_log(self, message):
        """
        Log wrapper usable before the webview window is attached.

        Args:
            message (str): The message to log.
        """
        if self._webview_window:
            self.log(message)
        else:
            print(message)

    def _reuse_window(self, window, url):
        """
        If `window` is still open, reload it (so it re-fetches fresh data) and
        bring it forward, returning True. Otherwise return False so the caller
        creates a new one. Guards against stacking duplicate / blank windows.
        """
        import webview

        if window is None or window not in webview.windows:
            return False
        try:
            window.load_url(url)
        except Exception:
            return False
        try:
            window.show()
        except Exception:
            pass
        return True

    def open_history_window(self):
        """Open (or refocus + reload) the history viewer window."""
        # Local import: pywebview is a GUI-only dependency, kept out of the
        # headless CLI import chain (see comment at top of this module).
        import webview

        url = os.path.join(GUI_DIR, "history.html")
        if self._reuse_window(self._history_window, url):
            return

        self._history_window = webview.create_window(
            title="Query History",
            url=url,
            js_api=self,
            width=700,
            height=500,
            resizable=True,
            background_color="#0b0716",
            text_select=True,
        )

    def open_background_logs_window(self):
        """Open (or refocus + reload) the background logs viewer window."""

        import webview

        url = os.path.join(GUI_DIR, "background_logs.html")
        if self._reuse_window(self._background_logs_window, url):
            return

        self._background_logs_window = webview.create_window(
            title="Background Logs",
            url=url,
            js_api=self,
            width=700,
            height=500,
            resizable=True,
            background_color="#0b0716",
            text_select=True,
        )

    def open_stats_window(self):
        """
        Open (or refocus + reload) the statistics dashboard window, docked to
        the right edge of the main window so it sits beside it instead of
        covering it. Falls back to the OS default position if the main window's
        geometry can't be read.
        """
        # Local import: pywebview is a GUI-only dependency, kept out of the
        # headless CLI import chain (see comment at top of this module).
        import webview

        url = os.path.join(GUI_DIR, "dashboard.html")
        if self._reuse_window(self._stats_window, url):
            return

        kwargs = {
            "title": "Statistics",
            "url": url,
            "js_api": self,
            "width": 760,
            "height": 620,
            "resizable": True,
            "background_color": "#0b0716",
            "text_select": True,
        }

        pos = self._dock_position(kwargs["width"], kwargs["height"])
        if pos is not None:
            kwargs["x"], kwargs["y"] = pos

        self._stats_window = webview.create_window(**kwargs)

    def _dock_position(self, win_w, win_h):
        """
        Compute on-screen (x, y) to dock a secondary window beside the main one:
        to its right if there's room, otherwise to its left, otherwise clamped
        so the window stays fully within the screen work area (never off-screen).
        Returns None if the main window isn't attached or its geometry can't be
        read, so the caller falls back to the OS default position.
        """
        if self._webview_window is None:
            return None
        try:
            raw = self._webview_window.evaluate_js(
                "JSON.stringify({"
                "x: window.screenX, y: window.screenY, w: window.outerWidth,"
                "sx: (screen.availLeft || 0), sy: (screen.availTop || 0),"
                "sw: screen.availWidth, sh: screen.availHeight"
                "})"
            )
            data = json.loads(raw) if raw else {}
            main_x = int(data["x"])
            main_y = int(data["y"])
            main_w = int(data["w"])
            sx = int(data["sx"])
            sy = int(data["sy"])
            sw = int(data["sw"])
            sh = int(data["sh"])
        except Exception:
            return None

        gap = 6
        right = main_x + main_w + gap
        left = main_x - gap - win_w

        if right + win_w <= sx + sw:
            x = right  # fits to the right of the main window
        elif left >= sx:
            x = left  # otherwise dock to the left
        else:
            # Neither side fits cleanly — clamp so it stays fully on screen.
            x = max(sx, min(right, sx + sw - win_w))

        # Align with the main window's top, clamped to the work area.
        y = max(sy, min(main_y, sy + sh - win_h))
        return x, y

    # ------------------------------------------------------------------
    # Python -> JS fire-and-forget queue (direct reads like _dock_position stay direct)
    # ------------------------------------------------------------------

    _UI_QUEUE_LIMIT = 200

    def _call_ui(self, fn_name, *args):
        """Queue or immediately call a JS function, JSON-encoded and typeof-guarded."""
        encoded_args = ", ".join(json.dumps(arg) for arg in args)
        script = f"typeof {fn_name} === 'function' && {fn_name}({encoded_args})"
        if not getattr(self, "_ui_ready", True) or not self._webview_window:
            lock = getattr(self, "_ui_queue_lock", None)
            queue = getattr(self, "_ui_queue", None)
            if lock is not None and queue is not None:
                with lock:
                    if len(queue) >= self._UI_QUEUE_LIMIT:
                        drop_idx = next(
                            (
                                i
                                for i, (name, _) in enumerate(queue)
                                if name == "update_log"
                            ),
                            0,
                        )
                        queue.pop(drop_idx)
                    queue.append((fn_name, script))
            return
        try:
            self._webview_window.evaluate_js(script)
        except Exception:
            pass

    def mark_ui_ready(self):
        """Called by the page after pywebviewready; flushes queued UI calls in order."""
        lock = getattr(self, "_ui_queue_lock", None)
        if lock is not None:
            with lock:
                self._ui_ready = True
                pending = list(getattr(self, "_ui_queue", []))
                if hasattr(self, "_ui_queue"):
                    self._ui_queue.clear()
        else:
            self._ui_ready = True
            pending = []
        if self._webview_window:
            for _name, script in pending:
                try:
                    self._webview_window.evaluate_js(script)
                except Exception:
                    pass
        if self._settings_pending:
            threading.Thread(target=self._watch_pending_settings, daemon=True).start()
        return True

    def start_update_check(self):
        """Start a one-time background update check."""
        if self._update_check_started:
            return
        self._update_check_started = True
        threading.Thread(target=self.run_update_check, daemon=True).start()

    def run_update_check(self):
        """Check for updates and notify the UI when a newer version exists."""
        try:
            needs_update, latest_version = check_for_updates(logger=self.log)
        except Exception as e:
            self.log(f"[ERROR] Error checking for updates: {short_error(e)}")
            return

        if not needs_update or not latest_version:
            return
        if not self._webview_window:
            return

        url = f"https://github.com/{REPO}/releases/latest"
        msg = (
            f"Update available: {latest_version} (current {CURRENT_VERSION}).\n"
            f"Link added to the log area. "
            f"Please download the latest version for better performance and "
            f"to avoid potential issues due to Microsoft updates."
        )

        # Structured call into JS: no native alert(), no HTML parsing.
        self._call_ui(
            "update_log_link",
            f"New version {latest_version} available.",
            "Click here to download",
            url,
        )
        self._call_ui("show_toast", msg, "info")

    def open_link(self, url):
        """Open a URL in the system default browser (PyInstaller-safe)."""
        try:
            if sys.platform == "linux":
                command = shutil.which("xdg-open")
                if command is None:
                    self.log(f"[ERROR] Could not find xdg-open to open {url}")
                    print(f"[ERROR] Could not find xdg-open to open {url}")
                    return False

                # PyInstaller modifies the environment variables of the frozen app.
                # When we spawn "xdg-open", it inherits these broken variables,
                # which causes it and the browser it launches to fail silently.
                env = os.environ.copy()

                if getattr(sys, "frozen", False):
                    # PyInstaller prepends its temp _MEI folder here. This makes xdg-open
                    # try to load the app's bundled libraries instead of system ones,
                    # resulting errors. We restore the original or remove it.
                    lp_orig = env.get("LD_LIBRARY_PATH_ORIG")
                    if lp_orig is not None:
                        env["LD_LIBRARY_PATH"] = lp_orig
                    else:
                        env.pop("LD_LIBRARY_PATH", None)

                    # PyInstaller overrides this, so xdg-open can't find system .desktop files
                    # so it doesn't know which browser to launch. Removing
                    # the _MEI path allows xdg-open to fall back to standard system paths.
                    if "XDG_DATA_DIRS" in env:
                        # Get the exact PyInstaller temp folder path
                        meipass = getattr(sys, "_MEIPASS", None)
                        if meipass:
                            clean_paths = [
                                p
                                for p in env["XDG_DATA_DIRS"].split(":")
                                if not p.startswith(meipass)
                            ]

                            if not clean_paths:
                                clean_paths = ["/usr/local/share", "/usr/share"]

                            env["XDG_DATA_DIRS"] = ":".join(clean_paths)

                # start_new_session=True ensures the browser process survives
                # even if the user closes MinecrosoftRewards immediately after clicking a link.
                subprocess.Popen(
                    [command, url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    env=env,
                )
                return True
            else:
                # Windows handle this natively without PyInstaller issues
                return webbrowser.open(url)

        except OSError as e:
            self.log(f"[ERROR] Failed to open {url}: {short_error(e)}")
            print(f"[ERROR] Failed to open {url}: {short_error(e)}")
            return False

    # ------------------------------------------------------------------
    # Exposed to JS: Settings > About
    # ------------------------------------------------------------------

    def get_app_info(self):
        """Return version and storage details for the About panel."""
        return {
            "version": CURRENT_VERSION,
            "app_dir": APP_DIR,
            "repo_url": f"https://github.com/{REPO}",
            "platform": platform.system(),
        }

    def open_data_folder(self):
        """
        Open the app data folder (profiles, settings.json, logs) in the OS
        file manager.

        Returns:
            bool: True if the file manager was launched, False otherwise.
        """
        try:
            if sys.platform == "win32":
                os.startfile(APP_DIR)
            else:
                subprocess.Popen(
                    ["xdg-open", APP_DIR],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            return True
        except Exception as e:
            self.log(f"[ERROR] Could not open the data folder: {short_error(e)}")
            return False

    def check_updates_now(self):
        """
        Check GitHub for a newer release on demand (About panel button).

        Unlike the launch-time check, the result is returned to the caller
        instead of being pushed into the activity log.

        Returns:
            dict: {ok, update_available, latest, current, url}. `ok` is False
                when GitHub could not be reached; `latest` is None then.
        """
        try:
            needs_update, latest = check_for_updates(logger=self.log)
        except Exception as e:
            self.log(f"[ERROR] Error checking for updates: {short_error(e)}")
            needs_update, latest = False, None
        return {
            "ok": latest is not None,
            "update_available": bool(needs_update and latest),
            "latest": latest,
            "current": CURRENT_VERSION,
            "url": f"https://github.com/{REPO}/releases/latest",
        }

    def load_driver_in_background(self):
        """Warmup the WebDriver download, only if an account is selected."""
        self._load_pending_settings()
        if self.account_manager.current_id() is None:
            # Nothing to warm up; empty state.
            self._call_ui("stop_loader")
            return

        self.is_driver_loading = True
        try:
            with self._background_browser(self.driver_manager) as warmup_driver:
                # Reuse the warmup driver — already open and bound to this
                # account's logged-in profile — to refresh the real points
                # balance on every launch, so the GUI always opens on an
                # up-to-date total (no extra browser, no UI blocking).
                self._refresh_balance_on_launch(warmup_driver)
        except Exception as e:
            self.log(f"[ERROR] Error loading WebDriver: {short_error(e)}")
        finally:
            self.is_driver_loading = False
            self._call_ui("stop_loader")

    def check_driver_status(self):
        """Return True while the driver warmup thread is active."""
        return self.is_driver_loading

    # ------------------------------------------------------------------
    # Exposed to JS: global settings
    # ------------------------------------------------------------------

    def is_settings_readable(self):
        """
        Return False while settings.json is locked and was never read.

        The Settings window asks this first: every getter would answer with
        defaults then, and Save would write them over the real values.
        """
        # Each read already retries a short lock for about a second.
        for _attempt in range(2):
            if self.global_settings.is_readable():
                return True
        self.log("[WARNING] settings.json could not be read; Settings can't be saved.")
        return False

    def get_settings(self):
        """Return global settings (hide_browser, current_account_id, schema_version)."""
        return self.global_settings.get_settings()

    def set_hide_browser(self, is_hide):
        """
        Persist and apply the hide-browser setting.

        Args:
            is_hide (bool): True to hide the browser, False to show it.

        Returns:
            bool: True if the setting was successfully updated, False otherwise.
        """
        self.hide_browser = bool(is_hide)
        if self.driver_manager is not None:
            self.driver_manager.hide_browser = bool(is_hide)
        self.global_settings.set_hide_browser(is_hide)
        self.log(f"Browser hidden mode: {'ON' if is_hide else 'OFF'}")

    def get_close_to_tray(self):
        """Return whether the window X-close should minimize to tray."""
        return bool(self.global_settings.get_settings().get("close_to_tray", True))

    def set_close_to_tray(self, value):
        """
        Persist the close-to-tray setting. Reads at app startup, so a
        change only takes effect on the next launch.

        Args:
            value (bool): True to hide the window on X (close-to-tray),
                False to quit the app entirely on X.
        """
        self.global_settings.set_close_to_tray(value)
        state = "ON (X → tray)" if value else "OFF (X → quit)"
        self.log(f"Close-to-tray: {state}. Restart to apply.")

    def get_enable_daily_tasks(self):
        """Return whether Daily Tasks are enabled."""
        return self.global_settings.get_enable_daily_tasks()

    def set_enable_daily_tasks(self, enabled):
        """
        Persist the Daily Tasks toggle.

        Args:
            enabled (bool): True to enable Daily Tasks, False to disable it.

        Returns:
            bool: True once the setting is saved.
        """
        self.global_settings.set_enable_daily_tasks(enabled)
        self.log(f"Daily Tasks: {'ON' if enabled else 'OFF'}")
        return True

    def get_enable_visual_search(self):
        """Return whether Visual Search is enabled."""
        return self.global_settings.get_enable_visual_search()

    def set_enable_visual_search(self, enabled):
        """
        Persist the Visual Search toggle.

        Args:
            enabled (bool): True to enable Visual Search, False to disable it.

        Returns:
            bool: True once the setting is saved.
        """
        self.global_settings.set_enable_visual_search(enabled)
        self.log(f"Visual Search: {'ON' if enabled else 'OFF'}")
        return True

    def get_force_tasks(self):
        """Return the persisted task rerun preferences."""
        return self.global_settings.get_force_tasks()

    def set_force_tasks(self, force_daily_tasks, force_visual_search):
        """Persist whether completed Daily Set and visual-search tasks may rerun."""
        self.global_settings.set_force_tasks(force_daily_tasks, force_visual_search)
        self.log(
            f"Force daily tasks: {'ON' if force_daily_tasks else 'OFF'} - "
            f"Force visual search: {'ON' if force_visual_search else 'OFF'}"
        )
        return True

    def get_daily_first(self):
        """Return whether the Daily Set runs before this phase's searches."""
        if self.daily_first is not None:
            return bool(self.daily_first)
        return bool(self.global_settings.get_daily_first())

    def set_daily_first(self, enabled):
        """
        Persist whether the Daily Set runs before the search queries.

        Returns:
            bool: True once the setting is saved.
        """
        self.global_settings.set_daily_first(enabled)
        self.log(
            f"Daily Set order: {'before searches' if enabled else 'after searches'}"
        )
        return True

    def get_queries_counts(self):
        """
        Return the saved PC and Mobile query counts from global settings.

        Returns:
            dict: {"queries_pc": int, "queries_mobile": int}
        """
        return {
            "queries_pc": self.global_settings.get_queries_pc(),
            "queries_mobile": self.global_settings.get_queries_mobile(),
        }

    def set_queries_counts(self, queries_pc, queries_mobile):
        """
        Save PC and Mobile query counts to global settings.

        Args:
            queries_pc (int): Number of PC searches.
            queries_mobile (int): Number of mobile searches.

        Returns:
            bool: True if successfully saved, False otherwise.
        """
        # Until the page has the saved counts, it shows (and sends) defaults.
        if self._settings_pending:
            return False
        try:
            before = (
                self.global_settings.get_queries_pc(),
                self.global_settings.get_queries_mobile(),
            )

            self.global_settings.set_queries_pc(queries_pc)
            self.global_settings.set_queries_mobile(queries_mobile)

            after = (
                self.global_settings.get_queries_pc(),
                self.global_settings.get_queries_mobile(),
            )

            if after != before:
                self.log(f"Search counts saved: PC={after[0]}, Mobile={after[1]}")
            return True
        except Exception as e:
            self.log(f"[WARNING] Failed to save search counts: {short_error(e)}")
            return False

    def get_batch_include_daily_tasks(self):
        """Return the saved Daily tasks choice for a multi-account batch."""
        return bool(
            self.global_settings.get_settings().get("batch_include_daily_tasks", False)
        )

    def set_batch_include_daily_tasks(self, include_daily_tasks):
        """Persist the Daily tasks choice used by the next account batch."""
        if self._settings_pending:
            return False
        try:
            updater = getattr(self.global_settings, "settings_for_update", None)
            settings = updater() if updater else self.global_settings.get_settings()
            settings["batch_include_daily_tasks"] = bool(include_daily_tasks)
            self.global_settings.save_settings(settings)
            return True
        except Exception as e:
            self.log(
                f"[WARNING] Failed to save batch Daily tasks setting: {short_error(e)}"
            )
            return False

    def get_behavior_options(self):
        """Return {random_search_pauses, show_cursor} for the Settings modal."""
        return self._behavior_options()

    def set_behavior_options(self, random_search_pauses, show_cursor):
        """
        Persist the random-pause and debug-cursor switches and apply them.

        Returns:
            bool: True if saved, False otherwise.
        """
        try:
            self.global_settings.set_behavior_options(random_search_pauses, show_cursor)
        except Exception as e:
            self.log(
                f"[WARNING] Failed to save search behavior options: {short_error(e)}"
            )
            return False
        self._apply_behavior_options()
        return True

    def get_batch_pacing(self):
        """Return how "Run all accounts" paces accounts (see batch_pacing.py)."""
        return self.global_settings.get_batch_pacing()

    def set_batch_pacing(self, pacing):
        """
        Persist the multi-account batch pacing from the Settings modal.

        Returns:
            bool: True if every value was valid and saved, False otherwise.
        """
        try:
            return self.global_settings.set_batch_pacing(pacing)
        except Exception as e:
            self.log(f"[WARNING] Failed to save batch pacing: {short_error(e)}")
            return False

    def get_manual_search_delay(self):
        """
        Return the min/max delay for normal manual searches, in seconds.

        Returns:
            dict: {"minimum": min_delay, "maximum": max_delay}
        """
        minimum, maximum = self.global_settings.get_manual_search_delay()

        return {"minimum": minimum, "maximum": maximum}

    def set_manual_search_delay(self, minimum, maximum):
        """
        Persist the min/max delay for normal manual searches, in seconds.

        Args:
            minimum (float): Minimum delay in seconds.
            maximum (float): Maximum delay in seconds.

        Returns:
            bool: True if successfully saved, False otherwise.
        """
        try:
            return self.global_settings.set_manual_search_delay(minimum, maximum)
        except Exception as e:
            self.log(f"[WARNING] Failed to save manual search delay: {short_error(e)}")
            return False

    def get_star_prompt_state(self):
        return self.global_settings.get_star_prompt_state()

    def postpone_star_prompt(self):
        return self.global_settings.postpone_star_prompt()

    def disable_star_prompt(self):
        return self.global_settings.disable_star_prompt()

    # ------------------------------------------------------------------
    # Exposed to JS: LLM-generated search terms + locale
    # ------------------------------------------------------------------

    def get_llm_config(self):
        """
        Return the LLM query-generation config plus the effective locale.

        Returns:
            dict: use_llm_queries, llm_provider, llm_model, llm_api_key,
            llm_base_url,
            search_locale, detected_locale, effective_locale.
        """
        cfg = self.global_settings.get_llm_config()
        cfg["effective_locale"] = self.global_settings.get_effective_locale()
        # Lets the Settings UI label the blank model choice with the actual
        # default id for the selected provider.
        cfg["default_models"] = dict(llm.DEFAULT_MODELS)
        return cfg

    def set_llm_config(
        self,
        use_llm_queries,
        provider,
        model,
        api_key,
        search_locale="auto",
        base_url="",
    ):
        """
        Persist the LLM query-generation config from the Settings modal.

        Returns:
            bool: True on success, False otherwise.
        """
        try:
            self.global_settings.set_llm_config(
                use_llm_queries, provider, model, api_key, search_locale, base_url
            )
            state = "ON" if use_llm_queries else "OFF"
            self.log(f"LLM query generation: {state} ({provider}).")
            return True
        except Exception as e:
            self.log(f"[WARNING] Failed to save LLM config: {short_error(e)}")
            return False

    def list_llm_models(self, provider, api_key, base_url=""):
        """
        Fetch the chat models `api_key` can use at `provider`, for the model
        picker in Settings > Search terms. Never raises.

        Returns:
            dict: {ok, models: [{id, label}], error?} — see llm.list_models.
        """
        return llm.list_models(provider, api_key, base_url, logger=self.log)

    def set_detected_locale(self, locale):
        """
        Store the locale the GUI read from navigator.language.

        Returns:
            bool: True on success, False otherwise.
        """
        try:
            self.global_settings.set_detected_locale(locale)
            return True
        except Exception as e:
            self.log(f"[WARNING] Failed to save detected locale: {short_error(e)}")
            return False

    # ------------------------------------------------------------------
    # Exposed to JS: per-account schedule + startup
    # ------------------------------------------------------------------

    def is_running(self):
        """True when the bot is mid-run. Used by the headless runner to avoid overlap."""
        return self._run_lock.locked()

    def stop(self):
        """
        User-initiated graceful stop.

        Sets the stop flag so cooperating loops (searches, daily set) bail at
        the next checkpoint, and force-quits the active driver to break any
        in-progress Selenium call. The current run thread will exit through
        its normal `finally` cleanup, which re-enables the Start button.
        """
        if not self._run_lock.locked():
            return False

        self.log("Stop requested. Closing browser…")
        self._stop_event.set()

        try:
            if self._driver is not None:
                self._driver.quit()
        except Exception:
            pass
        return True

    def shut_down(self, grace=5.0):
        """
        End everything that would keep the app alive once its window is gone.

        A First Setup still waiting for the sign-in is cancelled: its own thread
        closes Edge, restores the Edge policy and removes the new account.
        """
        self._closing = True
        # The page is gone; a call to it could wait forever.
        self._ui_ready = False
        self._stop_event.set()
        self.stop()

        deadline = time.monotonic() + grace
        while self._setup_driver is not None and time.monotonic() < deadline:
            time.sleep(0.1)
        # Still busy, for example with a page that does not load: break it off.
        driver, self._setup_driver = self._setup_driver, None
        self._quit_quietly(driver)

        # The hidden browser runs in a thread that ends with the process. Wait
        # for it: a leftover Edge would keep the account's profile in use.
        deadline = time.monotonic() + 20.0
        while self._background_browser_open and time.monotonic() < deadline:
            driver, self._background_driver = self._background_driver, None
            self._quit_quietly(driver)
            time.sleep(0.1)

    @staticmethod
    def _quit_quietly(driver):
        """Close a browser that may be gone already."""
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass

    @contextmanager
    def _background_browser(self, driver_manager):
        """Open a hidden browser that shut_down() can close at any moment."""
        # Set before the check: shut_down() sets _closing first and then looks here.
        self._background_browser_open = True
        driver = None
        try:
            if self._closing:
                raise RuntimeError("MinecrosoftRewards is closing.")
            driver = driver_manager.setup_driver(headless=True)
            self._background_driver = driver
            if self._closing:
                raise RuntimeError("MinecrosoftRewards is closing.")
            yield driver
        finally:
            self._background_driver = None
            self._quit_quietly(driver)
            self._background_browser_open = False

    def _reset_stop(self):
        """Forget an earlier Stop, unless the app is closing."""
        self._stop_event.clear()
        if self._closing:
            self._stop_event.set()

    def _get_account_schedule(self, account_id):
        """Return the merged schedule for one account."""
        return AccountMetaManager(account_id).get_schedule()

    def _get_batch_query_counts(self, schedule):
        """Return usable search counts for a batch account.

        Older account metadata can contain ``0/0`` after the schedule editor
        was saved while the schedule was disabled.  That should not abort a
        manual batch; use the current global counts as the compatibility
        fallback while preserving any non-zero per-account value.
        """
        try:
            pc = max(0, min(130, int(schedule.get("queries_pc", 0))))
        except (AttributeError, TypeError, ValueError):
            pc = 0
        try:
            mobile = max(0, min(99, int(schedule.get("queries_mobile", 0))))
        except (AttributeError, TypeError, ValueError):
            mobile = 0

        if pc == 0 and mobile == 0:
            pc = self.global_settings.get_queries_pc()
            mobile = self.global_settings.get_queries_mobile()
            self.log(
                "[WARNING] Account schedule has no search counts; "
                f"using global defaults PC={pc}, Mobile={mobile}."
            )
        return pc, mobile

    def _is_account_completed_today(self, account_id):
        """Return whether an account has a successful run recorded today."""
        from datetime import date

        return (
            self._get_account_schedule(account_id).get("last_triggered_date")
            == date.today().isoformat()
        )

    def _mark_account_completed_today(self, account_id):
        """Persist a successful account run as complete for the run's start date."""
        meta = AccountMetaManager(account_id)
        schedule = meta.get_schedule()
        run_date = getattr(self, "_run_started_date", None) or date.today().isoformat()
        schedule["last_triggered_date"] = run_date
        meta.set_schedule(schedule)

    def _notify_account_run_state(self, account_id, state, progress=None):
        """Send per-account state ('ready'|'running'|'done'|'failed') and 0..1 progress."""
        if not account_id:
            return
        prog_val = (
            None if progress is None else round(max(0.0, min(1.0, float(progress))), 4)
        )
        self._call_ui("update_account_run_state", account_id, state, prog_val)

    def _safe_task_flags(self, include_daily_tasks):
        """Read Daily/Visual enable toggles safely (defaults if unavailable)."""
        try:
            daily_enabled = bool(self.global_settings.get_enable_daily_tasks())
        except Exception:
            daily_enabled = True
        try:
            visual_enabled = bool(self.global_settings.get_enable_visual_search())
        except Exception:
            visual_enabled = False
        return {
            "include": bool(include_daily_tasks),
            "daily_enabled": daily_enabled,
            "visual_enabled": visual_enabled,
        }

    def _notify_batch_ui(
        self, state, account=None, completed=0, total=0, skipped=0, wait_seconds=0
    ):
        """
        Update batch-specific GUI state when a webview is attached.

        `state` is "running", "waiting" (pausing `wait_seconds` before
        `account` starts) or "idle".
        """
        self._call_ui(
            "update_batch_run_ui",
            state,
            account,
            int(completed),
            int(total),
            int(skipped),
            round(float(wait_seconds), 1),
        )

    def _select_account_for_batch(self, account_id):
        """Switch backend context and refresh the GUI for a batch account."""
        self.account_manager.select(account_id)
        self._rebuild_account_context(account_id)
        self._broadcast_account_ui()

    def _batch_random(self):
        """Randomness source for batch planning; tests pin it with a seed."""
        return getattr(self, "_batch_rng", None) or random

    def _get_batch_pacing(self):
        """Return the saved batch pacing, or the defaults if it can't be read."""
        try:
            return self.global_settings.get_batch_pacing()
        except Exception as e:
            self.log(
                f"[WARNING] Could not read batch pacing, using defaults: {short_error(e)}"
            )
            return default_batch_pacing()

    def _new_batch_eta(
        self, plans, phase_gap_range, include_daily_tasks, schedules_by_id=None
    ):
        """Set up the time-left estimate for a planned batch without extra unguarded reads."""
        try:
            delay = self.global_settings.get_manual_search_delay()
        except Exception:
            delay = DEFAULT_SEARCH_DELAY
        prior = expected_search_seconds(
            delay, self._behavior_options()["random_search_pauses"]
        )

        timed = {}
        for plan in plans:
            aid = plan.account["id"]
            if schedules_by_id is not None and aid in schedules_by_id:
                schedule = schedules_by_id[aid]
            else:
                try:
                    schedule = self._get_account_schedule(aid)
                except Exception as e:
                    self.log(
                        f"[WARNING] Could not read schedule for ETA of '{aid}': {short_error(e)}"
                    )
                    schedule = {}
            if schedule.get("enabled") and schedule.get("advancedScheduling"):
                try:
                    hours = max(1.0, float(schedule.get("runDuration", 3)))
                except (TypeError, ValueError):
                    hours = 3.0
                timed[aid] = hours * 3600

        # sample_pause draws from Beta(2, 4), whose mean is a third of the range.
        phase_gap_mean = 0.0
        if phase_gap_range:
            low, high = phase_gap_range
            phase_gap_mean = low + (high - low) / 3

        return BatchEta(
            plans,
            prior,
            phase_gap_mean=phase_gap_mean,
            include_daily_tasks=include_daily_tasks,
            timed_accounts=timed,
        )

    def _report_batch_eta(self, log=False):
        """Send the batch's time left to the GUI, and to the log when asked."""
        eta = getattr(self, "_batch_eta", None)
        if eta is None:
            return
        seconds = eta.seconds_left()
        if log:
            done_at = time.strftime("%H:%M", time.localtime(time.time() + seconds))
            self.log(
                f"Batch time left: about {format_eta(seconds)} (done around {done_at})."
            )
        self._call_ui("update_batch_eta", round(float(seconds)))

    def _on_search_done(self, succeeded):
        """Called by the search loop after each search; advances ETA and progress."""
        eta = getattr(self, "_batch_eta", None)
        if eta is not None:
            eta.search_done()
            self._report_batch_eta()

        prog = getattr(self, "_active_progress", None)
        if prog is not None:
            if succeeded:
                prog["done"] = min(prog["total"], prog["done"] + 1)
            ratio = min(1.0, prog["done"] / prog["total"]) if prog["total"] > 0 else 1.0
            self._notify_account_run_state(prog["account_id"], "running", ratio)

    def _log_batch_plan(self, plans, pacing):
        """Write the order and counts the batch is about to use to the log."""
        if not plans:
            return
        if not pacing["enabled"]:
            self.log(
                "Batch pacing is off: running accounts back to back in list order."
            )
        steps = []
        for plan in plans:
            parts = [f"PC {plan.pc_count}", f"Mobile {plan.mobile_count}"]
            if plan.mobile_first and plan.pc_count and plan.mobile_count:
                parts.append("Mobile first")
            steps.append(f"{plan.account['label']} ({', '.join(parts)})")
        self.log("Batch plan: " + " → ".join(steps))

    def _empty_batch_result(self, status, failed_account_id=None):
        return {
            "status": status,
            "completed_account_ids": [],
            "skipped_account_ids": [],
            "failed_accounts": [],
            "daily_task_failure_accounts": [],
            "retried_account_ids": [],
            "failed_account_id": failed_account_id,
        }

    def run_all_accounts(self, include_daily_tasks=False):
        """
        Run every ready account in turn, retrying missing work once at the end.

        One account failing (shortfall, browser error, unreadable meta, or
        exception) never stops the others. Only Stop ends the batch early.
        """
        if not self._run_lock.locked() and not self._page_choices_current():
            self._notify_batch_ui("idle")
            res = self._empty_batch_result("failed")
            res["error"] = "settings_unreadable"
            return res
        if not self._run_lock.acquire(blocking=False):
            return self._empty_batch_result("busy")

        self._reset_stop()
        keep_awake(True)
        lease = None
        original_account_id = None
        completed = []
        marked_accounts = set()
        skipped = []
        failed_accounts = []
        daily_task_failure_accounts = []
        retried_account_ids = []
        batch_run_id = uuid.uuid4().hex[:12]
        account_dates = {}
        interrupted_account_id = None
        stopped_early = False

        try:
            try:
                original_account_id = self.account_manager.current_id()
            except Exception:
                original_account_id = None

            # FR5: single 60 s deadline loop — stop every scheduled run that grabs
            # the lock, honor Stop immediately, wait on unreadable/initializing locks.
            wait_deadline = time.monotonic() + 60.0
            stop_requested_at = {}
            while True:
                if self._stop_event.is_set():
                    self.log("Batch stopped while waiting for the scheduled run.")
                    self._notify_batch_ui("idle")
                    return self._empty_batch_result("stopped")
                active = self.run_coordinator.active_run()
                if active is None:
                    lease = self.run_coordinator.acquire(RUN_ORIGIN_BATCH)
                    if lease is not None:
                        break
                    if time.monotonic() >= wait_deadline:
                        self._notify_batch_ui("idle")
                        return self._empty_batch_result("busy")
                    continue
                if active.get("unreadable") or active.get("initializing"):
                    if time.monotonic() >= wait_deadline:
                        self._notify_batch_ui("idle")
                        return self._empty_batch_result("busy")
                    if self._stop_event.wait(0.2):
                        self.log("Batch stopped while waiting for the active run.")
                        self._notify_batch_ui("idle")
                        return self._empty_batch_result("stopped")
                    continue
                if active.get("origin") != RUN_ORIGIN_SCHEDULED:
                    self._notify_batch_ui("idle")
                    return self._empty_batch_result("busy")
                sid = active.get("session_id")
                now = time.monotonic()
                last_req = stop_requested_at.get(sid)
                if last_req is None or (now - last_req) >= 3.0:
                    if last_req is None:
                        self.log(
                            "Stopping scheduled run before starting account batch…"
                        )
                    try:
                        self.run_coordinator.request_stop_for_scheduled()
                    except OSError as e:
                        self.log(
                            f"[WARNING] Could not signal scheduled run to stop: {short_error(e)}"
                        )
                    stop_requested_at[sid] = now
                remaining = wait_deadline - now
                if remaining <= 0:
                    self._notify_batch_ui("idle")
                    return self._empty_batch_result("busy")
                slice_s = min(0.2, remaining)
                self.run_coordinator.wait_for_release(
                    slice_s, interval=0.05, stop_event=self._stop_event
                )

            all_accounts = None
            list_deadline = time.monotonic() + 3.0
            last_list_err = None
            while True:
                try:
                    all_accounts = self.account_manager.list()
                    break
                except OSError as e:
                    last_list_err = e
                    if time.monotonic() >= list_deadline:
                        break
                    if self._stop_event.wait(0.25):
                        self.log("Batch stopped while reading the accounts list.")
                        self._notify_batch_ui("idle")
                        return self._empty_batch_result("stopped")
            if all_accounts is None:
                self.log(
                    f"[ERROR] Could not read accounts list: {short_error(last_list_err)}"
                )
                self._notify_batch_ui("idle")
                res = self._empty_batch_result("failed")
                res["error"] = "account_unreadable"
                return res
            runnable_accounts = []
            plan_failed_accounts = []
            for account in all_accounts:
                account_id = account.get("id")
                label = account.get("label") or account_id or "Account"
                if not account_id:
                    continue
                if account.get("unreadable"):
                    self.log(
                        f"[WARNING] '{label}': account metadata is unreadable. "
                        "Will retry planning at the end of the batch."
                    )
                    plan_failed_accounts.append(account)
                    continue
                if not account.get("first_setup_done"):
                    continue
                try:
                    done_today = bool(self._is_account_completed_today(account_id))
                except Exception as e:
                    self.log(
                        f"[WARNING] Could not check today's status for '{label}': {short_error(e)}"
                    )
                    plan_failed_accounts.append(account)
                    continue
                if done_today:
                    skipped.append(account_id)
                    self.log(f"Skipping '{label}': completed today.")
                else:
                    runnable_accounts.append(account)

            pacing = self._get_batch_pacing()
            counts = {}
            schedules_by_id = {}
            plannable_accounts = []
            for account in runnable_accounts:
                account_id = account["id"]
                label = account.get("label") or account_id
                try:
                    schedule = self._get_account_schedule(account_id)
                    schedules_by_id[account_id] = schedule
                    counts[account_id] = self._get_batch_query_counts(schedule)
                    plannable_accounts.append(account)
                except Exception as e:
                    self.log(
                        f"[WARNING] Could not read schedule for '{label}': {short_error(e)}. "
                        "Will retry planning at the end of the batch."
                    )
                    plan_failed_accounts.append(account)

            plans = plan_batch(
                plannable_accounts, counts, pacing, rng=self._batch_random()
            )
            self._log_batch_plan(plans, pacing)
            phase_gap_range = (
                (pacing["phase_gap_min"], pacing["phase_gap_max"])
                if pacing["enabled"]
                else None
            )
            self._batch_eta = self._new_batch_eta(
                plans,
                phase_gap_range,
                bool(include_daily_tasks),
                schedules_by_id=schedules_by_id,
            )
            self._report_batch_eta(log=True)

            total = len(plans) + len(plan_failed_accounts)
            skipped_count = len(skipped)
            self._notify_batch_ui(
                "running", completed=0, total=total, skipped=skipped_count
            )

            task_flags = self._safe_task_flags(include_daily_tasks)
            retry_queue = []
            progress_tracker = {}

            def _try_mark(account_id, run_date):
                if account_id in marked_accounts:
                    return
                self._run_started_date = run_date
                self._mark_account_completed_today(account_id)
                marked_accounts.add(account_id)

            def _sort_unfinished_item(item):
                """Sort one unfinished queue item into completed+daily_failure or failed_accounts (FR2)."""
                acc = item["account"]
                aid = acc["id"]
                lbl = acc.get("label") or aid
                if item["plan"] is None:
                    failed_accounts.append(
                        {
                            "id": aid,
                            "label": lbl,
                            "error": item["error"],
                            "missing": None,
                        }
                    )
                    return
                miss = missing_work(item["plan"], item["outcome"], item["tasks_state"])
                if (
                    miss["pc"] == 0
                    and miss["mobile"] == 0
                    and item["kind"] != "marker_only"
                    and aid in marked_accounts
                ):
                    if aid not in completed:
                        completed.append(aid)
                    if miss["daily"] or miss["visual"]:
                        daily_task_failure_accounts.append(
                            {"id": aid, "label": lbl, "missing": miss}
                        )
                elif (
                    miss["pc"] == 0
                    and miss["mobile"] == 0
                    and aid not in marked_accounts
                ):
                    failed_accounts.append(
                        {
                            "id": aid,
                            "label": lbl,
                            "error": "marker_not_saved",
                            "missing": miss,
                        }
                    )
                else:
                    failed_accounts.append(
                        {
                            "id": aid,
                            "label": lbl,
                            "error": item["error"],
                            "missing": miss,
                        }
                    )

            for main_idx, plan in enumerate(plans):
                account = plan.account
                account_id = account["id"]
                label = account.get("label") or account_id

                if self._stop_event.is_set():
                    stopped_early = True
                    break

                if plan.gap_before > 0:
                    self._batch_eta.start_wait(account_id)
                    self.log(
                        f"Waiting {format_duration(plan.gap_before)} before "
                        f"starting '{label}'…"
                    )
                    self._notify_batch_ui(
                        "waiting",
                        label,
                        completed=main_idx,
                        total=total,
                        skipped=skipped_count,
                        wait_seconds=plan.gap_before,
                    )
                    self._report_batch_eta()
                    if self._sleep_with_stop(plan.gap_before):
                        self.log("Batch stopped while waiting for the next account.")
                        stopped_early = True
                        interrupted_account_id = None
                        break

                account_dates[account_id] = date.today().isoformat()
                self._run_started_date = account_dates[account_id]
                self._current_batch_merge_key = f"{batch_run_id}:{account_id}"
                planned_total = max(0, plan.pc_count + plan.mobile_count)
                progress_tracker[account_id] = {
                    "account_id": account_id,
                    "done": 0,
                    "total": planned_total,
                }
                self._active_progress = progress_tracker[account_id]
                self._notify_batch_ui(
                    "running",
                    label,
                    completed=main_idx,
                    total=total,
                    skipped=skipped_count,
                )
                self._notify_account_run_state(
                    account_id, "running", 0.0 if planned_total > 0 else None
                )
                self._batch_eta.start_account(account_id)
                self._report_batch_eta(log=True)

                outcome = {
                    "completed": False,
                    "stopped": False,
                    "error": None,
                    "pc_completed": 0,
                    "mobile_completed": 0,
                    "daily_success": None,
                }
                visual_settled = False
                self._visual_search_settled = False
                try:
                    self._select_account_for_batch(account_id)
                    outcome = self._run_current_account(
                        plan.pc_count,
                        plan.mobile_count,
                        include_daily_tasks=bool(include_daily_tasks),
                        mobile_first=plan.mobile_first,
                        phase_gap_range=phase_gap_range,
                    )
                    visual_settled = bool(
                        getattr(self, "_visual_search_settled", False)
                    )
                except Exception as e:
                    outcome["error"] = f"exception: {short_error(e)}"
                    self.log(
                        f"[WARNING] '{label}' hit an error: {short_error(e)}. "
                        "Moving on, will retry at the end."
                    )
                finally:
                    self._active_progress = None
                    self._current_batch_merge_key = None

                self._batch_eta.finish_account(account_id)
                if outcome.get("stopped") or self._stop_event.is_set():
                    self.log(f"Batch stopped at '{label}'.")
                    stopped_early = True
                    interrupted_account_id = account_id
                    break

                tasks_state = {**task_flags, "visual_settled": visual_settled}
                missing = missing_work(plan, outcome, tasks_state)
                done_searches = max(0, int(outcome.get("pc_completed") or 0)) + max(
                    0, int(outcome.get("mobile_completed") or 0)
                )
                progress_tracker[account_id]["done"] = min(
                    planned_total,
                    max(progress_tracker[account_id]["done"], done_searches),
                )
                ratio = (
                    min(1.0, progress_tracker[account_id]["done"] / planned_total)
                    if planned_total > 0
                    else 1.0
                )

                searches_done = missing["pc"] == 0 and missing["mobile"] == 0
                tasks_done = not missing["daily"] and not missing["visual"]

                if searches_done and tasks_done:
                    try:
                        _try_mark(account_id, account_dates[account_id])
                        completed.append(account_id)
                        self._notify_account_run_state(account_id, "done", 1.0)
                        self.log(f"Completed '{label}'.")
                    except Exception as e:
                        self.log(
                            f"[WARNING] Could not save completion marker for '{label}': {short_error(e)}. "
                            "Will retry saving it at the end."
                        )
                        self._notify_account_run_state(account_id, "failed", ratio)
                        retry_queue.append(
                            {
                                "kind": "marker_only",
                                "account": account,
                                "plan": plan,
                                "outcome": dict(outcome),
                                "tasks_state": tasks_state,
                                "error": "marker_not_saved",
                            }
                        )
                else:
                    if searches_done:
                        try:
                            _try_mark(account_id, account_dates[account_id])
                        except Exception as e:
                            self.log(
                                f"[WARNING] Could not save completion marker for '{label}': {short_error(e)}."
                            )
                    err = outcome.get("error") or (
                        "daily_tasks_failed" if searches_done else "search_incomplete"
                    )
                    self._notify_account_run_state(account_id, "failed", ratio)
                    self.log(
                        f"[WARNING] '{label}' incomplete ({_describe_missing(missing, err)}). "
                        "Moving on, will retry at the end."
                    )
                    retry_queue.append(
                        {
                            "kind": "work",
                            "account": account,
                            "plan": plan,
                            "outcome": dict(outcome),
                            "tasks_state": tasks_state,
                            "error": err,
                        }
                    )

            for account in plan_failed_accounts:
                retry_queue.append(
                    {
                        "kind": "plan_failed",
                        "account": account,
                        "plan": None,
                        "outcome": None,
                        "tasks_state": {**task_flags, "visual_settled": False},
                        "error": "plan_failed",
                    }
                )

            if stopped_early:
                for item in retry_queue:
                    if item["account"]["id"] == interrupted_account_id:
                        continue
                    _sort_unfinished_item(item)
                return {
                    "status": "stopped",
                    "completed_account_ids": completed,
                    "skipped_account_ids": skipped,
                    "failed_accounts": failed_accounts,
                    "daily_task_failure_accounts": daily_task_failure_accounts,
                    "retried_account_ids": retried_account_ids,
                    "failed_account_id": interrupted_account_id,
                    "error": None,
                }

            # ----- Retry pass (at most once per account) -----
            retry_gap_range = (
                (pacing["account_gap_min"], pacing["account_gap_max"])
                if pacing["enabled"]
                else None
            )
            retry_total = len(retry_queue)
            for retry_idx, item in enumerate(retry_queue):
                if self._stop_event.is_set():
                    stopped_early = True
                    interrupted_account_id = None
                    for rem in retry_queue[retry_idx:]:
                        _sort_unfinished_item(rem)
                    break

                account = item["account"]
                account_id = account["id"]
                label = account.get("label") or account_id
                kind = item["kind"]

                if retry_gap_range:
                    gap = 60.0 * sample_pause(
                        *retry_gap_range, rng=self._batch_random()
                    )
                    if gap > 0:
                        self.log(
                            f"Waiting {format_duration(gap)} before retrying '{label}'…"
                        )
                        self._notify_batch_ui(
                            "waiting",
                            f"Retrying {label}",
                            completed=retry_idx,
                            total=retry_total,
                            skipped=skipped_count,
                            wait_seconds=gap,
                        )
                        if self._sleep_with_stop(gap):
                            self.log("Batch stopped while waiting to retry an account.")
                            stopped_early = True
                            interrupted_account_id = None
                            for rem in retry_queue[retry_idx:]:
                                _sort_unfinished_item(rem)
                            break

                retried_account_ids.append(account_id)
                self._notify_batch_ui(
                    "running",
                    f"Retrying {label}",
                    completed=retry_idx,
                    total=retry_total,
                    skipped=skipped_count,
                )

                if kind == "marker_only":
                    try:
                        _try_mark(account_id, account_dates[account_id])
                        completed.append(account_id)
                        self._notify_account_run_state(account_id, "done", 1.0)
                        self.log(f"Saved completion marker for '{label}' on retry.")
                    except Exception as e:
                        self.log(
                            f"[ERROR] Still could not save completion marker for '{label}': {short_error(e)}"
                        )
                        failed_accounts.append(
                            {
                                "id": account_id,
                                "label": label,
                                "error": "marker_not_saved",
                                "missing": {
                                    "pc": 0,
                                    "mobile": 0,
                                    "daily": False,
                                    "visual": False,
                                },
                            }
                        )
                        self._notify_account_run_state(account_id, "failed", 1.0)
                    continue

                if kind == "plan_failed":
                    try:
                        fresh = self.account_manager.get(account_id)
                        if fresh is None:
                            raise ValueError("account not found")
                        if fresh.get("unreadable"):
                            raise OSError("account metadata unreadable")
                        if not fresh.get("first_setup_done"):
                            self.log(f"Skipping '{label}': first setup not completed.")
                            continue
                        account = fresh
                        schedule = self._get_account_schedule(account_id)
                        if (
                            schedule.get("last_triggered_date")
                            == date.today().isoformat()
                        ):
                            skipped.append(account_id)
                            self.log(f"Skipping '{label}': completed today.")
                            continue
                        pc_c, mob_c = self._get_batch_query_counts(schedule)
                        item["plan"] = AccountPlan(
                            account=account,
                            pc_count=pc_c,
                            mobile_count=mob_c,
                            gap_before=0.0,
                            mobile_first=False,
                        )
                        item["outcome"] = {
                            "completed": False,
                            "stopped": False,
                            "error": None,
                            "pc_completed": 0,
                            "mobile_completed": 0,
                            "daily_success": None,
                        }
                        item["tasks_state"] = {**task_flags, "visual_settled": False}
                        account_dates[account_id] = date.today().isoformat()
                    except Exception as e:
                        self.log(
                            f"[ERROR] Could not plan '{label}' on retry: {short_error(e)}"
                        )
                        failed_accounts.append(
                            {
                                "id": account_id,
                                "label": label,
                                "error": "plan_failed",
                                "missing": None,
                            }
                        )
                        self._notify_account_run_state(account_id, "failed", None)
                        continue

                plan = item["plan"]
                combined_outcome = dict(item["outcome"])
                combined_tasks = dict(item["tasks_state"])
                missing = missing_work(plan, combined_outcome, combined_tasks)
                self._batch_eta.add_retry(
                    account_id,
                    missing["pc"],
                    missing["mobile"],
                    include_daily=bool(missing["daily"] or missing["visual"]),
                    gap_before=0.0,
                )
                self._batch_eta.start_account(account_id)
                self._report_batch_eta()

                self._run_started_date = account_dates.get(
                    account_id, date.today().isoformat()
                )
                self._current_batch_merge_key = f"{batch_run_id}:{account_id}"
                planned_total = max(0, plan.pc_count + plan.mobile_count)
                already_done = max(
                    0, int(combined_outcome.get("pc_completed") or 0)
                ) + max(0, int(combined_outcome.get("mobile_completed") or 0))
                progress_tracker[account_id] = {
                    "account_id": account_id,
                    "done": min(planned_total, already_done),
                    "total": planned_total,
                }
                self._active_progress = progress_tracker[account_id]
                self._notify_account_run_state(
                    account_id,
                    "running",
                    (
                        min(1.0, progress_tracker[account_id]["done"] / planned_total)
                        if planned_total > 0
                        else None
                    ),
                )

                last_err = item["error"]
                stopped_in_retry = False
                ran_retry_step = False
                try:
                    self._select_account_for_batch(account_id)
                    self._reset_session_state()

                    if missing["pc"] > 0 or missing["mobile"] > 0:
                        ran_retry_step = True
                        self.log(
                            f"Retrying '{label}': {missing['pc']} PC, "
                            f"{missing['mobile']} Mobile."
                        )
                        r_out = self._run_current_account(
                            missing["pc"],
                            missing["mobile"],
                            include_daily_tasks=False,
                            mobile_first=False,
                            phase_gap_range=phase_gap_range,
                            allow_advanced=False,
                            record_stats=False,
                        )
                        combined_outcome["pc_completed"] = int(
                            combined_outcome.get("pc_completed") or 0
                        ) + int(r_out.get("pc_completed") or 0)
                        combined_outcome["mobile_completed"] = int(
                            combined_outcome.get("mobile_completed") or 0
                        ) + int(r_out.get("mobile_completed") or 0)
                        if r_out.get("error"):
                            last_err = r_out["error"]
                        if r_out.get("stopped") or self._stop_event.is_set():
                            stopped_in_retry = True

                    if not stopped_in_retry and (missing["daily"] or missing["visual"]):
                        ran_retry_step = True
                        self.log(
                            f"Retrying tasks for '{label}': "
                            f"daily={missing['daily']}, visual={missing['visual']}."
                        )
                        self._visual_search_settled = False
                        d_out = self._run_daily_only(
                            run_daily=missing["daily"],
                            run_visual=missing["visual"],
                        )
                        if missing["daily"] and d_out.get("daily_success") is not None:
                            combined_outcome["daily_success"] = d_out["daily_success"]
                        if missing["visual"] and getattr(
                            self, "_visual_search_settled", False
                        ):
                            combined_tasks["visual_settled"] = True
                        if d_out.get("error"):
                            last_err = d_out["error"]
                        if d_out.get("stopped") or self._stop_event.is_set():
                            stopped_in_retry = True
                except Exception as e:
                    last_err = f"exception: {short_error(e)}"
                    self.log(f"[ERROR] Retry failed for '{label}': {short_error(e)}")
                finally:
                    if ran_retry_step:
                        pre_missing = missing_work(
                            plan, combined_outcome, combined_tasks
                        )
                        pre_ok = (
                            pre_missing["pc"] == 0
                            and pre_missing["mobile"] == 0
                            and not pre_missing["daily"]
                            and not pre_missing["visual"]
                        )
                        final_stats_outcome = {
                            "completed": pre_ok and not stopped_in_retry,
                            "stopped": stopped_in_retry,
                            "error": (
                                None if pre_ok else (last_err or "retry_incomplete")
                            ),
                        }
                        self._record_session_stats(outcome=final_stats_outcome)
                    self._active_progress = None
                    self._current_batch_merge_key = None
                    self._batch_eta.finish_account(account_id)

                if stopped_in_retry:
                    self.log(f"Batch stopped during retry of '{label}'.")
                    stopped_early = True
                    interrupted_account_id = account_id
                    rem_start = retry_idx + 1
                    for rem in retry_queue[rem_start:]:
                        _sort_unfinished_item(rem)
                    break

                still_missing = missing_work(plan, combined_outcome, combined_tasks)
                searches_done = (
                    still_missing["pc"] == 0 and still_missing["mobile"] == 0
                )
                tasks_done = not still_missing["daily"] and not still_missing["visual"]

                if searches_done:
                    try:
                        _try_mark(account_id, self._run_started_date)
                    except Exception as e:
                        self.log(
                            f"[ERROR] Could not save completion marker for '{label}': {short_error(e)}"
                        )
                        failed_accounts.append(
                            {
                                "id": account_id,
                                "label": label,
                                "error": "marker_not_saved",
                                "missing": still_missing,
                            }
                        )
                        self._notify_account_run_state(account_id, "failed", 1.0)
                        continue
                    completed.append(account_id)
                    if not tasks_done:
                        daily_task_failure_accounts.append(
                            {
                                "id": account_id,
                                "label": label,
                                "missing": still_missing,
                            }
                        )
                        self._notify_account_run_state(account_id, "failed", 1.0)
                    else:
                        self._notify_account_run_state(account_id, "done", 1.0)
                else:
                    failed_accounts.append(
                        {
                            "id": account_id,
                            "label": label,
                            "error": last_err or "search_incomplete",
                            "missing": still_missing,
                        }
                    )
                    final_done = int(combined_outcome.get("pc_completed") or 0) + int(
                        combined_outcome.get("mobile_completed") or 0
                    )
                    ratio = (
                        min(1.0, final_done / planned_total)
                        if planned_total > 0
                        else 0.0
                    )
                    self._notify_account_run_state(account_id, "failed", ratio)

            if stopped_early:
                return {
                    "status": "stopped",
                    "completed_account_ids": completed,
                    "skipped_account_ids": skipped,
                    "failed_accounts": failed_accounts,
                    "daily_task_failure_accounts": daily_task_failure_accounts,
                    "retried_account_ids": retried_account_ids,
                    "failed_account_id": interrupted_account_id,
                    "error": None,
                }

            # One plain summary line naming each account and what is missing.
            summary_parts = []
            for f in failed_accounts:
                summary_parts.append(
                    f"{f['label']}: {_describe_missing(f.get('missing'), f.get('error'))}"
                )
            for d in daily_task_failure_accounts:
                miss_txt = _describe_missing(d.get("missing"), "daily_tasks_failed")
                summary_parts.append(f"{d['label']}: {miss_txt}")
            if summary_parts:
                self.log(
                    "[WARNING] Batch summary — "
                    + f"{len(completed)} completed, {len(skipped)} skipped, "
                    + f"{len(failed_accounts)} failed. Needs attention: "
                    + "; ".join(summary_parts)
                    + "."
                )
            else:
                self.log(
                    f"Batch summary — {len(completed)} completed, "
                    f"{len(skipped)} skipped, 0 failed."
                )

            # Preserve plan order in completed_account_ids after retry.
            plan_order = [p.account["id"] for p in plans] + [
                a["id"] for a in plan_failed_accounts
            ]
            completed_set = set(completed)
            completed = [aid for aid in plan_order if aid in completed_set] + [
                aid for aid in completed if aid not in plan_order
            ]

            return {
                "status": "completed",
                "completed_account_ids": completed,
                "skipped_account_ids": skipped,
                "failed_accounts": failed_accounts,
                "daily_task_failure_accounts": daily_task_failure_accounts,
                "retried_account_ids": retried_account_ids,
                "failed_account_id": (
                    failed_accounts[0]["id"] if failed_accounts else None
                ),
            }
        finally:
            self._batch_eta = None
            self._active_progress = None
            self._current_batch_merge_key = None
            self._run_started_date = None
            if original_account_id is not None:
                try:
                    self._select_account_for_batch(original_account_id)
                except Exception:
                    pass
            self._notify_batch_ui("idle")
            if lease is not None:
                lease.release()
            keep_awake(False)
            self._run_lock.release()

    def get_schedule(self, account_id):
        """Return a specific account's schedule (defaults merged in)."""
        if not account_id or not self.account_manager.exists(account_id):
            return None
        return AccountMetaManager(account_id).get_schedule()

    def get_all_schedules(self):
        """Return schedule rows for Settings; a locked meta.json marks only that row unreadable."""
        result = []
        for acc in self.account_manager.list():
            if acc.get("unreadable"):
                result.append(
                    {
                        "id": acc["id"],
                        "label": acc["label"],
                        "first_setup_done": False,
                        "schedule": None,
                        "dashboard_variant": None,
                        "search_profile": None,
                        "unreadable": True,
                    }
                )
                continue
            meta = AccountMetaManager(acc["id"])
            try:
                result.append(
                    {
                        "id": acc["id"],
                        "label": acc["label"],
                        "first_setup_done": acc["first_setup_done"],
                        "schedule": meta.get_schedule(),
                        "dashboard_variant": meta.get_dashboard_variant(),
                        "search_profile": meta.get_search_profile(),
                        "unreadable": False,
                    }
                )
            except OSError as e:
                self.log(
                    f"[WARNING] Could not read schedule for '{acc.get('label') or acc['id']}': {short_error(e)}"
                )
                result.append(
                    {
                        "id": acc["id"],
                        "label": acc["label"],
                        "first_setup_done": acc["first_setup_done"],
                        "schedule": None,
                        "dashboard_variant": None,
                        "search_profile": None,
                        "unreadable": True,
                    }
                )
        return result

    def get_dashboard_variant(self, account_id):
        """Return a specific account's Rewards dashboard variant, or None if unknown."""
        if not account_id or not self.account_manager.exists(account_id):
            return None
        return AccountMetaManager(account_id).get_dashboard_variant()

    def set_dashboard_variant(self, account_id, variant):
        """
        Persist a specific account's Rewards dashboard variant.

        Args:
            account_id (str): The account to update.
            variant (str): One of "auto", "legacy", "new".

        Returns:
            bool: True if persisted, False if the account or value is invalid.
        """
        if not account_id or not self.account_manager.exists(account_id):
            return False
        ok = AccountMetaManager(account_id).set_dashboard_variant(variant)
        if not ok:
            return False
        # Keep the live DailySet in sync if we changed the current account, so a
        # run started right after the toggle uses the new variant.
        if account_id == self.account_manager.current_id() and self.daily_set:
            self.daily_set.dashboard_variant = variant
        return True

    def set_schedule(self, account_id, payload):
        """
        Persist the schedule for a specific account.
        `payload` accepts: enabled, advancedScheduling, runDuration (1..24),
        queriesPerHour (1..99), queries_pc (0..130), queries_mobile (0..99),
        run_time (HH:MM 24h). Unknown keys are ignored.

        After persisting, if the global "Start with Windows/Linux" toggle
        is on, the account's OS-level scheduled task is (re)created or
        removed to match the new state.

        Args:
            account_id (str): The ID of the account to set the schedule for.
            payload (dict): The schedule settings to persist.

        Returns:
            bool: True if the schedule was successfully updated, False otherwise.
        """
        if not account_id or not self.account_manager.exists(account_id):
            return False
        if not isinstance(payload, dict):
            return False

        meta = AccountMetaManager(account_id)
        current = meta.get_schedule()

        def _pick(key, default):
            return payload[key] if key in payload else default

        schedule_fields = (
            "enabled",
            "advancedScheduling",
            "runDuration",
            "queriesPerHour",
            "queries_pc",
            "queries_mobile",
            "run_time",
        )
        changed = any(
            new_val != current.get(key)
            for key, new_val in (
                ("enabled", bool(_pick("enabled", current["enabled"]))),
                (
                    "advancedScheduling",
                    bool(_pick("advancedScheduling", current["advancedScheduling"])),
                ),
                (
                    "runDuration",
                    max(1, min(24, int(_pick("runDuration", current["runDuration"])))),
                ),
                (
                    "queriesPerHour",
                    max(
                        1,
                        min(
                            99, int(_pick("queriesPerHour", current["queriesPerHour"]))
                        ),
                    ),
                ),
                (
                    "queries_pc",
                    max(0, min(130, int(_pick("queries_pc", current["queries_pc"])))),
                ),
                (
                    "queries_mobile",
                    max(
                        0,
                        min(
                            99, int(_pick("queries_mobile", current["queries_mobile"]))
                        ),
                    ),
                ),
                (
                    "run_time",
                    _normalize_run_time(_pick("run_time", current.get("run_time"))),
                ),
            )
            if key in schedule_fields
        )

        new = {
            "enabled": bool(_pick("enabled", current["enabled"])),
            "advancedScheduling": bool(
                _pick("advancedScheduling", current["advancedScheduling"])
            ),
            "runDuration": max(
                1, min(24, int(_pick("runDuration", current["runDuration"])))
            ),
            "queriesPerHour": max(
                1, min(99, int(_pick("queriesPerHour", current["queriesPerHour"])))
            ),
            "queries_pc": max(
                0, min(130, int(_pick("queries_pc", current["queries_pc"])))
            ),
            "queries_mobile": max(
                0, min(99, int(_pick("queries_mobile", current["queries_mobile"])))
            ),
            "run_time": _normalize_run_time(_pick("run_time", current.get("run_time"))),
            # Reset the daily-dedup marker only when a schedule field really changed.
            "last_triggered_date": (
                None if changed else current.get("last_triggered_date")
            ),
        }
        meta.set_schedule(new)

        label = self.account_manager.get(account_id)
        label = label["label"] if label else account_id
        if new["enabled"]:
            mode = "advanced" if new["advancedScheduling"] else "simple"
            self.log(
                f"Schedule '{label}' ({mode}) @ {new['run_time']}: "
                f"PC={new['queries_pc']}, Mobile={new['queries_mobile']}, "
                f"{new['runDuration']}h @ {new['queriesPerHour']}/h"
            )
        else:
            self.log(f"Schedule '{label}' disabled.")

        # Re-sync the OS-level scheduled task. _sync_account_autostart
        # itself respects the global Start-with-Windows toggle and the
        # new schedule.enabled value, so it correctly creates / updates
        # / removes the task in any state.
        try:
            self._sync_account_autostart(account_id)
        except Exception as e:
            self.log(
                f"[WARNING] Failed to sync autostart for '{label}': {short_error(e)}"
            )

        return True

    def _migrate_legacy_global_schedule(self):
        """
        Clean up any pre-existing global `schedule` key left over from an
        earlier version of this branch. The schedule now lives in each
        account's meta.json, so we just drop the global one. Anything
        valuable was already migrated during a previous upgrade cycle.
        """
        try:
            settings = self.global_settings.settings_for_update()
            if "schedule" in settings:
                settings.pop("schedule", None)
                self.global_settings.save_settings(settings)
        except OSError as e:
            # Only a clean-up; the next start tries again.
            self._safe_log(
                f"[WARNING] Could not clean up the old schedule setting: {short_error(e)}"
            )

    def _detect_legacy_autostart(self):
        """
        Return True if any pre-per-account autostart artifact exists on
        this system. Used both by the migration path and by every
        startup so stale legacy entries get cleaned up even when the
        user has already moved to the per-account model.

        Recognised sources:
          * Fire-on-login: HKCU Run (Windows) / .desktop (Linux)
          * Single-task daily scheduler: schtasks `AutoRewarder` /
            systemd `autorewarder.timer` (v3.3 single-task design)
        """
        system = platform.system()
        if system == "Windows":
            try:
                import winreg

                run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_READ
                ) as key:
                    winreg.QueryValueEx(key, _AUTOSTART_TASK_NAME)
                    return True
            except Exception:
                pass
            try:
                result = subprocess.run(
                    ["schtasks", "/Query", "/TN", _AUTOSTART_TASK_NAME],
                    capture_output=True,
                    creationflags=0x08000000,
                )
                if result.returncode == 0:
                    return True
            except Exception:
                pass
        elif system == "Linux":
            try:
                if os.path.exists(self._legacy_linux_autostart_path()):
                    return True
            except Exception:
                pass
            try:
                timer_path = os.path.join(
                    self._systemd_user_dir(),
                    f"{_SYSTEMD_UNIT_NAME}.timer",
                )
                if os.path.exists(timer_path):
                    return True
            except Exception:
                pass
        return False

    # Bumped whenever the format of registered scheduled tasks changes in
    # a way that requires re-creating existing tasks on disk:
    #   * v1 switched dev-mode commands from python.exe to pythonw.exe
    #     to avoid the console-window flash.
    #   * v2 switched Windows registration from `schtasks /Create /SC DAILY
    #     /ST HH:MM` (flag form) to `schtasks /Create /XML <file>` so the
    #     resulting task carries StartWhenAvailable=true — without it,
    #     Windows silently skips daily triggers that fired while the
    #     machine was off, unlike systemd's Persistent=true on Linux.
    #   * v3 follows the executable to its new name, MinecrosoftRewards.
    # Stored in global_settings as `autostart_schema_version`. Users on
    # autoStartUp=True with a lower version get all their tasks re-
    # registered on next launch.
    _AUTOSTART_SCHEMA_VERSION = 3

    def _migrate_legacy_autostart(self):
        """
        Two cleanup paths on every app launch:

        1. Legacy artifact exists → idempotent cleanup. Never auto-
           enables autostart, even if the user previously had it on
           under the old model: their explicit intent is whatever
           `autoStartUp` says today. If they want per-account
           autostart back, they re-toggle Start-with-Windows in
           Settings.
        2. User is on per-account model (autoStartUp=True) AND
           `autostart_schema_version` is below current → re-register
           every task so format changes (e.g. python.exe → pythonw.exe)
           take effect without the user having to toggle anything.

        Failures are logged but swallowed — a stale legacy entry is
        not worth crashing app startup.
        """
        legacy = self._detect_legacy_autostart()
        try:
            settings = self.global_settings.settings_for_update()
            autostartup = bool(settings.get("autoStartUp", False))
            schema_v = int(settings.get("autostart_schema_version", 0))
        except Exception:
            return

        needs_resync = autostartup and schema_v < self._AUTOSTART_SCHEMA_VERSION

        if not legacy and not needs_resync:
            return

        if legacy:
            self._safe_log("Cleaning up stale legacy autostart entries...")
            try:
                self._cleanup_legacy_autostart()
            except Exception as e:
                self._safe_log(f"[WARNING] Legacy cleanup failed: {short_error(e)}")

        if needs_resync:
            self._safe_log(
                f"Refreshing per-account scheduled tasks "
                f"(schema v{self._AUTOSTART_SCHEMA_VERSION})..."
            )
            try:
                self._sync_all_autostart()
            except Exception as e:
                self._safe_log(f"[WARNING] Autostart refresh failed: {short_error(e)}")

        # Mark current schema applied so we don't re-run unnecessarily.
        try:
            settings = self.global_settings.settings_for_update()
            settings["autostart_schema_version"] = self._AUTOSTART_SCHEMA_VERSION
            self.global_settings.save_settings(settings)
        except Exception:
            pass

    # ---- Autostart (OS-level) — ported from v3.1 main -----------------

    def _autostart_command(self, account_id):
        """
        Command string registered for an account's daily scheduled run.

        Args:
            account_id (str): the account this scheduled task targets.
                Passed to the CLI as `--account <id>` so the headless run
                only processes that account, regardless of which other
                accounts are enabled.

        Returns:
            str: The command to execute for autostart, which varies based on
                whether the app is frozen (packaged) or running in development mode.
        """
        # Frozen build: call the bundled exe with --headless --account <id>.
        # PyInstaller's `console=False` in AutoRewarder.spec means the exe
        # itself has no console, so this fires silently.
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}" --headless --account {account_id}'

        # Dev mode: prefer pythonw.exe on Windows. python.exe is the console
        # variant, so when Task Scheduler fires it Windows allocates a
        # console window — visible flash at every trigger. pythonw.exe is
        # the same interpreter without that console. Falls back to whatever
        # sys.executable is if pythonw isn't there (custom layout).
        python_exe = sys.executable
        if platform.system() == "Windows":
            candidate = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            if os.path.exists(candidate):
                python_exe = candidate
        entry = os.path.join(BASE_DIR, "AutoRewarder.py")
        return f'"{python_exe}" "{entry}" --headless --account {account_id}'

    # ---- Per-account OS-task naming -----------------------------------

    def _windows_task_name(self, account_id):
        """schtasks task name for a specific account."""
        return f"{_AUTOSTART_TASK_NAME}.{account_id}"

    def _systemd_unit_base(self, account_id):
        """Base name for the systemd service + timer of a specific account."""
        return f"{_SYSTEMD_UNIT_NAME}-{account_id}"

    # ------------------------------------------------------------------
    # Autostart — daily scheduled task (Windows Task Scheduler / systemd
    # user timer). Replaces the previous "fire on login" model so a daily
    # run still happens even when the machine stays logged in for days.
    # ------------------------------------------------------------------

    def _systemd_user_dir(self):
        return os.path.join(os.path.expanduser("~"), ".config", "systemd", "user")

    def _legacy_linux_autostart_path(self):
        """Old .desktop autostart path — kept only for migration cleanup."""
        return os.path.join(
            os.path.expanduser("~"), ".config", "autostart", "AutoRewarder.desktop"
        )

    def _cleanup_legacy_autostart(self):
        """
        Remove pre-per-account autostart entries:
          * HKCU Run / .desktop (the original fire-on-login mechanism)
          * Single-task `AutoRewarder` schtasks / `autorewarder.timer`
            systemd unit (the v3.3 single-task daily scheduler)

        Idempotent — safe to call on every startup. Outcomes are logged
        so that a silent failure can be diagnosed instead of leaving a
        stale task to fire alongside the new per-account ones.
        """
        system = platform.system()
        if system == "Windows":
            # HKCU Run value.
            try:
                import winreg

                run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE
                ) as key:
                    try:
                        winreg.DeleteValue(key, _AUTOSTART_TASK_NAME)
                        self.log("Removed legacy HKCU Run autostart entry")
                    except FileNotFoundError:
                        pass
            except Exception:
                pass
            # Single-task daily scheduler from the v3.3 design.
            # Only attempt delete if it actually exists, so failures are
            # always meaningful (don't log "delete failed" for tasks
            # that were never there).
            try:
                q = subprocess.run(
                    ["schtasks", "/Query", "/TN", _AUTOSTART_TASK_NAME],
                    capture_output=True,
                    text=True,
                    creationflags=0x08000000,
                )
                if q.returncode == 0:
                    d = subprocess.run(
                        [
                            "schtasks",
                            "/Delete",
                            "/TN",
                            _AUTOSTART_TASK_NAME,
                            "/F",
                        ],
                        capture_output=True,
                        text=True,
                        creationflags=0x08000000,
                    )
                    if d.returncode == 0:
                        self.log("Removed legacy single-task scheduler")
                    else:
                        msg = (d.stderr or d.stdout or "").strip()
                        self.log(
                            f"[WARNING] Could not delete legacy task "
                            f"'{_AUTOSTART_TASK_NAME}': {msg}"
                        )
            except FileNotFoundError:
                # schtasks not on PATH — nothing we can do.
                pass
            except Exception as e:
                self.log(f"[WARNING] Legacy schtasks cleanup error: {short_error(e)}")
        elif system == "Linux":
            old_desktop = self._legacy_linux_autostart_path()
            if os.path.exists(old_desktop):
                try:
                    os.remove(old_desktop)
                    self.log("Removed legacy .desktop autostart entry")
                except OSError as e:
                    self.log(f"[WARNING] Could not remove .desktop: {short_error(e)}")
            # Single-task systemd timer from the v3.3 design.
            base = self._systemd_user_dir()
            old_service = os.path.join(base, f"{_SYSTEMD_UNIT_NAME}.service")
            old_timer = os.path.join(base, f"{_SYSTEMD_UNIT_NAME}.timer")
            if os.path.exists(old_timer) or os.path.exists(old_service):
                try:
                    subprocess.run(
                        [
                            "systemctl",
                            "--user",
                            "disable",
                            "--now",
                            f"{_SYSTEMD_UNIT_NAME}.timer",
                        ],
                        capture_output=True,
                    )
                except Exception:
                    pass
                removed = False
                for path in (old_service, old_timer):
                    if os.path.exists(path):
                        try:
                            os.remove(path)
                            removed = True
                        except OSError as e:
                            self.log(
                                f"[WARNING] Could not remove {path}: {short_error(e)}"
                            )
                if removed:
                    self.log("Removed legacy single-task systemd timer")
                try:
                    subprocess.run(
                        ["systemctl", "--user", "daemon-reload"],
                        capture_output=True,
                    )
                except Exception:
                    pass

    # ---- Per-account OS-task management -------------------------------

    def _autostart_exec_and_args(self, account_id):
        """
        Split the autostart command into (executable, arguments) for the
        Task Scheduler XML Action element, which expects them separately.
        Mirrors the same dev-vs-frozen logic as _autostart_command.
        """
        if getattr(sys, "frozen", False):
            return sys.executable, f"--headless --account {account_id}"

        python_exe = sys.executable
        candidate = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if os.path.exists(candidate):
            python_exe = candidate
        entry = os.path.join(BASE_DIR, "AutoRewarder.py")
        return python_exe, f'"{entry}" --headless --account {account_id}'

    def _build_windows_task_xml(self, account_id, run_time, label):
        """
        Build a Task Scheduler 1.2 XML for a daily run.

        Key setting: <StartWhenAvailable>true</StartWhenAvailable>. Without
        it, Windows silently skips a trigger that fired while the machine
        was off (unlike systemd's Persistent=true). With it, the task
        runs as soon as possible after the missed time at the next boot —
        matching the Linux behavior.

        Also: <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
        so laptop users on battery still get their run.
        """
        executable, arguments = self._autostart_exec_and_args(account_id)

        def esc(s):
            return (
                s.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace('"', "&quot;")
                .replace("'", "&apos;")
            )

        description = f"MinecrosoftRewards daily run ({label})"
        # Past anchor date — only the HH:MM portion of StartBoundary
        # matters for DaysInterval=1 recurrence.
        start_boundary = f"2025-01-01T{run_time}:00"

        return (
            '<?xml version="1.0" encoding="UTF-16"?>\n'
            '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
            "  <RegistrationInfo>\n"
            f"    <Description>{esc(description)}</Description>\n"
            "  </RegistrationInfo>\n"
            "  <Triggers>\n"
            "    <CalendarTrigger>\n"
            f"      <StartBoundary>{start_boundary}</StartBoundary>\n"
            "      <Enabled>true</Enabled>\n"
            "      <ScheduleByDay>\n"
            "        <DaysInterval>1</DaysInterval>\n"
            "      </ScheduleByDay>\n"
            "    </CalendarTrigger>\n"
            "  </Triggers>\n"
            "  <Principals>\n"
            '    <Principal id="Author">\n'
            "      <LogonType>InteractiveToken</LogonType>\n"
            "      <RunLevel>LeastPrivilege</RunLevel>\n"
            "    </Principal>\n"
            "  </Principals>\n"
            "  <Settings>\n"
            "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n"
            "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n"
            "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n"
            "    <AllowHardTerminate>true</AllowHardTerminate>\n"
            "    <StartWhenAvailable>true</StartWhenAvailable>\n"
            "    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\n"
            "    <AllowStartOnDemand>true</AllowStartOnDemand>\n"
            "    <Enabled>true</Enabled>\n"
            "    <Hidden>false</Hidden>\n"
            "    <RunOnlyIfIdle>false</RunOnlyIfIdle>\n"
            "    <WakeToRun>false</WakeToRun>\n"
            "    <ExecutionTimeLimit>PT72H</ExecutionTimeLimit>\n"
            "    <Priority>7</Priority>\n"
            "  </Settings>\n"
            '  <Actions Context="Author">\n'
            "    <Exec>\n"
            f"      <Command>{esc(executable)}</Command>\n"
            f"      <Arguments>{esc(arguments)}</Arguments>\n"
            "    </Exec>\n"
            "  </Actions>\n"
            "</Task>\n"
        )

    def _register_windows_task(self, account_id, run_time, label=None):
        """
        Register a daily scheduled task via XML import.

        Why XML instead of `schtasks /SC DAILY /ST HH:MM` flags: the
        flag form doesn't expose StartWhenAvailable, so a trigger that
        fires while the machine is off is silently skipped forever.
        The XML form lets us flip StartWhenAvailable=true so a missed
        trigger catches up at next boot — same behavior as systemd's
        Persistent=true on the Linux side.
        """
        import tempfile

        xml_body = self._build_windows_task_xml(
            account_id, run_time, label or account_id
        )

        # schtasks /XML reads the task definition from disk; UTF-16 is
        # the encoding Task Scheduler expects (the XML decl says so and
        # schtasks refuses UTF-8 without a BOM on some Windows builds).
        fd, xml_path = tempfile.mkstemp(suffix=".xml", prefix="autorewarder-task-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(xml_body.encode("utf-16"))

            result = subprocess.run(
                [
                    "schtasks",
                    "/Create",
                    "/TN",
                    self._windows_task_name(account_id),
                    "/XML",
                    xml_path,
                    "/F",
                ],
                capture_output=True,
                text=True,
                creationflags=0x08000000,
            )
            if result.returncode != 0:
                self.log(
                    f"[ERROR] schtasks create failed for {label or account_id}: "
                    f"{(result.stderr or result.stdout).strip()}"
                )
                return False
            self.log(
                f"Scheduled task registered: '{label or account_id}' at {run_time}"
            )
            return True
        except FileNotFoundError:
            self.log("[ERROR] schtasks not found — Task Scheduler unavailable.")
            return False
        except Exception as e:
            self.log(f"[ERROR] Failed to register Windows task: {short_error(e)}")
            return False
        finally:
            try:
                os.remove(xml_path)
            except OSError:
                pass

    def _remove_windows_task(self, account_id):
        """schtasks /Delete an account's daily task (idempotent)."""
        try:
            subprocess.run(
                [
                    "schtasks",
                    "/Delete",
                    "/TN",
                    self._windows_task_name(account_id),
                    "/F",
                ],
                capture_output=True,
                creationflags=0x08000000,
            )
            return True
        except Exception:
            return False

    def _register_systemd_unit(self, account_id, run_time, label=None):
        """Write + enable a per-account systemd .service + .timer."""
        try:
            base = self._systemd_user_dir()
            unit_base = self._systemd_unit_base(account_id)
            service_path = os.path.join(base, f"{unit_base}.service")
            timer_path = os.path.join(base, f"{unit_base}.timer")
            timer_unit = f"{unit_base}.timer"

            os.makedirs(base, exist_ok=True)
            cmd = self._autostart_command(account_id)
            desc_label = label or account_id
            service_file = (
                "[Unit]\n"
                f"Description=MinecrosoftRewards daily run ({desc_label})\n\n"
                "[Service]\n"
                "Type=oneshot\n"
                f"ExecStart={cmd}\n"
            )
            timer_file = (
                "[Unit]\n"
                f"Description=Run MinecrosoftRewards daily ({desc_label})\n\n"
                "[Timer]\n"
                f"OnCalendar=*-*-* {run_time}:00\n"
                "Persistent=true\n"
                f"Unit={unit_base}.service\n\n"
                "[Install]\n"
                "WantedBy=timers.target\n"
            )
            with open(service_path, "w", encoding="utf-8") as fh:
                fh.write(service_file)
            with open(timer_path, "w", encoding="utf-8") as fh:
                fh.write(timer_file)

            subprocess.run(
                ["systemctl", "--user", "daemon-reload"], capture_output=True
            )
            result = subprocess.run(
                ["systemctl", "--user", "enable", "--now", timer_unit],
                capture_output=True,
                text=True,
            )
            if result.returncode != 0:
                self.log(
                    f"[ERROR] systemctl enable failed for {desc_label}: "
                    f"{(result.stderr or result.stdout).strip()}"
                )
                return False
            self.log(f"Scheduled timer registered: '{desc_label}' at {run_time}")
            return True
        except FileNotFoundError:
            self.log("[ERROR] systemctl not found — systemd unavailable.")
            return False
        except Exception as e:
            self.log(f"[ERROR] Failed to register systemd timer: {short_error(e)}")
            return False

    def _remove_systemd_unit(self, account_id):
        """Disable + delete an account's systemd service + timer."""
        try:
            base = self._systemd_user_dir()
            unit_base = self._systemd_unit_base(account_id)
            service_path = os.path.join(base, f"{unit_base}.service")
            timer_path = os.path.join(base, f"{unit_base}.timer")
            timer_unit = f"{unit_base}.timer"

            subprocess.run(
                ["systemctl", "--user", "disable", "--now", timer_unit],
                capture_output=True,
            )
            for path in (service_path, timer_path):
                if os.path.exists(path):
                    try:
                        os.remove(path)
                    except OSError:
                        pass
            subprocess.run(
                ["systemctl", "--user", "daemon-reload"], capture_output=True
            )
            return True
        except Exception:
            return False

    def _remove_account_autostart(self, account_id):
        """Remove an account's OS-level scheduled task (platform-aware)."""
        system = platform.system()
        if system == "Windows":
            return self._remove_windows_task(account_id)
        if system == "Linux":
            return self._remove_systemd_unit(account_id)
        return False

    def _sync_account_autostart(self, account_id):
        """
        Bring one account's OS-level scheduled task in sync with its
        meta.json schedule. Called whenever set_schedule mutates an
        account, or the global Start-with-Windows toggle is flipped on.

        Semantics:
          * Global toggle OFF → always remove (regardless of schedule.enabled)
          * Account doesn't exist anymore → remove
          * schedule.enabled = False → remove
          * Otherwise → register at schedule.run_time
        """
        if not self.is_autostart_enabled():
            self._remove_account_autostart(account_id)
            return False

        if not self.account_manager.exists(account_id):
            self._remove_account_autostart(account_id)
            return False

        meta = AccountMetaManager(account_id)
        sched = meta.get_schedule()
        if not sched.get("enabled"):
            self._remove_account_autostart(account_id)
            return True

        run_time = _normalize_run_time(sched.get("run_time"))
        acc = self.account_manager.get(account_id)
        label = acc["label"] if acc else account_id

        system = platform.system()
        if system == "Windows":
            return self._register_windows_task(account_id, run_time, label)
        if system == "Linux":
            return self._register_systemd_unit(account_id, run_time, label)
        self.log("Autostart is only supported on Windows and Linux.")
        return False

    def _sync_all_autostart(self):
        """Iterate every account and re-sync its scheduled task."""
        for acc in self.account_manager.list():
            try:
                self._sync_account_autostart(acc["id"])
            except Exception as e:
                self.log(
                    f"[WARNING] Sync failed for {acc.get('label')}: {short_error(e)}"
                )

    def _set_autostart_registry(self, enable):
        """
        Global autostart master toggle. Persists the user's intent in
        global settings (`autoStartUp`) and syncs every account's OS-level
        scheduled task to match.

          * enable=True  → autoStartUp=True; create a task for each
                           account whose schedule.enabled=True at its
                           own schedule.run_time.
          * enable=False → autoStartUp=False; remove every per-account
                           task that we might have registered.

        Legacy entries (HKCU Run, .desktop, single-task daily scheduler)
        are always cleaned up on either path.
        """
        system_name = platform.system()
        if system_name not in ("Windows", "Linux"):
            self.log("Autostart is only supported on Windows and Linux.")
            return False

        # Persist user intent FIRST so _sync_account_autostart reads the
        # new value when it queries is_autostart_enabled().
        settings = self.global_settings.settings_for_update()
        settings["autoStartUp"] = bool(enable)
        self.global_settings.save_settings(settings)

        # Always clean up legacy single-task / fire-on-login entries.
        self._cleanup_legacy_autostart()

        if not enable:
            # Remove every per-account task that might have been registered.
            for acc in self.account_manager.list():
                self._remove_account_autostart(acc["id"])
            self.log("Autostart disabled (all per-account tasks removed)")
            return True

        # Enable path: register tasks for every account with schedule.enabled.
        self._sync_all_autostart()
        self.log("Autostart enabled (per-account scheduled tasks registered)")
        return True

    def is_autostart_enabled(self):
        """Return True if the global 'Start with Windows/Linux' toggle is on.

        Per-account OS tasks are derived from this AND each account's
        schedule.enabled — the toggle here is the master switch.
        """
        try:
            return bool(self.global_settings.get_settings().get("autoStartUp", False))
        except Exception:
            return False

    def get_launch_on_startup(self):
        """Return OS support flag + current autostart state for the Settings UI."""
        system_name = platform.system()
        return {
            "supported": system_name in ("Windows", "Linux"),
            "enabled": self.is_autostart_enabled(),
        }

    def set_launch_on_startup(self, enabled):
        """
        Register or unregister the OS autostart entry. Called from JS.

        Args:
            enabled (bool): True to enable autostart, False to disable.

        Returns:
            bool: True if the operation succeeded, False otherwise.
        """
        ok = self._set_autostart_registry(bool(enabled))
        if ok:
            # Mirror the state into global settings.json for the UI.
            settings = self.global_settings.settings_for_update()
            settings["autoStartUp"] = bool(enabled)
            self.global_settings.save_settings(settings)
        return ok

    # ------------------------------------------------------------------
    # Exposed to JS: accounts
    # ------------------------------------------------------------------

    def list_accounts(self):
        """Return accounts for UI display, including completed_today and unreadable."""
        self._load_pending_settings()
        accounts = self.account_manager.list()
        out = []
        for acc in accounts:
            entry = dict(acc)
            aid = entry.get("id")
            unreadable = bool(entry.get("unreadable"))
            completed_today = False
            if aid and not unreadable:
                try:
                    completed_today = bool(self._is_account_completed_today(aid))
                except Exception:
                    unreadable = True
            entry["unreadable"] = unreadable
            entry["completed_today"] = completed_today
            out.append(entry)
        return out

    def get_current_account(self):
        """Return the currently selected account, or None."""
        return self.account_manager.get_current()

    def create_account(self, label):
        """
        Create a new account, select it, and run First Setup against it.
        On setup failure (user closes browser without logging in), rolls back
        and restores the previously-selected account.

        Args:
            label (str): The user-friendly label for the new account.

        Returns:
            dict: {ok (bool), id (str), label (str)} on success, or {ok: False, error: str} on failure.
        """
        if self._run_lock.locked():
            self.log("[WARNING] Cannot add an account while the bot is running.")
            return {"ok": False, "error": "bot_running"}
        # The rollback below needs the account that is selected now.
        if not self._settings_ready():
            return {"ok": False, "error": "settings_unreadable"}

        previous_id = self.account_manager.current_id()
        new_account = self.account_manager.create(label)
        new_id = new_account["id"]

        try:
            self.account_manager.select(new_id)
        except OSError as e:
            self.log(f"[ERROR] Could not select the new account: {short_error(e)}")
            self.account_manager.delete(new_id)
            return {"ok": False, "error": "settings_unreadable"}
        self._rebuild_account_context()
        self._broadcast_account_ui()

        success = self._run_first_setup_for_current()

        if not success:
            # Rollback: drop the new account and restore previous.
            self.account_manager.delete(new_id)
            self.account_manager.select(previous_id)
            self._rebuild_account_context()
            self._broadcast_account_ui()
            return {"ok": False, "error": "setup_failed", "id": new_id}

        return {"ok": True, "id": new_id, "label": new_account["label"]}

    def switch_account(self, account_id):
        """
        Switch to the specified account if possible.

        Args:
            account_id (str): The ID of the account to switch to.

        Returns:
            bool: True if switching succeeded, False otherwise.
        """
        if self._run_lock.locked():
            self.log("[WARNING] Cannot switch account while the bot is running.")
            return False
        if not self.account_manager.exists(account_id):
            self.log(f"[ERROR] Unknown account: {account_id}")
            return False

        self.account_manager.select(account_id)
        self._rebuild_account_context()
        try:
            current = self.account_manager.get_current()
        except OSError as e:
            current = None
            self.log(
                f"[WARNING] Switched account, but metadata is unreadable: {short_error(e)}"
            )
        if current:
            self.log(f"Switched to account '{current['label']}'.")
        self._broadcast_account_ui()

        # Refresh the new account's real balance in the background so the card
        # shows an up-to-date total, not just the last stored one.
        try:
            setup_done = (
                self.account_meta is not None
                and self.account_meta.is_first_setup_done()
            )
        except OSError as e:
            setup_done = False
            self.log(
                f"[WARNING] Could not check setup status after switching: {short_error(e)}"
            )
        if setup_done:
            threading.Thread(
                target=self._refresh_balance_async,
                args=(account_id,),
                daemon=True,
            ).start()
        return True

    def _refresh_balance_async(self, account_id):
        """
        Background balance refresh for a specific account. Only runs while that
        account is still selected, and retries with exponential backoff if the
        driver is momentarily busy (warmup / another refresh). A "busy" result
        means no scrape happened, so retrying doesn't add extra hits to
        Microsoft. Stops on success, account change, or a non-busy result.
        """
        retries = 3
        delay = 0.5
        for attempt in range(retries):
            if self.account_manager.current_id() != account_id:
                return  # switched away; that switch triggers its own refresh
            try:
                result = self.refresh_balance()
            except Exception as e:
                self.log(
                    f"[WARNING] Background balance refresh failed: {short_error(e)}"
                )
                return
            if not isinstance(result, dict) or result.get("error") != "busy":
                return  # succeeded, or a non-retryable outcome
            if attempt < retries - 1:
                time.sleep(delay)
                delay *= 2

    def rename_account(self, account_id, new_label):
        """
        Rename an account label.

        Args:
            account_id (str): The ID of the account to rename.
            new_label (str): The new label for the account.

        Returns:
            bool: True if renaming succeeded, False otherwise.
        """
        try:
            self.account_manager.rename(account_id, new_label)
        except ValueError as e:
            self.log(f"[ERROR] {short_error(e)}")
            return False
        self._broadcast_account_ui()
        return True

    def delete_account(self, account_id):
        """
        Delete an account and refresh the UI.

        Args:
            account_id (str): The ID of the account to delete.

        Returns:
            bool: True if deletion succeeded, False if the account is active or on error.
        """
        if self._run_lock.locked() and account_id == self.account_manager.current_id():
            self.log(
                "[WARNING] Cannot delete the active account while the bot is running."
            )
            return False

        # Tear down the account's OS-level scheduled task BEFORE deletion
        # so the task name (which embeds the account_id) is still
        # resolvable. Idempotent — no-op if no task was registered.
        try:
            self._remove_account_autostart(account_id)
        except Exception as e:
            self.log(f"[WARNING] Failed to remove scheduled task: {short_error(e)}")

        try:
            self.account_manager.delete(account_id)
        except ValueError as e:
            self.log(f"[ERROR] {short_error(e)}")
            return False

        self._rebuild_account_context()
        self._broadcast_account_ui()
        return True

    def rerun_setup(self, account_id):
        """
        Re-run First Setup for an existing account (e.g. profile got corrupted).
        Temporarily switches to it if not current, then restores previous.

        Args:
            account_id (str): The ID of the account to run setup for.

        Returns:
            bool: True if setup succeeded, False on failure or if the bot is running.
        """
        if self._run_lock.locked():
            self.log("[WARNING] Cannot re-run setup while the bot is running.")
            return False
        if not self.account_manager.exists(account_id):
            return False
        if not self._settings_ready():
            return False

        previous_id = self.account_manager.current_id()
        if account_id != previous_id:
            self.account_manager.select(account_id)
            self._rebuild_account_context()
            self._broadcast_account_ui()

        ok = self._run_first_setup_for_current()

        if account_id != previous_id:
            self.account_manager.select(previous_id)
            self._rebuild_account_context()
            self._broadcast_account_ui()

        return ok

    # ------------------------------------------------------------------
    # First setup flow (scoped to the currently-active account)
    # ------------------------------------------------------------------

    def _run_first_setup_for_current(self):
        """
        Open Bing in a visible Edge window for the user to log in manually.
        Returns True on success (browser closed after login attempt), False on error.

        On Windows, temporarily disables the browser-level Microsoft sign-in
        policy (BrowserSignin=0) so Edge does not silently authenticate using
        the Windows account identity. The previous policy value is restored
        when setup ends, regardless of outcome.
        """
        if self.driver_manager is None or self.account_meta is None:
            self.log("[ERROR] No account selected for setup.")
            return False

        current = self.account_manager.get_current()
        label = current["label"] if current else "account"
        self.log(
            f"Starting First Setup for '{label}'... Please log in to your Microsoft account."
        )

        # Capture current policy state so we can restore it afterwards.
        previous_policy = edge_policy.get_current_value()
        policy_applied = False
        if edge_policy.is_supported():
            policy_applied = edge_policy.set_browser_signin_disabled(True)
            if policy_applied:
                self.log("Edge: browser sign-in temporarily disabled for this setup.")

        setup_succeeded = False

        try:
            setup_driver = self._setup_driver = self.driver_manager.setup_driver(
                headless=False, disable_identity=True
            )
        except Exception as e:
            self.log(f"[ERROR] Could not start the browser: {short_error(e)}")
            if policy_applied:
                edge_policy.restore_value(previous_policy)
            return False

        def check_closing():
            if self._closing:
                raise RuntimeError("MinecrosoftRewards was closed during First Setup.")

        try:
            check_closing()
            # Windows WAM can silently push an MSA identity even on a fresh
            # profile. Before showing anything to the user, wipe every bit of
            # state that could carry an identity forward (cookies, cache,
            # storage) via the DevTools protocol.
            self.log("Clearing any cached Microsoft identity...")
            try:
                setup_driver.get("about:blank")
                time.sleep(0.5)
                setup_driver.execute_cdp_cmd("Network.clearBrowserCookies", {})
                setup_driver.execute_cdp_cmd("Network.clearBrowserCache", {})
            except Exception:
                pass

            check_closing()
            # Explicit logout at the Microsoft endpoint, then re-clear cookies
            # in case the logout page dropped new ones.
            try:
                setup_driver.get(
                    "https://login.live.com/logout.srf?wa=wsignout1.0&ct=0&rver=7.0"
                )
                time.sleep(3)
                try:
                    setup_driver.execute_cdp_cmd("Network.clearBrowserCookies", {})
                except Exception:
                    pass
            except Exception:
                pass

            check_closing()
            # Force the Microsoft sign-in form with prompt=login. This is an
            # OAuth2 parameter that forces re-authentication no matter what
            # cached/WAM session exists. The wreply sends the user back to
            # Bing after a successful sign-in.
            self.log("Opening the Microsoft sign-in page...")
            try:
                setup_driver.get(
                    "https://login.live.com/login.srf?"
                    "wa=wsignin1.0&"
                    "rpsnv=13&"
                    "ct=0&"
                    "rver=7.0&"
                    "wp=MBI_SSL&"
                    "wreply=https%3a%2f%2fwww.bing.com%2f&"
                    "lc=1033&"
                    "id=264960&"
                    "mkt=en-us&"
                    "prompt=login"
                )
            except Exception:
                check_closing()
                # Fallback if the forced-prompt URL fails.
                setup_driver.get("https://login.live.com/")

            self.log(
                "Sign in with the Microsoft account for THIS profile.\n"
                "- Enter the email and password yourself; don't pick a suggested account.\n"
                "- If Microsoft still auto-connects another account, click the avatar "
                "(top-right on Bing) and choose 'Sign in with a different account'.\n"
                "- Close the browser when you're done."
            )

            while len(setup_driver.window_handles) > 0:
                check_closing()
                time.sleep(1)

            setup_succeeded = True

        except Exception as e:
            if self._closing:
                # Closed by us, not by the user after signing in.
                self.log("First Setup cancelled because MinecrosoftRewards was closed.")
            elif is_network_error(e):
                self.log(
                    "[ERROR] First Setup failed: the sign-in page could not be "
                    f"opened. Check your internet connection. ({short_error(e)})"
                )
                if self.history is not None:
                    self.history.add_to_history(
                        "First Setup Failed", "[ERROR] No internet connection"
                    )
            elif is_browser_closed(e):
                setup_succeeded = True
            else:
                self.log(f"[ERROR] Error during setup: {short_error(e)}")
                if self.history is not None:
                    self.history.add_to_history(
                        "First Setup Failed", "[ERROR] " + short_error(e, max_len=50)
                    )

        finally:
            self._setup_driver = None
            try:
                setup_driver.quit()
            except Exception:
                pass

            # Always restore the Edge policy to its previous state.
            if policy_applied:
                edge_policy.restore_value(previous_policy)

            if setup_succeeded:
                self.log(
                    f"First Setup completed for '{label}'! You can now start the bot."
                )
                self.account_meta.mark_up_as_done()
                if self.history is not None:
                    self.history.add_to_history("First Setup Completed", "Success")

        return setup_succeeded

    # ------------------------------------------------------------------
    # History (scoped to current account)
    # ------------------------------------------------------------------

    def get_history(self):
        """Return the current account query history."""
        if self.history is None:
            return []
        return self.history.get_history()

    def get_run_history(self):
        """Return newest-first structured run summaries for the current account."""
        if self.stats is None:
            return []
        stats = self.stats.get_stats()
        recent_runs = stats.get("recent_runs", [])
        if not isinstance(recent_runs, list):
            recent_runs = []
        runs = list(reversed([run for run in recent_runs if isinstance(run, dict)]))
        if runs:
            return runs

        # Profiles created before the run ledger only have a last-session
        # summary. Surface that single record until a new structured run is
        # recorded, rather than showing an apparently empty history.
        last_session = stats.get("last_session", {})
        if not isinstance(last_session, dict) or not last_session.get("ended_at"):
            return []
        return [
            {
                "ended_at": last_session.get("ended_at"),
                "status": "recorded",
                "error": None,
                "pc_searches": last_session.get("pc_searches", 0),
                "mobile_searches": last_session.get("mobile_searches", 0),
                "daily_cards": last_session.get("daily_cards", 0),
                "earn_cards": last_session.get("earn_cards", 0),
                "quest_tasks": last_session.get("quest_tasks", 0),
                "points_estimate": last_session.get("points_estimate", 0),
                "points_delta": last_session.get("points_delta"),
            }
        ]

    # ------------------------------------------------------------------
    # Background logs
    # ------------------------------------------------------------------

    def get_background_logs(self):
        """
        Return the last 1000 lines of the background log file.

        Returns:
            dict: {"ok": True, "content": str} on success,
                or {"ok": False, "error": str} on failure.
        """

        if not os.path.exists(LOG_FILE_PATH):
            return {"ok": True, "content": ""}

        try:
            with open(LOG_FILE_PATH, "r", encoding="utf-8") as f:
                lines = f.readlines()
                return {
                    "ok": True,
                    "content": "".join(lines[-1000:]),
                }
        except Exception as e:
            print(f"[ERROR] Error reading background logs: {short_error(e)}")
            return {
                "ok": False,
                "error": f"[ERROR] Error reading background logs: {short_error(e)}",
            }

    # ------------------------------------------------------------------
    # Statistics (scoped to current account)
    # ------------------------------------------------------------------

    def get_stats(self):
        """
        Return the current account's statistics for the dashboard, augmented
        with a couple of derived convenience fields the UI displays directly:

          * total_points — the real scraped balance when available, else the
            cumulative estimate. `is_estimate` flags which one it is.
          * session_points — points earned in the last recorded run: the real
            balance delta when available, otherwise the activity estimate.

        Returns None when no account is selected.
        """
        if self.stats is None:
            return None
        data = self.stats.get_stats()

        balance = data["balance"]["current"]
        last = data["last_session"]
        is_estimate = balance is None
        estimate_total = data["lifetime"]["points_estimate"]
        total_points = balance if balance is not None else estimate_total
        session_delta = last.get("points_delta")

        data["derived"] = {
            "total_points": total_points,
            "is_estimate": is_estimate,
            "session_points": (
                session_delta
                if session_delta is not None
                else last.get("points_estimate", 0)
            ),
            "session_is_estimate": session_delta is None,
        }

        # Per-item point values, so the dashboard can split a day's bar into
        # searches vs daily without hard-coding the constants.
        data["constants"] = {
            "points_per_search": POINTS_PER_SEARCH,
            "points_per_card": POINTS_PER_CARD,
        }

        current = self.account_manager.get_current()
        if current:
            data["account"] = {"id": current["id"], "label": current["label"]}
        return data

    def get_all_stats(self):
        """
        Return a compact per-account summary for the dashboard's multi-account
        recap: [{id, label, total_points, is_estimate, lifetime_runs}].
        """
        result = []
        for acc in self.account_manager.list():
            stats = StatsManager(stats_path(acc["id"])).get_stats()
            balance = stats["balance"]["current"]
            result.append(
                {
                    "id": acc["id"],
                    "label": acc["label"],
                    "total_points": (
                        balance
                        if balance is not None
                        else stats["lifetime"]["points_estimate"]
                    ),
                    "is_estimate": balance is None,
                    "lifetime_runs": stats["lifetime"]["runs"],
                    "pc_searches": stats["lifetime"]["pc_searches"],
                    "mobile_searches": stats["lifetime"]["mobile_searches"],
                    "daily_cards": stats["lifetime"]["daily_cards"],
                    "earn_cards": stats["lifetime"].get("earn_cards", 0),
                    "quest_tasks": stats["lifetime"].get("quest_tasks", 0),
                }
            )
        return result

    def _fetch_balance_with_driver(self, driver, attempts=8):
        """
        Navigate the given driver to the rewards dashboard and poll for the
        points balance. Polls because the rewards counter is an Angular SPA
        that hydrates / animates a moment after the page loads.

        Args:
            driver: an open Selenium WebDriver bound to a logged-in profile.
            attempts (int): how many times to re-check before giving up.

        Returns:
            int | None: the scraped balance, or None if it never appeared.
        """
        # Cap the page load so a stuck/headless navigation can't hang forever
        # (which would leave the browser open with nothing to read). On timeout
        # we still try to scrape whatever rendered.
        from selenium.common.exceptions import TimeoutException

        try:
            driver.set_page_load_timeout(30)
        except Exception:
            pass

        # Try the dashboard root first (legacy dashboard + the new dashboard when
        # migrated accounts are redirected there), then the explicit /dashboard
        # path used by the new Next.js app in case the root doesn't render it.
        urls = ["https://rewards.bing.com", "https://rewards.bing.com/dashboard"]

        attempts = max(1, attempts)
        self._last_balance_debug = {}

        for url in urls:
            try:
                driver.get(url)
            except TimeoutException:
                pass  # scrape whatever managed to render
            except Exception as e:
                self._last_balance_debug = {
                    "error": short_error(e, max_len=120),
                    "url": url,
                }
                continue

            # Give the SPA a beat to mount before the first read.
            time.sleep(2.5)

            for _ in range(attempts):
                # The app is closing and waits for this browser to end.
                if self._closing:
                    return None
                info = scrape_points_balance_debug(driver)
                self._last_balance_debug = info
                value = info.get("value")
                if isinstance(value, int) and value >= 0:
                    # No log here — the caller emits a single user-facing line, so
                    # a scrape+update pair doesn't read as a duplicate.
                    return value
                time.sleep(1.5)

        # Not found on any URL. Surface the diagnostic to the activity feed so a
        # failure can be debugged from the logs (which page did we land on, what
        # did the selectors match), then also keep it in _last_balance_debug for
        # the dashboard's on-demand refresh diagnostic.
        info = self._last_balance_debug or {}
        self.log(
            "[WARNING] Balance not found — "
            f"url={info.get('url')!r} title={info.get('title')!r} "
            f"via={info.get('via')!r} candidates={info.get('candidates') or []}"
        )
        return None

    def _refresh_balance_on_launch(self, driver):
        """
        On-launch balance refresh: if this account is set up, scrape the real
        balance now using the already-open warmup driver so the GUI opens on an
        up-to-date total. Runs every launch (not just the first); a failed read
        silently keeps the previously stored balance.
        """
        # Pin to the account that owns this warmup driver. The scrape runs on a
        # background thread, so a mid-scrape account switch could otherwise save
        # this profile's balance into another account's stats.json.
        stats = self.stats
        meta = self.account_meta
        account_id = self.account_manager.current_id()
        if stats is None or meta is None or account_id is None:
            return
        if not meta.is_first_setup_done():
            return

        # Only animate the card on the first launch, when there's nothing to
        # show yet. On later launches a value is already displayed, so refresh
        # it silently in the background — no distracting shimmer on a number
        # that's already there.
        animate = stats.get_stats()["balance"]["current"] is None

        self.log("Refreshing your Rewards points balance…")
        if animate:
            self._set_stats_loading(True)
        try:
            balance = self._fetch_balance_with_driver(driver)
        finally:
            if animate:
                self._set_stats_loading(False)
        if balance is None:
            self.log(
                "[INFO] Couldn't read the points balance right now "
                "(keeping the last known total)."
            )
            return
        # Skip if the user switched accounts while we were scraping.
        if self.account_manager.current_id() != account_id:
            return
        stats.update_balance(balance)
        self._notify_stats_refresh()
        self.log(f"Points balance updated: {balance:,}")

    def refresh_balance(self):
        """
        Exposed to JS (dashboard 'Refresh balance' button). Open a short-lived
        headless driver, scrape the real balance, persist it, and refresh the
        UI without recording a run.

        Returns:
            dict: {"ok": True, "balance": int} on success, else
                  {"ok": False, "error": <reason>}.
        """
        account_id = self.account_manager.current_id()
        if account_id is None:
            return {"ok": False, "error": "no_account"}
        if self.account_meta is None or not self.account_meta.is_first_setup_done():
            return {"ok": False, "error": "setup_needed"}
        # A run or the startup warmup is already driving this profile; a second
        # driver on the same EdgeProfile would clash, so refuse and let the
        # caller retry once things settle.
        if self._run_lock.locked() or self.is_driver_loading:
            return {"ok": False, "error": "busy"}

        # Atomically claim the profile: the checks above are advisory, so a
        # dedicated lock is what actually prevents two refreshes from opening a
        # driver on the same Edge profile at once.
        if not self._balance_lock.acquire(blocking=False):
            return {"ok": False, "error": "busy"}

        # Pin to the account that opened the driver so a concurrent account
        # switch can't redirect this profile's balance to another account.
        stats = self.stats
        driver_manager = self.driver_manager

        self.log("Refreshing points balance…")
        self._set_stats_loading(True)
        try:
            with self._background_browser(driver_manager) as driver:
                balance = self._fetch_balance_with_driver(driver)
        except Exception as e:
            self.log(f"[WARNING] Balance refresh failed: {short_error(e)}")
            return {"ok": False, "error": "driver"}
        finally:
            self._set_stats_loading(False)
            self._balance_lock.release()

        if balance is None:
            self.log("[INFO] Could not read the points balance from the rewards page.")
            info = self._last_balance_debug or {}
            return {
                "ok": False,
                "error": "not_found",
                "url": info.get("url"),
                "title": info.get("title"),
                "candidates": info.get("candidates") or [],
                "diag_error": info.get("error"),
            }

        # Only persist + refresh the UI if we're still on the same account.
        if stats is None or self.account_manager.current_id() != account_id:
            return {"ok": False, "error": "account_changed"}
        stats.update_balance(balance)
        self._notify_stats_refresh()
        self.log(f"Points balance updated: {balance:,}")
        return {"ok": True, "balance": balance}

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------

    def log(self, message):
        """
        Log to the GUI when attached; otherwise to stdout.

        Args:
            message (str): The message to log.
        """
        if self._webview_window:
            self._call_ui("update_log", str(message))
        else:
            print(message)

    def _broadcast_account_ui(self):
        """Ask the GUI to refresh the account dropdown and setup state."""
        self._call_ui("refresh_account_ui")

    # ------------------------------------------------------------------
    # Main run
    # ------------------------------------------------------------------

    def _sleep_with_stop(self, seconds):
        """
        Sleep up to `seconds`, but return early if Stop was requested.

        Args:
            seconds (float): The number of seconds to sleep.

        Returns:
            bool: True if stop was requested during the wait, else False.
        """
        try:
            return self._stop_event.wait(timeout=float(seconds))
        except Exception:
            time.sleep(seconds)
            return self._stop_event.is_set()

    @staticmethod
    def _new_run_outcome():
        """Create the public result shape for one account run."""
        return {
            "completed": False,
            "stopped": False,
            "error": None,
            "pc_completed": 0,
            "mobile_completed": 0,
            "daily_success": None,
        }

    def _reset_session_state(self):
        """Reset the counters that are persisted after one account run."""
        self._session_counts = {
            "pc": 0,
            "mobile": 0,
            "cards": 0,
            "earn": 0,
            "quests": 0,
        }
        self._last_scraped_balance = None
        self._balance_scraped_this_run = False
        self._visual_search_attempted = False
        self._visual_search_settled = False

    def _run_advanced_schedule(
        self,
        pc_count,
        mobile_count,
        duration_hours,
        queries_per_hour,
        include_daily_tasks,
        search_delay_range=DEFAULT_SEARCH_DELAY,
    ):
        """
        Drip-feed queries across a duration using the GUI run pipeline.

        Args:
            pc_count (int): total PC queries to run
            mobile_count (int): total Mobile queries to run
            duration_hours (float|int): how many hours to spread the queries across
            queries_per_hour (int): target queries per hour (overrides duration_hours if > 0)
            search_delay_range (tuple): the range of delays to use for each search
        """
        try:
            pc = max(0, int(pc_count or 0))
        except (TypeError, ValueError):
            pc = 0
        try:
            mobile = max(0, int(mobile_count or 0))
        except (TypeError, ValueError):
            mobile = 0

        try:
            duration_hours = float(duration_hours)
        except (TypeError, ValueError):
            duration_hours = 3.0

        duration_hours = max(1.0, duration_hours)

        try:
            qph = int(queries_per_hour or 0)
        except (TypeError, ValueError):
            qph = 0

        if qph < 0:
            qph = 0

        total = pc + mobile
        self.log(
            f"Advanced scheduling: PC={pc}, Mobile={mobile} over {duration_hours}h (qph={qph})"
        )

        outcome = self._new_run_outcome()
        if total <= 0:
            self.log("[WARNING] Nothing to do (PC and Mobile counts are both 0).")
            outcome["error"] = "no_queries"
            return outcome

        if qph > 0:
            raw_batch = qph // 6  # ~10-minute batches
        else:
            raw_batch = total // max(1, int(duration_hours * 2))
        per_batch = max(1, min(10, raw_batch))

        num_batches = math.ceil(total / per_batch)
        total_seconds = duration_hours * 3600
        interval = total_seconds / max(num_batches, 1)

        self.log(
            f"Planning {num_batches} batches of ~{per_batch} queries, interval ~{interval:.1f}s"
        )

        pc_left = pc
        mobile_left = mobile
        ran_daily_set = False
        empty_batches = 0
        last_error = None

        for i in range(num_batches):
            if self._stop_event.is_set():
                outcome["stopped"] = True
                return outcome

            if pc_left > 0:
                batch_pc = min(per_batch, pc_left)
                batch_mobile = 0
            else:
                batch_pc = 0
                batch_mobile = min(per_batch, mobile_left)

            if batch_pc == 0 and batch_mobile == 0:
                break

            self.log(
                f"Batch {i+1}/{num_batches}: PC={batch_pc}, Mobile={batch_mobile} "
                f"(PC left {pc_left}, Mobile left {mobile_left})"
            )
            batch_done = 0

            if batch_pc > 0 and not self._stop_event.is_set():
                try:
                    phase = self._run_phase(
                        mobile=False,
                        count=batch_pc,
                        do_daily_set=bool(include_daily_tasks and not ran_daily_set),
                        search_delay_range=search_delay_range,
                    )
                except Exception as e:
                    self.log(f"[WARNING] PC batch failed: {short_error(e)}")
                    phase = {
                        "expected": batch_pc,
                        "completed": 0,
                        "daily_success": None,
                        "error": "phase_failed",
                    }
                done_now = int(phase["completed"] or 0)
                outcome["pc_completed"] += done_now
                batch_done += done_now
                ran_daily_set = True
                if phase["daily_success"] is not None:
                    outcome["daily_success"] = phase["daily_success"]
                if phase["error"]:
                    last_error = phase["error"]
                    outcome["error"] = phase["error"]
                elif done_now != batch_pc:
                    last_error = "pc_search_incomplete"
                    outcome["error"] = last_error

            if batch_mobile > 0 and not self._stop_event.is_set():
                try:
                    phase = self._run_phase(
                        mobile=True,
                        count=batch_mobile,
                        do_daily_set=False,
                        search_delay_range=search_delay_range,
                    )
                except Exception as e:
                    self.log(f"[WARNING] Mobile batch failed: {short_error(e)}")
                    phase = {
                        "expected": batch_mobile,
                        "completed": 0,
                        "daily_success": None,
                        "error": "phase_failed",
                    }
                done_now = int(phase["completed"] or 0)
                outcome["mobile_completed"] += done_now
                batch_done += done_now
                if phase["error"]:
                    last_error = phase["error"]
                    outcome["error"] = phase["error"]
                elif done_now != batch_mobile:
                    last_error = "mobile_search_incomplete"
                    outcome["error"] = last_error

            if self._stop_event.is_set():
                outcome["stopped"] = True
                return outcome

            if batch_done == 0:
                empty_batches += 1
                if empty_batches >= 2:
                    outcome["error"] = last_error or "schedule_incomplete"
                    self.log(
                        "[WARNING] Advanced schedule stopping after 2 empty batches in a row."
                    )
                    return outcome
            else:
                empty_batches = 0

            pc_left -= batch_pc
            mobile_left -= batch_mobile

            if pc_left <= 0 and mobile_left <= 0:
                break

            sleep_time = max(5.0, interval * random.uniform(0.75, 1.25))
            self.log(f"Sleeping {sleep_time:.1f}s until next batch")
            if self._sleep_with_stop(sleep_time):
                outcome["stopped"] = True
                return outcome

        if self._stop_event.is_set():
            outcome["stopped"] = True
            return outcome
        if outcome["pc_completed"] < pc or outcome["mobile_completed"] < mobile:
            outcome["error"] = last_error or (
                "pc_search_incomplete"
                if outcome["pc_completed"] < pc
                else "mobile_search_incomplete"
            )
            return outcome
        if include_daily_tasks and pc > 0 and outcome["daily_success"] is False:
            outcome["error"] = outcome["error"] or "daily_tasks_failed"
            return outcome
        outcome["completed"] = True
        self.log("Advanced schedule completed!")
        return outcome

    def _run_current_account(
        self,
        pc_count,
        mobile_count,
        include_daily_tasks=True,
        run_context="manual",
        mobile_first=False,
        phase_gap_range=None,
        allow_advanced=True,
        record_stats=True,
    ):
        """
        Run the selected account once and return a structured outcome.

        A phase shortfall never cancels the next phase; only Stop returns early.
        """
        try:
            pc = max(0, int(pc_count or 0))
            mobile = max(0, int(mobile_count or 0))
        except (TypeError, ValueError):
            pc, mobile = 0, 0

        outcome = self._new_run_outcome()
        if pc == 0 and mobile == 0:
            outcome["error"] = "no_queries"
            return outcome

        self._reset_session_state()
        active_id = (
            getattr(self, "_active_account_id", None)
            or self.account_manager.current_id()
        )
        schedule = self._get_account_schedule(active_id)
        use_advanced = bool(
            allow_advanced
            and schedule.get("enabled")
            and schedule.get("advancedScheduling")
        )

        if (
            allow_advanced
            and schedule.get("advancedScheduling")
            and not schedule.get("enabled")
        ):
            self.log(
                "[WARNING] Advanced scheduling is enabled, but Schedule is off. "
                "Running normal pace."
            )

        if run_context == "manual" and not use_advanced:
            search_delay_range = self.global_settings.get_manual_search_delay()
            self.log(
                "Normal manual run: using configured search delay "
                f"{search_delay_range[0]:.1f}-"
                f"{search_delay_range[1]:.1f}s."
            )
        else:
            search_delay_range = DEFAULT_SEARCH_DELAY

        try:
            if use_advanced:
                self.log("Advanced scheduling enabled. Using scheduled pacing.")
                outcome = self._run_advanced_schedule(
                    pc,
                    mobile,
                    schedule.get("runDuration", 3),
                    schedule.get("queriesPerHour", 10),
                    include_daily_tasks,
                    search_delay_range,
                )
                return outcome
            else:
                phases = [(False, pc), (True, mobile)]
                if mobile_first:
                    phases.reverse()
                phases = [(is_mobile, count) for is_mobile, count in phases if count]
                search_error = None
                daily_error = None

                for index, (is_mobile, count) in enumerate(phases):
                    if self._stop_event.is_set():
                        outcome["stopped"] = True
                        return outcome
                    if index > 0 and phase_gap_range:
                        gap = sample_pause(*phase_gap_range, rng=self._batch_random())
                        label = "Mobile" if is_mobile else "PC"
                        self.log(
                            f"Switching device: sleeping for {gap:.1f} seconds "
                            f"before the {label} phase."
                        )
                        if self._sleep_with_stop(gap):
                            outcome["stopped"] = True
                            return outcome

                    phase = self._run_phase(
                        mobile=is_mobile,
                        count=count,
                        do_daily_set=bool(include_daily_tasks) and not is_mobile,
                        search_delay_range=search_delay_range,
                    )
                    if is_mobile:
                        outcome["mobile_completed"] = int(phase["completed"] or 0)
                        if phase["error"] or outcome["mobile_completed"] != count:
                            if not search_error:
                                search_error = (
                                    phase["error"] or "mobile_search_incomplete"
                                )
                        if self._stop_event.is_set():
                            outcome["error"] = search_error or daily_error
                            outcome["stopped"] = True
                            return outcome
                        continue

                    outcome["pc_completed"] = int(phase["completed"] or 0)
                    outcome["daily_success"] = phase["daily_success"]
                    daily_task_only_failure = (
                        phase["error"] in _DAILY_TASK_FAILURE_ERRORS
                        and outcome["pc_completed"] == count
                    )
                    if daily_task_only_failure:
                        daily_error = phase["error"]
                    elif phase["error"] or outcome["pc_completed"] != count:
                        if not search_error:
                            search_error = phase["error"] or "pc_search_incomplete"
                    if self._stop_event.is_set():
                        outcome["error"] = search_error or daily_error
                        outcome["stopped"] = True
                        return outcome

                if self._stop_event.is_set():
                    outcome["stopped"] = True
                    return outcome
                if search_error:
                    outcome["error"] = search_error
                    return outcome
                if include_daily_tasks and pc > 0 and outcome["daily_success"] is False:
                    outcome["error"] = daily_error or "daily_tasks_failed"
                    return outcome
                outcome["completed"] = True
                return outcome
        except Exception as e:
            self.log(f"[ERROR] Account run failed: {short_error(e)}")
            outcome["error"] = short_error(e, max_len=120)
            outcome["stopped"] = self._stop_event.is_set()
            return outcome
        finally:
            if record_stats:
                self._record_session_stats(outcome=outcome)

    def _watch_scheduled_stop_request(self, lease):
        """Return an event that stops the watcher for an external batch request."""
        watcher_done = threading.Event()
        if self.run_origin != RUN_ORIGIN_SCHEDULED:
            return watcher_done

        def watch():
            while not watcher_done.wait(0.25):
                if lease.stop_requested():
                    self.log("Batch run requested; stopping scheduled run…")
                    self.stop()
                    return

        threading.Thread(target=watch, daemon=True).start()
        return watcher_done

    def main(
        self,
        pc_count,
        mobile_count=0,
        daily_only=False,
        include_daily_tasks=True,
        run_context="manual",
    ):
        """
        Run the bot against the currently-selected account.

        Default mode (daily_only=False): runs sequentially
          1. PC phase     — desktop UA, `pc_count` Bing searches and the Daily
                            Set (in the order the "daily_first" setting picks).
          2. Mobile phase — iPhone UA, `mobile_count` Bing searches only.
        Either count may be 0 to skip that phase.

        Daily-only mode (daily_only=True): skips searches entirely and only
        opens a desktop driver to run the Daily Set + More Activities. Both
        count arguments are ignored. Useful when the user just wants to
        collect today's daily-task points without churning searches.

        Args:
            pc_count (int): how many searches to do in the PC phase (ignored if daily_only)
            mobile_count (int): how many searches to do in the Mobile phase (ignored if daily_only)
            daily_only (bool): whether to skip searches and just run the Daily Set
            run_context (str): The context in which the bot is running. Can be "manual" or "scheduled"
        """
        if run_context not in ("manual", "scheduled"):
            self.log(
                f"[WARNING] Unknown run context '{run_context}'. "
                "Using scheduled mode."
            )
            run_context = "scheduled"

        if (
            self.run_origin == RUN_ORIGIN_INTERACTIVE
            and not self._page_choices_current()
        ):
            self._call_ui("enable_start_button")
            return {**self._new_run_outcome(), "error": "settings_unreadable"}

        settings_loaded = self._load_pending_settings()
        active_id = (
            getattr(self, "_active_account_id", None)
            or self.account_manager.current_id()
        )
        if not settings_loaded and (active_id is None or self.account_meta is None):
            self.log(
                "[ERROR] settings.json is locked by another program, so the selected "
                "account is unknown. Try again in a moment."
            )
            self._call_ui("enable_start_button")
            return {**self._new_run_outcome(), "error": "settings_unreadable"}
        if active_id is None:
            self.log("[ERROR] No account selected. Add one via the dropdown.")
            self._call_ui("enable_start_button")
            return {**self._new_run_outcome(), "error": "no_account"}

        if self.account_meta is None or not self.account_meta.is_first_setup_done():
            self.log("[ERROR] First Setup has not been completed for this account.")
            self._call_ui("enable_start_button")
            return {**self._new_run_outcome(), "error": "setup_required"}

        daily_only = bool(daily_only)

        try:
            pc_count = max(0, int(pc_count or 0))
            mobile_count = max(0, int(mobile_count or 0))
        except (TypeError, ValueError):
            pc_count, mobile_count = 0, 0

        if not daily_only and pc_count == 0 and mobile_count == 0:
            self.log("[WARNING] Nothing to do (PC and Mobile counts are both 0).")
            self._call_ui("enable_start_button")
            return {**self._new_run_outcome(), "error": "no_queries"}

        if not self._run_lock.acquire(blocking=False):
            self.log("[WARNING] A run is already in progress.")
            return {**self._new_run_outcome(), "error": "busy"}

        lease = self.run_coordinator.acquire(self.run_origin)
        if lease is None:
            self.log("[WARNING] Another MinecrosoftRewards run is already active.")
            self._run_lock.release()
            self._call_ui("enable_start_button")
            return {**self._new_run_outcome(), "error": "busy"}

        # Reset stop flag before each run so a previous Stop doesn't carry over.
        self._reset_stop()
        keep_awake(True)
        self._run_started_date = date.today().isoformat()
        account_id = active_id
        outcome = self._new_run_outcome()
        stop_watcher_done = self._watch_scheduled_stop_request(lease)
        if not daily_only:
            self._active_progress = {
                "account_id": account_id,
                "done": 0,
                "total": max(0, pc_count + mobile_count),
            }
            self._notify_account_run_state(account_id, "running", 0.0)
        else:
            self._active_progress = None
            self._notify_account_run_state(account_id, "running", None)

        try:
            if daily_only:
                self.log("Starting MinecrosoftRewards (Daily tasks only)...")
            else:
                self.log("Starting MinecrosoftRewards (Edge Edition)...")
            self._call_ui("update_status_indicator", "executing")

            if daily_only:
                self._reset_session_state()
                outcome = self._run_daily_only()
                self._record_session_stats(outcome=outcome)
            else:
                outcome = self._run_current_account(
                    pc_count,
                    mobile_count,
                    include_daily_tasks=include_daily_tasks,
                    run_context=run_context,
                )

            if outcome["stopped"]:
                self.log("Stopped.")
            elif outcome["completed"]:
                outcome["searches_completed"] = True
                if not daily_only:
                    try:
                        self._mark_account_completed_today(account_id)
                    except OSError as e:
                        outcome["completed"] = False
                        outcome["error"] = "marker_not_saved"
                        self.log(
                            f"[ERROR] Could not save completion marker: {short_error(e)}"
                        )
                if outcome["completed"]:
                    self.log("Done!")
                # Register completed runs for the GitHub star prompt
                completed_activity = (
                    self._session_counts.get("pc", 0) > 0
                    or self._session_counts.get("mobile", 0) > 0
                    or self._session_counts.get("cards", 0) > 0
                    or self._session_counts.get("earn", 0) > 0
                    or self._session_counts.get("quests", 0) > 0
                )

                if completed_activity:
                    try:
                        before = self.global_settings.get_star_prompt_state()

                        if before["star_prompt_status"] != "pending":
                            self.global_settings.register_successful_run()
                    except OSError as e:
                        self.log(
                            f"[WARNING] Failed to update GitHub star prompt state: {short_error(e)}"
                        )
            elif (
                not daily_only
                and outcome.get("error") in _DAILY_TASK_FAILURE_ERRORS
                and outcome.get("pc_completed") == pc_count
                and outcome.get("mobile_completed") == mobile_count
            ):
                # D3: all searches finished; mark the day and warn instead of error.
                outcome["searches_completed"] = True
                try:
                    self._mark_account_completed_today(account_id)
                except OSError as e:
                    outcome["error"] = "marker_not_saved"
                    self.log(
                        f"[ERROR] Searches completed, but could not save completion marker: {short_error(e)}"
                    )
                else:
                    self.log(
                        "[WARNING] Searches completed for today, but Daily tasks need attention "
                        f"({outcome['error']})."
                    )
            else:
                outcome["searches_completed"] = False
                self.log(
                    f"[ERROR] Run incomplete: {outcome['error'] or 'unknown error'}"
                )
            return outcome
        finally:
            stop_watcher_done.set()
            self._active_progress = None
            # Runtime 'done' is used only for completion animation; the page derives
            # lasting "Done today" strictly from backend completed_today (FR16).
            final_state = "done" if outcome.get("completed") else "failed"
            if outcome.get("stopped"):
                final_state = "ready"
            self._notify_account_run_state(
                account_id,
                final_state,
                None if daily_only else (1.0 if outcome.get("completed") else None),
            )
            self._run_started_date = None
            self._active_account_id = None
            self._call_ui("enable_start_button")
            lease.release()
            keep_awake(False)
            self._run_lock.release()

    def _try_scrape_balance(self):
        """
        Best-effort read of the real points balance from the page the active
        driver is currently on. Returns None when no driver is active.
        """
        if self._driver is None:
            return None
        try:
            value = scrape_points_balance(self._driver, self.log)
        except Exception:
            value = None
        if value is not None:
            self._last_scraped_balance = value
            self._balance_scraped_this_run = True
        return value

    def _record_session_stats(self, outcome=None):
        """
        Fold this run's accumulated counters + scraped balance into stats.json
        and ask the GUI (if attached) to refresh the stats card.
        """
        if self.stats is None:
            return
        try:
            merge_key = getattr(self, "_current_batch_merge_key", None)
            kwargs = {
                "pc_searches": self._session_counts.get("pc", 0),
                "mobile_searches": self._session_counts.get("mobile", 0),
                "daily_cards": self._session_counts.get("cards", 0),
                "earn_cards": self._session_counts.get("earn", 0),
                "quest_tasks": self._session_counts.get("quests", 0),
                "balance": self._last_scraped_balance,
                "outcome": outcome,
            }
            if merge_key:
                kwargs["merge_key"] = merge_key
            self.stats.record_session(**kwargs)
        except Exception as e:
            self.log(f"[WARNING] Failed to record stats: {short_error(e)}")
            return

        self._notify_stats_refresh()

    def _notify_stats_refresh(self):
        """Ask the GUI (if attached) to refresh the compact stats card."""
        self._call_ui("refresh_stats_ui")

    def _set_stats_loading(self, flag):
        """Toggle the compact stats card's loading animation in the GUI."""
        self._call_ui("set_stats_loading", bool(flag))

    def _run_daily_only(self, run_daily=None, run_visual=None):
        """
        Open a PC driver, run only the Daily Set + More Activities and/or
        Visual Search, scrape the points balance, then quit.
        """
        if self.daily_set is None:
            self.log("[ERROR] Daily tasks unavailable for this account.")
            return {**self._new_run_outcome(), "error": "daily_tasks_unavailable"}

        daily_tasks_enabled = (
            self.global_settings.get_enable_daily_tasks()
            if run_daily is None
            else bool(run_daily)
        )
        visual_search_enabled = (
            self.global_settings.get_enable_visual_search()
            if run_visual is None
            else bool(run_visual)
        )

        if not daily_tasks_enabled and not visual_search_enabled:
            self.log(
                "Daily Tasks and Visual Search are disabled in Settings. "
                "Nothing to run."
            )
            return {**self._new_run_outcome(), "error": "tasks_disabled"}

        if daily_tasks_enabled and not self.daily_set.should_perform_daily_set():
            self.log(
                "Note: today is already marked as done in status.json, "
                "but running anyway since you asked explicitly."
            )

        self.log("=== Daily tasks and Visual Search only ===")

        self._driver = self.driver_manager.setup_driver(mobile=False)
        try:
            if daily_tasks_enabled:
                success = self._attempt_daily_set()
                if self._stop_event.is_set():
                    self.log("Daily tasks aborted by Stop.")
                    return {
                        **self._new_run_outcome(),
                        "stopped": True,
                        "error": "stopped",
                    }
                outcome = {
                    **self._new_run_outcome(),
                    "completed": success,
                    "error": None if success else "daily_tasks_failed",
                    "daily_success": success,
                }
                driver_alive = True
                try:
                    self._ensure_driver_alive()
                except Exception as e:
                    driver_alive = False
                    self.log(
                        f"[WARNING] Could not restart browser after Daily tasks: {short_error(e)}"
                    )
                    if not outcome.get("error"):
                        outcome["error"] = "browser_restart_failed"
            else:
                self.log("Daily Tasks disabled in Settings. Skipping.")
                self._try_scrape_balance()
                outcome = {**self._new_run_outcome(), "completed": True}
                driver_alive = True

            # Run visual search even if the Daily Set failed.
            if visual_search_enabled and driver_alive and not self._stop_event.is_set():
                vis_ok = self._run_visual_search_if_needed()
                if not daily_tasks_enabled and vis_ok is False:
                    outcome["completed"] = False
                    outcome["error"] = "visual_search_failed"
            return outcome

        finally:
            try:
                self._driver.quit()
            except Exception as e:
                self.log(f"[WARNING] Error closing driver: {short_error(e)}")
            self._driver = None
            time.sleep(0.5)

    def _build_queries(self, count, mobile=False):
        """
        Build the list of queries for a phase.

        Queries follow the account's search profile (see search/profiles.py):
        related searches about its interests, plus a few from the general
        list. An account set to "random" gets the old random sample of
        assets/queries.json instead.

        When LLM generation is enabled and an API key is set, the chosen
        provider is asked for `count` fresh queries in the user's language,
        about the profile's interests when there is one. Any failure (no key,
        invalid key, quota, offline, malformed answer) or a shortfall is
        topped up from the profile, then from the static file, so the daily
        search target is still met and the run never depends on the network.

        Args:
            count (int): how many queries to produce.
            mobile (bool): whether this is the Mobile phase, which leans
                toward the profile's everyday questions.

        Returns:
            list: up to `count` query strings (empty only if the static file is
            missing).
        """
        if count <= 0:
            return []

        profile = self._resolve_search_profile()
        queries = []
        cfg = self.global_settings.get_llm_config()
        if cfg["use_llm_queries"]:
            if cfg["llm_api_key"]:
                locale = resolve_search_locale(
                    self.global_settings.get_settings(), self.log
                )
                key = (
                    getattr(self, "_active_account_id", None)
                    or self.account_manager.current_id(),
                    cfg["llm_provider"],
                    cfg["llm_model"],
                    cfg["llm_base_url"],
                    locale,
                    profile["id"] if profile else None,
                )
                if key != self._query_pool_key:
                    self._query_pool, self._query_pool_key = [], key
                if len(self._query_pool) < count:
                    recent = []
                    if self.history is not None:
                        try:
                            recent = filter_history_for_avoid(
                                self.history.get_history()[-50:]
                            )
                        except (OSError, ValueError) as e:
                            self.log(
                                f"[WARNING] Could not read history: {short_error(e)}"
                            )
                    want = max(count, 20)
                    self.log(
                        f"Generating {want} queries via LLM "
                        f"({cfg['llm_provider']}, {locale})…"
                    )
                    fresh = llm.generate_queries(
                        want,
                        locale,
                        provider=cfg["llm_provider"],
                        model=cfg["llm_model"],
                        api_key=cfg["llm_api_key"],
                        base_url=cfg["llm_base_url"],
                        logger=self.log,
                        interests=(
                            [i.get("about") or i["name"] for i in profile["interests"]]
                            if profile
                            else None
                        ),
                        avoid=recent[-15:],
                    )
                    seen = {q.casefold() for q in self._query_pool + recent}
                    for q in fresh:
                        clean_q = q.strip()
                        if clean_q and clean_q.casefold() not in seen:
                            seen.add(clean_q.casefold())
                            self._query_pool.append(clean_q)
                queries = self._query_pool[:count]
                self._query_pool = self._query_pool[count:]
                if not queries:
                    self.log(
                        "[WARNING] LLM generation failed — "
                        "falling back to built-in queries."
                    )
            else:
                self.log(
                    "[WARNING] LLM enabled but no API key set — "
                    "using built-in queries."
                )

        if len(queries) >= count:
            return queries[:count]

        if profile is not None:
            return queries + self._build_profile_queries(
                profile, count - len(queries), mobile, exclude=queries
            )

        # Top up from the static file, skipping any query the LLM already
        # produced. Request extra headroom so de-dup can't leave us short.
        static = self.search_engine.load_queries_from_json(
            JSON_FILE_PATH, num_needed=count + len(queries)
        )

        if not queries:
            from .utils import humanize_queries

            return humanize_queries(static, self.log)

        seen = set(queries)
        extra = [q for q in static if q not in seen][: count - len(queries)]
        self.log(
            f"LLM returned {len(queries)}/{count} queries — "
            f"topped up with {len(extra)} static queries."
        )
        return queries + extra

    def _build_profile_queries(self, profile, count, mobile, exclude=()):
        """
        Build `count` queries from a search profile plus a few general ones.

        Recently searched profile queries are held back using this account's
        history; the general list fills whatever the profile can't.
        """
        history = []
        if self.history is not None:
            try:
                history = self.history.get_history()
            except Exception:
                history = []

        general_count = general_mix_count(count)
        streaks = build_profile_streaks(
            profile, count - general_count, mobile=mobile, history=history
        )
        themed = [query for streak in streaks for query in streak]

        seen = {q.lower() for q in exclude} | {q.lower() for q in themed}
        needed = count - len(themed)
        general = []
        if needed > 0:
            static = self.search_engine.load_queries_from_json(
                JSON_FILE_PATH, num_needed=needed + len(seen)
            )
            general = [q for q in static if q.lower() not in seen][:needed]

        self.log(
            f"Search interests '{profile.get('name', profile['id'])}': "
            f"{len(themed)} themed + {len(general)} general queries."
        )

        from .utils import humanize_queries

        return humanize_queries(blend_general_queries(streaks, general), self.log)

    # ------------------------------------------------------------------
    # Search profiles (per-account interests)
    # ------------------------------------------------------------------

    def _search_profiles(self):
        """The profiles from assets/search_profiles.json ([] if unreadable)."""
        return load_profiles(SEARCH_PROFILES_PATH)

    def _resolve_search_profile(self, account_id=None):
        """
        Return the search profile for an account, or None for the random list.

        An account still on "auto" (or on a profile that no longer exists)
        gets the profile fewest other accounts use, saved so it keeps
        searching the same interests from then on.
        """
        account_id = (
            account_id
            or getattr(self, "_active_account_id", None)
            or self.account_manager.current_id()
        )
        if not account_id:
            return None
        profiles = self._search_profiles()
        meta = AccountMetaManager(account_id)
        try:
            chosen = meta.get_search_profile()
        except OSError as e:
            self.log(f"[WARNING] Could not read search profile: {short_error(e)}")
            return None
        if chosen == RANDOM_PROFILE or not profiles:
            return None

        profile = find_profile(profiles, chosen)
        if profile is not None:
            return profile

        if chosen != AUTO_PROFILE:
            self.log(
                f"[WARNING] Search profile '{chosen}' no longer exists. "
                "Picking a new one."
            )
        taken = []
        for acc in self.account_manager.list():
            if acc["id"] == account_id:
                continue
            try:
                taken.append(AccountMetaManager(acc["id"]).get_search_profile())
            except OSError:
                continue
        picked = find_profile(profiles, choose_profile(profiles, taken))
        if picked is None:
            return None
        try:
            meta.set_search_profile(picked["id"])
        except OSError as e:
            self.log(f"[WARNING] Could not save the search profile: {short_error(e)}")
        self.log(
            f"Assigned search interests '{picked.get('name', picked['id'])}' "
            f"to this account: {profile_summary(picked)}."
        )
        return picked

    def get_search_profiles(self):
        """Return [{id, name, summary, interests}] for the Settings dropdown."""
        return describe_profiles(self._search_profiles())

    def set_search_profile(self, account_id, profile_id):
        """
        Persist which search profile an account uses.

        Args:
            account_id (str): the account to update.
            profile_id (str): a profile id, "auto" or "random".

        Returns:
            bool: True if saved, False if the account or value is invalid.
        """
        if not account_id or not self.account_manager.exists(account_id):
            return False
        valid = {AUTO_PROFILE, RANDOM_PROFILE} | {
            p["id"] for p in self._search_profiles()
        }
        if profile_id not in valid:
            return False
        try:
            return AccountMetaManager(account_id).set_search_profile(profile_id)
        except OSError as e:
            self.log(f"[WARNING] Failed to save search profile: {short_error(e)}")
            return False

    def _attempt_daily_set(self, mobile=False):
        """
        Run the Daily Set + More Activities on the active driver.

        Never raises: these pages change often and break in new ways, and that
        must not cost the account its searches or end a batch.

        Returns:
            bool: True if the tasks were completed.
        """
        success = False
        self._set_page_load_timeout(TASK_PAGE_LOAD_TIMEOUT)
        try:
            human = HumanBehavior(
                self._driver,
                show_cursor=self._behavior_options()["show_cursor"],
                mobile=mobile,
            )
            success = bool(
                self.daily_set.perform_daily_set(
                    self._driver, human, stop_event=self._stop_event
                )
            )
        except Exception as e:
            if not self._stop_event.is_set():
                self.log(f"[WARNING] Daily tasks hit an error: {short_error(e)}")
        finally:
            self._set_page_load_timeout(DEFAULT_PAGE_LOAD_TIMEOUT)

        try:
            # Record cards + scrape the balance while still on the rewards
            # dashboard, before a Stop check can short-circuit.
            totals = self.daily_set.last_totals or {}
            self._session_counts["cards"] += totals.get("newly", 0)
            self._session_counts["earn"] += totals.get("earn", 0)
            self._session_counts["quests"] += totals.get("quests", 0)
            self._try_scrape_balance()
            if self._stop_event.is_set():
                return success
            if success:
                self.daily_set.mark_as_completed()
                self.log("Daily tasks completed and marked as done for today.")
            else:
                self.log("Daily tasks failed. Not marked as done for today.")
        except Exception as e:
            self.log(
                f"[WARNING] Could not record the Daily tasks result: {short_error(e)}"
            )
        return success

    def _set_page_load_timeout(self, seconds):
        """Best-effort page-load limit for the active driver."""
        try:
            self._driver.set_page_load_timeout(seconds)
        except Exception:
            pass

    def _ensure_driver_alive(self, mobile=False):
        """
        Restart the browser if searches or Daily tasks left it crashed.

        Returns:
            bool: True if the driver was restarted, False if it was already alive
                or Stop was requested.
        """
        if self._stop_event.is_set():
            return False
        try:
            _ = self._driver.current_url
            return False
        except Exception:
            if self._stop_event.is_set():
                return False
        self.log("[WARNING] The browser stopped responding. Restarting it.")
        try:
            self._driver.quit()
        except Exception:
            pass
        self._driver = self.driver_manager.setup_driver(mobile=mobile)
        return True

    def _run_visual_search_if_needed(self):
        """
        Run the visual search if it is due. Never raises, so a failure here
        can't cost the account its finished searches or end a batch.

        Returns:
            bool: True if visual search was performed, False otherwise.
        """
        self._set_page_load_timeout(TASK_PAGE_LOAD_TIMEOUT)
        try:
            return self._perform_visual_search_task()
        except Exception as e:
            if not self._stop_event.is_set():
                self.log(
                    f"[WARNING] Visual search hit an error, skipping it: {short_error(e)}"
                )
            return False
        finally:
            self._set_page_load_timeout(DEFAULT_PAGE_LOAD_TIMEOUT)

    def _perform_visual_search_task(self):
        """
        Controls the visual search process.

        Checks if the task is needed today, generates a unique image,
        performs the search, and updates the status after successful completion.

        Returns:
            bool: True if visual search was performed, False otherwise.
        """
        if self.daily_set is None or self.search_engine is None:
            return False

        if not self.global_settings.get_enable_visual_search():
            self.log("Visual Search disabled in Settings. Skipping.")
            return None

        force_visual_search = (
            not self._visual_search_attempted
            and self.global_settings.get_force_tasks()["force_visual_search"]
        )
        if (
            not self.daily_set.should_perform_visual_search()
            and not force_visual_search
        ):
            self._visual_search_settled = True
            self.log("Visual Search already completed today. Skipping.")
            return None

        if force_visual_search:
            self.log("Force visual search is ON. Starting Visual Search task...")
        else:
            self.log(
                "Visual Search not completed today. Starting Visual Search task..."
            )

        self._visual_search_attempted = True
        self._visual_search_settled = True
        used_images = self.daily_set.get_used_visual_search_images()
        mission_url = getattr(self.daily_set, "visual_search_url", None)

        # If earlier progress is unknown, read it before the attempt so the
        # post-attempt check can detect an increment (AC55b).
        if getattr(self.daily_set, "visual_search_progress", None) is None:
            try:
                before = self.daily_set.read_visual_search_progress(self._driver)
                if before is not None:
                    self.daily_set.visual_search_progress = before
            except Exception as e:
                self.log(
                    f"[WARNING] Could not read visual search progress before attempt: {short_error(e)}"
                )

        # Surface to search from: None lets the engine use its own order; the
        # second pass forces the other one when Rewards ignored the first.
        search_url = None

        for attempt in (1, 2):
            image_id, updated_images = self.search_engine.get_next_image_id(used_images)

            image_path = self.search_engine.prepare_unique_image(image_id)

            if image_path is None:
                return False

            try:
                success = self.search_engine.perform_visual_search(
                    self._driver,
                    image_path,
                    stop_event=self._stop_event,
                    entry_url=mission_url,
                    search_url=search_url,
                )

                # Rewards is the authority, in both directions: a results page
                # is not proof of credit, and Bing rendering the results
                # somewhere we didn't recognise is not proof of failure. So ask
                # the mission.
                stopped = self._stop_event is not None and self._stop_event.is_set()
                credited = None if stopped else self._check_visual_search_credited()

                # The image reached Bing in either of these cases, so don't
                # offer it again on the next run.
                if success or credited is True:
                    self.daily_set.save_used_visual_search_images(updated_images)
                    used_images = updated_images

                if not success:
                    if credited is not True:
                        return False
                    self.log(
                        "Bing's results page never loaded, but Rewards counted "
                        "the search anyway."
                    )
                elif credited is False:
                    # Which surface Rewards credits is Microsoft's call and has
                    # changed before, so one refusal doesn't write the day off:
                    # search again from the other surface, once, with a fresh
                    # image.
                    other = self.search_engine.other_surface_url()

                    if attempt == 1 and other and not stopped:
                        self.log(
                            f"Rewards ignored a search from "
                            f"{self.search_engine.last_search_url}. "
                            f"Trying again from {other}."
                        )
                        search_url = other
                        continue

                    self.log(
                        "[WARNING] Rewards did not count the visual search. "
                        "Not marked as done for today."
                    )
                    return False

                self.daily_set.mark_visual_search_as_completed()
                self.log("Visual search marked as done for today.")

                return True

            except Exception as e:
                self.log(f"[WARNING] Visual search failed: {short_error(e)}")
                return False

            finally:
                if os.path.exists(image_path):
                    try:
                        os.remove(image_path)
                    except Exception as e:
                        self.log(
                            f"[WARNING] Failed to remove temporary image file: {short_error(e)}"
                        )

        return False

    def _check_visual_search_credited(self):
        """Return True if progress rose or reached total, False if unchanged, None if unknown."""
        try:
            progress = self.daily_set.read_visual_search_progress(self._driver)
        except Exception as e:
            self.log(
                f"[WARNING] Could not read the visual search mission: {short_error(e)}"
            )
            return None

        if progress is None:
            return None

        done, total = progress
        before = getattr(self.daily_set, "visual_search_progress", None)
        was = f" (was {before[0]}/{before[1]})" if before else ""
        self.log(f"Rewards visual search streak: {done}/{total}{was}")
        self.daily_set.visual_search_progress = (done, total)
        if total > 0 and done >= total:
            return True
        if before is not None and len(before) == 2 and before[1] == total:
            return done > before[0]
        return None

    def _run_phase(self, mobile, count, do_daily_set, search_delay_range):
        """
        Open a driver for a single phase (PC or Mobile), do `count` searches,
        optionally run the Daily Set, then quit.

        The Daily Set runs after the searches unless "daily_first" is set.

        Args:
            mobile (bool): whether this is the Mobile phase (True) or PC phase (False)
            count (int): how many searches to perform in this phase
            do_daily_set (bool): whether this phase may run the Daily Set (PC phase only)
        """
        label = "Mobile" if mobile else "PC"
        self.log(
            f"=== {label} phase — {count} {'queries' if count != 1 else 'query'} ==="
        )

        try:
            queries_to_search = self._build_queries(count, mobile=mobile)
            if not queries_to_search:
                self.log(f"[WARNING] {label}: no queries available. Skipping phase.")
                if self.history is not None:
                    self.history.add_to_history(
                        "N/A", f"[ERROR] {label}: no queries available"
                    )
                return {
                    "expected": count,
                    "completed": 0,
                    "daily_success": None,
                    "error": "no_queries",
                }
        except Exception as e:
            self.log(f"[ERROR] Could not prepare {label} phase: {short_error(e)}")
            return {
                "expected": count,
                "completed": 0,
                "daily_success": None,
                "error": "phase_failed",
            }

        try:
            self._driver = self.driver_manager.setup_driver(mobile=mobile)
        except Exception as e:
            self.log(f"[ERROR] Could not start {label} driver: {short_error(e)}")
            return {
                "expected": count,
                "completed": 0,
                "daily_success": None,
                "error": "driver_start_failed",
            }
        daily_success = None
        phase_error = None
        done = 0
        eta = getattr(self, "_batch_eta", None)
        if eta is not None:
            eta.start_phase()
        try:
            ran_daily_set = False
            daily_restarted = False

            def run_searches_block():
                """Do this phase's searches and tally the ones that landed."""
                nonlocal done, phase_error
                if self._stop_event.is_set():
                    return
                error_before = phase_error
                todo = list(queries_to_search)
                restarts = 0
                while True:
                    attempted = 0

                    def search_done(succeeded):
                        nonlocal attempted
                        attempted += 1
                        self._on_search_done(succeeded)

                    landed = int(
                        self.search_engine.perform_searches(
                            self._driver,
                            todo,
                            mobile=mobile,
                            stop_event=self._stop_event,
                            search_delay_range=search_delay_range,
                            on_search_done=search_done,
                        )
                        or 0
                    )
                    done += landed
                    # Tally successful searches against the right platform bucket.
                    self._session_counts["mobile" if mobile else "pc"] += landed
                    if self._stop_event.is_set():
                        return
                    search_error = self.search_engine.last_search_error
                    if search_error != "browser_crashed":
                        phase_error = (
                            search_error
                            if search_error == "no_internet"
                            else error_before
                        )
                        return

                    # The browser died, for example because the PC slept.
                    phase_error = "browser_crashed"
                    del todo[: max(attempted, landed)]
                    if not todo or restarts >= MAX_SEARCH_RESTARTS:
                        break
                    restarts += 1
                    self.log(
                        "[WARNING] Continuing with the remaining "
                        f"{len(todo)} searches in a new browser."
                    )
                    # After a sleep the network needs a moment to come back.
                    if self._sleep_with_stop(5.0):
                        return
                    self._ensure_driver_alive(mobile=mobile)
                if do_daily_set:
                    # Daily tasks and the visual search still need a browser.
                    self._ensure_driver_alive(mobile=mobile)

            def run_daily_set_block():
                """Run the Daily Set if this phase may and it is still due."""
                nonlocal ran_daily_set, daily_restarted, daily_success, phase_error
                if not do_daily_set or self._stop_event.is_set():
                    return
                if not self.global_settings.get_enable_daily_tasks():
                    self.log("Daily Tasks disabled in Settings. Skipping.")
                    return
                if self.daily_set is None:
                    daily_success = False
                    phase_error = phase_error or "daily_tasks_unavailable"
                    return

                if self.daily_set.should_perform_daily_set():
                    self.log(
                        "Daily Set not completed today. Starting Daily Set tasks..."
                    )
                elif self.global_settings.get_force_tasks()["force_daily_tasks"]:
                    self.log("Force daily tasks is ON. Starting Daily Set tasks...")
                else:
                    self.log(
                        "Daily Set already completed today. Skipping. "
                        "(Enable 'Force daily tasks' in Settings to run it anyway.)"
                    )
                    daily_success = True
                    return

                ran_daily_set = True
                daily_success = self._attempt_daily_set(mobile=mobile)
                # If Daily tasks failed and the browser died, restart once and retry once.
                if not daily_success and not self._stop_event.is_set():
                    restarted = self._ensure_driver_alive(mobile=mobile)
                    if restarted:
                        daily_restarted = True
                    if restarted and not self._stop_event.is_set():
                        self.log("Retrying Daily tasks once on the restarted browser.")
                        daily_success = self._attempt_daily_set(mobile=mobile)
                if eta is not None:
                    eta.finish_daily_tasks()
                if not daily_success and not self._stop_event.is_set():
                    phase_error = phase_error or "daily_tasks_failed"
                # The searches or the visual search still have to run after this.
                if self._ensure_driver_alive(mobile=mobile):
                    daily_restarted = True

            # Daily-first banks the fixed points before the long search phase.
            daily_first = do_daily_set and self.get_daily_first()
            if daily_first:
                # Daily tasks can't wait for the internet themselves.
                try:
                    self.search_engine.open_bing(self._driver, self._stop_event)
                except Exception:
                    pass
                run_daily_set_block()
                run_searches_block()
            else:
                run_searches_block()
                run_daily_set_block()

            # Visual search runs only in PC phase,
            # do_daily_set=False in Mobile phase.
            if do_daily_set and not self._stop_event.is_set():
                self._run_visual_search_if_needed()

            # Scrape the balance when Daily Set didn't run, after daily_first
            # searches, or after a restart when the first scrape failed.
            need_balance_after_restart = daily_restarted and not getattr(
                self, "_balance_scraped_this_run", False
            )
            if (
                not ran_daily_set or daily_first or need_balance_after_restart
            ) and not self._stop_event.is_set():
                self._try_scrape_balance()

            return {
                "expected": count,
                "completed": int(done or 0),
                "daily_success": daily_success,
                "error": phase_error,
            }

        except Exception as e:
            self.log(f"[ERROR] {label} phase failed: {short_error(e)}")
            return {
                "expected": count,
                "completed": int(done or 0),
                "daily_success": daily_success,
                # A failed restart after a crash lands here too.
                "error": (
                    phase_error if phase_error == "browser_crashed" else "phase_failed"
                ),
            }

        finally:
            try:
                self._driver.quit()
            except Exception as e:
                self.log(f"[WARNING] Error closing driver: {short_error(e)}")
            self._driver = None
            time.sleep(0.5)
