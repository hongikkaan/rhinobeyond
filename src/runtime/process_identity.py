"""Read and compare Windows process identities through owned handles."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import sys

FILETIME_TO_TICKS = 504911232000000000
_QUERY_LIMITED_INFORMATION = 0x1000
_ERROR_INVALID_PARAMETER = 87
_STILL_ACTIVE = 259
_MAX_PID = 0xFFFFFFFF
_MAX_TICKS = 0x7FFFFFFFFFFFFFFF


class _ProcessUnavailable(OSError):
    pass


class _ProcessMissing(_ProcessUnavailable):
    pass


@contextmanager
def _query_process(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        error = ctypes.get_last_error()
        if error == _ERROR_INVALID_PARAMETER:
            raise _ProcessMissing(error, "Process is unavailable.")
        raise _ProcessUnavailable(error, "Cannot open process.")
    try:
        yield handle
    finally:
        kernel.CloseHandle(handle)


def _is_active(handle):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.restype = wintypes.BOOL
    code = wintypes.DWORD()
    if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
        raise ctypes.WinError(ctypes.get_last_error())
    return code.value == _STILL_ACTIVE


def process_identity_from_handle(pid: int, handle) -> dict:
    """Read creation time even when a caller-owned child has already exited."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    times = [wintypes.FILETIME() for _ in range(4)]
    if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
        raise ctypes.WinError(ctypes.get_last_error())
    started = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    return {"pid": pid, "process_start_ticks": str(started + FILETIME_TO_TICKS)}


def process_identity(pid: int) -> dict:
    if sys.platform != "win32":
        raise RuntimeError("AlmondRhino requires Windows.")
    with _query_process(pid) as handle:
        return process_identity_from_handle(pid, handle)


def process_start_ticks(pid: int) -> str:
    """Require a live process when binding a document to its PID."""
    if sys.platform != "win32":
        raise RuntimeError("This installation requires Windows.")
    try:
        with _query_process(int(pid)) as handle:
            try:
                active = _is_active(handle)
            except OSError as error:
                raise RuntimeError(f"Process {pid} has exited.") from error
            if not active:
                raise RuntimeError(f"Process {pid} has exited.")
            return process_identity_from_handle(int(pid), handle)["process_start_ticks"]
    except _ProcessUnavailable as error:
        raise RuntimeError(f"Process {pid} is no longer available.") from error


def process_identity_alive(record: dict) -> bool | None:
    """False proves exit or PID reuse. Missing evidence stays unknown."""
    try:
        pid = record["pid"]
        expected = str(record["process_start_ticks"])
        if (type(pid) is not int or not 0 < pid <= _MAX_PID or not expected.isascii()
                or not expected.isdecimal() or not 0 < int(expected) <= _MAX_TICKS
                or str(int(expected)) != expected):
            return None
    except (KeyError, ValueError, TypeError):
        return None
    if sys.platform != "win32":
        return None

    try:
        with _query_process(pid) as handle:
            if not _is_active(handle):
                return False
            return process_identity_from_handle(pid, handle)["process_start_ticks"] == expected
    except _ProcessMissing:
        return False
    except OSError:
        return None
