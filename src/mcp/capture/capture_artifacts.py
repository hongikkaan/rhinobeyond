"""Store validated capture bytes in an owned artifact or connection folder."""

import hashlib
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from rhinobeyond.managed_paths import project_path, relative_path


def sanitize_capture_file_name(file_name: str) -> str:
    if not isinstance(file_name, str):
        raise ValueError("file_name must be a string.")
    cleaned = file_name.strip()
    if not cleaned:
        return ""
    if cleaned in {".", ".."} or any(c in cleaned for c in ("/", "\\", ":", "<", ">", '"', "|", "?", "*")) or any(ord(c) < 32 for c in cleaned):
        raise ValueError("file_name must be a clean filename without folders or invalid path characters.")
    if not cleaned.lower().endswith(".png"):
        cleaned = f"{cleaned}.png"
    stem = cleaned[:-4].strip()
    if not stem or stem in {".", ".."}:
        raise ValueError("file_name must have a nonempty filename stem.")
    return cleaned


def capture_directory(save_mode: str = "temp") -> tuple[Path, str]:
    """Choose the current connection's temp capture folder or active Plan artifact folder."""
    if save_mode not in {"temp", "save"}:
        raise ValueError("save_mode must be 'temp' or 'save'.")
    root = Path(os.environ["RHINOBEYOND_PROJECT_ROOT"]).resolve()
    if save_mode == "save":
        artifact = os.environ.get("RHINOBEYOND_ARTIFACT_DIR", "")
        if not artifact:
            raise ValueError("save_mode='save' requires an active Plan artifact folder.")
        return project_path((Path(artifact) / "captures").as_posix(), base=root), "plan"

    owned_env = os.environ.get("RHINOBEYOND_CAPTURE_ROOT", "")
    if owned_env:
        owned = Path(owned_env)
        if not owned.is_absolute():
            raise ValueError("No bound connection capture directory is available.")
        relative = owned.relative_to(root)
        parts = relative.parts
        if (len(parts) != 5 or parts[:3] != (".rhinobeyond", "tmp", "python")
                or not re.fullmatch(r"[0-9a-f]{32}", parts[3]) or parts[4] != "captures"):
            raise ValueError("Capture directory is outside this connection's managed scratch layout.")
        return project_path(relative.as_posix(), base=root), "temp"
    return project_path(".rhinobeyond/tmp/captures", base=root), "temp"


def write_png(path: Path, raw: bytes, *, replace: bool = False) -> None:
    """Commit complete PNG bytes in the destination directory without a partial final file."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".capture-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            os.replace(temporary, path)
        else:
            # Windows os.rename refuses to replace an existing destination.
            os.rename(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save_png(raw: bytes, kind: str, *, save_mode: str = "temp", file_name: str = "") -> dict:
    """Saving is best effort; callers can inspect or promote captures independently."""
    info = {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    try:
        blocker = os.environ.get("RHINOBEYOND_CAPTURE_SAVE_ERROR")
        if blocker:
            raise OSError("Capture file ownership could not be acquired: " + blocker)
        if kind not in {"viewport", "context", "inspection"}:
            raise ValueError("Unknown capture kind.")
        custom_name = sanitize_capture_file_name(file_name)
        directory, lifetime = capture_directory(save_mode)
        directory.mkdir(parents=True, exist_ok=True)
        # Revalidate after creation so a preexisting link never becomes a write target.
        root = Path(os.environ["RHINOBEYOND_PROJECT_ROOT"]).resolve()
        relative_directory = directory.relative_to(root)
        project_path(relative_directory.as_posix(), base=root)
        target_name = custom_name or f"{kind}-{uuid4().hex}.png"
        destination = project_path((relative_directory / target_name).as_posix(), base=root)
        write_png(destination, raw, replace=bool(custom_name))
        return {"status": "saved", "path": relative_path(str(destination), str(root)),
                "lifetime": lifetime, **info}
    except (OSError, ValueError, KeyError) as exc:
        return {"status": "error", "error_code": "capture_file_write_failed",
                "message": str(exc), **info}
