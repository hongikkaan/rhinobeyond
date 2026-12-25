"""One detached agy invocation. Only the coordinator writes the project ledger."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


def publish(directory: Path, name: str, payload: dict) -> None:
    tmp = directory / (name + ".tmp")
    with tmp.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False)
    os.replace(tmp, directory / name)


def main() -> None:
    slug, proc, model, conversation, *command = sys.argv[1:]
    if not re.fullmatch(r"orch_[a-f0-9]{32}", proc):
        raise ValueError("Invalid run identifier")
    base = Path.cwd() / ".orchestrate"
    directory = base / "runs" / proc
    b = json.loads((base / "state.json").read_text(encoding="utf-8"))["buildings"][slug]
    raw = sys.stdin.buffer.read()
    sys.stdin.close()
    if (b.get("status") != "AGY_RUNNING" or b.get("proc_id") != proc
            or proc != "orch_" + b["run_id"] or b.get("result_source") != "project"
            or (b.get("agy_conversation_id") or "") != conversation
            or hashlib.sha256(raw).hexdigest() != b["prompt_digest"]):
        raise ValueError("Stale binding or changed prompt. Inspect the run before continuing.")

    info = dict(id=proc, run_id=b["run_id"], building=slug, runner_pid=os.getpid(),
                started_at=time.time(), conversation=conversation or None, model=model)
    # Never reuse a reservation, including after an interrupted launch.
    with (directory / "launch.json").open("x", encoding="utf-8") as stream:
        json.dump(info, stream, ensure_ascii=False)
    if conversation:
        command.extend(["--conversation", conversation])
    command.extend(["-p", raw.decode("utf-8"), "--model", model, "--dangerously-skip-permissions"])
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=sys.stderr, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError) as exc:
        print(f"agy launch failed: {exc}", file=sys.stderr)
        info.update(exit_code=-1, output="", launch_error=str(exc))
    else:
        info["worker_pid"] = child.pid
        try:
            publish(directory, "started.json", info)
        except OSError as exc:
            print(f"Could not record worker pid: {exc}", file=sys.stderr)
        stdout, _ = child.communicate()
        info.update(exit_code=child.returncode, output=stdout.decode("utf-8", errors="replace"))
    publish(directory, "result.json", dict(info, finished_at=time.time()))


if __name__ == "__main__":
    main()
