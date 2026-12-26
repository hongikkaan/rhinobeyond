"""Single-file connection snapshots. Only serialized worker records may retry replacement."""

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import time
import uuid


def read_snapshot(path: str | Path) -> dict:
    """Release the Windows handle before decoding the immutable bytes."""
    if sys.platform != "win32":
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.GetFileSizeEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_longlong)]
    kernel.GetFileSizeEx.restype = wintypes.BOOL
    kernel.ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                                ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    kernel.ReadFile.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    # READ access; share READ|WRITE|DELETE; OPEN_EXISTING. No path is created.
    handle = kernel.CreateFileW(str(path), 0x80000000, 7, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_last_error(), f"Cannot read connection metadata: {path}")
    try:
        size = ctypes.c_longlong()
        if not kernel.GetFileSizeEx(handle, ctypes.byref(size)):
            raise OSError(ctypes.get_last_error(), "Cannot size connection metadata.")
        if not 0 <= size.value <= 1024 * 1024:
            raise ValueError("Connection metadata exceeds the 1 MiB limit.")
        buffer = ctypes.create_string_buffer(size.value)
        count = wintypes.DWORD()
        if not kernel.ReadFile(handle, buffer, size.value, ctypes.byref(count), None):
            raise OSError(ctypes.get_last_error(), "Cannot read connection metadata.")
        if count.value != size.value:
            raise RuntimeError("Connection metadata was truncated.")
        raw = buffer.raw
    finally:
        kernel.CloseHandle(handle)
    value = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("Connection metadata must be an object.")
    return value


def _replace_record(temporary: Path, path: Path) -> None:
    # The worker holds the generation's mcp.lock and serial gate throughout.
    # A reader sharing DELETE can still briefly prevent Windows replacement.
    deadline = time.monotonic() + 0.2
    first = None
    while True:
        try:
            os.replace(temporary, path)
            return
        except OSError as exc:
            if sys.platform != "win32" or getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            if first is None:
                first = exc
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not temporary.is_file() or not path.is_file():
            raise first
        time.sleep(min(0.01, remaining))
        if time.monotonic() >= deadline:
            raise first


def publish_owned(path: str | Path, value: dict, *, retry_replace=False) -> None:
    """Stage once. Never recreate a lost stage or remove a competing writer's file."""
    path = Path(path)
    if retry_replace and (path.name not in {"operation.json", "artifact-write.json"}
                          or path.parent.name != value.get("token")):
        raise ValueError("Only the owning generation can retry operation metadata.")
    temporary = path.with_name(path.name + ".new-" + uuid.uuid4().hex)
    # The UUID stage can exceed MAX_PATH even when the retained receipt fits.
    # Keep the full nonce and the same directory for exclusive, atomic publication.
    if (sys.platform == "win32" and temporary.is_absolute() and len(temporary.drive) == 2
            and ".." not in temporary.parts and len(str(temporary).encode("utf-16-le")) >= 520):
        temporary = Path("\\\\?\\" + str(temporary))
    stream = temporary.open("x", encoding="utf-8", newline="\n")
    try:
        with stream:
            json.dump(value, stream, ensure_ascii=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if retry_replace:
            _replace_record(temporary, path)
        else:
            os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass  # Preserve the publishing error. Retirement recognizes owned stages.
        raise
