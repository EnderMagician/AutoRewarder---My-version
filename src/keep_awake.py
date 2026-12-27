"""Keep the PC from falling asleep by itself while a run is active."""

import sys

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001


def keep_awake(active: bool) -> None:
    """
    Switch the idle sleep of Windows off for the calling thread, or on again.

    A sleeping PC ends the Edge session, and the rest of the run fails. The
    screen may still turn off, and the user can still send the PC to sleep.
    Windows forgets the request when the thread ends. No-op on Linux.
    """
    if sys.platform != "win32":
        return
    import ctypes

    state = _ES_CONTINUOUS | (_ES_SYSTEM_REQUIRED if active else 0)
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(state))
    except Exception:
        pass
