"""
One MinecrosoftRewards window per data folder.

Two open windows would share the same settings files and Edge profiles, so a
second launch asks the first one to show its window and then exits. Scheduled
(`--headless`) runs do not take part; `run_coordinator.py` keeps those apart.

The first app holds a private local channel: a named pipe on Windows, an
abstract socket on Linux. The system frees both when the process ends, also
after a crash, so nothing can be left behind that blocks the next start.
"""

import hashlib
import os
import sys
import threading
import time
from multiprocessing.connection import Client, Listener
from typing import Callable, List, Optional, Tuple

from .config import APP_DIR

FIRST = "first"  # nobody else is open: go on and open the window
SHOWN = "shown"  # the running app has shown its window
STUCK = "stuck"  # another app is open but did not react

_SHOW = b"show"
_REPLY_SHOWN = b"shown"
_REPLY_CLOSING = b"closing"
_MAX_MESSAGE = 64

_ANSWER_SECONDS = 5.0
_RETRY_SECONDS = 0.3
# No first app answers and the channel still can't be opened: something else is
# wrong with it. Open the app without the guard instead of never opening it.
_MAX_MISSING = 10


def channel_address(app_dir: str = APP_DIR) -> str:
    """Return the channel name for one data folder."""
    folder = os.path.normcase(os.path.realpath(app_dir))
    # The old name on purpose: an older version must not run next to this one.
    name = "AutoRewarder-" + hashlib.sha256(folder.encode("utf-8")).hexdigest()[:16]
    return rf"\\.\pipe\{name}" if sys.platform == "win32" else f"\0{name}"


def _family() -> str:
    return "AF_PIPE" if sys.platform == "win32" else "AF_UNIX"


class AppChannel:
    """Held by the first app; answers later launches. Raises OSError if taken."""

    def __init__(self, address: str):
        self._listener = Listener(address, _family())
        self._closing = False
        # Set once the window exists. Until then it is about to open by itself.
        self.show: Optional[Callable[[], None]] = None
        threading.Thread(target=self._serve, daemon=True).start()

    def mark_closing(self) -> None:
        """From now on tell later launches to wait for this process to end."""
        self._closing = True

    def close(self) -> None:
        """Free the channel (the system also does this when the process ends)."""
        self._closing = True
        self._listener.close()

    def _serve(self) -> None:
        while True:
            try:
                with self._listener.accept() as conn:
                    self._answer(conn)
            except Exception:
                # A caller that went away must not end the service.
                if self._closing:
                    return
                time.sleep(0.1)

    def _answer(self, conn) -> None:
        conn.send_bytes(str(os.getpid()).encode("ascii"))
        if not conn.poll(_ANSWER_SECONDS) or conn.recv_bytes(_MAX_MESSAGE) != _SHOW:
            return
        reply = _REPLY_CLOSING
        if not self._closing:
            try:
                if self.show is not None:
                    self.show()
                reply = _REPLY_SHOWN
            except Exception:
                pass
        conn.send_bytes(reply)


def _allow_foreground(pid: int) -> None:
    """Windows only lets the program the user just started pass on the focus."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(pid)


def _ask_to_show(address: str) -> str:
    """Return "shown", "closing", "silent", "denied" or "missing"."""
    try:
        with Client(address, _family()) as conn:
            if not conn.poll(_ANSWER_SECONDS):
                return "silent"
            _allow_foreground(int(conn.recv_bytes(_MAX_MESSAGE)))
            conn.send_bytes(_SHOW)
            if not conn.poll(_ANSWER_SECONDS):
                return "silent"
            reply = conn.recv_bytes(_MAX_MESSAGE)
            return "shown" if reply == _REPLY_SHOWN else "closing"
    except PermissionError:
        return "denied"
    except (FileNotFoundError, ConnectionRefusedError):
        return "missing"
    except (OSError, EOFError, ValueError):
        return "silent"


def _ask_in_time(address: str, seconds: float) -> str:
    """Like _ask_to_show(); a connection that never opens counts as "silent"."""
    answers: List[str] = []
    asking = threading.Thread(
        target=lambda: answers.append(_ask_to_show(address)), daemon=True
    )
    asking.start()
    asking.join(seconds)
    return answers[0] if answers else "silent"


def claim_or_show_running(
    address: Optional[str] = None, timeout: float = 25.0
) -> Tuple[str, Optional[AppChannel]]:
    """
    Become the only open app, or show the one that is already open.

    An app that is just quitting is given *timeout* seconds to end.

    Returns:
        (FIRST, channel), (SHOWN, None) or (STUCK, None). The channel is None
        with FIRST when it could not be opened although no other app is there.
    """
    address = address or channel_address()
    deadline = time.monotonic() + timeout
    missing = 0
    while True:
        try:
            return FIRST, AppChannel(address)
        except OSError:
            pass
        answer = _ask_in_time(
            address, max(_ANSWER_SECONDS, deadline - time.monotonic())
        )
        if answer == "shown":
            return SHOWN, None
        if answer == "denied":
            return STUCK, None
        missing = missing + 1 if answer == "missing" else 0
        if missing >= _MAX_MISSING:
            return FIRST, None
        if time.monotonic() >= deadline:
            return STUCK, None
        time.sleep(_RETRY_SECONDS)


def show_window(window) -> None:
    """Bring the main window back from the tray or the taskbar, to the front."""
    if not window.events.shown.is_set():
        return  # Still starting; it opens by itself.
    # Windows needs restore before show to get the focus, Linux after it.
    window.restore()
    window.show()
    window.restore()


def tell_stuck() -> None:
    """Tell the user why no window opened."""
    text = (
        "MinecrosoftRewards is already running, but its window did not open.\n\n"
        "If an Edge sign-in window is still open, close it first. Then open "
        "MinecrosoftRewards from its tray icon. If that does not work, end MinecrosoftRewards "
        "in Task Manager and start it again."
    )
    if sys.platform == "win32":
        import ctypes

        # MB_ICONINFORMATION | MB_SETFOREGROUND
        ctypes.windll.user32.MessageBoxW(
            None, text, "MinecrosoftRewards", 0x40 | 0x10000
        )
        return
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        app = QApplication(sys.argv[:1])
        QMessageBox.information(None, "MinecrosoftRewards", text)
        del app
    except Exception:
        print(text)
