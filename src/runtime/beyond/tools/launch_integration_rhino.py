"""Launch a detached Rhino for acceptance and report the exact child identity."""
import argparse
import io
import json
import os
from pathlib import Path
import sys

BEYOND = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BEYOND), str(BEYOND.parent)]

from detached_process import current_process_in_job, launch_detached
from process_identity import process_identity_from_handle
from retained_records import session_environment


def _installed_rhino() -> Path:
    # Read the native Program Files directory, not the forwarded environment.
    import winreg

    access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion", 0, access) as key:
        root, _ = winreg.QueryValueEx(key, "ProgramFilesDir")
    filename = Path(root) / "Rhino 8/System/Rhino.exe"
    if not filename.is_file():
        raise FileNotFoundError("The installed Rhino 8 executable could not be found.")
    return filename.resolve(strict=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rhino", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    try:
        rhino = _installed_rhino()
        requested_rhino = args.rhino.resolve(strict=True)
        model = args.model.resolve(strict=True)
    except OSError as exc:
        parser.error(str(exc))
    if requested_rhino != rhino:
        parser.error("Use the installed Rhino 8 executable.")
    if model.suffix.lower() != ".3dm" or not model.is_file():
        parser.error("Select a saved Rhino .3dm document.")

    if current_process_in_job() and not os.environ.get("RHINOBEYOND_DESKTOP_STOP_EVENT"):
        from desktop_runtime import run_desktop
        raise SystemExit(run_desktop(
            ["-B", "-E", "-X", "utf8", str(Path(__file__).resolve()), "--rhino", str(rhino), "--model", str(model)],
            stdin=io.BytesIO(b""),
        ))
    process = launch_detached(
        [str(rhino), "/nosplash", str(model)],
        cwd=str(model.parent),
        env=session_environment(os.environ),
    )
    try:
        try:
            identity = process_identity_from_handle(process.pid, process.handle)
        except OSError as exc:
            raise RuntimeError(f"Started Rhino PID {process.pid}, but could not verify its creation time.") from exc
        print(json.dumps(identity), flush=True)
    finally:
        process.close()


if __name__ == "__main__":
    main()
