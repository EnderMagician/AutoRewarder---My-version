"""Shared atomic JSON persistence helpers with Windows lock retries."""

from __future__ import annotations

import json
import os
import time
from typing import Any, Tuple

# Returned when a file exists on disk but could not be opened due to a lock /
# OSError after retries. Distinct from `default`, which means missing/corrupt.
UNREADABLE: Any = object()


def _backup_corrupt_file(path: str, preserve_existing_backup: bool = False) -> None:
    """Move a corrupt file aside to `<path>.backup`."""
    if not os.path.exists(path):
        return  # Already moved aside; that backup must stay.
    backup_path = path + ".backup"
    if os.path.exists(backup_path):
        if preserve_existing_backup:
            return
        try:
            os.remove(backup_path)
        except OSError:
            pass
    try:
        os.replace(path, backup_path)
    except OSError:
        pass


def read_json_detailed(
    path: str,
    default: Any,
    *,
    backup_on_corrupt: bool = True,
    preserve_existing_backup: bool = False,
    retries: int = 4,
) -> Tuple[Any, str]:
    """Read a JSON file and return ``(value, status)``.

    ``status`` is one of: ``"missing"``, ``"ok"``, ``"corrupt"``, ``"unreadable"``.
    A file that merely cannot be opened (transient Windows lock from Defender,
    the indexer, or another process) is retried and then reported as
    ``"unreadable"`` without modifying or backing up the file.
    """
    if not os.path.exists(path):
        return default, "missing"

    last_err: BaseException | None = None
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle), "ok"
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            if backup_on_corrupt:
                _backup_corrupt_file(
                    path, preserve_existing_backup=preserve_existing_backup
                )
            return default, "corrupt"
        except FileNotFoundError:
            return default, "missing"
        except OSError as exc:
            last_err = exc
            if attempt + 1 < attempts:
                time.sleep(0.15 * (attempt + 1))

    _ = last_err
    return UNREADABLE, "unreadable"


def read_json(
    path: str,
    default: Any,
    *,
    backup_on_corrupt: bool = True,
    preserve_existing_backup: bool = False,
    retries: int = 4,
) -> Any:
    """Read JSON, returning ``default`` when missing/corrupt or ``UNREADABLE`` on lock."""
    value, _status = read_json_detailed(
        path,
        default,
        backup_on_corrupt=backup_on_corrupt,
        preserve_existing_backup=preserve_existing_backup,
        retries=retries,
    )
    return value


def read_json_strict(
    path: str,
    default: Any,
    *,
    backup_on_corrupt: bool = True,
    preserve_existing_backup: bool = False,
    retries: int = 4,
) -> Any:
    """Read JSON for read-modify-write; raises ``OSError`` if the file is locked."""
    value, status = read_json_detailed(
        path,
        default,
        backup_on_corrupt=backup_on_corrupt,
        preserve_existing_backup=preserve_existing_backup,
        retries=retries,
    )
    if status == "unreadable":
        raise OSError(f"File is unreadable or locked: {path}")
    return value


def write_json(path: str, data: Any, *, retries: int = 4) -> None:
    """Atomically write JSON via `<path>.tmp`, retrying transient Windows locks."""
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    temp_path = path + ".tmp"

    if os.path.exists(temp_path):
        try:
            os.remove(temp_path)
        except OSError:
            pass

    last_err: OSError | None = None
    attempts = max(1, int(retries))
    try:
        for attempt in range(attempts):
            try:
                with open(temp_path, "w", encoding="utf-8") as handle:
                    json.dump(data, handle, indent=4)
                os.replace(temp_path, path)
                return
            except PermissionError as exc:
                last_err = exc
                if attempt + 1 < attempts:
                    time.sleep(0.15 * (attempt + 1))
            except OSError as exc:
                last_err = exc
                if attempt + 1 < attempts:
                    time.sleep(0.1)
    finally:
        if os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass

    raise last_err if last_err else OSError(f"Could not write {path}")
