"""History storage and retrieval for per-account searches."""

import os
from datetime import datetime, timedelta

from ..json_store import read_json_detailed, read_json_strict, write_json

_DATE_FORMAT = "%m-%d-%Y"

# Older searches are removed when the next one is saved. The app itself only
# looks back a few days (RECENT_WINDOWS in profiles.py).
HISTORY_KEEP_DAYS = 90


def _is_expired(record, oldest):
    """True for a record dated before *oldest*; unknown dates are never expired."""
    try:
        return datetime.strptime(record["date"], _DATE_FORMAT).date() < oldest
    except (KeyError, TypeError, ValueError):
        return False


class HistoryManager:
    """
    Manages the history of search queries for a single account.
    Each instance is bound to a specific history.json file path.
    """

    def __init__(self, history_file, logger=None):
        """
        Args:
            history_file (str): Absolute path to this account's history.json.
            logger (callable, optional): Logging function.
        """

        self.history_file = history_file
        self._logger = logger

    def _log(self, message):
        if self._logger:
            self._logger(message)

    def get_history(self):
        """
        Retrieve the search history from the JSON file.
        Returns an empty list if the file is missing or unreadable.
        """
        if (
            not os.path.exists(self.history_file)
            or os.path.getsize(self.history_file) == 0
        ):
            return []

        history, status = read_json_detailed(self.history_file, [])
        if status == "unreadable":
            self._log("[WARNING] History file is temporarily locked.")
            return []
        if status == "corrupt" or not isinstance(history, list):
            self._log(
                "[ERROR] History file was unreadable or damaged. Starting with a fresh one."
            )
            if status == "ok":
                from ..json_store import _backup_corrupt_file

                _backup_corrupt_file(self.history_file)
            try:
                write_json(self.history_file, [])
            except OSError:
                pass
            return []
        return history

    def save_history(self, history_list):
        """Save search history atomically with Windows lock retries."""
        write_json(self.history_file, history_list)

    def add_to_history(self, query_text, status):
        """
        Append a search record and drop those older than HISTORY_KEEP_DAYS.
        A locked history file is never overwritten.
        """
        now = datetime.now()
        current_date = now.strftime(_DATE_FORMAT)
        current_time = now.strftime("%H:%M:%S")

        new_record = {
            "date": current_date,
            "time": current_time,
            "query": query_text,
            "status": status,
        }

        if os.path.exists(self.history_file) and os.path.getsize(self.history_file) > 0:
            history_list = read_json_strict(self.history_file, [])
            if not isinstance(history_list, list):
                history_list = []
        else:
            history_list = []
        oldest = now.date() - timedelta(days=HISTORY_KEEP_DAYS)
        history_list = [r for r in history_list if not _is_expired(r, oldest)]
        history_list.append(new_record)
        self.save_history(history_list)
