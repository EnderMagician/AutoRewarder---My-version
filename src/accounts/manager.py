"""
Account management for MinecrosoftRewards.

Each account has its own isolated Edge profile, search history, daily-set
status, and metadata. The account index lives at APP_DIR/accounts.json and the
currently-selected account is tracked in global settings.
"""

import json
import os
import shutil
import uuid
from datetime import datetime

from ..config import (
    ACCOUNTS_DIR,
    ACCOUNTS_INDEX_PATH,
    APP_DIR,
    LEGACY_EDGE_PROFILE_PATH,
    LEGACY_HISTORY_FILE_PATH,
    LEGACY_STATUS_FILE_PATH,
    account_dir,
    account_meta_path,
)
from ..errors import short_error
from ..json_store import read_json_detailed, write_json


def _new_account_id():
    """Return a random short account id."""
    return uuid.uuid4().hex[:12]


class AccountManager:
    """
    CRUD + current-account tracking for accounts.

    Account index schema (accounts.json):
        [{"id": "<hex12>", "label": "Default", "created_at": "<ISO>"}]

    Per-account first_setup_done lives in meta.json (via AccountMetaManager).
    """

    def __init__(self, global_settings, logger=None):
        """
        Args:
            global_settings: an instance of GlobalSettingsManager for current account tracking.
            logger: optional callable for logging messages.
        """
        self._global = global_settings
        self._logger = logger
        os.makedirs(ACCOUNTS_DIR, exist_ok=True)

    def _log(self, msg):
        """Send a log message if a logger is configured."""
        if self._logger:
            self._logger(msg)

    # ---- Index I/O ----------------------------------------------------

    def _rebuild_index_from_folders(self, raise_on_write_error=False, reason="damaged"):
        """Rebuild accounts.json entries from existing folders under ACCOUNTS_DIR."""
        rebuilt = []
        try:
            entries = sorted(os.listdir(ACCOUNTS_DIR))
        except OSError:
            return []
        idx = 1
        for name in entries:
            full = os.path.join(ACCOUNTS_DIR, name)
            if not os.path.isdir(full):
                continue
            rebuilt.append(
                {
                    "id": name,
                    "label": f"Recovered account {idx}",
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                }
            )
            idx += 1
        if rebuilt:
            try:
                self._write_index(rebuilt)
            except OSError:
                if raise_on_write_error:
                    raise
            self._log(
                f"[WARNING] accounts.json was {reason}. "
                f"Recovered {len(rebuilt)} account(s) from disk."
            )
        return rebuilt

    def _read_index(self, raise_on_rebuild_write_error=False):
        """Load the accounts index list from disk.

        Raises OSError if accounts.json exists but is locked so mutations
        never drop accounts. Rebuilds from disk folders if missing or malformed.
        """
        data, status = read_json_detailed(
            ACCOUNTS_INDEX_PATH,
            [],
            backup_on_corrupt=True,
            preserve_existing_backup=True,
        )
        if status == "missing":
            return self._rebuild_index_from_folders(
                raise_on_write_error=raise_on_rebuild_write_error,
                reason="missing",
            )
        if status == "unreadable":
            raise OSError(
                f"accounts.json is locked or unreadable: {ACCOUNTS_INDEX_PATH}"
            )
        if status == "corrupt" or not isinstance(data, list):
            if status == "ok":
                from ..json_store import _backup_corrupt_file

                _backup_corrupt_file(ACCOUNTS_INDEX_PATH, preserve_existing_backup=True)
            return self._rebuild_index_from_folders(
                raise_on_write_error=raise_on_rebuild_write_error,
                reason="damaged and backed up",
            )
        return data

    def _write_index(self, accounts):
        """Persist the accounts index list to disk atomically with lock retries."""
        write_json(ACCOUNTS_INDEX_PATH, accounts)

    # ---- Queries ------------------------------------------------------

    def list(self):
        """Return account entries with UI-ready metadata."""
        current = self.current_id()
        accounts = self._read_index()
        result = []
        for acc in accounts:
            aid = acc.get("id")
            if not aid:
                continue
            setup_done, unreadable = self._read_setup_status(aid)
            result.append(
                {
                    "id": aid,
                    "label": acc.get("label") or "Account",
                    "first_setup_done": setup_done,
                    "unreadable": unreadable,
                    "is_current": aid == current,
                    "created_at": acc.get("created_at"),
                }
            )
        return result

    def get(self, account_id):
        """Return metadata for a specific account id, or None."""
        for acc in self._read_index():
            if acc.get("id") == account_id:
                setup_done, unreadable = self._read_setup_status(account_id)
                return {
                    "id": account_id,
                    "label": acc.get("label") or "Account",
                    "first_setup_done": setup_done,
                    "unreadable": unreadable,
                    "is_current": account_id == self.current_id(),
                    "created_at": acc.get("created_at"),
                }
        return None

    def current_id(self):
        """Return the currently selected account id, or None."""
        return self._global.get_current_account_id()

    def get_current(self):
        """Return the currently selected account entry, or None."""
        aid = self.current_id()
        return self.get(aid) if aid else None

    def exists(self, account_id):
        """Return True if the account id exists in the index."""
        return any(acc.get("id") == account_id for acc in self._read_index())

    def _read_setup_status(self, account_id):
        """Return (first_setup_done, unreadable) using the shared JSON reader."""
        meta_path = account_meta_path(account_id)
        data, status = read_json_detailed(meta_path, None, backup_on_corrupt=False)
        if status == "missing":
            return False, False
        if status == "unreadable":
            return False, True
        if status == "corrupt" or not isinstance(data, dict):
            return False, True
        return bool(data.get("first_setup_done")), False

    def _is_first_setup_done(self, account_id):
        """Check whether the account meta marks first setup done."""
        done, _unreadable = self._read_setup_status(account_id)
        return done

    # ---- Mutations ----------------------------------------------------

    def create(self, label):
        """
        Create a new account directory and index entry. Does NOT select it.

        Args:
            label (str): The label for the new account.

        Returns:
            dict: A dictionary containing the new account's ID and label.
        """
        label = (label or "").strip() or "Account"
        # Read the index BEFORE creating the new directory so a missing/damaged
        # index rebuild never picks up the brand-new folder and duplicates it (GR12).
        accounts = self._read_index(raise_on_rebuild_write_error=True)
        existing_ids = {acc.get("id") for acc in accounts}
        aid = _new_account_id()
        # Vanishingly unlikely collision, but defensive.
        while aid in existing_ids:
            aid = _new_account_id()

        os.makedirs(account_dir(aid), exist_ok=True)
        accounts.append(
            {
                "id": aid,
                "label": label,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
        )
        self._write_index(accounts)
        self._log(f"Created account '{label}' ({aid})")
        return {"id": aid, "label": label, "first_setup_done": False}

    def select(self, account_id):
        """
        Set the current account id in global settings.

        Raises:
            ValueError: If the account_id is not found in the index.
        """
        if account_id is not None and not self.exists(account_id):
            raise ValueError(f"Account not found: {account_id}")
        self._global.set_current_account_id(account_id)

    def rename(self, account_id, new_label):
        """
        Rename an account label in the index.

        Args:
            account_id (str): The ID of the account to rename.
            new_label (str): The new label for the account.
        Raises:
            ValueError: If the account is not found or the new label is empty.
        """
        new_label = (new_label or "").strip()
        if not new_label:
            raise ValueError("Label must not be empty")
        accounts = self._read_index(raise_on_rebuild_write_error=True)
        found = False
        for acc in accounts:
            if acc.get("id") == account_id:
                acc["label"] = new_label
                found = True
                break
        if not found:
            raise ValueError(f"Account not found: {account_id}")
        self._write_index(accounts)
        self._log(f"Renamed account {account_id} to '{new_label}'")

    def delete(self, account_id):
        """
        Remove the account directory and index entry.

        Returns the next account_id that should become current (first remaining) or None.
        """
        if not self.exists(account_id):
            raise ValueError(f"Account not found: {account_id}")

        accounts = [
            acc
            for acc in self._read_index(raise_on_rebuild_write_error=True)
            if acc.get("id") != account_id
        ]
        self._write_index(accounts)

        target_dir = account_dir(account_id)
        if os.path.exists(target_dir):
            try:
                shutil.rmtree(target_dir)
            except OSError as e:
                self._log(
                    f"[WARNING] Could not fully remove {target_dir}: {short_error(e)}"
                )

        self._log(f"Deleted account {account_id}")

        if self.current_id() == account_id:
            next_id = accounts[0]["id"] if accounts else None
            self._global.set_current_account_id(next_id)
            return next_id
        return self.current_id()

    # ---- Migration ----------------------------------------------------

    def migrate_legacy(self):
        """
        One-shot migration: if no accounts.json exists and the old single-profile
        files are present at APP_DIR root, move them into a new 'Default' account.

        Returns the new account id (if migration occurred), or None.
        """
        if os.path.exists(ACCOUNTS_INDEX_PATH):
            return None

        has_legacy = any(
            os.path.exists(p)
            for p in (
                LEGACY_EDGE_PROFILE_PATH,
                LEGACY_HISTORY_FILE_PATH,
                LEGACY_STATUS_FILE_PATH,
            )
        )

        if not has_legacy:
            # If account folders already exist on disk, rebuild instead of writing [].
            if self._rebuild_index_from_folders(reason="missing"):
                return None
            # Fresh install: create an empty index and stop.
            self._write_index([])
            return None

        aid = _new_account_id()
        target = account_dir(aid)

        try:
            os.makedirs(target, exist_ok=True)

            if os.path.exists(LEGACY_EDGE_PROFILE_PATH):
                shutil.move(
                    LEGACY_EDGE_PROFILE_PATH, os.path.join(target, "EdgeProfile")
                )
            if os.path.exists(LEGACY_HISTORY_FILE_PATH):
                shutil.move(
                    LEGACY_HISTORY_FILE_PATH, os.path.join(target, "history.json")
                )
            if os.path.exists(LEGACY_STATUS_FILE_PATH):
                shutil.move(
                    LEGACY_STATUS_FILE_PATH, os.path.join(target, "status.json")
                )

            # Lift legacy "first_setup_done" into the new per-account meta.json.
            legacy_settings_path = os.path.join(APP_DIR, "settings.json")
            legacy_first_setup_done = False
            legacy_settings = None
            if os.path.exists(legacy_settings_path):
                try:
                    with open(legacy_settings_path, "r", encoding="utf-8") as f:
                        legacy_settings = json.load(f)
                    if isinstance(legacy_settings, dict):
                        legacy_first_setup_done = bool(
                            legacy_settings.get("first_setup_done")
                        )
                except (json.JSONDecodeError, UnicodeDecodeError, OSError):
                    legacy_settings = None

            # Write per-account meta.json.
            meta_path = account_meta_path(aid)
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({"first_setup_done": legacy_first_setup_done}, f, indent=4)

            # Strip the legacy key from global settings and persist
            # (preserve hide_browser which still lives at the global layer).
            if isinstance(legacy_settings, dict):
                hide_browser = bool(legacy_settings.get("hide_browser", False))
                self._global.set_hide_browser(hide_browser)
                stripped = {**self._global.get_settings()}
                stripped.pop("first_setup_done", None)
                self._global.save_settings(stripped)

            self._write_index(
                [
                    {
                        "id": aid,
                        "label": "Default",
                        "created_at": datetime.now().isoformat(timespec="seconds"),
                    }
                ]
            )
            self._global.set_current_account_id(aid)

            self._log("Migrated legacy single-account files into 'Default' account.")
            return aid

        except OSError as e:
            self._log(f"[ERROR] Legacy migration failed: {short_error(e)}")
            # Best-effort rollback: remove the partially-created account dir.
            try:
                if os.path.exists(target):
                    shutil.rmtree(target)
            except OSError:
                pass
            # Do not write accounts.json on failure so migration can retry next launch.
            return None
