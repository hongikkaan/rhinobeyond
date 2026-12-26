"""Offline project transition. Diagnose by default, stage only with explicit paths.

The staged copy is for review. Activation, retirement of the old root and
session recovery require a separate offline handoff. Never open the original DB
for writing, infer a home directory, or move a model or linked library.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile

OLD = ".almond"
NEW = ".rhinobeyond"
DATABASE = "scene.sqlite3"
SIDECARS = ("-wal", "-shm", "-journal")


def _info(path: Path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Linked path requires manual review: {path}")
    return info


def check_project(model: Path, storage: Path) -> None:
    """Block initialization before project tmp, lease or SQLite creation."""
    if OLD in (part.casefold() for part in model.parts):
        raise ValueError("Choose a model outside the previous storage directory.")
    previous = model.parent / OLD
    if _info(previous):
        raise ValueError(f"Previous project storage exists at {previous}. "
                         "Review both locations offline before connecting.")
    if _info(storage):
        db = storage / DATABASE
        info = _info(db)
        if info and (not stat.S_ISREG(info.st_mode) or info.st_size == 0):
            raise ValueError(f"Invalid database path: {db}")
        if not info and (any(_info(storage / (DATABASE + suffix)) for suffix in SIDECARS)
                         or (_info(storage / "produced") and not _info(storage / "DB"))):
            raise ValueError("Project data without a database requires offline recovery.")


def _plain(path: Path) -> None:
    if not path.is_absolute() or ".." in path.parts or str(path).startswith("\\\\"):
        raise ValueError("Use explicit absolute local paths without traversal.")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3:
            raise ValueError("Use a fixed local drive.")
    for part in reversed((path, *path.parents)):
        _info(part)


def _fixed_lock(key: str) -> bool:
    return key in {"launcher.lock", "rhino.lock", "mcp.lock", ".sessions/store.lock",
                   ".sessions/artifacts.lock"} or bool(re.fullmatch(r"\.sessions/model-write-[a-f0-9]{16}\.lock", key))


def _inventory(root: Path) -> dict[str, str]:
    """Fixed empty lease files are checked separately and never deleted."""
    files = {}

    def visit(folder):
        for path in folder.iterdir():
            info = _info(path)
            key = path.relative_to(root).as_posix()
            if (_fixed_lock(key) and stat.S_ISREG(info.st_mode) and not info.st_size
                    and info.st_nlink == 1):
                files[key] = ""
                continue
            name = path.name.casefold()
            if (name.endswith((".lock", *SIDECARS)) or name in {
                    "workspace-rename.json", "artifact-write.json", "manifest.pending.json",
                    "ready.json", "operation.json", "native.json", "rhinocode.json", "db"}):
                raise ValueError(f"Unresolved storage evidence: {path}")
            if stat.S_ISDIR(info.st_mode):
                if name == ".sessions" and any(not _fixed_lock(item.relative_to(root).as_posix())
                                               for item in path.iterdir()):
                    raise ValueError("Resolve session records before staging.")
                files[key + "/"] = ""
                visit(path)
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                with path.open("rb") as stream:
                    files[key] = hashlib.file_digest(stream, "sha256").hexdigest()
            else:
                raise ValueError(f"Unsupported storage member: {path}")

    visit(root)
    if DATABASE not in files or (root / DATABASE).stat().st_size == 0:
        raise ValueError("Missing or empty project database.")
    return files


def _reference(value: str, root: Path) -> str:
    """Remap only local managed path components in the current plan revision."""
    match = re.match(r"^(\s*(?:(?:file|파일):\s*)?)(.*)$", value, re.I)
    if not match:
        raise ValueError("Invalid multiline reference")
    prefix, raw = match.groups()
    relative = raw.replace("\\", "/")
    if not relative.casefold().startswith(OLD + "/"):
        if OLD + "/" in relative.casefold() and not re.match(r"^(layout|named view):", raw, re.I):
            raise ValueError("Resolve non-relative storage references before staging.")
        return value
    parts = relative.split("/")
    if (len(parts) < 2 or parts[1].casefold() not in {"produced", "tmp"}
            or any(part in {".", ".."} or ":" in part or part.endswith((" ", ".")) for part in parts)):
        raise ValueError("Unsafe or unknown managed path")
    if not (root / Path(*parts[1:])).exists():
        raise ValueError("Missing current artifact")
    return prefix + NEW + raw[len(OLD):]


def _update_copy(root: Path) -> None:
    with closing(sqlite3.connect((root / DATABASE).as_uri() + "?mode=rw", uri=True, timeout=0)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' "
                      "AND lower(tbl_name) IN ('generation_plans','plan_versions')").fetchone():
            raise ValueError("Database triggers require manual review.")
        db.execute("BEGIN EXCLUSIVE")
        with db:
            plans = db.execute("SELECT plan_id, version_no, artifact_dir FROM generation_plans").fetchall()
            for plan, version, directory in plans:
                row = db.execute(
                    "SELECT artifact_dir, artifact_refs_json, input_refs_json, output_refs_json "
                    "FROM plan_versions WHERE plan_id=? AND version_no=?", (plan, version)
                ).fetchone()
                if row is None:
                    raise ValueError("Missing current plan version")
                refs = []
                for encoded in row[1:]:
                    items = json.loads(encoded)
                    if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
                        raise ValueError("Unsupported artifact reference format")
                    changed = [_reference(item, root) for item in items]
                    refs.append(encoded if changed == items else json.dumps(changed, ensure_ascii=False))
                db.execute("UPDATE generation_plans SET artifact_dir=? WHERE plan_id=?",
                           (_reference(directory, root), plan))
                db.execute("UPDATE plan_versions SET artifact_dir=?, artifact_refs_json=?, "
                           "input_refs_json=?, output_refs_json=? WHERE plan_id=? AND version_no=?",
                           (_reference(row[0], root), *refs, plan, version))
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute(
                    "PRAGMA foreign_key_check").fetchone():
                raise ValueError("Invalid project database or relationships")


def _exclusive(path: Path):
    """Read an existing file without creating a missing lock or allowing other handles."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_last_error(), f"Storage is in use or unavailable: {path}")
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        raise
    return os.fdopen(fd, "rb")


def transition(source: Path, target: Path, *, stage: bool = False) -> str:
    """Create only a detached review copy. Repeated runs never overwrite it."""
    for path in (source, target):
        _plain(path)
    if source.name != OLD or target.name != NEW or source in target.parents or target in source.parents:
        raise ValueError("Expected separate previous and new project storage directories.")
    if not _info(source):
        if _info(target):
            if _info(target.parent / OLD):
                raise ValueError("Conflicting storage directories at the target.")
            _inventory(target)
            return "current-only"
        return "absent"
    if _info(target) or _info(source.parent / NEW):
        raise ValueError("Conflicting storage directories. Review without merging.")
    if stage and (source.parent == target.parent or _info(target.parent / OLD)
                  or any(target.parent.iterdir())):
        raise ValueError("Use a separate empty review directory, outside the live project.")
    before = _inventory(source)
    if not stage:
        return "review-required"
    if os.name != "nt":
        raise ValueError("Staging requires Windows non-replacing directory rename.")
    with ExitStack() as held:
        for key in sorted(before):
            if _fixed_lock(key):
                held.enter_context(_exclusive(source / key))
        original = held.enter_context(_exclusive(source / DATABASE))
        work = Path(tempfile.mkdtemp(prefix=".review-", dir=target.parent))
        for key in before:
            dest = work / key
            if _fixed_lock(key):
                continue
            if key.endswith("/"):
                dest.mkdir()
            elif key == DATABASE:
                with dest.open("xb") as output:
                    shutil.copyfileobj(original, output)
            else:
                _plain(source / key)
                with (source / key).open("rb") as member, dest.open("xb") as output:
                    shutil.copyfileobj(member, output)
        if _inventory(work) != {k: v for k, v in before.items() if not _fixed_lock(k)}:
            raise ValueError("Source changed during staging.")
        _update_copy(work)
        after = _inventory(work)
        if (after.keys() != {key for key in before if not _fixed_lock(key)}
                or any(after[key] != before[key] for key in after if key != DATABASE)):
            raise ValueError("Staged artifacts changed during validation.")
    _plain(target)
    if (_inventory(source) != before or _info(target) or _info(source.parent / NEW)
            or set(target.parent.iterdir()) != {work}):
        raise ValueError("Storage changed during staging. Retain the review directory for inspection.")
    work.rename(target)
    return "staged-for-review"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--stage", action="store_true", help="Create a detached review copy only")
    args = parser.parse_args()
    try:
        print(transition(args.source, args.target, stage=args.stage))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
