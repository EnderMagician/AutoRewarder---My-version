"""Helpers for formatting errors safely and detecting dead browser sessions."""

from __future__ import annotations

import re
from typing import Iterable, Optional

import urllib3.exceptions
from selenium.common.exceptions import (
    InvalidSessionIdException,
    NoSuchWindowException,
    TimeoutException,
    WebDriverException,
)

_DEAD_BROWSER_MARKERS = (
    "invalid session id",
    "session deleted",
    "session not created",
    "no such window",
    "target window already closed",
    "chrome not reachable",
    "edge not reachable",
    "disconnected",
    "not connected to devtools",
    "tab crashed",
    "page crash",
    "browser has closed",
    "failed to establish a new connection",
    "connection refused",
    "max retries exceeded",
    "winerror 10061",
    "winerror 10054",
    "cannot connect",
)

# Edge works but could not load the page, for example without internet.
_NETWORK_ERROR_MARKER = "net::err_"

_STACKTRACE_SPLIT_RE = re.compile(r"\bStacktrace:\s*", re.IGNORECASE)
_NO_SYMBOL_RE = re.compile(r"\(No symbol\)\s*\[[^\]]+\]", re.IGNORECASE)


def redact(text: str, secrets: Iterable[Optional[str]] = ()) -> str:
    """Replace any non-empty secret value in *text* with ``[redacted]``."""
    out = str(text or "")
    for secret in secrets:
        if not secret:
            continue
        cleaned = str(secret).strip()
        if cleaned:
            out = out.replace(cleaned, "[redacted]")
    # Also redact any Gemini ?key=... / &key=... query parameter defensively.
    out = re.sub(r"([?&]key=)[^&\s\"']+", r"\1[redacted]", out, flags=re.IGNORECASE)
    return out


def short_error(
    exc: BaseException,
    max_len: int = 160,
    secrets: Iterable[Optional[str]] = (),
) -> str:
    """Return a single-line, bounded error summary without stack traces or secrets."""
    raw = str(exc) if exc is not None else ""
    if not raw.strip():
        return exc.__class__.__name__ if exc is not None else "UnknownError"

    first = _STACKTRACE_SPLIT_RE.split(raw, maxsplit=1)[0]
    first = first.splitlines()[0] if first else ""
    first = _NO_SYMBOL_RE.sub("", first)
    first = re.sub(r"\s+", " ", first).strip()
    if re.fullmatch(r"Message:\s*", first, flags=re.IGNORECASE):
        first = ""
    if secrets or "key=" in first.lower():
        first = redact(first, secrets)
    if not first:
        return exc.__class__.__name__
    if len(first) > max_len:
        return first[: max_len - 1].rstrip() + "…"
    return first


def is_network_error(exc: BaseException) -> bool:
    """Return True when Edge itself works but could not reach the page."""
    return (
        isinstance(exc, WebDriverException)
        and _NETWORK_ERROR_MARKER in str(exc).lower()
    )


def is_browser_closed(exc: BaseException) -> bool:
    """
    Return True when *exc* is what a call gives after the user closed Edge.

    Needs the whole text: Edge says "disconnected" only on the second line.
    """
    text = str(exc).lower()
    return not is_network_error(exc) and any(
        marker in text
        for marker in ("target window already closed", "disconnected", "not reachable")
    )


def is_browser_dead(exc: BaseException) -> bool:
    """Return True when *exc* indicates the WebDriver session or window is gone."""
    # "net::ERR_INTERNET_DISCONNECTED" also contains "disconnected".
    if isinstance(exc, TimeoutException) or is_network_error(exc):
        return False
    if isinstance(
        exc,
        (
            InvalidSessionIdException,
            NoSuchWindowException,
            ConnectionError,
            urllib3.exceptions.HTTPError,
        ),
    ):
        return True
    if not isinstance(exc, WebDriverException):
        return False
    text = str(exc).lower()
    return any(marker in text for marker in _DEAD_BROWSER_MARKERS)
