"""Unit tests for AutoRewarder with mandatory safety guards."""

import atexit
import contextlib
import ipaddress
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import threading
import webbrowser
from typing import Any, Iterator, Optional

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore[assignment]


class TestSafetyViolation(RuntimeError):
    """Raised when a test attempts an unsafe host, network, or registry operation."""


_FORBIDDEN_CMD_RE = re.compile(
    r"(?:^|[\s/\\\"'&|;])(?:schtasks|systemctl)(?:\.exe)?(?=$|[\s\"'&|;])",
    re.IGNORECASE,
)
_FORBIDDEN_BROWSER_RE = re.compile(
    r"(?:^|[\s/\\\"'&|;])(?:msedge|msedgedriver|chrome|chromedriver)(?:\.exe)?(?=$|[\s\"'&|;])",
    re.IGNORECASE,
)
_ALLOW_BROWSER_STATE = threading.local()
_REAL_WEBBROWSER_OPEN = webbrowser.open


@contextlib.contextmanager
def allow_offline_headless_edge() -> Iterator[None]:
    """Allow tests/gui/harness.py to launch offline headless msedgedriver/Edge."""
    prev = getattr(_ALLOW_BROWSER_STATE, "count", 0)
    _ALLOW_BROWSER_STATE.count = prev + 1
    try:
        yield
    finally:
        _ALLOW_BROWSER_STATE.count = prev


def _is_offline_headless_edge_allowed() -> bool:
    return getattr(_ALLOW_BROWSER_STATE, "count", 0) > 0


_GUARDS_INSTALLED = False
_REAL_POPEN_INIT = subprocess.Popen.__init__
_REAL_OS_SYSTEM = os.system
_REAL_OS_POPEN = os.popen
_REAL_SOCKET_CONNECT = socket.socket.connect
_REAL_SOCKET_CONNECT_EX = socket.socket.connect_ex
_REAL_SOCKET_SENDTO = socket.socket.sendto
_REAL_CREATE_CONNECTION = socket.create_connection

_REAL_SLEEP = time.sleep  # tests replace time.sleep

REAL_HOME: str = os.environ.get("AR_REAL_HOME") or (
    os.environ.get("USERPROFILE") or os.environ.get("HOME") or os.path.expanduser("~")
)
os.environ.setdefault("AR_REAL_HOME", REAL_HOME)


def remove_folder(path: str) -> None:
    """Delete a test folder at exit; Edge may hold its files for a moment."""
    for _attempt in range(25):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return
        _REAL_SLEEP(0.2)


_existing_test_home = os.environ.get("AR_TEST_HOME")
if _existing_test_home and os.path.isdir(_existing_test_home):
    TEST_HOME: str = _existing_test_home
else:
    TEST_HOME = tempfile.mkdtemp(prefix="ar_test_home_")
    os.environ["AR_TEST_HOME"] = TEST_HOME
    atexit.register(remove_folder, TEST_HOME)

# Always redirect home and local app data directories before any src import.
os.environ["USERPROFILE"] = TEST_HOME
os.environ["HOME"] = TEST_HOME
os.environ["LOCALAPPDATA"] = os.path.join(TEST_HOME, "AppData", "Local")
os.environ["APPDATA"] = os.path.join(TEST_HOME, "AppData", "Roaming")
os.makedirs(os.environ["LOCALAPPDATA"], exist_ok=True)
os.makedirs(os.environ["APPDATA"], exist_ok=True)


def _is_path_inside(child: str, parent: str) -> bool:
    try:
        child_norm = os.path.normcase(os.path.realpath(os.path.abspath(child)))
        parent_norm = os.path.normcase(os.path.realpath(os.path.abspath(parent)))
        return os.path.commonpath([child_norm, parent_norm]) == parent_norm
    except ValueError:
        return False


def assert_safe_app_dir(app_dir: Optional[str] = None) -> str:
    """Abort if APP_DIR is not inside TEST_HOME."""
    if app_dir is None:
        import src.config as cfg

        app_dir = cfg.APP_DIR
    if not app_dir or not _is_path_inside(app_dir, TEST_HOME):
        raise TestSafetyViolation(
            f"Refusing to run tests with unsafe APP_DIR={app_dir!r} "
            f"(expected inside {TEST_HOME!r})"
        )
    return app_dir


def _check_forbidden_command(args: Any, shell: bool = False) -> None:
    allow_edge = _is_offline_headless_edge_allowed()
    if isinstance(args, (list, tuple)):
        if not args:
            return
        first = str(args[0])
        base = os.path.basename(first).lower()
        if base in {"schtasks", "schtasks.exe", "systemctl", "systemctl.exe"}:
            raise TestSafetyViolation(f"Blocked forbidden command in tests: {first!r}")
        if not allow_edge and base in {
            "msedge",
            "msedge.exe",
            "msedgedriver",
            "msedgedriver.exe",
            "chrome",
            "chrome.exe",
            "chromedriver",
            "chromedriver.exe",
        }:
            raise TestSafetyViolation(
                f"Blocked browser/driver launch in tests: {first!r}"
            )
        if shell:
            joined = " ".join(str(part) for part in args)
            if _FORBIDDEN_CMD_RE.search(joined):
                raise TestSafetyViolation(
                    f"Blocked forbidden command in tests: {joined!r}"
                )
            if not allow_edge and _FORBIDDEN_BROWSER_RE.search(joined):
                raise TestSafetyViolation(
                    f"Blocked browser/driver launch in tests: {joined!r}"
                )
    elif isinstance(args, (str, bytes, os.PathLike)):
        text = (
            args.decode("utf-8", errors="ignore")
            if isinstance(args, bytes)
            else os.fspath(args)
        )
        if _FORBIDDEN_CMD_RE.search(text):
            raise TestSafetyViolation(f"Blocked forbidden command in tests: {text!r}")
        if not allow_edge and _FORBIDDEN_BROWSER_RE.search(text):
            raise TestSafetyViolation(
                f"Blocked browser/driver launch in tests: {text!r}"
            )


def _guarded_webbrowser_open(url: str, *args: Any, **kwargs: Any) -> bool:
    raise TestSafetyViolation(f"Blocked webbrowser.open({url!r}) in tests")


def _is_local_host(host: Any) -> bool:
    if host is None or host == "":
        return True
    if isinstance(host, bytes):
        host_str = host.decode("ascii", errors="ignore")
    else:
        host_str = str(host)
    cleaned = host_str.strip().strip("[]")
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    if cleaned.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def _check_socket_address(family: int, address: Any) -> None:
    af_unix = getattr(socket, "AF_UNIX", None)
    if af_unix is not None and family == af_unix:
        return
    if isinstance(address, tuple) and address:
        host = address[0]
        if not _is_local_host(host):
            raise TestSafetyViolation(
                f"Blocked non-local network connection to {host!r}"
            )


def _guarded_popen(self: Any, args: Any, *pargs: Any, **kwargs: Any) -> Any:
    _check_forbidden_command(args, shell=bool(kwargs.get("shell", False)))
    return _REAL_POPEN_INIT(self, args, *pargs, **kwargs)


def _guarded_os_system(command: str) -> int:
    _check_forbidden_command(command, shell=True)
    return _REAL_OS_SYSTEM(command)


def _guarded_os_popen(cmd: str, mode: str = "r", buffering: int = -1) -> Any:
    _check_forbidden_command(cmd, shell=True)
    return _REAL_OS_POPEN(cmd, mode, buffering)


def _guarded_connect(self: socket.socket, address: Any) -> Any:
    _check_socket_address(self.family, address)
    return _REAL_SOCKET_CONNECT(self, address)


def _guarded_connect_ex(self: socket.socket, address: Any) -> int:
    _check_socket_address(self.family, address)
    return _REAL_SOCKET_CONNECT_EX(self, address)


def _guarded_sendto(self: socket.socket, data: Any, *args: Any) -> int:
    if args:
        _check_socket_address(self.family, args[-1])
    return _REAL_SOCKET_SENDTO(self, data, *args)


def _guarded_create_connection(
    address: Any, *args: Any, **kwargs: Any
) -> socket.socket:
    if isinstance(address, tuple) and address:
        host = address[0]
        if not _is_local_host(host):
            raise TestSafetyViolation(
                f"Blocked non-local network connection to {host!r}"
            )
    return _REAL_CREATE_CONNECTION(address, *args, **kwargs)


def _install_winreg_guards() -> None:
    if sys.platform != "win32" or winreg is None:
        return

    _real_open_key = winreg.OpenKey
    _real_open_key_ex = winreg.OpenKeyEx
    _write_mask = (
        winreg.KEY_SET_VALUE
        | winreg.KEY_CREATE_SUB_KEY
        | winreg.KEY_CREATE_LINK
        | winreg.KEY_WRITE
        | getattr(winreg, "DELETE", 0x00010000)
        | getattr(winreg, "WRITE_DAC", 0x00040000)
        | getattr(winreg, "WRITE_OWNER", 0x00080000)
    )

    def _blocked(name: str) -> Any:
        def _raiser(*args: Any, **kwargs: Any) -> Any:
            raise TestSafetyViolation(f"Blocked winreg.{name} in tests")

        return _raiser

    def _is_write_access(access: int) -> bool:
        return bool(
            (access & _write_mask)
            or (access & winreg.KEY_ALL_ACCESS) == winreg.KEY_ALL_ACCESS
        )

    def _guarded_open_key(
        key: Any, sub_key: Any, reserved: int = 0, access: int = winreg.KEY_READ
    ) -> Any:
        if _is_write_access(access):
            raise TestSafetyViolation(
                f"Blocked winreg.OpenKey write access to {sub_key!r} in tests"
            )
        return _real_open_key(key, sub_key, reserved, access)

    def _guarded_open_key_ex(
        key: Any, sub_key: Any, reserved: int = 0, access: int = winreg.KEY_READ
    ) -> Any:
        # Python itself reads the Windows version from HKLM when the PC is busy.
        python_read = key == winreg.HKEY_LOCAL_MACHINE and access == winreg.KEY_READ
        if _is_write_access(access) and not python_read:
            raise TestSafetyViolation(
                f"Blocked winreg.OpenKeyEx write access to {sub_key!r} in tests"
            )
        return _real_open_key_ex(key, sub_key, reserved, access)

    for _fn_name in (
        "SetValue",
        "SetValueEx",
        "DeleteValue",
        "DeleteKey",
        "DeleteKeyEx",
        "CreateKey",
        "CreateKeyEx",
    ):
        if hasattr(winreg, _fn_name):
            setattr(winreg, _fn_name, _blocked(_fn_name))

    winreg.OpenKey = _guarded_open_key  # type: ignore[assignment]
    winreg.OpenKeyEx = _guarded_open_key_ex  # type: ignore[assignment]


def install_guards() -> None:
    """Install all test safety guards once per process."""
    global _GUARDS_INSTALLED
    if _GUARDS_INSTALLED:
        return

    setattr(subprocess.Popen, "__init__", _guarded_popen)
    setattr(os, "system", _guarded_os_system)
    setattr(os, "popen", _guarded_os_popen)
    setattr(socket.socket, "connect", _guarded_connect)
    setattr(socket.socket, "connect_ex", _guarded_connect_ex)
    setattr(socket.socket, "sendto", _guarded_sendto)
    setattr(socket, "create_connection", _guarded_create_connection)
    setattr(webbrowser, "open", _guarded_webbrowser_open)
    if hasattr(os, "startfile"):

        def _guarded_startfile(path: Any, *args: Any, **kwargs: Any) -> None:
            raise TestSafetyViolation(f"Blocked os.startfile({path!r}) in tests")

        setattr(os, "startfile", _guarded_startfile)
    try:
        from selenium.webdriver.edge.webdriver import WebDriver as _EdgeWebDriver

        _real_edge_init = _EdgeWebDriver.__init__

        def _guarded_edge_init(self: Any, *args: Any, **kwargs: Any) -> Any:
            if not _is_offline_headless_edge_allowed():
                raise TestSafetyViolation(
                    "Blocked selenium.webdriver.Edge outside offline GUI harness"
                )
            return _real_edge_init(self, *args, **kwargs)

        setattr(_EdgeWebDriver, "__init__", _guarded_edge_init)
    except Exception:
        pass
    _install_winreg_guards()

    _GUARDS_INSTALLED = True

    if "src.config" in sys.modules:
        assert_safe_app_dir(sys.modules["src.config"].APP_DIR)


install_guards()
