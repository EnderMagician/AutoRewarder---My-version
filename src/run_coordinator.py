"""Runtime coordination for MinecrosoftRewards processes.

The GUI and scheduled CLI can be active in separate processes.  This module
uses a small lock file in the application's runtime-data directory so those
processes can coordinate without touching repository files or browser state.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional, Set

from .config import APP_DIR

_LIVE_SESSIONS_LOCK = threading.Lock()
_LIVE_SESSIONS: Set[str] = set()

RUN_ORIGIN_BATCH = "batch"
RUN_ORIGIN_SCHEDULED = "scheduled"
RUN_ORIGIN_INTERACTIVE = "interactive"
_VALID_ORIGINS = {RUN_ORIGIN_BATCH, RUN_ORIGIN_SCHEDULED, RUN_ORIGIN_INTERACTIVE}
_CORRUPT_GRACE_SECONDS = 10.0

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _STILL_ACTIVE = 259
    _ERROR_ACCESS_DENIED = 5

    class _FILETIME(ctypes.Structure):
        _fields_ = [
            ("dwLowDateTime", wintypes.DWORD),
            ("dwHighDateTime", wintypes.DWORD),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.GetExitCodeProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    _kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
    ]
    _kernel32.GetProcessTimes.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL


def get_process_start_time(pid: int) -> Optional[int]:
    """Return a stable OS process start-time token for *pid*, or None."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    if sys.platform == "win32":
        handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            creation = _FILETIME()
            exit_t = _FILETIME()
            kernel_t = _FILETIME()
            user_t = _FILETIME()
            if not _kernel32.GetProcessTimes(
                handle,
                ctypes.byref(creation),
                ctypes.byref(exit_t),
                ctypes.byref(kernel_t),
                ctypes.byref(user_t),
            ):
                return None
            return int((creation.dwHighDateTime << 32) | creation.dwLowDateTime)
        finally:
            _kernel32.CloseHandle(handle)
    try:
        with open(f"/proc/{pid}/stat", "r", encoding="utf-8") as handle:
            content = handle.read()
        end = content.rfind(")")
        if end == -1:
            return None
        start = end + 2
        fields = content[start:].split()
        if len(fields) > 19:
            return int(fields[19])
    except (OSError, ValueError):
        return None
    return None


def _default_pid_alive(pid: int) -> bool:
    """Return whether *pid* appears to identify a live local process."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if sys.platform == "win32":
        ctypes.set_last_error(0)
        handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
        try:
            code = wintypes.DWORD(0)
            if not _kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == _STILL_ACTIVE
        finally:
            _kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


@dataclass
class RunLease:
    """Ownership token returned by :class:`RunCoordinator.acquire`."""

    coordinator: "RunCoordinator"
    session_id: str
    origin: str
    released: bool = False

    def stop_requested(self) -> bool:
        """Return whether another process asked this scheduled run to stop."""
        return self.coordinator.stop_requested(self)

    def release(self) -> None:
        """Release this lease once, leaving another owner's lock untouched."""
        if self.released:
            return
        self.coordinator.release(self)
        self.released = True


class RunCoordinator:
    """Coordinate one active MinecrosoftRewards run across local processes."""

    def __init__(
        self,
        state_path: Optional[str] = None,
        pid_alive: Optional[Callable[[int], bool]] = None,
        process_start_time: Optional[Callable[[int], Optional[int]]] = None,
    ):
        self.state_path = state_path or os.path.join(APP_DIR, "active_run.json")
        self.stop_path = self.state_path + ".stop"
        self._pid_alive = pid_alive or _default_pid_alive
        self._process_start_time = process_start_time or get_process_start_time

    def acquire(self, origin: str) -> Optional[RunLease]:
        """Acquire the shared lease, returning ``None`` when another run owns it."""
        if origin not in _VALID_ORIGINS:
            raise ValueError(f"Unknown run origin: {origin}")

        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        for _ in range(2):
            session_id = uuid.uuid4().hex
            pid = os.getpid()
            state = {
                "origin": origin,
                "pid": pid,
                "process_start_time": self._process_start_time(pid),
                "session_id": session_id,
                "started_at": datetime.now().isoformat(timespec="seconds"),
            }
            try:
                with open(self.state_path, "x", encoding="utf-8") as handle:
                    json.dump(state, handle)
                with _LIVE_SESSIONS_LOCK:
                    _LIVE_SESSIONS.add(session_id)
                return RunLease(self, session_id, origin)
            except FileExistsError:
                active = self.active_run()
                if active is not None:
                    return None
            except OSError:
                if os.path.exists(self.state_path):
                    return None
                raise
        return None

    def active_run(self) -> Optional[dict]:
        """Return the live active-run record, removing stale/old corrupt locks."""
        record, status = self._read_state(self.state_path)
        if status == "missing":
            return None
        if status == "unreadable":
            # Never delete a lock we could not read; treat it as busy.
            return {"origin": "unknown", "unreadable": True}
        if status == "corrupt" or record is None:
            if self._is_old_file(self.state_path, _CORRUPT_GRACE_SECONDS):
                self._remove_file(self.state_path)
                self._remove_file(self.stop_path)
                return None
            return {"origin": "unknown", "initializing": True}
        if self._is_stale(record):
            self._remove_file(self.state_path)
            self._remove_file(self.stop_path)
            return None
        return record

    def request_stop_for_scheduled(self) -> bool:
        """Ask the active scheduled run to stop; never interrupts interactive runs."""
        active = self.active_run()
        if active is None or active.get("origin") != RUN_ORIGIN_SCHEDULED:
            return False

        payload = {"session_id": active["session_id"]}
        directory = os.path.dirname(self.stop_path) or "."
        fd, tmp_path = tempfile.mkstemp(prefix=".ar_stop_", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
            os.replace(tmp_path, self.stop_path)
        except Exception:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise
        return True

    def stop_requested(self, lease: RunLease) -> bool:
        """Return True only for a stop request addressed to this active lease."""
        payload = self._read_json(self.stop_path)
        return bool(payload and payload.get("session_id") == lease.session_id)

    def release(self, lease: RunLease) -> None:
        """Remove the lock only when this lease still owns it (retrying transient reads/deletes)."""
        with _LIVE_SESSIONS_LOCK:
            _LIVE_SESSIONS.discard(lease.session_id)
        deadline = time.monotonic() + 2.0
        active = self._read_json_with_retry(self.state_path, deadline)
        if active and active.get("session_id") == lease.session_id:
            self._remove_file(
                self.state_path, timeout=max(0.0, deadline - time.monotonic())
            )
            stop = self._read_json_with_retry(self.stop_path, deadline)
            if stop and stop.get("session_id") == lease.session_id:
                self._remove_file(
                    self.stop_path, timeout=max(0.0, deadline - time.monotonic())
                )

    def _read_json_with_retry(self, path: str, deadline: float) -> Optional[dict]:
        """Read a lock/stop JSON file, retrying transient read failures until *deadline*."""
        while True:
            value = self._read_json(path)
            if value is not None:
                return value
            if not os.path.exists(path):
                return None
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.05)

    def wait_for_release(
        self,
        timeout: float,
        interval: float = 0.2,
        stop_event: Optional[threading.Event] = None,
    ) -> bool:
        """Wait for no active lease, returning False after *timeout* or when stopped."""
        deadline = time.monotonic() + max(0.0, float(timeout))
        while self.active_run() is not None:
            if stop_event is not None and stop_event.is_set():
                return False
            if time.monotonic() >= deadline:
                return False
            step = max(0.01, float(interval))
            if stop_event is not None:
                if stop_event.wait(step):
                    return False
            else:
                time.sleep(step)
        return True

    def _is_stale(self, record: dict) -> bool:
        session_id = record.get("session_id")
        origin = record.get("origin")
        pid = record.get("pid")
        if (
            not isinstance(session_id, str)
            or origin not in _VALID_ORIGINS
            or not isinstance(pid, int)
            or isinstance(pid, bool)
        ):
            return True
        if pid == os.getpid():
            with _LIVE_SESSIONS_LOCK:
                if session_id not in _LIVE_SESSIONS:
                    return True
        if not self._pid_alive(pid):
            return True
        recorded_start = record.get("process_start_time")
        if isinstance(recorded_start, int) and not isinstance(recorded_start, bool):
            current_start = self._process_start_time(pid)
            if current_start is not None and current_start != recorded_start:
                return True
        return False

    @staticmethod
    def _is_old_file(path: str, min_age_seconds: float) -> bool:
        try:
            age = time.time() - os.path.getmtime(path)
            return age >= min_age_seconds
        except OSError:
            return False

    @staticmethod
    def _read_state(path: str) -> tuple[Optional[dict], str]:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                value = json.load(handle)
        except FileNotFoundError:
            return None, "missing"
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return None, "corrupt"
        except OSError:
            return None, "unreadable"
        if not isinstance(value, dict):
            return None, "corrupt"
        return value, "ok"

    @staticmethod
    def _read_json(path: str) -> Optional[dict]:
        value, status = RunCoordinator._read_state(path)
        return value if status == "ok" else None

    @staticmethod
    def _remove_file(path: str, timeout: float = 2.0) -> None:
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            try:
                os.remove(path)
                return
            except FileNotFoundError:
                return
            except OSError:
                if time.monotonic() >= deadline:
                    return
                time.sleep(0.05)
