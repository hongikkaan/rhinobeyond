"""Filesystem operations shared by asset preparation, publication and recovery."""
from contextlib import contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path


@contextmanager
def asset_file_lock(path: Path):
    # The OS releases the lock on process exit. The marker can be reused.
    with path.open("a+b") as handle:
        if handle.seek(0, 2) == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def bytes_sha256(data: bytes) -> str:
    return sha256(data).hexdigest().upper()


def file_sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest().upper()


def write_json(path: Path, value) -> None:
    """Persist the staged JSON before publishing its directory entry."""
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
