"""Read-only guard for defaults. Never move linked sources or choose between copies."""
from pathlib import Path
import stat


def _present(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Review the linked data location before proceeding: {path}")
    return True


def check_default(root: Path, name: str, variable: str) -> None:
    """An explicit user path bypasses this guard, including an old physical root."""
    old = root.with_name("Almond")
    state = variable == "RHINO_MCP_STATE_DB"
    for directory in (old, root):
        if not _present(directory):
            continue
        if not directory.is_dir():
            raise ValueError(f"Expected a data directory: {directory}")
        member = directory / ("almond_state.sqlite3" if state else name)
        if _present(member) or (state and any(_present(member.with_name(member.name + suffix))
                                              for suffix in ("-wal", "-shm", "-journal"))):
            if not state and not member.is_dir():
                raise ValueError(f"Expected a library directory: {member}")
            if directory == old or state:
                raise ValueError(f"Existing data at {member}. Set {variable} explicitly to the verified "
                                 "location before starting. No files were moved.")
    if state:
        db = root / name
        if _present(db):
            if not db.is_file() or db.stat().st_size == 0:
                raise ValueError(f"Invalid state database: {db}")
        elif any(_present(root / (name + suffix)) for suffix in ("-wal", "-shm", "-journal")):
            raise ValueError(f"State database sidecars without a database: {db}")
