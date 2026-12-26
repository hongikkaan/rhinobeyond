"""Shared project data, connection generations and Windows leases.

DB and tmp belong to the model directory. A fresh token owns connection metadata;
neither a port nor a model name is a storage namespace for user data.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack, asynccontextmanager
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import re
import sys

from data_transition import check_project
from metadata_io import publish_owned, read_snapshot as read_json
from process_identity import process_start_ticks


INVALID_ATTACHMENT_MESSAGE = 'Use a local drive, not a network share, for the model and its SQLite DB.'

SLOTS = "ABCDEFGHIJ"
STORAGE_PROTOCOL = 2
LEGACY_LOCKS = ("launcher.lock", "rhino.lock", "mcp.lock")
LOCK_WAIT_SECONDS = 10.0


@asynccontextmanager
async def serial_gate(lock: asyncio.Lock, timeout: float = LOCK_WAIT_SECONDS):
    """Bound only queued-call waiting; an executing owner's lock is untouched."""
    try:
        await asyncio.wait_for(lock.acquire(), timeout)
    except TimeoutError as exc:
        raise TimeoutError(f"Serialization lock wait exceeded {timeout:g} seconds. No operation was started.") from exc
    try:
        yield
    finally:
        lock.release()


def project_paths(model: str | Path, *, create: bool = False, recovery: bool = False) -> dict[str, str]:
    """Resolve storage; recovery may read an old locator but can never create it."""
    if recovery and create:
        raise ValueError("Execution recovery is read only; create cannot be enabled.")
    candidate = Path(model).expanduser()
    if recovery:
        if not candidate.is_absolute():
            raise ValueError("Execution recovery requires the original absolute model path.")
        if sys.platform == "win32" and (str(candidate).startswith("\\\\")
                or ctypes.windll.kernel32.GetDriveTypeW(str(candidate.anchor)) == 4):
            raise ValueError(INVALID_ATTACHMENT_MESSAGE)
        for part in (candidate, *candidate.parents):
            if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
                raise ValueError("Execution recovery paths must not contain filesystem links.")
    path = candidate.resolve(strict=not recovery)
    if (path.suffix.lower() != ".3dm" or (path.exists() and not path.is_file())
            or (not recovery and not path.is_file())):
        raise ValueError("Select an existing saved .3dm file.")
    if path.stem.endswith(('.', ' ')):
        raise ValueError('The model name before .3dm must not end with a dot or a space.')
    if ".rhinobeyond" in (part.lower() for part in path.parts):
        raise ValueError("The model must be outside .rhinobeyond.")
    if sys.platform == "win32":
        drive_type = ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor))
        if str(path).startswith("\\\\") or drive_type == 4:
            raise ValueError(INVALID_ATTACHMENT_MESSAGE)
    storage = path.parent / ".rhinobeyond"
    if not recovery:
        check_project(path, storage)
    for folder in (storage.parent, storage, storage / "tmp"):
        if folder.is_symlink() or (hasattr(folder, "is_junction") and folder.is_junction()):
            raise ValueError(".rhinobeyond storage must be a real local folder, not a directory link.")
        if folder.exists() and not folder.is_dir():
            raise ValueError(f"Expected a folder: {folder}")
    if create:
        # A fresh standalone Rhino receives this directory as TEMP before it starts.
        (storage / "tmp").mkdir(parents=True, exist_ok=True)
    return dict(model_path=str(path), project_dir=str(path.parent),
                workspace_dir=workspace_root(path), storage=str(storage),
                state_db=str(storage / "scene.sqlite3"), temp=str(storage / "tmp"))


def workspace_root(model: str | Path, *, max_levels: int = 5) -> str:
    """Return the nearest ancestor holding project context, else the model's folder."""
    start = Path(model).resolve(strict=False).parent
    current = start
    for depth in range(max_levels + 1):
        if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
            break
        has_context = (current / "PROJECT_CONTEXT").is_dir()
        has_data_and_kb = (current / "(data)").is_dir() and (current / "Knowledge-Base").is_dir()
        if has_context or has_data_and_kb:
            return str(current)
        if depth >= max_levels or current.parent == current:
            break
        current = current.parent
    return str(start)


def connection_paths(model: str | Path, slot: str, token: str, *, create: bool = False,
                     recovery: bool = False) -> dict[str, str]:
    """Return the one shared DB/tmp and metadata owned by a single generation."""
    if not isinstance(slot, str) or len(slot) != 1 or slot not in SLOTS:
        raise ValueError("Invalid RhinoBeyond slot.")
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("A connection needs a fresh 32-character lowercase UUID token.")
    locations = project_paths(model, create=create, recovery=recovery)
    storage = Path(locations["storage"])
    session = storage / ".sessions" / token
    calls = Path(locations["temp"]) / "python" / token
    for folder in (session.parent, session, calls.parent, calls):
        if folder.is_symlink() or (hasattr(folder, "is_junction") and folder.is_junction()):
            raise ValueError("Connection directories must not be directory links.")
        if folder.exists() and not folder.is_dir():
            raise ValueError(f"Expected a folder: {folder}")
    if create:
        session.parent.mkdir(parents=True, exist_ok=True)
        # A generation is never reused, even when its old lock handles are gone.
        session.mkdir(exist_ok=False)
    return dict(locations, session_dir=str(session), ready_path=str(session / "ready.json"),
                call_root=str(calls))


def write_json(path: str | Path, value: dict) -> None:
    """General metadata has no implicit retry or claim replay."""
    publish_owned(path, value)


class FileLease:
    """An OS-held handle. Stale files are harmless; never unlink a lock file."""
    def __init__(self, path: str | Path, *, shared: bool = False):
        if sys.platform != "win32":
            raise RuntimeError("This installation requires Windows.")
        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
            wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        self._kernel.CreateFileW.restype = wintypes.HANDLE
        self._kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel.CloseHandle.restype = wintypes.BOOL
        # Shared handles form a compatibility barrier against old exclusive clients.
        # They never truncate or write the legacy files, and do not permit deletion.
        handle = self._kernel.CreateFileW(str(path), 0xC0000000, 3 if shared else 0, None, 4, 0x80, None)
        if handle == ctypes.c_void_p(-1).value:
            raise OSError(ctypes.get_last_error(), f"Lease is in use or not writable: {path}")
        self.handle = handle

    def close(self):
        if self.handle is not None:
            self._kernel.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class ExclusiveFile(FileLease):
    """One owner for a connection role or a shared DB operation."""


class SharedStorageLease:
    """Allow protocol-2 connections together while excluding old root-lock owners."""
    def __init__(self, storage: str | Path):
        self._handles = ExitStack()
        try:
            for name in LEGACY_LOCKS:
                self._handles.enter_context(FileLease(Path(storage) / name, shared=True))
        except BaseException:
            self._handles.close()
            raise

    def close(self):
        self._handles.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def verify_process(binding: dict) -> None:
    if process_start_ticks(int(binding["pid"])) != str(binding["process_start_ticks"]):
        raise RuntimeError('The bound Rhino process ended or its PID was reused. Reconnect.')


def read_binding(path: str | Path, token: str) -> tuple[dict, dict]:
    path = Path(path).resolve(strict=True)
    binding = read_json(path)
    if binding.get("token") != token or binding.get("schema") != "rhinobeyond-project":
        raise RuntimeError('Connection binding changed. Close this Codex and restart the slot.')
    if binding.get('valid') is False:
        raise RuntimeError('Rhino document connection ended or changed. Exit Codex and reconnect with rhinobeyond.')
    slot = binding.get("label")
    if not isinstance(slot, str) or len(slot) != 1 or slot not in SLOTS or binding.get("port") != 5501 + SLOTS.index(slot):
        raise RuntimeError("Invalid slot/port binding.")
    if binding.get("storage_protocol") == STORAGE_PROTOCOL:
        paths = connection_paths(binding["model_path"], slot, token)
        if path != Path(paths["ready_path"]):
            raise RuntimeError("The connection generation and metadata path do not match.")
        for field in ("storage", "temp", "session_dir", "ready_path"):
            if not binding.get(field) or Path(binding[field]).resolve() != Path(paths[field]):
                raise RuntimeError(f"Invalid connection {field}.")
        if binding.get("valid") is not True:
            raise RuntimeError("The connection has not published a valid ready state.")
    else:
        # Reading a legacy locator remains useful for maintenance. New workers
        # explicitly reject it before opening the DB; it is not a shared session.
        paths = project_paths(binding["model_path"])
        if path != Path(paths["storage"]) / "ready.json":
            raise RuntimeError('Model and .rhinobeyond folder do not match. Restart the connection.')
    return binding, paths


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--create", action="store_true")
    parser.add_argument("--slot", choices=list(SLOTS))
    parser.add_argument("--token")
    args = parser.parse_args()
    try:
        if bool(args.slot) != bool(args.token):
            raise ValueError("--slot and --token must be supplied together.")
        locations = (connection_paths(args.model, args.slot, args.token, create=args.create)
                     if args.slot else project_paths(args.model, create=args.create))
        print(json.dumps(locations, ensure_ascii=True))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
