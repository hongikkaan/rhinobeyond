"""Publish registered 3DM revisions without overwriting concurrent saves."""
import os
from pathlib import Path
import shutil


PENDING_MANIFEST = "manifest.pending.json"
HELD_SOURCE = "held-source.3dm"
HELD_ROLLBACK = "held-rollback.3dm"


class PublicationUnconfirmed(RuntimeError):
    """Preserve revision evidence when a concurrent source edit prevents rollback."""


def _read_for_commit(source: Path):
    if os.name != "nt":
        return source.open("rb")

    # CPython's Windows handle shares reads only through the manifest commit.
    import _winapi
    import msvcrt
    file_share_read = 0x1
    handle = _winapi.CreateFile(str(source), _winapi.GENERIC_READ, file_share_read, 0,
                                _winapi.OPEN_EXISTING, 0, 0)
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        _winapi.CloseHandle(handle)
        raise
    return os.fdopen(descriptor, "rb")


def _move_to_empty(staged: Path, target: Path) -> None:
    """Install a complete file only if the destination name is still free."""
    if os.name == "nt":
        os.rename(staged, target)
        return

    # POSIX rename replaces its target. A hard link fails if an editor got there first.
    os.link(staged, target)
    staged.unlink()


def _swap_source(source: Path, expected: bytes, staged: Path, held: Path) -> None:
    # Claim the actual directory entry before comparing it. The revision owns held.
    try:
        source.rename(held)
    except OSError as claim_error:
        if held.exists():
            raise PublicationUnconfirmed(
                f"Source claim at {held} needs reconciliation with {source}") from claim_error
        raise
    try:
        if held.read_bytes() != expected:
            raise ValueError(f"The linked source changed during publication: {source}")
        _move_to_empty(staged, source)
    except Exception:
        try:
            _move_to_empty(held, source)
        except OSError as restore_error:
            raise PublicationUnconfirmed(
                f"Could not restore {held} to {source}; reconcile {held.parent}") from restore_error
        raise


def publish_revision(stage, final, manifest_path, manifest_bytes, *,
                     source=None, input_bytes=None, published_bytes=None):
    """Commit the model and manifest together, retaining evidence if rollback is unsafe."""
    final.parent.mkdir(exist_ok=True)
    stage.rename(final)
    try:
        if source is None:
            os.replace(final / PENDING_MANIFEST, manifest_path)
            return
        _publish_linked(final, manifest_path, manifest_bytes, source, input_bytes, published_bytes)
    except PublicationUnconfirmed:
        raise
    except Exception:
        # A displaced file can still receive writes through an editor's open handle.
        if not (final / HELD_SOURCE).exists() and not (final / HELD_ROLLBACK).exists():
            shutil.rmtree(final)
        raise


def _publish_linked(final, manifest_path, manifest_bytes, source, input_bytes, published_bytes):
    if manifest_path.read_bytes() != manifest_bytes:
        raise ValueError("The manifest changed during publication")
    changed = input_bytes != published_bytes
    held = final / HELD_SOURCE
    if changed:
        # Keep the linked file independent of the immutable published snapshot.
        staged = final / "pending-source.3dm"
        with staged.open("xb") as handle:
            handle.write(published_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            # Detect unsupported hard links before taking the linked name out of service.
            probe = final / "link-check"
            os.link(source, probe)
            probe.unlink()
        _swap_source(source, input_bytes, staged, held)

    try:
        current = _read_for_commit(source)
    except OSError as guard_error:
        if changed:
            raise PublicationUnconfirmed(
                f"Cannot verify linked file at {source}; reconcile {final}") from guard_error
        raise

    try:
        with current:
            if current.read() != published_bytes:
                if not changed:
                    raise ValueError(f"The linked source changed during publication: {source}")
                raise PublicationUnconfirmed(f"Concurrent edit preserved at {source}; reconcile {final}")
            if manifest_path.read_bytes() != manifest_bytes:
                raise PublicationUnconfirmed(f"Manifest changed during publication; reconcile {final}")
            os.replace(final / PENDING_MANIFEST, manifest_path)
            # POSIX readers cannot exclude editors. Detect saves completed during the commit.
            if os.name != "nt" and source.read_bytes() != published_bytes:
                raise PublicationUnconfirmed(f"Source changed at manifest commit: {source}; reconcile {final}")
    except PublicationUnconfirmed:
        raise
    except Exception as publish_error:
        rollback = final / HELD_ROLLBACK
        try:
            if manifest_path.read_bytes() != manifest_bytes:
                raise ValueError("The manifest changed before rollback")
            if changed:
                _swap_source(source, published_bytes, held, rollback)
                # A writer may have saved into the held file while the manifest was pending.
                with _read_for_commit(source) as restored:
                    if restored.read() != input_bytes or manifest_path.read_bytes() != manifest_bytes:
                        raise ValueError(f"Restored source or manifest differs at {source}")
        except Exception as restore_error:
            raise PublicationUnconfirmed(
                f"Source rollback could not be confirmed at {source}; reconcile {final}: {restore_error}"
            ) from restore_error
        if changed:
            raise OSError(
                f"{publish_error}. Restored {source}; displaced file retained at {rollback}") from publish_error
        raise
