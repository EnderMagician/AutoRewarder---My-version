"""Pytest session safety checks for AutoRewarder tests."""

import pytest

import tests


def pytest_sessionstart(session: pytest.Session) -> None:
    """Abort the pytest session immediately if APP_DIR is outside the temp folder."""
    try:
        tests.assert_safe_app_dir()
    except tests.TestSafetyViolation as exc:
        raise pytest.UsageError(str(exc)) from exc
