"""Inspect and restore generated asset pairs from the local distribution."""
from dataclasses import dataclass
from importlib.resources.abc import Traversable
import os
from pathlib import Path
import re
import shutil
from tempfile import mkdtemp

from .files import asset_file_lock, file_sha256

_FIELDS = (
    ("file", "sha256", "download_url"),
    ("contract_file", "contract_sha256", "contract_download_url"),
)


@dataclass(frozen=True)
class AssetFile:
    path: Path
    sha256: str
    source_url: str

    def status(self) -> str:
        if not self.path.is_file():
            return "missing"
        return "ok" if file_sha256(self.path) == self.sha256 else "hash-mismatch"


def _relative(name: str) -> Path:
    if not isinstance(name, str):
        raise ValueError("library path must be a string")
    relative = Path(name)
    if not relative.parts or relative.anchor or ".." in relative.parts:
        raise ValueError(f"invalid library path: {name}")
    return relative


def _local_member(root: Path, relative: Path) -> Path:
    candidate = root / relative
    if candidate.is_symlink() or not candidate.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"file path is outside the library or is a symbolic link: {relative}")
    return candidate


def asset_files(root: Path, asset: dict) -> tuple[AssetFile, ...]:
    """Read the expected destination paths, hashes and provenance from the manifest."""
    files = []
    for path_key, hash_key, url_key in _FIELDS:
        expected = asset.get(hash_key, "")
        if not isinstance(expected, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
            raise ValueError(f"invalid manifest {hash_key}")
        files.append(AssetFile(_local_member(root, _relative(asset[path_key])), expected.upper(), asset.get(url_key, "")))
    if files[0].path.resolve() == files[1].path.resolve():
        raise ValueError("model and sidecar must have distinct paths")
    return tuple(files)


def _stage(source: Traversable, pending: Path, target: AssetFile) -> None:
    if not source.is_file():
        raise FileNotFoundError(f"bundled file missing: {source}")
    with source.open("rb") as original, pending.open("wb") as staged:
        shutil.copyfileobj(original, staged)
    if file_sha256(pending) != target.sha256:
        raise ValueError(f"bundled SHA-256 mismatch: {source}")


def _swap_files(replacements: list[tuple[Path, Path, Path | None]]) -> None:
    # Publish only after both staged files and all necessary backups exist.
    changed = []
    try:
        for target, pending, backup in replacements:
            os.replace(pending, target)
            changed.append((target, backup))
    except (OSError, KeyboardInterrupt) as error:
        rollback_errors = []
        for target, backup in reversed(changed):
            try:
                if backup is None:
                    target.unlink()
                else:
                    os.replace(backup, target)
            except OSError as rollback_error:
                rollback_errors.append(f"{target} (backup: {backup}): {rollback_error}")
        if rollback_errors:
            raise _RollbackError(f"{error}; recovery needed: " + "; ".join(rollback_errors)) from error
        raise


class _RollbackError(OSError):
    """A backup must be kept for manual recovery."""


def restore_asset(root: Path, files: tuple[AssetFile, ...], bundle: Traversable,
                  source_asset: dict) -> bool:
    """Validate staged copies before replacing either member of the asset pair."""
    if isinstance(bundle, Path) and root.resolve() == bundle.resolve():
        raise ValueError("destination is the bundle itself")

    with asset_file_lock(root / ".fetch-assets.lock"):
        staging = []
        replacements = []
        preserve_backups = False
        try:
            for target, (path_key, hash_key, _) in zip(files, _FIELDS, strict=True):
                status = target.status()
                if status == "ok":
                    continue
                relative = _relative(source_asset[path_key])
                source = (_local_member(bundle, relative) if isinstance(bundle, Path)
                          else bundle.joinpath(*relative.parts))
                source_hash = source_asset.get(hash_key)
                if not isinstance(source_hash, str) or source_hash.upper() != target.sha256:
                    raise ValueError(f"manifest SHA-256 differs from the bundle: {source}")
                target.path.parent.mkdir(parents=True, exist_ok=True)
                work = Path(mkdtemp(prefix=".rhinobeyond-repair-", dir=target.path.parent))
                staging.append(work)
                pending = work / "pending"
                _stage(source, pending, target)
                backup = None
                if status == "hash-mismatch":
                    backup = work / "original"
                    shutil.copy2(target.path, backup)
                replacements.append((target.path, pending, backup))
            _swap_files(replacements)
            return bool(replacements)
        except _RollbackError:
            preserve_backups = True
            raise
        finally:
            if not preserve_backups:
                for work in staging:
                    shutil.rmtree(work)
