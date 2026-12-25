#!/usr/bin/env python3
"""Shared agy controller for Hermes, Antigravity and Codex (Python 3.12+)."""

from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from uuid import uuid4
import sqlite3
import subprocess
import sys
import tempfile
import time
from typing import Any
import zlib


KST = timezone(timedelta(hours=9))
DEFAULT_MODEL = "Gemini Neon (High)"
DEFAULT_STEP_ROLLOVER_LIMIT = 400
DEFAULT_DB_BYTES_ROLLOVER_LIMIT = 14 * 1024 * 1024  # ~14 MiB trajectory DB fallback proxy

SAVE_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?SAVE(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
SHEETS_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?SHEETS(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
PDF_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?PDF(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
STATUS_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?STATUS(?:\*\*|`)?\s*:\s*([A-Z_]+)\s*$", re.MULTILINE)
CHECKPOINT_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*|`)?CHECKPOINT(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE
)
CLEANUP_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?CLEANUP(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
PLAN_STATUS_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*|`)?PLAN_STATUS(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE
)
SHEET_COUNT_RE = re.compile(r"(\d+)\s*(?:매|장|sheets?|pages?)", re.IGNORECASE)
ROUND_DIR_RE = re.compile(r"^\d{2,}$")


def _now_kst() -> datetime:
    return datetime.now(KST)


def _iso_now() -> str:
    return _now_kst().isoformat(timespec="seconds")


def _norm_slash(path_val: str | Path) -> str:
    s = str(path_val).strip().strip('"').strip("'")
    if s.startswith("file:///"):
        s = s[len("file:///") :]
    elif s.startswith("file://"):
        s = s[len("file://") :]
    if re.match(r"^/[A-Za-z]/", s):
        s = f"{s[1].upper()}:{s[2:]}"
    s = s.replace("\\", "/")
    if re.match(r"^[a-z]:/", s):
        s = s[0].upper() + s[1:]
    return s


def _default_agy_cli_home() -> Path:
    override = os.environ.get("AGY_CLI_HOME")
    if override:
        return Path(override)
    user_home = Path(os.environ.get("USERPROFILE") or Path.home())
    return user_home / ".gemini" / "antigravity-cli"


def _default_hermes_profile_home() -> Path:
    for env_key in ("HERMES_PROFILE_DIR", "HERMES_HOME"):
        val = os.environ.get(env_key)
        if val and Path(val).exists():
            p = Path(val)
            if (p / "logs" / "process-results").exists() or (p / "skills").exists():
                return p
    script_ancestors = Path(__file__).resolve().parents
    if len(script_ancestors) >= 4 and (script_ancestors[3] / "logs/process-results").is_dir():
        return script_ancestors[3]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        cand = Path(local_app) / "hermes" / "profiles" / "architect"
        if cand.exists():
            return cand
    return Path.home() / "AppData" / "Local" / "hermes" / "profiles" / "architect"


def _load_state(project_root: Path) -> tuple[Path, dict[str, Any]]:
    state_path = project_root / ".orchestrate" / "state.json"
    if not state_path.is_file():
        raise FileNotFoundError(f"Missing orchestration state file: {_norm_slash(state_path)}")
    data = json.loads(state_path.read_text(encoding="utf-8"))
    return state_path, data


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(serialized)
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


@contextmanager
def _writer_lock(root: Path):
    """Serialize read/check/replace across processes. Never hold this while waiting for agy."""
    with (root / ".orchestrate" / "coordinator.lock").open("a+b") as fh:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)
        yield  # Closing the descriptor releases the lock even on failure.


def _owner(state: dict) -> str | None:
    session = state.get("active_coordinator_session")
    return f"{session}@{state.get('coordinator_generation', 0)}" if session else None


def _change_owner(args: argparse.Namespace, path: Path, state: dict) -> int:
    current = _owner(state)
    if args.subcommand == "claim" and args.take_over != current:
        print("OWNER_CHANGED: inspect status before taking over an existing session.", file=sys.stderr)
        return 2
    if not re.fullmatch(r"(hermes|antigravity|codex):[\w.-]{1,160}", args.session):
        print("Use a unique hermes:<id>, antigravity:<id> or codex:<id>.", file=sys.stderr)
        return 2
    state["active_coordinator_session"] = args.session
    state["coordinator_generation"] = state.get("coordinator_generation", 0) + 1
    state["updated_at"] = _iso_now()
    change = dict(previous=current, owner=_owner(state), at=state["updated_at"], action=args.subcommand)
    state.setdefault("coordinator_history", []).append(change)
    _atomic_write_json(path, state)
    print(json.dumps(change, ensure_ascii=False))
    return 0


def _connect_ro_sqlite(db_path: Path) -> sqlite3.Connection:
    uri = db_path.resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def _resolve_scene_db(project_root: Path, state: dict[str, Any]) -> Path:
    raw = state.get("scene_db")
    if raw:
        p = Path(_norm_slash(raw))
        if p.is_file():
            return p
    return project_root / "modeling" / ".almond" / "scene.sqlite3"


def _query_scene_db_for_building(
    conn: sqlite3.Connection,
    *,
    plan_id: str | None,
    rhino_file: str | None,
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "db_available": True,
        "plan_exists": False,
        "title": None,
        "latest_version_no": None,
        "version_dir": None,
        "latest_status": None,
        "artifact_dir": None,
        "completed_summary": None,
        "output_refs": [],
        "updated_at": None,
        "file_id": None,
        "db_pending_candidates_do_not_start": [],
    }
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    file_basename = Path(_norm_slash(rhino_file)).name if rhino_file else None

    if file_basename and "project_files" in tables:
        frow = conn.execute(
            "SELECT file_id, file_name FROM project_files WHERE lower(file_name) = lower(?) LIMIT 1",
            (file_basename,),
        ).fetchone()
        if frow:
            info["file_id"] = frow["file_id"]

    if plan_id and "generation_plans" in tables:
        prow = conn.execute(
            "SELECT plan_id, title, version_no, artifact_dir, completed_summary, updated_at "
            "FROM generation_plans WHERE plan_id = ?",
            (plan_id,),
        ).fetchone()
        if prow:
            info["plan_exists"] = True
            info["title"] = prow["title"]
            info["latest_version_no"] = int(prow["version_no"])
            info["artifact_dir"] = prow["artifact_dir"] or ""
            info["completed_summary"] = prow["completed_summary"] or ""
            info["updated_at"] = prow["updated_at"]

            if "plan_versions" in tables:
                vrow = conn.execute(
                    "SELECT version_no, status, artifact_dir, output_refs_json, updated_at "
                    "FROM plan_versions WHERE plan_id = ? ORDER BY version_no DESC LIMIT 1",
                    (plan_id,),
                ).fetchone()
                if vrow:
                    info["latest_version_no"] = int(vrow["version_no"])
                    info["latest_status"] = vrow["status"]
                    info["version_dir"] = vrow["artifact_dir"] or ""
                    if vrow["artifact_dir"]:
                        info["artifact_dir"] = vrow["artifact_dir"]
                    info["updated_at"] = vrow["updated_at"]
                    try:
                        info["output_refs"] = json.loads(vrow["output_refs_json"] or "[]")
                    except json.JSONDecodeError:
                        info["output_refs"] = []

    if file_basename and {"generation_plan_files", "generation_plans", "plan_versions"}.issubset(tables):
        rows = conn.execute(
            """
            SELECT gp.plan_id, gp.title, gp.version_no, pv.status
            FROM generation_plan_files gpf
            JOIN generation_plans gp ON gp.plan_id = gpf.plan_id
            JOIN plan_versions pv ON pv.plan_id = gp.plan_id AND pv.version_no = gp.version_no
            WHERE lower(gpf.file_name) = lower(?) AND pv.status = 'pending'
            ORDER BY gp.updated_at DESC
            """,
            (file_basename,),
        ).fetchall()
        for r in rows:
            if r["plan_id"] != plan_id:
                info["db_pending_candidates_do_not_start"].append(
                    {
                        "plan_id": r["plan_id"],
                        "plan_label": f"{r['plan_id']}({r['title']})",
                        "state_term": "DB pending (미착수 후보 — 명시 지시 전 착수·예약 보고 금지)",
                    }
                )
    return info


def _plan_snapshot(conn: sqlite3.Connection, plan_id: str, rhino_file: str) -> dict[str, Any] | None:
    """Get the version the worker can actually update, including the preceding handoff."""
    rows = conn.execute(
        "SELECT p.title, p.version_no AS current_version, v.* FROM generation_plans p "
        "JOIN plan_versions v USING(plan_id) WHERE p.plan_id=? ORDER BY v.version_no DESC LIMIT 2",
        (plan_id,),
    ).fetchall()
    if not rows or rows[0]["current_version"] != rows[0]["version_no"] or rows[0]["status"] == "completed":
        return None
    targets = [r[0] for r in conn.execute(
        "SELECT file_name FROM generation_plan_files WHERE plan_id=? ORDER BY file_name", (plan_id,)
    )]
    if not rhino_file or Path(_norm_slash(rhino_file)).name.casefold() not in {t.casefold() for t in targets}:
        return None
    plan = {"rhino_file": _norm_slash(rhino_file), "targets": targets}
    for row, key in zip(rows, ("current", "previous")):
        item = {k: row[k] for k in (
            "plan_id", "title", "version_no", "status", "grounding", "goal", "feedback",
            "takeaways", "design_rationale", "artifact_dir",
        )}
        for field in ("input_refs", "output_refs"):
            try:
                refs = json.loads(row[field + "_json"] or "[]")
            except json.JSONDecodeError:
                return None
            if not isinstance(refs, list) or any(not isinstance(r, str) or not r.strip() for r in refs):
                return None
            item[field] = refs
        plan[key] = item
    return plan


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _read_object(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _read_result(root: Path, args: argparse.Namespace, slug: str, b: dict) -> dict:
    """Choose by recorded origin, never by whichever result file happens to exist."""
    proc = b.get("proc_id") if b.get("status") == "AGY_RUNNING" else b.get("last_proc_id")
    if not proc or not re.fullmatch(r"[\w-]+", proc):
        return {}
    run = b.get("run_id")
    source = b.get("result_source", "hermes")
    if source == "project":
        if not run or proc != f"orch_{run}" or not re.fullmatch(r"orch_[0-9a-f]{32}", proc):
            return {}
        directory = root / ".orchestrate" / "runs" / proc
        data = _read_object(directory / "result.json")
        if (data.get("id") != proc or data.get("run_id") != run or data.get("building") != slug
                or not isinstance(data.get("started_at"), (int, float))
                or not isinstance(data.get("finished_at"), (int, float))
                or not 0 < data["started_at"] <= data["finished_at"] or not isinstance(data.get("output"), str)):
            return {}
        if data.get("launch_error"):
            if data.get("exit_code") != -1:
                return {}
        elif not data.get("worker_pid") or not data.get("runner_pid"):
            return {}
        elif (started := _read_object(directory / "started.json")) and any(
                started.get(key) != data.get(key) for key in ("worker_pid", "runner_pid", "started_at", "run_id")):
            return {}
    elif source == "hermes":
        home = Path(_norm_slash(args.hermes_home)) if args.hermes_home else _default_hermes_profile_home()
        data = _read_object(home / "logs" / "process-results" / f"{proc}.json")
        command = str(data.get("command") or "")
        if data.get("id", proc) != proc or (run and "agy_prompt_" in command and f"agy_prompt_{run}.txt" not in command):
            return {}
    else:
        return {}
    if (type(data.get("exit_code")) is not int or not isinstance(data.get("output", ""), str)
            or (b.get("status") in {"PLAN_REVIEW", "CHECKPOINT_REVIEW"} and data["exit_code"] != 0)):
        return {}
    try:
        if float(data.get("started_at") or b.get("dispatched_epoch") or 0) + 1 < float(b.get("dispatched_epoch") or 0):
            return {}
    except (ValueError, TypeError):
        return {}
    return data


def cmd_wait(args: argparse.Namespace) -> int:
    root = Path(_norm_slash(args.project_root)).resolve()
    deadline = time.monotonic() + args.timeout
    while True:
        _, state = _load_state(root)
        b = state["buildings"].get(args.building, {})
        if b.get("status") != "AGY_RUNNING" or b.get("proc_id") != args.proc_id:
            print("STALE_BINDING: inspect status. Do not relaunch.", file=sys.stderr)
            return 2
        result = _read_result(root, args, args.building, b)
        remaining = deadline - time.monotonic()
        if result or remaining <= 0:
            print(json.dumps(dict(status="RESULT_READY" if result else "WAIT_TIMEOUT",
                                  building=args.building, proc_id=args.proc_id, run_id=b.get("run_id"),
                                  exit_code=result.get("exit_code")), ensure_ascii=False))
            return 0 if result else 3
        time.sleep(min(remaining, 0.5))


def _protected_plan(snapshot: dict[str, Any], next_draft: bool) -> str:
    # Only the current unsubmitted version's proposal fields may change in PLAN_ONLY.
    if next_draft:
        return _digest(snapshot)
    current = {k: v for k, v in snapshot["current"].items() if k not in ("grounding", "goal", "input_refs")}
    return _digest(snapshot | {"current": current})


def _proposal(snapshot: dict[str, Any] | None, b: dict[str, Any], output: str) -> dict[str, Any] | None:
    """Never open the next working version just to write or revise its proposal."""
    if not snapshot or not b.get("run_id"):
        return None
    if _protected_plan(snapshot, b["next_draft"]) != b.get("source_digest"):
        return None
    current = snapshot["current"]
    if current["plan_id"] != b["plan_id"] or current["version_no"] != b["version_no"]:
        return None
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    markers = [line for line in lines if line.startswith("PLAN_READY:")]
    if markers != [f"PLAN_READY: {b['run_id']}"]:
        return None
    drafts = [line.removeprefix("NEXT_PLAN:").strip() for line in lines if line.startswith("NEXT_PLAN:")]
    summary = "\n".join(line for line in lines if not line.startswith(("PLAN_READY:", "NEXT_PLAN:")))
    if not summary or bool(drafts) != b["next_draft"]:
        return None
    target = current
    if drafts:
        if len(drafts) != 1:
            return None
        try:
            draft = json.loads(drafts[0])
        except json.JSONDecodeError:
            return None
        if not isinstance(draft, dict) or not isinstance(draft.get("feedback"), str):
            return None
        target = {k: draft.get(k) for k in ("grounding", "goal", "input_refs")}
        target.update(plan_id=b["plan_id"], version_no=b["version_no"] + 1, previous_feedback=draft["feedback"])
    refs = target.get("input_refs")
    if (not isinstance(refs, list) or not refs or any(not isinstance(r, str) or not r.strip() for r in refs)
            or not all(isinstance(target.get(k), str) and target[k].strip() for k in ("grounding", "goal"))):
        return None
    return {"plan": target, "source": snapshot if drafts else snapshot.get("previous"), "worker_reply": summary}


def _review_digest(root: Path, b: dict[str, Any], snapshot: dict[str, Any], proposal: dict[str, Any]) -> str:
    # Track observable local changes without loading model bytes or following external URLs.
    stamps = []
    for ref in [*proposal["plan"]["input_refs"], *b["feedback_paths"], *b["ref_paths"], b["rhino_file"]]:
        if "://" in ref:
            continue
        path = Path(_norm_slash(ref.removeprefix("file:").strip()))
        try:
            if not path.is_absolute():
                path = root / "modeling" / path
            if path.is_dir():
                paths = sorted(p for p in path.iterdir() if p.is_file())
            else:
                paths = [path]
            for p in paths:
                stat = p.stat()
                stamps.append((str(p), stat.st_size, stat.st_mtime_ns))
        except (OSError, ValueError):
            stamps.append((ref, None))
    return _digest([snapshot, proposal, stamps, b["instruction_digest"]])


def _review(root: Path, snapshot: dict[str, Any] | None, b: dict[str, Any], output: str) -> dict[str, Any] | None:
    if not snapshot or b.get("status") != "PLAN_REVIEW":
        return None
    proposal = _proposal(snapshot, b, output)
    if proposal and _review_digest(root, b, snapshot, proposal) == b.get("review_digest"):
        return proposal
    return None


def _checkpoint_payload(
    snapshot: dict[str, Any] | None,
    b: dict[str, Any],
    output: str,
) -> dict[str, Any] | None:
    if not snapshot or not b.get("run_id"):
        return None
    m_status = STATUS_LINE_RE.search(output)
    m_save = SAVE_RE.search(output)
    if not m_status or m_status.group(1).strip() != "CHECKPOINT":
        return None
    save_val = m_save.group(1).strip() if m_save else ""
    if save_val.upper() != "OK":
        return None
    if SHEETS_RE.search(output) or PDF_RE.search(output):
        return None
    m_cp = CHECKPOINT_RE.search(output)
    cp_summary = m_cp.group(1).strip() if m_cp else ""
    body_lines = [
        line.strip()
        for line in output.splitlines()
        if line.strip() and not STATUS_LINE_RE.match(line) and not SAVE_RE.match(line)
    ]
    worker_reply = "\n".join(body_lines).strip()
    if not worker_reply:
        return None
    current = snapshot["current"]
    return {
        "plan_id": current["plan_id"],
        "version_no": current["version_no"],
        "db_status": current["status"],
        "save": "OK",
        "summary": cp_summary or body_lines[0],
        "worker_reply": worker_reply,
    }


def _checkpoint_digest(
    root: Path,
    b: dict[str, Any],
    snapshot: dict[str, Any],
    checkpoint: dict[str, Any],
) -> str:
    stamps = []
    for ref in [*(b.get("feedback_paths") or []), *(b.get("ref_paths") or []), b.get("rhino_file") or ""]:
        if not ref or "://" in ref:
            continue
        path = Path(_norm_slash(ref.removeprefix("file:").strip()))
        try:
            if not path.is_absolute():
                path = root / "modeling" / path
            paths = sorted(p for p in path.iterdir() if p.is_file()) if path.is_dir() else [path]
            for p in paths:
                stat = p.stat()
                stamps.append((str(p), stat.st_size, stat.st_mtime_ns))
        except (OSError, ValueError):
            stamps.append((ref, None))
    return _digest([snapshot, checkpoint, stamps, b.get("instruction_digest")])


def _checkpoint_review(
    root: Path,
    snapshot: dict[str, Any] | None,
    b: dict[str, Any],
    output: str,
) -> dict[str, Any] | None:
    if not snapshot or b.get("status") != "CHECKPOINT_REVIEW":
        return None
    cp = _checkpoint_payload(snapshot, b, output)
    if cp and _checkpoint_digest(root, b, snapshot, cp) == b.get("checkpoint_digest"):
        return cp
    return None


def _steer_queue_path(agy_home: Path, conversation_id: str) -> Path:
    safe_id = Path(conversation_id.strip()).name
    return agy_home / "steer" / f"{safe_id}.jsonl"


def _resolve_plan_dir(
    project_root: Path,
    *,
    file_id: str | None,
    plan_id: str | None,
    db_artifact_dir: str | None,
    last_pdf_path: str | None,
) -> Path | None:
    produced_root = project_root / "modeling" / ".almond" / "produced"
    candidates: list[Path] = []

    if db_artifact_dir:
        # plan_versions.artifact_dir already ends in /NN, including for nested plans.
        path = Path(_norm_slash(db_artifact_dir))
        if ROUND_DIR_RE.fullmatch(path.name):
            path = path.parent
        if path.is_absolute():
            candidates.append(path)
        else:
            candidates.extend(base / path for base in (
                project_root / "modeling", project_root, produced_root.parent, produced_root
            ))

    if last_pdf_path:
        pdf_p = Path(_norm_slash(last_pdf_path))
        if ROUND_DIR_RE.fullmatch(pdf_p.parent.name) and not db_artifact_dir:
            candidates.append(pdf_p.parent.parent)

    if file_id and plan_id:
        candidates.append(produced_root / file_id / plan_id)

    for c in candidates:
        if c.is_dir():
            return c

    if file_id and plan_id and (produced_root / file_id).is_dir():
        file_root = produced_root / file_id
        for depth1 in file_root.iterdir():
            if not depth1.is_dir():
                continue
            if depth1.name == plan_id:
                return depth1
            cand2 = depth1 / plan_id
            if cand2.is_dir():
                return cand2
            for depth2 in depth1.iterdir():
                if depth2.is_dir() and (depth2 / plan_id).is_dir():
                    return depth2 / plan_id

    return candidates[0] if candidates else None


def _scan_round_dirs(plan_dir: Path | None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "plan_dir": _norm_slash(plan_dir) if plan_dir else None,
        "latest_round": None,
        "latest_pdf_on_disk": None,
        "latest_pdf_mtime": None,
        "feedback_dirs": [],
        "feedback_files": [],
    }
    if not plan_dir or not plan_dir.is_dir():
        return out

    rounds = sorted([d for d in plan_dir.iterdir() if d.is_dir() and ROUND_DIR_RE.match(d.name)], key=lambda x: x.name)
    if not rounds:
        return out

    latest_r = rounds[-1]
    out["latest_round"] = latest_r.name

    pdfs: list[Path] = []
    for rdir in reversed(rounds):
        r_pdfs = sorted([p for p in rdir.glob("*.pdf") if p.is_file()], key=lambda p: p.stat().st_mtime, reverse=True)
        if r_pdfs and not pdfs:
            pdfs = r_pdfs
        for fb_name in ("Feedback", "feedback", "피드백"):
            fb_dir = rdir / fb_name
            if fb_dir.is_dir():
                files = sorted([f for f in fb_dir.iterdir() if f.is_file()], key=lambda f: f.name)
                if files:
                    norm_fb = _norm_slash(fb_dir)
                    if norm_fb not in out["feedback_dirs"]:
                        out["feedback_dirs"].append(norm_fb)
                    if rdir == latest_r or not out["feedback_files"]:
                        for f in files:
                            out["feedback_files"].append(
                                {
                                    "round": rdir.name,
                                    "name": f.name,
                                    "path": _norm_slash(f),
                                    "mtime": datetime.fromtimestamp(f.stat().st_mtime, KST).isoformat(timespec="seconds"),
                                }
                            )

    if pdfs:
        out["latest_pdf_on_disk"] = _norm_slash(pdfs[0])
        out["latest_pdf_mtime"] = datetime.fromtimestamp(pdfs[0].stat().st_mtime, KST).isoformat(timespec="seconds")
    return out


def _inspect_agy_session(
    agy_home: Path,
    conversation_id: str | None,
    *,
    step_rollover_limit: int = DEFAULT_STEP_ROLLOVER_LIMIT,
) -> dict[str, Any]:
    res: dict[str, Any] = {
        "conversation_id": conversation_id,
        "exists": False,
        "step_count": None,
        "db_bytes": 0,
        "wal_active_recently": False,
        "rollover_recommended": False,
        "pending_steers": 0,
    }
    if not conversation_id:
        return res

    qpath = _steer_queue_path(agy_home, conversation_id)
    if qpath.is_file():
        try:
            res["pending_steers"] = sum(1 for ln in qpath.read_text(encoding="utf-8").splitlines() if ln.strip())
        except OSError:
            pass

    db_file = agy_home / "conversations" / f"{conversation_id}.db"
    if not db_file.is_file():
        return res

    res["exists"] = True
    st = db_file.stat()
    res["db_bytes"] = st.st_size
    wal_file = agy_home / "conversations" / f"{conversation_id}.db-wal"
    now_ts = datetime.now().timestamp()
    if wal_file.is_file():
        wal_age = now_ts - wal_file.stat().st_mtime
        if wal_age <= 75.0 and wal_file.stat().st_size > 0:
            res["wal_active_recently"] = True

    try:
        with closing(_connect_ro_sqlite(db_file)) as conn:
            row = conn.execute("SELECT COUNT(*) FROM steps").fetchone()
            if row:
                res["step_count"] = int(row[0])
    except sqlite3.Error:
        pass

    res["rollover_recommended"] = (
        res["step_count"] >= step_rollover_limit if res["step_count"] is not None
        else res["db_bytes"] >= DEFAULT_DB_BYTES_ROLLOVER_LIMIT
    )
    return res


def _list_live_processes() -> dict[str, Any]:
    out: dict[str, Any] = {"rhino_pids": [], "agy_pids": [], "agy_cmdlines": []}
    if os.name == "nt":
        try:
            cp = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5.0,
            )
            for line in cp.stdout.splitlines():
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) >= 2:
                    pname = parts[0].lower()
                    pid = parts[1]
                    if pname == "rhino.exe":
                        out["rhino_pids"].append(pid)
                    elif pname == "agy.exe":
                        out["agy_pids"].append(pid)
        except Exception:
            pass

        if out["agy_pids"]:
            try:
                cp_cmd = subprocess.run(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-Command",
                        "Get-CimInstance Win32_Process -Filter \"name='agy.exe'\" | "
                        "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress",
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5.0,
                )
                raw_json = cp_cmd.stdout.strip()
                if raw_json:
                    parsed = json.loads(raw_json)
                    items = [parsed] if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
                    for it in items:
                        out["agy_cmdlines"].append(
                            {"pid": str(it.get("ProcessId", "")), "cmdline": str(it.get("CommandLine") or "")}
                        )
            except Exception:
                pass
    return out


def _find_matching_new_agy_session(
    agy_home: Path,
    *,
    since_epoch: float,
    needles: list[str],
) -> str | None:
    conv_dir = agy_home / "conversations"
    if not conv_dir.is_dir():
        return None
    candidates = sorted(
        [p for p in conv_dir.glob("*.db") if p.is_file() and p.stat().st_mtime >= (since_epoch - 15.0)],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    encoded_needles = [n.encode("utf-8") for n in needles if n]
    for db_path in candidates[:12]:
        try:
            with closing(_connect_ro_sqlite(db_path)) as conn:
                rows = conn.execute("SELECT step_payload FROM steps ORDER BY idx ASC LIMIT 8").fetchall()
                blob = b"\n".join(bytes(r[0]) for r in rows if r[0] is not None)
                if any(en in blob for en in encoded_needles):
                    return db_path.stem
        except sqlite3.Error:
            continue
    return None


def _inspect_pdf_physical(pdf_path: Path) -> dict[str, Any]:
    res: dict[str, Any] = {
        "exists": False,
        "size_bytes": 0,
        "sha256_16": None,
        "page_count": None,
        "paper_sizes": [],
        "all_a4": None,
    }
    if not pdf_path.is_file():
        return res

    raw = pdf_path.read_bytes()
    res["exists"] = True
    res["size_bytes"] = len(raw)
    res["sha256_16"] = hashlib.sha256(raw).hexdigest()[:16]

    corpora: list[bytes] = [raw]
    for m in re.finditer(rb"<<(.*?)>>\s*stream\r?\n", raw, re.DOTALL):
        dict_bytes = m.group(1)
        if b"/ObjStm" in dict_bytes and b"/FlateDecode" in dict_bytes:
            start = m.end()
            end = raw.find(b"endstream", start)
            if end != -1:
                stream_data = raw[start:end].strip(b"\r\n")
                try:
                    corpora.append(zlib.decompress(stream_data))
                except zlib.error:
                    pass

    direct_page_hits = 0
    mediaboxes: list[tuple[float, float]] = []
    page_re = re.compile(rb"/Type\s*/Page(?![sA-Za-z])")
    mb_re = re.compile(
        rb"/MediaBox\s*\[\s*([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s+([+-]?\d+(?:\.\d+)?)\s*\]"
    )

    for chunk in corpora:
        direct_page_hits += len(page_re.findall(chunk))
        for mb in mb_re.finditer(chunk):
            x0, y0, x1, y1 = (float(mb.group(i)) for i in range(1, 5))
            w = round(abs(x1 - x0), 1)
            h = round(abs(y1 - y0), 1)
            if w > 0 and h > 0:
                mediaboxes.append((min(w, h), max(w, h)))

    counts_in_pages = [
        int(m.group(1))
        for chunk in corpora
        for m in re.finditer(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)", chunk, re.DOTALL)
    ]
    if direct_page_hits > 0:
        res["page_count"] = direct_page_hits
    elif counts_in_pages:
        res["page_count"] = max(counts_in_pages)

    if mediaboxes:
        labels: list[str] = []
        a4_flags: list[bool] = []
        for short_pt, long_pt in mediaboxes:
            is_a4 = abs(short_pt - 595.3) <= 6.0 and abs(long_pt - 841.9) <= 6.0
            is_a3 = abs(short_pt - 841.9) <= 6.0 and abs(long_pt - 1190.6) <= 6.0
            lbl = "A4" if is_a4 else ("A3" if is_a3 else f"{short_pt}x{long_pt}pt")
            if lbl not in labels:
                labels.append(lbl)
            a4_flags.append(is_a4)
        res["paper_sizes"] = labels
        res["all_a4"] = all(a4_flags)

    return res


def _build_thin_prompt(
    *,
    action: str,
    building: str,
    rhino_file: str,
    plan_id: str,
    plan_title: str,
    version_no: int | None,
    db_status: str | None,
    instruction: str,
    feedback_paths: list[str],
    ref_paths: list[str],
    rollover_note: str | None,
    run_id: str,
    review_note: str,
    reviewed_run: str | None,
    next_draft: bool,
    proposal: dict[str, Any] | None,
    checkpoint: dict[str, Any] | None = None,
) -> str:
    plan_label = f"{plan_id}({plan_title})" if plan_title else plan_id

    if action == "complete":
        lines = [
            "DISPATCH_MODE: thin",
            "ACTION: PLAN_COMPLETE_ONLY",
            f"RUN: {run_id}",
            f"- 대상 건물/모델: `{building}` · `{rhino_file}`",
            f"- 완료 대상 플랜: `{plan_label}` (현재 version_no={version_no or '?'}, status={db_status or '?'})",
            "- 작업 시작 전 `rhinobeyond` 스킬(`SKILL.md` 4절 완료 게이트)을 확인하고 정확한 공개 도구명(`plan_03-set_working`, `script_04-save_document`, `connect_05-close_session`)만 사용하라.",
            "- 완료 처리만 수행하라: `plan_03-set_working(mode=\"complete\")` 1차 호출로 `cleanup_pending`/`cleanup_audit` 대상을 확인한 뒤, 해당 플랜 전용 Layout·Detail·NamedView·ClippingPlane·임시 검토 지오메트리를 정리하고 `script_04-save_document`로 저장한 다음, 2차 `cleanup_confirmed=true` + `completed_summary` + `cleanup_note`로 완료 확정하라.",
            "- 완료 회고 인터뷰, 후속 플랜 재작성, 범위 밖 추가 설계 변경, 백그라운드 워처(`wait_for_reply`) 등록을 하지 마라. 완료 확정 직후 응답 전에 반드시 `connect_05-close_session` tool로 해당 Rhino 창을 닫는다.",
        ]
        if instruction.strip():
            lines.extend(["", "[사용자 추가 지시 원문]", instruction])
        lines.extend(
            [
                "",
                "[최종 응답 최상단 고정 형식]",
                "SAVE: OK | ERR(<사유>)",
                "CLEANUP: <정리한 Layout/NamedView/ClippingPlane/객체 수 요약>",
                "PLAN_STATUS: completed | ERR(<사유>)",
            ]
        )
        return "\n".join(lines) + "\n"

    phase = {"plan": "PLAN_ONLY", "execute": "EXECUTE", "chores": "CHORES_ONLY"}[action]
    lines = [
        "DISPATCH_MODE: thin",
        f"ACTION: {phase}",
        f"RUN: {run_id}",
        f"대상 건물 {building} · 활성 모델 {rhino_file}",
    ]
    if plan_id:
        lines.extend([
            f"대상 Plan {plan_label} (DB V{version_no}, {db_status})",
            "rhinobeyond/SKILL.md에서 이번 단계에 해당하는 지침을 읽는다. "
            "plan_05-get tool로 대상·회차·선행 근거와 피드백을 직접 확인한다. 워처를 등록하지 않는다.",
        ])
    else:
        lines.append("활성 Plan이 없는 독립 정리다. rhinobeyond/SKILL.md를 읽고 지정 모델만 다룬다. "
                     "Plan을 만들거나 다른 회차에 연결하지 않는다. 워처를 등록하지 않는다.")
    if action == "plan":
        lines.extend([
            "이번 파견은 구상만 한다. 원문에 실행이나 단순 정리가 있어도 이번에는 구분해 계획에만 담는다.",
            "rhinobeyond/references/defining-goal.md를 읽고 원본과 현황을 조사·실측한다. "
            "plan_03-set_working tool의 모든 모드, 모델·시트·참조 변경, 저장·출력은 금지하되, "
            "조사를 위해 Rhino 창을 열거나 연결했다면 응답 직전 connect_05-close_session tool로 해당 Rhino 창을 닫는다.",
        ])
        if next_draft:
            lines.extend([
                "이미 제출한 회차를 수정하거나 다음 회차를 열지 않는다. 다음 회차 구상은 응답에만 작성한다.",
                "대상과 제출본을 재조회하고 아래 형식으로 실제 내용을 담아 한 줄 JSON으로 반환한다. "
                "feedback은 직전 제출에 대한 사용자 지적만 기록한다. 기존 지적을 보존하고 없으면 빈 문자열을 쓴다.",
                'NEXT_PLAN: {"grounding":"현황과 근거","goal":"작업 범위 및 완료 기준","input_refs":["근거 경로"],"feedback":""}',
            ])
        else:
            lines.append("지정한 현 회차에서만 plan_12-update tool로 grounding·goal·input_refs를 작성 또는 보완하고 "
                         "plan_05-get tool로 다시 읽는다. 사용자 Feedback과 기존 결과는 보존한다.")
    elif action == "execute":
        if checkpoint:
            lines.append(
                f"총괄이 직전 체크포인트 {reviewed_run}을 검토하고 작업 계속 진행을 지시했다. "
                "원문·근거·회차가 달라졌으면 변경 전에 총괄에 돌려보낸다."
            )
            if next_draft:
                lines.append(
                    "직전 체크포인트가 새 회차 개설 전이었으므로 이제 plan_03-set_working tool의 next_version으로 새 회차를 한 번만 열고 이어간다."
                )
                if checkpoint.get("approved_plan"):
                    lines.append(json.dumps(checkpoint["approved_plan"], ensure_ascii=False))
            else:
                lines.append("이미 진행 중인 현 회차를 plan_03-set_working tool의 start로 바인딩해 이어간다. 새 회차를 열지 않는다.")
        else:
            lines.append(f"총괄이 검토한 구상 {reviewed_run}을 별도로 실행한다. "
                         "원문·근거·회차가 달라졌으면 변경 전에 총괄에 돌려보낸다.")
            if next_draft:
                lines.extend([
                    "이제 plan_03-set_working tool의 next_version으로 직전 제출의 사용자 feedback을 보존·반영하고 "
                    "새 회차를 한 번만 연다. plan_12-update tool로 검토한 구상을 기록하고 plan_05-get tool로 대조한다.",
                    json.dumps(proposal["plan"], ensure_ascii=False),
                ])
            else:
                lines.append("검토한 현 회차를 start로 바인딩한다. 다음 회차를 열지 않는다.")
    else:
        lines.append("대상과 해법이 확정된 독립 정리만 수행한다. 설계 선택이 필요하면 어떤 변경도 하기 전에 "
                     "STATUS: NEEDS_PLAN 과 이유를 총괄에 반환한다.")
    if rollover_note and plan_id:
        lines.append(f"세션 교체 후 인계 · {rollover_note}")
    lines.extend(["", "[익환 지시 원문 · 적용 범위는 이번 ACTION에 한정]", instruction])
    if review_note:
        lines.extend(["", "[총괄의 검토 의견과 이번 지시 · 사용자 Feedback에 기록하지 않음]", review_note])
    if proposal:
        lines.extend(["[검토 대상인 직전 구상 요약 · 총괄 지시와 구별]", proposal["worker_reply"]])
    if checkpoint:
        lines.extend(["[검토 완료된 직전 체크포인트 요약 · 총괄 지시와 구별]", checkpoint["worker_reply"]])
    if proposal and action == "plan" and next_draft:
        lines.extend(["[직전 구상 초안 · 같은 회차 보완]", json.dumps(proposal["plan"], ensure_ascii=False)])
    if feedback_paths:
        lines.extend(["[피드백 원본 · 파일명과 표시 위치도 직접 판독]", *feedback_paths])
    if ref_paths:
        lines.extend(["[추가 참조 경로]", *ref_paths])
    lines.extend(["", "손글씨·화살표를 크롭 포함 2회 시도해도 판독하지 못하거나 사용자 조치가 필요하면 "
                  "STATUS: BLOCKED_USER 와 위치·이유를 반환한다."])
    if action == "plan":
        lines.extend([
            "확인한 출처와 관찰, 제안과 반론, 검증할 장면·도면, 미결 선택을 총괄에게 돌려주고 종료한다. "
            "같은 대화에서도 별도 EXECUTE 파견 전에는 실행하지 않는다.",
            f"구상을 작성·재확인했다면 마지막에 아래 한 줄을 그대로 쓴다. 차단 시에는 쓰지 않는다.\nPLAN_READY: {run_id}",
        ])
    else:
        lines.append(
            "실행·실측 검증 후 script_04-save_document tool로 저장하고, 응답 직전 반드시 connect_05-close_session tool로 "
            "해당 Rhino 창을 닫는다(다중 건물 병렬 실행 메모리 보호)."
        )
        if action == "execute":
            lines.extend([
                "한 번의 실행 턴에 최종 PDF까지 무리하게 모두 끝낼 필요 없다. 무가구 평면 골격·2.5D 구획 스터디를 마친 시점, "
                "대안 선택이나 타 건물 정합 불일치를 발견한 시점, 또는 본 모델링·도면 작도 전 중간 확인이 유리한 시점에는 "
                "저장 및 Rhino 창 종료 후 SHEETS:/PDF: 줄 없이 아래 형식으로 중간 체크포인트를 반환하라(총괄이 검토 후 같은 대화 세션으로 계속 진행을 지시한다):",
                "SAVE: OK",
                "STATUS: CHECKPOINT",
                "CHECKPOINT: <이번 단계에서 수행한 모델링/스터디 요약, 검토할 work/ 경로, 다음 단계 계획>",
            ])
        if action == "chores":
            lines.append(f"PDF 제출 지시가 없으면 수정과 검증 결과, SAVE: OK 및 CHORES_DONE: {run_id} 를 "
                         "각각 별도 줄에 쓰고 종료한다. 이전 제출을 재사용하지 않는다.")
        lines.extend([
            "최종 PDF 제출 시 이번 회차에 새로 출력한다. 기본 A4, 사용자 지정 시에만 A3를 쓴다. "
            "rhinobeyond의 검수·제출 절차와 references/defining-goal.md의 기록 기준을 따른다. "
            "Feedback/에는 사본을 두지 않는다. 최종 제출 보고 첫 세 줄은 다음과 같다.",
            "SAVE: OK | ERR(<사유>)",
            "SHEETS: <N>매 · <PlanSection|ClippingView|Mixed> · A4 · <대상 플랜 시트만 포함 여부>",
            "PDF: <검증 완료된 제출 PDF 절대경로>",
        ])
    return "\n".join(lines) + "\n"


def cmd_status(args: argparse.Namespace) -> int:
    project_root = Path(_norm_slash(args.project_root)).resolve()
    state_path, state = _load_state(project_root)
    scene_db = _resolve_scene_db(project_root, state)
    agy_home = Path(_norm_slash(args.agy_home)) if args.agy_home else _default_agy_cli_home()
    live_procs = _list_live_processes()
    buildings_cfg: dict[str, Any] = state.get("buildings") or {}
    target_slugs = [args.building] if args.building else list(buildings_cfg.keys())

    db_conn: sqlite3.Connection | None = None
    if scene_db.is_file():
        db_conn = _connect_ro_sqlite(scene_db)

    report_buildings: dict[str, Any] = {}
    try:
        for slug in target_slugs:
            if slug not in buildings_cfg:
                print(f"Error: unknown building slug {slug!r}; available: {list(buildings_cfg.keys())}", file=sys.stderr)
                return 2
            b = buildings_cfg[slug]
            plan_id = b.get("plan_id")
            rhino_file = b.get("rhino_file")
            db_info = (
                _query_scene_db_for_building(db_conn, plan_id=plan_id, rhino_file=rhino_file)
                if db_conn is not None
                else {"db_available": False}
            )
            file_id = b.get("file_id") or db_info.get("file_id")
            plan_dir = _resolve_plan_dir(
                project_root,
                file_id=file_id,
                plan_id=plan_id,
                db_artifact_dir=db_info.get("artifact_dir"),
                last_pdf_path=b.get("last_pdf_path"),
            )
            disk_info = _scan_round_dirs(plan_dir)
            agy_info = _inspect_agy_session(
                agy_home,
                b.get("agy_conversation_id"),
                step_rollover_limit=args.step_rollover_limit,
            )

            proc_id = b.get("proc_id")
            result = (_read_result(project_root, args, slug, b)
                      if b.get("status") in {"AGY_RUNNING", "PLAN_REVIEW", "CHECKPOINT_REVIEW"} else {})
            proc_result_exists = bool(proc_id and result)

            state_pdf = _norm_slash(b["last_pdf_path"]) if b.get("last_pdf_path") else None
            disk_pdf = disk_info.get("latest_pdf_on_disk")
            warnings: list[str] = []
            if state_pdf and not Path(state_pdf).is_file():
                warnings.append(f"state.last_pdf_path missing on disk: {state_pdf}")
            if disk_pdf and state_pdf and disk_pdf.lower() != state_pdf.lower():
                warnings.append(f"newer PDF found on disk ({Path(disk_pdf).name}) != state.last_pdf_path ({Path(state_pdf).name})")
            if b.get("status") == "AGY_RUNNING" and proc_result_exists:
                warnings.append(f"proc_id {proc_id} already has completed result JSON; run 'verify' now")
            receipt = {}
            if b.get("result_source") == "project" and proc_id and re.fullmatch(r"orch_[a-f0-9]{32}", proc_id):
                directory = project_root / ".orchestrate" / "runs" / proc_id
                receipt = _read_object(directory / "started.json")
                if not result and (not receipt or (directory / "result.json").exists()):
                    warnings.append("RUN_UNCONFIRMED: check launcher and result files. Keep binding, do not redispatch.")

            title = db_info.get("title") or b.get("plan_title") or ""
            report_buildings[slug] = {
                "plan_label": f"{plan_id}({title})" if plan_id else None,
                "plan_id": plan_id,
                "plan_title": title,
                "rhino_file": _norm_slash(rhino_file) if rhino_file else None,
                "orchestrate_status": b.get("status"),
                "expected_action": b.get("expected_action"),
                "db_version_no": db_info.get("latest_version_no") or b.get("version_no"),
                "db_status": db_info.get("latest_status"),
                "proc_id": proc_id,
                "run_id": b.get("run_id"),
                "result_source": b.get("result_source", "hermes"),
                "process": receipt,
                "proc_completed_file_ready": proc_result_exists,
                "agy_session": agy_info,
                "last_pdf_path": state_pdf,
                "latest_pdf_on_disk": disk_pdf,
                "latest_round_dir": disk_info.get("latest_round"),
                "latest_feedback_files": disk_info.get("feedback_files", [])[:6],
                "db_pending_candidates_do_not_start": db_info.get("db_pending_candidates_do_not_start", []),
                "warnings": warnings,
            }
            if b.get("status") == "PLAN_REVIEW":
                snapshot = _plan_snapshot(db_conn, plan_id, rhino_file) if db_conn else None
                proposal = _review(project_root, snapshot, b, result.get("output", ""))
                if proposal:
                    report_buildings[slug]["review_run"] = b["run_id"]
                    if args.building:
                        report_buildings[slug]["proposal"] = proposal
                else:
                    warnings.append("PLAN_REVIEW_STALE")
            elif b.get("status") == "CHECKPOINT_REVIEW":
                snapshot = _plan_snapshot(db_conn, plan_id, rhino_file) if db_conn else None
                cp = _checkpoint_review(project_root, snapshot, b, result.get("output", ""))
                if cp:
                    report_buildings[slug]["review_run"] = b["run_id"]
                    if args.building:
                        report_buildings[slug]["checkpoint"] = cp
                else:
                    warnings.append("CHECKPOINT_REVIEW_STALE")
    finally:
        if db_conn is not None:
            db_conn.close()

    payload = {
        "timestamp": _iso_now(),
        "project_slug": state.get("project_slug"),
        "owner": _owner(state),
        "project_root": _norm_slash(project_root),
        "state_file": _norm_slash(state_path),
        "live_processes": {
            "rhino_gui_count": len(live_procs["rhino_pids"]),
            "rhino_pids": live_procs["rhino_pids"],
            "agy_cli_count": len(live_procs["agy_pids"]),
            "agy_pids": live_procs["agy_pids"],
        },
        "buildings": report_buildings,
    }

    if args.format == "table":
        print(
            f"[{payload['timestamp']}] project={payload['project_slug']} owner={payload['owner']} "
            f"RhinoGUI={len(live_procs['rhino_pids'])} agyCLI={len(live_procs['agy_pids'])}"
        )
        for slug, info in report_buildings.items():
            agy_s = info["agy_session"]
            agy_tag = (
                f"{(agy_s['conversation_id'] or '')[:8]}({agy_s['step_count']}st"
                f"{',ROLLOVER' if agy_s['rollover_recommended'] else ''})"
                if agy_s["conversation_id"]
                else "none"
            )
            print(
                f"- {slug}: status={info['orchestrate_status']} | {info['plan_label']} "
                f"| v={info['db_version_no']}(db:{info['db_status']}) | agy={agy_tag} | proc={info['proc_id'] or '-'}"
            )
            for w in info["warnings"]:
                print(f"    ! WARN: {w}")
            for cand in info["db_pending_candidates_do_not_start"]:
                print(f"    * {cand['state_term']}: {cand['plan_label']}")
    else:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def _agy_command() -> list[str]:
    # Windows command lookup can implicitly prefer the working directory.
    for directory in os.get_exec_path():
        exe = Path(directory) / ("agy.exe" if os.name == "nt" else "agy")
        if exe.is_absolute() and exe.is_file() and os.access(exe, os.X_OK):
            return [str(exe)]
    raise FileNotFoundError("Install agy or add its directory to PATH.")


def _start_runner(root: Path, slug: str, b: dict, model: str, command: list[str], agy_home: Path) -> None:
    runner = Path(__file__).resolve().with_name("orch_runner.py")
    if not runner.is_file():
        raise FileNotFoundError(runner)
    argv = [sys.executable, "-I", "-B", str(runner), slug, b["proc_id"], model,
            b.get("agy_conversation_id") or "", *command]
    options = (dict(creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
               if os.name == "nt" else dict(start_new_session=True))
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["AGY_CLI_HOME"] = str(agy_home.resolve())
    # Only the prompt and run-local diagnostics survive the calling terminal.
    log = root / ".orchestrate" / "runs" / b["proc_id"] / "runner.log"
    with Path(b["temp_prompt_file"]).open("rb") as prompt, log.open("xb") as err:
        subprocess.Popen(argv, cwd=root, env=env, stdin=prompt, stdout=subprocess.DEVNULL, stderr=err, **options)


def cmd_dispatch(args: argparse.Namespace) -> int:
    project_root = Path(_norm_slash(args.project_root)).resolve()
    state_path, state = _load_state(project_root)
    buildings_cfg: dict[str, Any] = state.get("buildings") or {}
    slug = args.building
    if slug not in buildings_cfg:
        print(f"Error: unknown building slug {slug!r}; available: {list(buildings_cfg.keys())}", file=sys.stderr)
        return 2

    b = buildings_cfg[slug]
    instruction = ""
    if args.instruction_file:
        instruction = Path(_norm_slash(args.instruction_file)).read_text(encoding="utf-8")
    elif args.instruction is not None:
        instruction = args.instruction
    elif args.action != "complete":
        instruction = sys.stdin.read()

    if args.review_note and args.action not in ("plan", "execute"):
        print("Error: --review-note is for planning and execution only.", file=sys.stderr)
        return 2
    if args.action != "complete" and not instruction.strip():
        print("Error: non-empty --instruction or --instruction-file is required.", file=sys.stderr)
        return 2
    if args.reviewed_run and args.action != "execute":
        print("Error: --reviewed-run is only valid for execute.", file=sys.stderr)
        return 2

    scene_db = _resolve_scene_db(project_root, state)
    agy_home = Path(_norm_slash(args.agy_home)) if args.agy_home else _default_agy_cli_home()

    prev_plan_id = b.get("plan_id")
    plan_id = (args.plan_id or prev_plan_id or "").strip()
    if args.action == "chores" and not b.get("rhino_file"):
        print("Error: independent chores need a target model.", file=sys.stderr)
        return 2
    if not plan_id and args.action != "chores":
        print(f"Error: building {slug!r} has no active plan_id; pass --plan-id.", file=sys.stderr)
        return 2
    plan_changed = plan_id != (prev_plan_id or "")

    db_info: dict[str, Any] = {}
    snapshot = None
    if scene_db.is_file():
        with closing(_connect_ro_sqlite(scene_db)) as conn:
            db_info = _query_scene_db_for_building(conn, plan_id=plan_id, rhino_file=b.get("rhino_file"))
            if args.action in ("plan", "execute") and db_info.get("plan_exists"):
                snapshot = _plan_snapshot(conn, plan_id, b.get("rhino_file"))
    if args.action in ("plan", "execute") and not snapshot:
        print("PLAN_TARGET_REQUIRED: check active Plan, version and registered model.", file=sys.stderr)
        return 2

    is_checkpoint_resume = (not plan_changed and b.get("status") == "CHECKPOINT_REVIEW" and args.action == "execute")
    previous = _read_result(project_root, args, slug, b) if b.get("status") in {"PLAN_REVIEW", "CHECKPOINT_REVIEW"} else {}
    output = previous.get("output", "")
    proposal = None if (plan_changed or is_checkpoint_resume) else _review(project_root, snapshot, b, output)
    checkpoint = _checkpoint_review(project_root, snapshot, b, output) if is_checkpoint_resume else None
    if checkpoint and b.get("approved_proposal_plan"):
        checkpoint = {**checkpoint, "approved_plan": b["approved_proposal_plan"]}
    if args.action == "execute":
        if b.get("result_source", "hermes") == "hermes":
            instruction = instruction.strip()  # Legacy digests excluded outer whitespace.
        if not args.reviewed_run or args.reviewed_run != b.get("run_id") or not args.review_note.strip():
            print("PLAN_REVIEW_REQUIRED: supply --reviewed-run and explicit --review-note.", file=sys.stderr)
            return 2
        if is_checkpoint_resume:
            if not checkpoint or _digest(instruction) != b.get("instruction_digest"):
                print("CHECKPOINT_REVIEW_STALE: checkpoint state changed; dispatch plan first.", file=sys.stderr)
                return 2
        elif not proposal or _digest(instruction) != b.get("instruction_digest"):
            print("PLAN_REVIEW_STALE: dispatch plan for these instructions first.", file=sys.stderr)
            return 2

    plan_title = (db_info.get("title") or args.plan_title or (b.get("plan_title") if not plan_changed else "") or "").strip()
    rhino_file = _norm_slash(b.get("rhino_file") or "")
    version_no = db_info.get("latest_version_no") or (b.get("version_no") if not plan_changed else 1)
    db_status = db_info.get("latest_status")

    # 1. Concurrency / duplicate-run guard
    live_procs = _list_live_processes()
    existing_proc = b.get("proc_id")
    existing_agy_id = args.adopt_agy_id or (None if plan_changed else b.get("agy_conversation_id"))
    agy_info = _inspect_agy_session(agy_home, existing_agy_id, step_rollover_limit=args.step_rollover_limit)

    if b.get("status") in {"DISPATCHING", "AGY_RUNNING"}:
        print(f"ERR_CONCURRENT_BUILDING_RUN: {slug} ({existing_proc}), verify before redispatch.", file=sys.stderr)
        return 2
    if existing_agy_id:
        colliding_pids = [
            item["pid"]
            for item in live_procs["agy_cmdlines"]
            if existing_agy_id.lower() in item["cmdline"].lower()
        ]
        if any(other.get("status") in {"DISPATCHING", "AGY_RUNNING"}
               and other.get("agy_conversation_id") == existing_agy_id for other in buildings_cfg.values()):
            print("ERR_CONCURRENT_CONVERSATION_LOCK: already bound to a building.", file=sys.stderr)
            return 2
        if colliding_pids or (agy_info["wal_active_recently"] and live_procs["agy_pids"]):
            print(
                json.dumps(
                    {
                        "error": "ERR_CONCURRENT_CONVERSATION_LOCK",
                        "building": slug,
                        "agy_conversation_id": existing_agy_id,
                        "colliding_pids": colliding_pids,
                        "wal_active_recently": agy_info["wal_active_recently"],
                        "message": f"agy conversation {existing_agy_id} is active. Wait before dispatching.",
                    },
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
            return 2

    # 2. Session continuity and automatic rollover
    resume_agy_id: str | None = existing_agy_id
    rollover_triggered = False
    rollover_note: str | None = None

    if plan_changed or b.get("status") == "DONE" or args.force_new_session:
        resume_agy_id = None
    elif resume_agy_id and not agy_info["exists"] and not args.adopt_agy_id:
        resume_agy_id = None
    elif (
        resume_agy_id
        and args.action != "complete"
        and not args.no_rollover
        and agy_info["rollover_recommended"]
    ):
        rollover_triggered = True
        count = agy_info["step_count"]
        reason = f"{count} steps ≥ {args.step_rollover_limit}" if count is not None else "스텝 계측 불가, DB ≥ 14 MiB"
        rollover_note = (
            f"직전 세션 {resume_agy_id} ({reason}). plan_05-get tool로 현 회차와 직전 회차의 목표·현황·"
            "입출력 근거·설계 판단·사용자 피드백을 다시 읽고 원문과 총괄 지시를 대조한다."
        )
        resume_agy_id = None

    # 3. Optional auto-discovery of latest round Feedback/ paths (never OCRs)
    feedback_paths = [_norm_slash(p) for p in (args.feedback or []) if str(p).strip()]
    plan_dir = _resolve_plan_dir(
        project_root, file_id=b.get("file_id") or db_info.get("file_id"), plan_id=plan_id,
        db_artifact_dir=db_info.get("artifact_dir"), last_pdf_path=None if plan_changed else b.get("last_pdf_path"),
    )
    disk_info = _scan_round_dirs(plan_dir)
    if args.auto_feedback and not feedback_paths and args.action != "complete" and plan_id:
        feedback_paths = [fb["path"] for fb in disk_info["feedback_files"]]
    ref_paths = [_norm_slash(p) for p in (args.ref or []) if str(p).strip()]
    if (proposal or checkpoint) and (args.action == "execute" or args.review_note):
        feedback_paths = feedback_paths or b.get("feedback_paths") or []
        ref_paths = ref_paths or b.get("ref_paths") or []
        if args.action == "execute" and (feedback_paths != (b.get("feedback_paths") or []) or ref_paths != (b.get("ref_paths") or [])):
            print("PLAN_REVIEW_STALE: new feedback or references require planning.", file=sys.stderr)
            return 2
    # A previous SUBMITTED flag is consumed by dispatch. Carry that evidence through
    # review even if an older project omitted output_refs or moved its PDF.
    reviewed_submission = b.get("next_draft") and b.get("expected_action") == "plan"
    carried_unopened_next = is_checkpoint_resume and b.get("next_draft") and b.get("version_no") == version_no
    next_draft = bool(snapshot and (
        db_info.get("output_refs")
        or (disk_info["latest_round"] == f"{version_no:02d}" and plan_dir and any((plan_dir / f"{version_no:02d}").glob("*.pdf")))
        or (not plan_changed and b.get("version_no") == version_no
            and (b.get("status") == "SUBMITTED" or reviewed_submission or carried_unopened_next))
    ))
    if args.action == "execute" and not is_checkpoint_resume and next_draft != b.get("next_draft"):
        print("PLAN_REVIEW_STALE: submission changed.", file=sys.stderr)
        return 2

    # 4. Build one phase-specific prompt.
    run_id = uuid4().hex
    temp_dir = Path(tempfile.gettempdir()).resolve()
    prompt_path = temp_dir / f"agy_prompt_{run_id}.txt"
    prompt_text = _build_thin_prompt(
        action=args.action,
        building=slug,
        rhino_file=rhino_file,
        plan_id=plan_id,
        plan_title=plan_title,
        version_no=version_no,
        db_status=db_status,
        instruction=instruction,
        feedback_paths=feedback_paths,
        ref_paths=ref_paths,
        rollover_note=rollover_note,
        run_id=run_id,
        review_note=args.review_note.strip(),
        reviewed_run=args.reviewed_run,
        next_draft=next_draft,
        proposal=proposal,
        checkpoint=checkpoint,
    )
    command = _agy_command()
    proc_id = f"orch_{run_id}"
    run_dir = project_root / ".orchestrate" / "runs" / proc_id
    run_dir.mkdir(parents=True, exist_ok=False)
    with prompt_path.open("x", encoding="utf-8", newline="\n") as prompt:
        prompt.write(prompt_text)
    norm_prompt_path = _norm_slash(prompt_path)

    # Reserve the binding before launch. A lost caller cannot cause a second launch.
    now_iso = _iso_now()
    state["updated_at"] = now_iso

    if plan_changed:
        b["last_pdf_path"] = None
        b["last_verify_log"] = None
    b.pop("review_digest", None)
    b.pop("checkpoint_digest", None)
    b.pop("source_digest", None)
    if proposal and args.action == "execute":
        b["approved_proposal_plan"] = proposal["plan"]
    elif args.action != "execute" or plan_changed:
        b.pop("approved_proposal_plan", None)
    if args.action == "plan":
        b["source_digest"] = _protected_plan(snapshot, next_draft)
    b["next_draft"] = next_draft
    b["run_id"] = run_id
    b["instruction_digest"] = _digest(instruction)
    b["feedback_paths"] = feedback_paths
    b["ref_paths"] = ref_paths
    b["plan_id"] = plan_id
    b["plan_title"] = plan_title
    if db_info.get("file_id") and not b.get("file_id"):
        b["file_id"] = db_info["file_id"]
    if version_no:
        b["version_no"] = version_no
    b["dispatch_mode"] = "thin"
    b["expected_action"] = args.action
    b["status"] = "AGY_RUNNING"
    b["subagent_id"] = None
    if rollover_triggered and existing_agy_id:
        b["previous_agy_conversation_id"] = existing_agy_id
    b["agy_conversation_id"] = resume_agy_id
    b["proc_id"] = proc_id
    b["result_source"] = "project"
    b["prompt_digest"] = hashlib.sha256(prompt_text.encode()).hexdigest()
    b["temp_prompt_file"] = norm_prompt_path
    b["dispatched_at"] = now_iso
    b["dispatched_epoch"] = _now_kst().timestamp()

    progress = b.get("progress")
    if not isinstance(progress, list):
        progress = []
    short_instr = re.sub(r"\s+", " ", instruction).strip()
    if len(short_instr) > 90:
        short_instr = short_instr[:87] + "..."
    wrapper_entry = [
        f"{args.action} 파견 ({plan_id}): {short_instr or '완료 정리'}"
        + (f" [롤오버: {existing_agy_id[:8]}->new]" if rollover_triggered and existing_agy_id else "")
    ]
    if is_checkpoint_resume and args.reviewed_run:
        wrapper_entry.append(f"체크포인트 검토 후 계속 실행 ({args.reviewed_run})")
    elif args.reviewed_run:
        wrapper_entry.append(f"총괄 검토 후 실행 ({args.reviewed_run})")
    elif args.review_note:
        wrapper_entry.append("총괄 보완 요청")
    if feedback_paths:
        wrapper_entry.append(f"피드백 경로 전달 ({len(feedback_paths)}건)")
    progress.append({"wrapper": wrapper_entry, "cli": []})
    b["progress"] = progress

    _, prior = _load_state(project_root)
    _atomic_write_json(state_path, state)
    try:
        _start_runner(project_root, slug, b, args.model or DEFAULT_MODEL, command, agy_home)
    except OSError:
        # Popen failed before a worker existed. Preserve the last review for retry.
        _atomic_write_json(state_path, prior)
        prompt_path.unlink(missing_ok=True)
        raise

    out = {
        "status": "AGY_RUNNING",
        "building": slug,
        "plan_label": f"{plan_id}({plan_title})" if plan_title else plan_id,
        "action": args.action,
        "run_id": run_id,
        "dispatch_mode": "thin",
        "resume_agy_conversation_id": resume_agy_id,
        "rollover_triggered": rollover_triggered,
        "prior_step_count": agy_info["step_count"],
        "prompt_file": norm_prompt_path,
        "prompt_chars": len(prompt_text),
        "proc_id": proc_id,
        "result_dir": _norm_slash(run_dir),
        "wait_args": ["wait", "--building", slug, "--proc-id", proc_id],
        "verify_args": ["verify", "--building", slug, "--proc-id", proc_id],
        "next_step": "Use terminal completion notification for wait if available, then verify the same proc_id.",
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_bind(args: argparse.Namespace) -> int:
    project_root = Path(_norm_slash(args.project_root)).resolve()
    state_path, state = _load_state(project_root)
    buildings_cfg: dict[str, Any] = state.get("buildings") or {}

    pairs: list[tuple[str, str]] = []
    if args.building and args.proc_id:
        pairs.append((args.building.strip(), args.proc_id.strip()))
    for item in args.bind or []:
        if "=" not in item:
            print(f"Error: --bind {item!r} must be '<building>=<proc_id>'", file=sys.stderr)
            return 2
        k, v = item.split("=", 1)
        pairs.append((k.strip(), v.strip()))

    if not pairs:
        print("Error: provide --bind <building>=<proc_id> (or --building and --proc-id).", file=sys.stderr)
        return 2

    now_iso = _iso_now()
    bound: list[dict[str, str]] = []
    for slug, proc_id in pairs:
        if slug not in buildings_cfg:
            print(f"Error: unknown building slug {slug!r}", file=sys.stderr)
            return 2
        b = buildings_cfg[slug]
        if (b.get("status") != "DISPATCHING" or b.get("result_source", "hermes") != "hermes"
                or not re.fullmatch(r"[\w-]+", proc_id)
                or any(proc_id in (item.get("proc_id"), item.get("last_proc_id")) for item in buildings_cfg.values())):
            print(f"Invalid or duplicate binding: {slug}={proc_id}", file=sys.stderr)
            return 2
        b["status"] = "AGY_RUNNING"
        b["proc_id"] = proc_id
        bound.append({"building": slug, "proc_id": proc_id, "status": "AGY_RUNNING"})

    state["updated_at"] = now_iso
    _atomic_write_json(state_path, state)
    print(json.dumps({"updated_at": now_iso, "bound": bound}, indent=2, ensure_ascii=False))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    project_root = Path(_norm_slash(args.project_root)).resolve()
    state_path, state = _load_state(project_root)
    buildings_cfg: dict[str, Any] = state.get("buildings") or {}
    slug = args.building
    if slug not in buildings_cfg:
        print(f"Error: unknown building slug {slug!r}", file=sys.stderr)
        return 2

    b = buildings_cfg[slug]
    proc_id = b.get("proc_id")
    if b.get("status") != "AGY_RUNNING" or not proc_id or args.proc_id != proc_id:
        print("No matching active binding. Check status before verifying.", file=sys.stderr)
        return 2
    expected_action = b.get("expected_action") or "work"
    plan_id = b.get("plan_id") or ""
    rhino_file = b.get("rhino_file") or ""
    run_id = b.get("run_id")
    planning = expected_action == "plan"
    agy_home = Path(_norm_slash(args.agy_home)) if args.agy_home else _default_agy_cli_home()
    proc_data = _read_result(project_root, args, slug, b)
    if not proc_data:
        print(f"PROCESS_RESULT_NOT_READY_OR_STALE: {proc_id}. Keep binding and inspect status.", file=sys.stderr)
        return 2
    exit_code = proc_data.get("exit_code")
    output_text = str(proc_data.get("output") or "")
    dispatched = float(b.get("dispatched_epoch") or 0)
    started_at = float(proc_data.get("started_at") or dispatched)

    if args.agy_id and b.get("agy_conversation_id") not in (None, "", args.agy_id):
        print("AGY_ID_MISMATCH: inspect the active binding.", file=sys.stderr)
        return 2
    agy_id = args.agy_id or b.get("agy_conversation_id")
    if not agy_id:
        needles = [run_id] if run_id else [plan_id, Path(_norm_slash(rhino_file)).name]
        agy_id = _find_matching_new_agy_session(agy_home, since_epoch=started_at, needles=needles)
    session = _inspect_agy_session(agy_home, agy_id, step_rollover_limit=args.step_rollover_limit)
    step_count = session["step_count"]
    live_procs = _list_live_processes()
    if any((agy_id and agy_id.lower() in item["cmdline"].lower()) or (run_id and run_id in item["cmdline"])
           for item in live_procs["agy_cmdlines"]):
        print("AGY_STILL_RUNNING: wait for the worker to exit before verification.", file=sys.stderr)
        return 2

    temp_deleted = False
    if b.get("temp_prompt_file"):
        tp = Path(_norm_slash(b["temp_prompt_file"])).resolve()
        if (tp.parent == Path(tempfile.gettempdir()).resolve() and tp.name == f"agy_prompt_{run_id}.txt"
                and tp.is_file() and (not b.get("prompt_digest")
                                      or hashlib.sha256(tp.read_bytes()).hexdigest() == b["prompt_digest"])):
            tp.unlink(missing_ok=True)
            temp_deleted = True

    snapshot = None
    scene_db = _resolve_scene_db(project_root, state)
    db_info: dict[str, Any] = {}
    if scene_db.is_file():
        with closing(_connect_ro_sqlite(scene_db)) as conn:
            db_info = _query_scene_db_for_building(conn, plan_id=plan_id, rhino_file=rhino_file)
            if (planning or expected_action == "execute") and db_info.get("plan_exists"):
                snapshot = _plan_snapshot(conn, plan_id, rhino_file)

    plan_title = db_info.get("title") or b.get("plan_title") or ""
    version_no = db_info.get("latest_version_no") or b.get("version_no") or 1
    db_status = db_info.get("latest_status")
    db_output_refs: list[str] = [str(r) for r in (db_info.get("output_refs") or [])]

    # 5. Parse manifest & blocker lines
    m_save = SAVE_RE.search(output_text)
    m_sheets = SHEETS_RE.search(output_text)
    m_pdf = PDF_RE.search(output_text)
    m_status = STATUS_LINE_RE.search(output_text)
    m_cleanup = CLEANUP_RE.search(output_text)
    m_plan_status = PLAN_STATUS_RE.search(output_text)

    save_val = m_save.group(1).strip() if m_save else None
    sheets_val = m_sheets.group(1).strip() if m_sheets else None
    pdf_val = _norm_slash(m_pdf.group(1).strip().strip("`")) if m_pdf else None
    explicit_status = m_status.group(1).strip() if m_status else None
    cleanup_val = m_cleanup.group(1).strip() if m_cleanup else None
    plan_status_val = m_plan_status.group(1).strip() if m_plan_status else None

    plan_dir = _resolve_plan_dir(
        project_root,
        file_id=b.get("file_id") or db_info.get("file_id"),
        plan_id=plan_id,
        db_artifact_dir=db_info.get("artifact_dir"),
        last_pdf_path=b.get("last_pdf_path"),
    )
    disk_info = _scan_round_dirs(plan_dir)

    discrepancies: list[str] = []
    proposal = _proposal(snapshot, b, output_text) if planning else None
    is_checkpoint = expected_action == "execute" and explicit_status == "CHECKPOINT"
    checkpoint_data = _checkpoint_payload(snapshot, b, output_text) if is_checkpoint else None
    lines = [line.strip() for line in output_text.splitlines() if line.strip()]
    chores_done = (expected_action == "chores" and run_id and not m_pdf and not m_sheets
                   and save_val == "OK" and f"CHORES_DONE: {run_id}" in lines
                   and any(not line.startswith(("SAVE:", "CHORES_DONE:")) for line in lines))
    blocked = explicit_status in ("BLOCKED_USER", "NEEDS_PLAN")
    if is_checkpoint:
        if not save_val:
            discrepancies.append("MISSING_MANIFEST_SAVE_LINE")
        elif save_val.upper() != "OK":
            discrepancies.append(f"SAVE_NOT_OK: {save_val}")
        if m_sheets or m_pdf:
            discrepancies.append("CHECKPOINT_MUST_NOT_INCLUDE_FINAL_SHEETS_OR_PDF_MANIFEST")
        allowed_versions = {b.get("version_no"), (b.get("version_no") or 1) + int(bool(b.get("next_draft")))}
        if version_no not in allowed_versions:
            discrepancies.append("UNREVIEWED_VERSION")
        if not checkpoint_data:
            discrepancies.append("INVALID_CHECKPOINT_RESPONSE")
    submission = expected_action in ("execute", "work", "chores") and not chores_done and not blocked and not is_checkpoint
    target_pdf_str = pdf_val if submission else None
    if submission and not target_pdf_str:
        discrepancies.append("MISSING_MANIFEST_PDF_LINE")
        if expected_action == "work":
            target_pdf_str = disk_info.get("latest_pdf_on_disk")

    version_dir = db_info.get("version_dir")
    round_dir = None
    if version_dir and Path(_norm_slash(version_dir)).name == f"{version_no:02d}":
        round_dir = project_root / "modeling" / _norm_slash(version_dir)
    pdf_audit = {"exists": False}
    produced = (project_root / "modeling" / ".almond" / "produced").resolve()
    if target_pdf_str:
        pdf = Path(target_pdf_str)
        if expected_action != "work" and (
            not pdf.is_absolute() or pdf.suffix.lower() != ".pdf" or not round_dir
            or not pdf.resolve().is_relative_to(produced) or pdf.resolve().parent != round_dir.resolve()
        ):
            discrepancies.append("PDF_OUTSIDE_CURRENT_ROUND")
        else:
            pdf_audit = _inspect_pdf_physical(pdf)
    if submission:
        if not save_val:
            discrepancies.append("MISSING_MANIFEST_SAVE_LINE")
        elif save_val.upper() != "OK":
            discrepancies.append(f"SAVE_NOT_OK: {save_val}")
        if not sheets_val:
            discrepancies.append("MISSING_MANIFEST_SHEETS_LINE")
        if not pdf_audit.get("exists"):
            discrepancies.append(f"PDF_NOT_FOUND_ON_DISK: {target_pdf_str}")
        else:
            match = SHEET_COUNT_RE.search(sheets_val or "")
            if not match or not pdf_audit["page_count"] or int(match.group(1)) != pdf_audit["page_count"]:
                discrepancies.append(f"PAGE_COUNT_MISMATCH: {sheets_val} vs {pdf_audit['page_count']}")
            paper = "A3" if "A3" in (sheets_val or "").upper() else "A4"
            if pdf_audit["paper_sizes"] != [paper]:
                discrepancies.append(f"NON_{paper}_MEDIABOX_DETECTED: {pdf_audit['paper_sizes']}")
            if pdf.stat().st_mtime < dispatched:
                discrepancies.append("PDF_PREDATES_DISPATCH")
            refs = [_norm_slash(ref.removeprefix("file:").strip()) for ref in db_output_refs]
            if not any((project_root / "modeling" / ref).resolve() == pdf.resolve()
                       for ref in refs if ref.lower().endswith(".pdf") and "://" not in ref):
                discrepancies.append(f"DB_OUTPUT_REFS_NOT_UPDATED_WITH_PDF: {pdf.name}")
            if any(ref.lower().startswith("modeling/.almond/") for ref in refs):
                discrepancies.append("DB_OUTPUT_REFS_HAS_REDUNDANT_MODELING_PREFIX")
            if expected_action == "execute" and version_no != b["version_no"] + int(b["next_draft"]):
                discrepancies.append("UNREVIEWED_VERSION")

        if plan_dir and disk_info.get("latest_round"):
            rdir = plan_dir / str(disk_info["latest_round"])
            for fb_name in ("Feedback", "feedback", "피드백"):
                fb_dir = rdir / fb_name
                if fb_dir.is_dir():
                    polluted = [
                        f.name
                        for f in fb_dir.iterdir()
                        if f.is_file() and f.stat().st_mtime >= (started_at + 2.0)
                    ]
                    if polluted:
                        discrepancies.append(
                            f"FEEDBACK_INBOX_WRITTEN_DURING_RUN ({_norm_slash(fb_dir)}): {polluted}"
                        )

    rhino_alive = bool(live_procs["rhino_pids"])
    if exit_code != 0:
        final_status = "FAILED"
        discrepancies.append(f"NON_ZERO_EXIT_CODE: {exit_code}")
    elif blocked:
        final_status = explicit_status
    elif planning:
        if not proposal or m_pdf or m_sheets or m_save:
            final_status = "FAILED"
            discrepancies.append("EXPECTED_PLAN_ONLY_RESPONSE_WITH_GROUNDING_GOAL_AND_INPUT_REFS")
        else:
            final_status = "PLAN_REVIEW"
            b["review_digest"] = _review_digest(project_root, b, snapshot, proposal)
    elif is_checkpoint:
        if checkpoint_data and not discrepancies:
            final_status = "CHECKPOINT_REVIEW"
            b["checkpoint_digest"] = _checkpoint_digest(project_root, b, snapshot, checkpoint_data)
        else:
            final_status = "FAILED"
    elif chores_done:
        final_status = "CHORES_DONE"
    elif expected_action == "complete":
        if db_status == "completed" and (not run_id or (save_val == "OK" and cleanup_val and plan_status_val == "completed")):
            final_status = "DONE"
        else:
            final_status = "FAILED"
            discrepancies.append(f"CHECK_COMPLETE_CLEANUP_AND_DB_STATUS: {db_status!r}")
    elif expected_action == "work":
        # Finish pre-upgrade runs under the original acceptance contract, retaining audit warnings.
        final_status = "SUBMITTED" if pdf_audit["exists"] and (save_val or "").upper().startswith("OK") else "FAILED"
    else:
        final_status = "SUBMITTED" if submission and not discrepancies else "FAILED"

    # Only an already bound, existing version may own a log. Never claim the next folder.
    verify_dir = project_root / ".orchestrate" / "verify_fallback"
    if (not planning and round_dir and round_dir.is_dir()
            and (round_dir / "verify").resolve().is_relative_to(produced)):
        verify_dir = round_dir / "verify"
    verify_dir.mkdir(parents=True, exist_ok=True)
    ts_tag = _now_kst().strftime("%Y%m%d_%H%M%S_%f")
    verify_log_path = verify_dir / f"orch_verify_{ts_tag}.md"

    md_lines = [
        f"# Orchestration Verification — `{slug}` (`{plan_id}`)",
        "",
        f"- Run: {run_id or proc_id}",
        f"- **Timestamp**: `{_iso_now()}`",
        f"- **Status**: `{final_status}` (`action={expected_action}`, `dispatch_mode=thin`)",
        f"- **Plan**: `{plan_id}({plan_title})` (DB `version_no={version_no}`, `status={db_status}`)",
        f"- **Process**: `{proc_id or 'manual'}` (`exit_code={exit_code}`)",
        f"- **agy Session**: `{agy_id or 'unknown'}` (`steps={step_count}`)",
        f"- **Temp Prompt Deleted**: `{temp_deleted}`",
        f"- **Rhino GUI Alive**: `{rhino_alive}` (PIDs: `{live_procs['rhino_pids']}`)",
        "",
        "## Manifest & Artifact Audit",
        f"- `SAVE`: `{save_val}`",
        f"- `SHEETS`: `{sheets_val}`",
        f"- `PDF`: `{target_pdf_str}`",
    ]
    if cleanup_val or plan_status_val:
        md_lines.append(f"- `CLEANUP`: `{cleanup_val}` | `PLAN_STATUS`: `{plan_status_val}`")
    if pdf_audit.get("exists"):
        md_lines.append(
            f"- **PDF Physical**: `exists=True`, `bytes={pdf_audit['size_bytes']:,}`, "
            f"`pages={pdf_audit['page_count']}`, `paper={pdf_audit['paper_sizes']}`, `sha256_16={pdf_audit['sha256_16']}`"
        )
    else:
        md_lines.append("- **PDF Physical**: `exists=False`")

    if discrepancies:
        md_lines.extend(["", "## Discrepancies / Warnings", *[f"- {d}" for d in discrepancies]])
    verify_log_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8", newline="\n")

    # 7. Atomically update `state.json` (status + last_pdf_path + agy_conversation_id + progress[-1].cli)
    now_iso = _iso_now()
    state["updated_at"] = now_iso
    b["status"] = final_status
    b["version_no"] = version_no
    b["last_proc_id"] = proc_id
    b["proc_id"] = None
    b["temp_prompt_file"] = None
    b["last_verify_log"] = _norm_slash(verify_log_path)

    if final_status == "DONE":
        b.pop("approved_proposal_plan", None)
        b["last_completed_agy_id"] = agy_id
        b["agy_conversation_id"] = None
    elif agy_id:
        b["agy_conversation_id"] = agy_id

    if final_status == "SUBMITTED":
        b.pop("approved_proposal_plan", None)
        if target_pdf_str:
            b["last_pdf_path"] = target_pdf_str

    cli_items: list[str] = [final_status]
    if final_status == "DONE":
        cli_items.append(f"완료 정리 확정 (DB status={db_status}, CLEANUP={cleanup_val or '확인'})")
    elif final_status == "CHECKPOINT_REVIEW" and checkpoint_data:
        cli_items.append(f"SAVE: {save_val}")
        cli_items.append(f"CHECKPOINT: {checkpoint_data['summary'][:120]}")
    else:
        if save_val:
            cli_items.append(f"SAVE: {save_val}")
        if sheets_val:
            cli_items.append(f"SHEETS: {sheets_val}")
        if final_status == "SUBMITTED" and target_pdf_str:
            cli_items.append(
                f"PDF 검증 완료: {Path(target_pdf_str).name} ({pdf_audit['page_count']}p, {','.join(pdf_audit['paper_sizes']) or 'PDF'})"
            )
    if agy_id:
        cli_items.append(f"agy={agy_id[:8]} ({step_count} steps)")
    cli_items.extend(f"경고: {d}" for d in discrepancies)

    progress = b.get("progress")
    if not isinstance(progress, list) or not progress:
        progress = [{"wrapper": [f"{expected_action} 검증 ({plan_id})"], "cli": cli_items}]
    else:
        last_entry = progress[-1]
        if isinstance(last_entry, dict):
            last_entry["cli"] = cli_items
        else:
            progress.append({"wrapper": [f"{expected_action} 검증 ({plan_id})"], "cli": cli_items})
    b["progress"] = progress

    _atomic_write_json(state_path, state)

    result_summary = {
        "status": final_status,
        "building": slug,
        "plan_label": f"{plan_id}({plan_title})" if plan_title else plan_id,
        "version_no": version_no,
        "db_status": db_status,
        "proc_id": proc_id,
        "exit_code": exit_code,
        "agy_conversation_id": b.get("agy_conversation_id"),
        "agy_step_count": step_count,
        "rollover_next_round": final_status != "DONE" and session["rollover_recommended"],
        "action": expected_action,
        "manifest": {
            "SAVE": save_val,
            "SHEETS": sheets_val,
            "PDF": target_pdf_str if final_status == "SUBMITTED" else None,
        },
        "pdf_audit": pdf_audit,
        "verify_log": _norm_slash(verify_log_path),
        "temp_prompt_deleted": temp_deleted,
        "rhino_gui_alive": rhino_alive,
        "discrepancies": discrepancies,
    }
    if final_status == "PLAN_REVIEW":
        result_summary.update(review_run=run_id, proposal=proposal)
    elif final_status == "CHECKPOINT_REVIEW":
        result_summary.update(review_run=run_id, checkpoint=checkpoint_data)
    elif final_status == "CHORES_DONE":
        result_summary["verification"] = "\n".join(
            line for line in lines if not line.startswith(("SAVE:", "CHORES_DONE:"))
        )
    elif final_status in ("BLOCKED_USER", "NEEDS_PLAN"):
        result_summary["reason"] = output_text.strip()
    print(json.dumps(result_summary, indent=2, ensure_ascii=False))
    return 1 if final_status == "FAILED" else 0


def cmd_steer(args: argparse.Namespace) -> int:
    project_root = Path(_norm_slash(args.project_root)).resolve()
    state_path, state = _load_state(project_root)
    buildings_cfg: dict[str, Any] = state.get("buildings") or {}
    slug = args.building
    if slug not in buildings_cfg:
        print(f"Error: unknown building slug {slug!r}; available: {list(buildings_cfg.keys())}", file=sys.stderr)
        return 2

    b = buildings_cfg[slug]
    agy_home = Path(_norm_slash(args.agy_home)) if args.agy_home else _default_agy_cli_home()
    if args.agy_id and b.get("agy_conversation_id") not in (None, "", args.agy_id):
        print("AGY_ID_MISMATCH: inspect the active binding.", file=sys.stderr)
        return 2
    if not args.list and not args.clear and (
            b.get("status") != "AGY_RUNNING" or _read_result(project_root, args, slug, b)):
        print("NO_RUNNING_WORKER: check status before steering.", file=sys.stderr)
        return 2
    agy_id = (args.agy_id or b.get("agy_conversation_id") or "").strip()
    if not agy_id and b.get("status") in {"DISPATCHING", "AGY_RUNNING"}:
        since_epoch = float(b.get("dispatched_epoch") or 0)
        needles = [str(b.get("run_id") or b.get("plan_id") or "")]
        agy_id = _find_matching_new_agy_session(agy_home, since_epoch=since_epoch, needles=needles)
        if agy_id and not args.list:
            b["agy_conversation_id"] = agy_id
            state["updated_at"] = _iso_now()
            _atomic_write_json(state_path, state)

    if not agy_id:
        print(
            f"ERR_NO_ACTIVE_AGY_SESSION: building {slug!r} has no bound agy_conversation_id yet; pass --agy-id or wait for step 1.",
            file=sys.stderr,
        )
        return 2

    qpath = _steer_queue_path(agy_home, agy_id)
    if args.clear:
        removed = False
        if qpath.is_file():
            qpath.unlink(missing_ok=True)
            removed = True
        print(json.dumps({"status": "STEER_CLEARED", "building": slug, "agy_conversation_id": agy_id, "removed": removed}, indent=2, ensure_ascii=False))
        return 0

    if args.list:
        entries: list[Any] = []
        if qpath.is_file():
            for ln in qpath.read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    try:
                        entries.append(json.loads(ln))
                    except json.JSONDecodeError:
                        entries.append({"message": ln.strip()})
        print(json.dumps({"status": "STEER_QUEUE", "building": slug, "agy_conversation_id": agy_id, "pending_count": len(entries), "entries": entries}, indent=2, ensure_ascii=False))
        return 0

    msg = ""
    if args.message_file:
        msg = Path(_norm_slash(args.message_file)).read_text(encoding="utf-8").strip()
    elif args.message is not None:
        msg = args.message.strip()
    else:
        msg = sys.stdin.read().strip()

    if not msg:
        print("Error: non-empty --message or --message-file is required for steer.", file=sys.stderr)
        return 2

    now_iso = _iso_now()
    record = {
        "ts": now_iso,
        "building": slug,
        "plan_id": b.get("plan_id"),
        "sender": args.sender,
        "message": msg,
    }
    qpath.parent.mkdir(parents=True, exist_ok=True)
    with qpath.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    pending = sum(1 for ln in qpath.read_text(encoding="utf-8").splitlines() if ln.strip())
    progress = b.get("progress")
    if not isinstance(progress, list):
        progress = []
    short_msg = re.sub(r"\s+", " ", msg).strip()
    if len(short_msg) > 90:
        short_msg = short_msg[:87] + "..."
    note = f"steer 주입 ({agy_id[:8]}): {short_msg}"
    if progress and isinstance(progress[-1], dict) and b.get("status") == "AGY_RUNNING":
        wrapper_list = progress[-1].setdefault("wrapper", [])
        if isinstance(wrapper_list, list):
            wrapper_list.append(note)
    else:
        progress.append({"wrapper": [note], "cli": []})
    b["progress"] = progress
    state["updated_at"] = now_iso
    _atomic_write_json(state_path, state)

    print(
        json.dumps(
            {
                "status": "STEER_QUEUED",
                "building": slug,
                "agy_conversation_id": agy_id,
                "building_status": b.get("status"),
                "pending_count": pending,
                "queue_file": _norm_slash(qpath),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Shared agy controller for Hermes, Antigravity and Codex.")
    p.add_argument("--owner", help="Current coordinator session@generation from claim or handoff")
    p.add_argument("--project-root", required=True, help="Project root directory containing .orchestrate/state.json")
    p.add_argument("--agy-home", default=None, help="Override ~/.gemini/antigravity-cli path")
    p.add_argument("--hermes-home", default=None, help="Override Hermes architect profile path")
    p.add_argument(
        "--step-rollover-limit",
        type=int,
        default=DEFAULT_STEP_ROLLOVER_LIMIT,
        help=f"Auto-rollover agy conversation when prior step count >= limit (default: {DEFAULT_STEP_ROLLOVER_LIMIT})",
    )
    sub = p.add_subparsers(dest="subcommand", required=True)

    claim = sub.add_parser("claim", help="Claim an unowned project or explicitly recover a lost coordinator")
    claim.add_argument("--session", required=True, help="hermes:<id>, antigravity:<id> or codex:<id>")
    claim.add_argument("--take-over", metavar="PREVIOUS_OWNER", help="Recovery only. Exact owner including generation")
    handoff = sub.add_parser("handoff", help="Transfer ownership without changing workers or pending reviews")
    handoff.add_argument("--to", dest="session", required=True)

    wait = sub.add_parser("wait", help="Read-only wait for one binding. Exit 3 on timeout, 2 on stale binding")
    wait.add_argument("--building", required=True)
    wait.add_argument("--proc-id", required=True)
    wait.add_argument("--timeout", type=int, default=300, help="Maximum wait in seconds (0 for one check)")

    sp_st = sub.add_parser("status", help="Read-only multi-building snapshot (state.json + scene.sqlite3 + agy steps)")
    sp_st.add_argument("--building", default=None, help="Filter to a single building slug")
    sp_st.add_argument("--format", choices=("json", "table"), default="json")

    sp_dp = sub.add_parser("dispatch", help="Validate, bind and start one detached agy worker")
    sp_dp.add_argument("--building", required=True, help="Target building slug in state.json")
    sp_dp.add_argument("--action", choices=("plan", "execute", "chores", "complete"), default="plan",
                       help="Plan only (default), reviewed execution, independent chores or approved cleanup")
    sp_dp.add_argument("--reviewed-run", help="Latest PLAN_REVIEW review_run for this building (execute only)")
    sp_dp.add_argument("--review-note", default="", help="Coordinator revision request or required execution scope")
    sp_dp.add_argument("--plan-id", default=None, help="Switch to a new plan_id (automatically starts a fresh agy session)")
    sp_dp.add_argument("--plan-title", default=None, help="Fallback title when not available in the database")
    sp_dp.add_argument("--instruction", default=None, help="Verbatim user instruction text")
    sp_dp.add_argument("--instruction-file", default=None, help="UTF-8 file containing verbatim user instruction")
    sp_dp.add_argument("--feedback", action="append", default=[], help="Feedback folder or image file path(s)")
    sp_dp.add_argument("--auto-feedback", action="store_true", help="Auto-attach files found in latest <NN>/Feedback/")
    sp_dp.add_argument("--ref", action="append", default=[], help="Additional reference path(s)")
    sp_dp.add_argument("--adopt-agy-id", default=None, help="Adopt an existing coordinator-started agy conversation UUID")
    sp_dp.add_argument("--force-new-session", action="store_true", help="Force starting a fresh agy session")
    sp_dp.add_argument("--no-rollover", action="store_true", help="Keep existing agy session even above step limit")
    sp_dp.add_argument("--model", default=DEFAULT_MODEL, help=f"agy model name (default: {DEFAULT_MODEL!r})")
    sp_dp.add_argument("--force", action="store_true", help=argparse.SUPPRESS)  # Accepted but never bypasses guards.

    sp_bd = sub.add_parser("bind", help="Attach a pre-upgrade Hermes DISPATCHING run only")
    sp_bd.add_argument("--bind", action="append", default=[], help="Pair '<building>=<proc_id>' (repeatable)")
    sp_bd.add_argument("--building", default=None, help="Single building slug")
    sp_bd.add_argument("--proc-id", default=None, help="Single Hermes background proc_id")

    sp_vf = sub.add_parser("verify", help="Verify finished proc_id, clean temp prompt, write verify log, update state.json")
    sp_vf.add_argument("--building", required=True, help="Target building slug")
    sp_vf.add_argument("--proc-id", required=True, help="Exact project or legacy Hermes process ID")
    sp_vf.add_argument("--agy-id", default=None, help="Explicit agy conversation UUID override")

    sp_sr = sub.add_parser("steer", help="Queue a live mid-turn steering message into the active agy PreInvocation inbox")
    sp_sr.add_argument("--building", required=True, help="Target building slug")
    sp_sr.add_argument("--message", default=None, help="Steering instruction text")
    sp_sr.add_argument("--message-file", default=None, help="UTF-8 file containing steering instruction")
    sp_sr.add_argument("--sender", default="coordinator", help="Sender tag recorded in steer payload")
    sp_sr.add_argument("--agy-id", default=None, help="Explicit agy conversation UUID override")
    queue = sp_sr.add_mutually_exclusive_group()
    queue.add_argument("--list", action="store_true", help="List pending unconsumed steering messages")
    queue.add_argument("--clear", action="store_true", help="Clear pending unconsumed steering messages")

    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.subcommand == "status":
            return cmd_status(args)
        if args.subcommand == "wait":
            return cmd_wait(args)
        if args.subcommand == "steer" and args.list:
            return cmd_steer(args)
        # Don't hold the project lock while waiting for input from a terminal.
        if args.subcommand == "dispatch" and args.action != "complete" and args.instruction is None and not args.instruction_file:
            args.instruction = sys.stdin.read()
        if args.subcommand == "steer" and not args.clear and args.message is None and not args.message_file:
            args.message = sys.stdin.read()
        root = Path(_norm_slash(args.project_root)).resolve()
        with _writer_lock(root):
            path, state = _load_state(root)
            if args.subcommand != "claim" and (not args.owner or args.owner != _owner(state)):
                print("NOT_COORDINATOR: claim or obtain handoff before writing. Check status.", file=sys.stderr)
                return 2
            if args.subcommand in {"claim", "handoff"}:
                return _change_owner(args, path, state)
            return {"dispatch": cmd_dispatch, "bind": cmd_bind,
                    "verify": cmd_verify, "steer": cmd_steer}[args.subcommand](args)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Controller I/O failed: {exc}. Inspect status before retrying.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
