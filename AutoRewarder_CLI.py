"""
MinecrosoftRewards headless / scheduled runner (multi-account aware).

Launched automatically by the OS autostart entry (written by the Settings
toggle "Start with Windows/Linux"): both on Windows (HKCU Run) and Linux
(~/.config/autostart/AutoRewarder.desktop). Reads each account's schedule
from its meta.json and drives `AutoRewarderAPI.main(pc_count, mobile_count)`
without bringing up the pywebview GUI.

Usage examples:
    # Fire every enabled schedule sequentially (this is what autostart does):
    python AutoRewarder.py --headless

    # Target a single account by id or label:
    python AutoRewarder.py --headless --account <id-or-label>

    # Override PC / Mobile counts on the fly (only with --account):
    python AutoRewarder.py --headless --account Alice --pc 10 --mobile 5
"""

import argparse
import os
import sys
import time
from datetime import date, datetime, time as dt_time

from src.api import AutoRewarderAPI
from src.run_coordinator import RUN_ORIGIN_SCHEDULED
from src.accounts import AccountMetaManager
from src.config import LOG_FILE_PATH, LOG_MAX_SIZE
from src.errors import short_error

_WAIT_POLL_SECONDS = 5.0

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


def _iso_now():
    """
    Return current time as an ISO string with seconds precision.
    Example: "2024-06-01T14:23:45"
    """
    return datetime.now().isoformat(timespec="seconds")


def console_log(message, account_label=None):
    """
    Print to stdout and append to the rotating background log file.

    Args:
        message (str): The message to log.
        account_label (str): The label of the account to log.
    """
    account_prefix = f"[{account_label}] " if account_label else ""
    line = f"[{_iso_now()}] {account_prefix}{message}"

    print(line)

    try:
        if (
            os.path.exists(LOG_FILE_PATH)
            and os.path.getsize(LOG_FILE_PATH) >= LOG_MAX_SIZE
        ):
            try:
                os.remove(LOG_FILE_PATH)
            except OSError:
                pass
        with open(LOG_FILE_PATH, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception as e:
        print(f"[ERROR] Can't write log file: {short_error(e)}")


def make_account_logger(account_label):
    """
    Create a logger function that binds to a specific account label.

    Args:
        account_label (str): The label of the account to log.
    Returns:
        function: A logging function that automatically includes the account label.
    """

    def account_log(message):
        console_log(message, account_label)

    return account_log


# ---------------------------------------------------------------------------
# Run helpers
# ---------------------------------------------------------------------------


def _run_once(api, pc, mobile, account_log):
    """
    Single burst: PC then Mobile, all in one go.

    Args:
        api: AutoRewarderAPI instance (must already be headless-configured)
        pc: number of PC queries to run
        mobile: number of Mobile queries to run
        account_log: logger function for the current account
    """
    account_log(f"Single run: PC={pc}, Mobile={mobile}")
    try:
        return api.main(int(pc), int(mobile), run_context="scheduled")
    except Exception as e:
        account_log(f"[ERROR] Run failed: {short_error(e)}")
        return {"completed": False, "stopped": False, "error": short_error(e)}


def _run_scheduled(api, pc, mobile, duration_hours, queries_per_hour, account_log):
    """
    Delegate advanced pacing to the single-account API pipeline.

    Advanced Scheduling is evaluated inside ``AutoRewarderAPI.main`` from the
    current account's schedule. Keeping this compatibility helper as a single
    call prevents the CLI from nesting one scheduling loop inside another.

    Args:
        api: AutoRewarderAPI instance (must already be headless-configured)
        pc: total PC queries to run
        mobile: total Mobile queries to run
        duration_hours: how many hours to spread the queries across
        queries_per_hour: target queries per hour (overrides duration_hours if > 0)
    """
    account_log(
        f"Scheduled run: PC={pc}, Mobile={mobile} over {duration_hours}h "
        f"(qph={queries_per_hour})"
    )
    return _run_once(api, pc, mobile, account_log)


# ---------------------------------------------------------------------------
# API bootstrap
# ---------------------------------------------------------------------------


def _create_headless_api(visible=False):
    """
    Build an AutoRewarderAPI bound to the console logger, headless unless
    `visible`.

    Returns:
        AutoRewarderAPI: a ready-to-run API instance with no GUI
    """
    api = AutoRewarderAPI()
    api.run_origin = RUN_ORIGIN_SCHEDULED
    # Replace the GUI-bound logger with our console one.
    api.log = console_log
    api._safe_log = console_log

    # Toggle headless at runtime only — do NOT call api.set_hide_browser(),
    # which persists to settings.json and would silently flip the user's GUI
    # preference every time a scheduled run fires.
    api.hide_browser = not visible
    if api.driver_manager is not None:
        api.driver_manager.hide_browser = not visible

    # Rebind the logger on per-account managers that captured it early.
    if api.history is not None:
        api.history._logger = console_log
    if api.daily_set is not None:
        api.daily_set.logger = console_log
    if api.search_engine is not None:
        api.search_engine._logger = console_log
    if api.stats is not None:
        api.stats._logger = console_log

    return api


def _list_accounts_with_retry(api, timeout=3.0):
    """Read accounts list, retrying transient locks before raising."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return api.account_manager.list()
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.25)


def _resolve_account(api, token):
    """
    Resolve an --account argument (id or label) to an account entry, or None.

    Args:
        api: AutoRewarderAPI instance (must already be headless-configured)
        token: the --account argument to resolve

    Returns:
        dict: the matching account entry, or None if no match
    """
    if not token:
        return None
    for acc in _list_accounts_with_retry(api):
        if acc["id"] == token or acc["label"].strip().lower() == token.strip().lower():
            return acc
    return None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _run_account(api, acc, pc_override=None, mobile_override=None, force=False):
    """
    Run a single account. Returns True if something executed.

    Respects the per-account schedule unless overrides are supplied. Skips if
    already triggered today unless `force=True`.

    Args:
        api: AutoRewarderAPI instance (must already be headless-configured)
        acc: account dict from api.account_manager.list()
        pc_override: if not None, ignore schedule and run this many PC queries
        mobile_override: if not None, ignore schedule and run this many Mobile queries
        force: if True, ignore "already triggered today" and run anyway

    Returns:
        bool: True if the account was run, False if skipped
    """
    aid = acc["id"]
    label = acc["label"]

    account_log = make_account_logger(label)

    if acc.get("unreadable"):
        account_log(f"[WARNING] Skipping '{label}': account metadata is unreadable.")
        return False

    if not acc["first_setup_done"]:
        account_log(f"Skipping '{label}': First Setup not completed.")
        return False

    meta = AccountMetaManager(aid)
    sched = None
    for attempt in range(3):
        try:
            sched = meta.get_schedule()
            break
        except OSError as e:
            if attempt == 2:
                account_log(
                    f"[WARNING] Skipping '{label}': account metadata is unreadable ({short_error(e)})."
                )
                return False
            time.sleep(0.15)
    assert sched is not None

    if pc_override is None and mobile_override is None:
        if not sched.get("enabled"):
            account_log(f"Skipping '{label}': schedule disabled.")
            return False
        today = date.today().isoformat()
        if not force and sched.get("last_triggered_date") == today:
            account_log(f"Skipping '{label}': already triggered today.")
            return False

    pc = int(pc_override if pc_override is not None else sched.get("queries_pc", 0))
    mobile = int(
        mobile_override
        if mobile_override is not None
        else sched.get("queries_mobile", 0)
    )

    if pc + mobile <= 0:
        account_log(f"Skipping '{label}': both PC and Mobile counts are 0.")
        return False

    # Wait for another active run until the end of the day this run started on.
    # Poll the coordinator lock directly so waiting never floods the log (FR12).
    start_day = datetime.now().date()
    end_of_day = datetime.combine(start_day, dt_time(23, 59, 59))
    waited_once = False
    while True:
        # Never write the shared current_account_id in settings.json from a scheduled run (FR1).
        if api.run_coordinator.active_run() is None:
            api._rebuild_account_context(account_id=aid)
            api.log = account_log
            api._safe_log = account_log
            if api.history is not None:
                api.history._logger = account_log
            if api.daily_set is not None:
                api.daily_set.logger = account_log
            if api.search_engine is not None:
                api.search_engine._logger = account_log
            if api.stats is not None:
                api.stats._logger = account_log
            if api.driver_manager is not None:
                api.driver_manager.logger = account_log

            if waited_once:
                account_log(f"Wait finished; starting '{label}'.")
            outcome = _run_once(api, pc, mobile, account_log)
            if outcome.get("error") != "busy":
                break
        if not waited_once:
            account_log(
                f"Waiting for another MinecrosoftRewards run to finish before '{label}'…"
            )
            waited_once = True
        now = datetime.now()
        if now >= end_of_day:
            account_log(
                f"Wait ended at end of day for '{label}'; another run stayed active."
            )
            return False
        remaining = max(0.0, (end_of_day - now).total_seconds())
        time.sleep(min(_WAIT_POLL_SECONDS, remaining))
        if datetime.now() >= end_of_day:
            account_log(
                f"Wait ended at end of day for '{label}'; another run stayed active."
            )
            return False
        # Re-read today's marker after waiting; skip if a batch already finished it.
        if pc_override is None and mobile_override is None and not force:
            try:
                refreshed = AccountMetaManager(aid).get_schedule()
                if refreshed.get("last_triggered_date") == start_day.isoformat():
                    account_log(
                        f"Skipping '{label}': already completed today while waiting."
                    )
                    return False
            except OSError:
                pass

    if not outcome.get("completed"):
        if outcome.get("stopped"):
            account_log(f"Scheduled run for '{label}' stopped before completion.")
        elif outcome.get("searches_completed"):
            account_log(
                f"[WARNING] Scheduled run for '{label}' finished searches, "
                f"but Daily tasks need attention ({outcome.get('error')})."
            )
        else:
            account_log(
                f"[ERROR] Scheduled run for '{label}' incomplete: "
                f"{outcome.get('error') or 'unknown error'}"
            )

    return True


def main():
    """Parse CLI args and run scheduled or targeted accounts."""
    parser = argparse.ArgumentParser(
        description="MinecrosoftRewards headless / scheduled runner (multi-account aware)"
    )
    parser.add_argument(
        "--account",
        help="Run only this account (by id or label). Default: all enabled schedules.",
    )
    parser.add_argument("--pc", type=int, help="Override PC queries for this run.")
    parser.add_argument(
        "--mobile", type=int, help="Override Mobile queries for this run."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Run even if already triggered today.",
    )
    parser.add_argument(
        "--daily-first",
        action="store_true",
        help="Run the Daily Set and More Activities before the search queries.",
    )
    parser.add_argument(
        "--visible",
        action="store_true",
        help="Show the browser window (non-headless mode).",
    )
    args = parser.parse_args()

    if args.pc is not None and args.pc < 0:
        parser.error("--pc must be >= 0")
    if args.mobile is not None and args.mobile < 0:
        parser.error("--mobile must be >= 0")

    api = _create_headless_api(visible=args.visible)

    if args.daily_first:
        # Runtime-only: a scheduled run must not persist a GUI preference.
        api.daily_first = True
        console_log("Daily Set order: before the search queries (--daily-first).")

    try:
        accounts = _list_accounts_with_retry(api)
    except OSError as e:
        console_log(f"[ERROR] Could not read accounts list: {short_error(e)}")
        return
    if not accounts:
        console_log("No accounts configured. Nothing to do.")
        return

    if args.account:
        try:
            acc = _resolve_account(api, args.account)
        except OSError as e:
            console_log(f"[ERROR] Could not read accounts list: {short_error(e)}")
            return
        if acc is None:
            console_log(f"[ERROR] No account matches '{args.account}'.")
            return
        try:
            _run_account(
                api,
                acc,
                pc_override=args.pc,
                mobile_override=args.mobile,
                force=args.force,
            )
        except Exception as e:
            label = acc.get("label") or acc.get("id") or args.account
            console_log(
                f"[ERROR] Scheduled run for '{label}' hit an unexpected error: {short_error(e)}"
            )
        return

    # Default: iterate every enabled schedule. api._run_lock ensures only one
    # run executes at a time inside the process.
    ran_any = False
    for acc in accounts:
        try:
            if _run_account(api, acc, force=args.force):
                ran_any = True
        except Exception as e:
            label = acc.get("label") or acc.get("id") or "account"
            console_log(
                f"[ERROR] Scheduled run for '{label}' hit an unexpected error: {short_error(e)}"
            )
    if not ran_any:
        console_log("No schedules matched today.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        console_log("Interrupted by user; exiting.")
        sys.exit(0)
