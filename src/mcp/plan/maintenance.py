"""Offline Plan maintenance boundary. Never discover, create or replace a project DB."""
from __future__ import annotations

from contextlib import closing, contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat

OLD = ".almond"
CURRENT = ".rhinobeyond"
FILE_ID = re.compile(r"(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})", re.I)
GUIDE = ("Stop all project writers. Use data_transition.py --source OLD --target NEW "
         "for offline review, then --stage into a separate review project. Never merge roots.")


def component(name: str) -> str:
    if (not isinstance(name, str) or not name or name != name.strip() or name.endswith(".")
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or Path(name).is_reserved()
            or name.casefold() in {OLD, CURRENT}):
        raise ValueError(f"Unsafe name: {name!r}. {GUIDE}")
    return name


def _info(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise ValueError(f"Linked or special path: {path}. {GUIDE}")
    return info


def _check_chain(path):
    for parent in reversed((path, *path.parents)):
        _info(parent)


def locations(db_path, project_root=None):
    db = Path(db_path).expanduser().absolute() if db_path is not None else None
    root = Path(project_root).absolute() if project_root is not None else db.parent.parent
    expected = root / CURRENT / "scene.sqlite3"
    if ((db is not None and db != expected) or ".." in root.parts or str(root).startswith("\\\\")
            or any(p.casefold() in {OLD, CURRENT} for p in root.parts)):
        raise ValueError(f"Expected only the current project DB at {expected}. {GUIDE}")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(root.anchor) != 3:
            raise ValueError(f"Use a fixed local drive. {GUIDE}")
    for name in root.parts[1:]:
        component(name)
    _check_chain(root)
    if _info(root / OLD):
        raise ValueError(f"Previous project storage at {root / OLD}. {GUIDE}")
    _check_chain(expected)
    if not expected.is_file() or not expected.stat().st_size:
        raise FileNotFoundError(f"Missing or empty DB: {expected}. {GUIDE}")
    if _info(expected.parent / "workspace-rename.json"):
        raise ValueError(f"Unresolved workspace rename. {GUIDE}")
    for suffix in ("-wal", "-shm", "-journal"):
        if _info(expected.with_name(expected.name + suffix)):
            raise ValueError(f"Unresolved SQLite sidecar at {expected}. {GUIDE}")
    return root, expected


@contextmanager
def _offline(storage):
    """Hold existing Windows writer leases exclusively without creating lock files."""
    with ExitStack() as stack:
        sessions = storage / ".sessions"
        locks = [storage / name for name in ("launcher.lock", "rhino.lock", "mcp.lock")]
        if _info(sessions):
            for entry in sessions.iterdir():
                _info(entry)
                if entry.name.endswith(".lock"):
                    locks.append(entry)
                elif entry.is_dir() and _info(entry / "artifact-write.json"):
                    raise ValueError(f"Pending artifact write: {entry}. {GUIDE}")
        for path in locks:
            info = _info(path)
            if not info:
                continue
            if os.name != "nt" or info.st_size or not path.is_file():
                raise ValueError(f"Unresolved lease: {path}. {GUIDE}")
            import ctypes
            from ctypes import wintypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
            kernel.CreateFileW.restype = wintypes.HANDLE
            handle = kernel.CreateFileW(str(path), 0x80000000, 0, None, 3, 0x80, None)
            if handle == ctypes.c_void_p(-1).value:
                raise OSError(ctypes.get_last_error(), f"Storage in use: {path}. {GUIDE}")
            stack.callback(kernel.CloseHandle, wintypes.HANDLE(handle))
        yield


def _tree(path):
    """Paths, identities and content, without following links."""
    info = _info(path)
    if not info:
        return {}
    if stat.S_ISREG(info.st_mode):
        with path.open("rb") as stream:
            return {path: (info.st_ino, hashlib.file_digest(stream, "sha256").digest())}
    result = {path: (info.st_ino, None)}
    for child in path.iterdir():
        component(child.name)
        result.update(_tree(child))
    return result


def _managed(raw):
    if not isinstance(raw, str):
        raise ValueError("Invalid artifact path")
    parts = raw.replace("\\", "/").split("/")
    if parts[:2] != [CURRENT, "produced"] or len(parts) < 3:
        raise ValueError(f"Unexpected managed directory: {raw}. {GUIDE}")
    for name in parts[2:]:
        component(name)
    return Path(*parts)


def _validate(conn, root):
    # Index each existing managed reference so a previously missing sibling
    # cannot mask a newly broken reference in the same JSON column.
    references = {}
    ids, names = set(), set()
    file_ids = {}
    for row in conn.execute("SELECT * FROM project_files"):
        name = component(row["file_name"]).casefold()
        if name in names:
            raise ValueError("Duplicate project file")
        names.add(name)
        fid = row["file_id"] if "file_id" in row.keys() else None
        if fid not in (None, ""):
            if not isinstance(fid, str) or not FILE_ID.fullmatch(fid) or not int(fid.replace("-", ""), 16) or fid.lower() in ids:
                raise ValueError(f"Invalid or duplicate file ID: {fid}")
            ids.add(fid.lower())
            file_ids[name] = fid.lower()

    if conn.execute("PRAGMA table_info(_project_file_locations)").fetchall():
        for name, model in conn.execute("SELECT file_name, model_path FROM _project_file_locations"):
            if name.casefold() not in names or Path(model) != root / name:
                raise ValueError(f"Model location does not match this project. {GUIDE}")

    plans, seen, directories = {}, set(), set()
    for row in conn.execute("SELECT plan_id, artifact_dir, parent_plan_json FROM generation_plans"):
        pid = component(row["plan_id"])
        parents = json.loads(row["parent_plan_json"])
        if pid.casefold() in seen or not isinstance(parents, list):
            raise ValueError(f"Invalid plan: {pid}")
        seen.add(pid.casefold())
        directory = _managed(row["artifact_dir"]) if row["artifact_dir"] else None
        if directory:
            if directory in directories or not (root / directory).is_dir():
                raise ValueError(f"Duplicate or missing plan source: {directory}")
            directories.add(directory)
            top = directory.parts[2]
            if FILE_ID.fullmatch(top) and (top.lower() not in ids or len(directory.parts) < 4):
                raise ValueError(f"Unknown owner: {top}")
        plans[pid] = directory, parents
    for pid, (_, parents) in plans.items():
        if any(component(p) not in plans or p == pid for p in parents) or len(set(parents)) != len(parents):
            raise ValueError(f"Invalid plan parent: {pid}")
        chain = set()
        while plans[pid][1]:
            if pid in chain:
                raise ValueError("Cyclic plan hierarchy")
            chain.add(pid)
            pid = plans[pid][1][0]

    positions, links, primary = set(), set(), {}
    for pid, name, pos in conn.execute("SELECT plan_id, file_name, position FROM generation_plan_files"):
        if (pid not in plans or name.casefold() not in names or not isinstance(pos, int)
                or pos < 0 or (pid, pos) in positions or (pid, name.casefold()) in links):
            raise ValueError(f"Invalid project file association: {pid}")
        positions.add((pid, pos))
        links.add((pid, name.casefold()))
        if pid not in primary or primary[pid][0] > pos:
            primary[pid] = pos, file_ids.get(name.casefold())
    for pid, (directory, _) in plans.items():
        if directory and FILE_ID.fullmatch(directory.parts[2]):
            while plans[pid][1]:
                pid = plans[pid][1][0]
            if pid in primary and primary[pid][1] != directory.parts[2].lower():
                raise ValueError("Plan path belongs to a different project file")

    versions = set()
    for row in conn.execute("SELECT * FROM plan_versions"):
        pid, n = row["plan_id"], row["version_no"]
        if pid not in plans or not isinstance(n, int) or n < 1 or (pid, n) in versions:
            raise ValueError(f"Invalid or duplicate version: {pid}/{n}")
        versions.add((pid, n))
        if row["artifact_dir"]:
            directory = _managed(row["artifact_dir"])
            match = re.fullmatch(r"(?:v|Version_)?([0-9]+)", directory.name, re.I)
            if (directory.parent != plans[pid][0] or not match or int(match[1]) != n
                    or directory in directories or not (root / directory).is_dir()):
                raise ValueError(f"Invalid version source: {directory}")
            directories.add(directory)
        for col in ("input_refs_json", "output_refs_json", "artifact_refs_json"):
            refs = json.loads(row[col])
            if not isinstance(refs, list):
                raise ValueError(f"Invalid {col}")
            for index, ref in enumerate(refs):
                if not isinstance(ref, str):
                    raise ValueError(f"Invalid {col} entry")
                text = ref.replace("\\", "/")
                if re.match(r"^(layout|named view):", text, re.I):
                    continue
                if OLD + "/" in text.casefold():
                    raise ValueError(GUIDE)
                marker = text.casefold().find(CURRENT + "/produced/")
                if marker >= 0:
                    prefix = re.sub(r"^(?:file|파일):\s*", "", text[:marker], flags=re.I)
                    if prefix not in ("", "./", "modeling/") and Path(prefix) != root:
                        raise ValueError(f"Foreign artifact reference. {GUIDE}")
                    target = root / _managed(text[marker:])
                    _check_chain(target)
                    info = _info(target)
                    if info:
                        references[pid, n, col, index] = info.st_ino if target.is_file() else None
    return references


class Moves:
    def __init__(self, root):
        self.produced = root / CURRENT / "produced"
        if _info(self.produced) and not self.produced.is_dir():
            raise ValueError(f"Invalid produced root: {self.produced}")
        self.expected = _tree(self.produced)
        self.undo = []
        self.backup_path = None

    def backup(self, db, path):
        with db.open("rb") as source, path.open("xb") as target:
            shutil.copyfileobj(source, target)
        self.backup_path = path
        return str(path)

    def preflight(self, pairs):
        destinations = set()
        sources = set()
        for src, dst in pairs:
            if (self.produced not in src.parents or self.produced not in dst.parents
                    or src not in self.expected or src in sources or src in dst.parents):
                raise ValueError(f"Invalid move: {src} -> {dst}")
            if dst in destinations or _info(dst):
                raise FileExistsError(dst)
            for parent in dst.parents:
                if parent in self.expected and not parent.is_dir():
                    raise ValueError(f"Blocked destination: {parent}")
            destinations.add(dst)
            sources.add(src)
        for dst in destinations:
            if destinations.intersection(dst.parents):
                raise ValueError(f"Overlapping targets: {dst}")

    def ensure_directory(self, path):
        _check_chain(path)
        for parent in reversed((path, *path.parents)):
            if not _info(parent):
                if self.produced not in parent.parents:
                    raise RuntimeError(f"Storage disappeared: {parent}")
                parent.mkdir()
                self.undo.append(("mkdir", parent, None))
                self.expected[parent] = (parent.stat().st_ino, None)

    def move(self, src, dst):
        _check_chain(src)
        _check_chain(dst)
        previous = {p: v for p, v in self.expected.items() if p.is_relative_to(src)}
        if not previous or previous != _tree(src) or _info(dst):
            raise RuntimeError(f"Concurrent change: {src} -> {dst}")
        self.ensure_directory(dst.parent)
        src.rename(dst)
        self.undo.append(("move", src, dst))
        self._remap(src, dst, previous)

    def _remap(self, src, dst, previous):
        for path, entry in previous.items():
            del self.expected[path]
            self.expected[dst / path.relative_to(src)] = entry

    def remove_empty(self, path):
        _check_chain(path)
        if _tree(path) == {path: self.expected[path]}:
            path.rmdir()
            self.undo.append(("rmdir", path, None))
            del self.expected[path]

    def rollback(self):
        errors = []
        blocked = set()
        for action, src, dst in reversed(self.undo):
            try:
                if blocked.intersection(src.parents):
                    raise RuntimeError("parent could not be restored")
                _check_chain(src)
                if action == "mkdir":
                    if _tree(src) != {src: self.expected[src]}:
                        raise RuntimeError("directory changed")
                    src.rmdir()
                elif action == "rmdir":
                    src.mkdir()
                else:
                    _check_chain(dst)
                    items = {p: v for p, v in self.expected.items() if p.is_relative_to(dst)}
                    if _info(src) or not items or items != _tree(dst):
                        raise RuntimeError("source reappeared or destination changed")
                    dst.rename(src)
                    self._remap(dst, src, items)
            except Exception as exc:
                if action == "rmdir":
                    blocked.add(src)
                errors.append(f"{action} {src} -> {dst}: {exc}")
        if errors:
            raise RuntimeError(f"Manual recovery required. Backup={self.backup_path}. " + " | ".join(errors))


@contextmanager
def maintenance(db, dry_run):
    root = db.parent.parent
    uri = db.as_uri() + ("?mode=ro&immutable=1" if dry_run else "?mode=rw")
    with _offline(db.parent), ExitStack() as stack:
        moves = Moves(root)
        locations(db, root)
        conn = stack.enter_context(closing(sqlite3.connect(uri, uri=True, timeout=0)))
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN" if dry_run else "BEGIN IMMEDIATE")
        try:
            before = _validate(conn, root)
            yield conn, moves
            if not dry_run:
                after = _validate(conn, root)
                if not before.items() <= after.items():
                    raise RuntimeError("Managed reference lost or redirected")
                if _tree(moves.produced) != moves.expected or _info(root / OLD):
                    raise RuntimeError("Project changed during maintenance")
                conn.commit()
        except BaseException:
            try:
                moves.rollback()
            finally:
                conn.rollback()
            raise
