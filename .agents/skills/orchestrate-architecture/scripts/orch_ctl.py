#!/usr/bin/env python3
"""Deterministic 1-hop orchestration controller for multi-building RhinoBeyond (`orchestrate-architecture` v4).

Replaces per-building LLM wrapper subagents on routine status, dispatch, binding, and post-run verification:
  1. `status`   — Read-only snapshot joining `.orchestrate/state.json`, `scene.sqlite3` (`?mode=ro`),
                  `antigravity-cli` session step counts, latest `produced/` PDFs & `Feedback/` files,
                  and live `Rhino.exe` / `agy.exe` process counts in <0.5s without CLI path triggers.
  2. `dispatch` — Concurrency-guarded, auto-rollover (`steps >= 100`), uncapped `thin` prompt builder.
                  Writes 1-time UTF-8 prompt to native OS Temp (`C:/.../Temp/agy_prompt_*.txt`),
                  atomically updates `state.json` (`DISPATCHING` + `progress`), and emits the exact
                  `launch_command` for Hermes `terminal(background=true, notify=true)`.
  3. `bind`     — Atomically binds one or more `<building>=<proc_id>` handles to `AGY_RUNNING` in `state.json`.
  4. `verify`   — Deletes the 1-time OS Temp prompt, parses `logs/process-results/<proc_id>.json`,
                  resolves new/rollover `agy_conversation_id` + step counts, validates the 3-line manifest
                  and PDF existence/pages/A4 MediaBox/SHA256 against `scene.sqlite3`, writes
                  `<NN>/verify/orch_verify_<YYYYMMDD_HHMMSS>.md`, and atomically updates `state.json`.

Standard-library Python 3.12+ only.
"""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from typing import Any
import zlib


KST = timezone(timedelta(hours=9))
DEFAULT_MODEL = "Gemini Neon (High)"
DEFAULT_STEP_ROLLOVER_LIMIT = 100
DEFAULT_DB_BYTES_ROLLOVER_LIMIT = 14 * 1024 * 1024  # ~14 MiB trajectory DB fallback proxy

SAVE_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?SAVE(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
SHEETS_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?SHEETS(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
PDF_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?PDF(?:\*\*|`)?\s*:\s*(.+?)\s*$", re.IGNORECASE | re.MULTILINE)
STATUS_LINE_RE = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*|`)?STATUS(?:\*\*|`)?\s*:\s*([A-Z_]+)\s*$", re.MULTILINE)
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
    if len(script_ancestors) >= 4 and script_ancestors[2].name == "skills":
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
        norm = _norm_slash(db_artifact_dir)
        p = Path(norm)
        if p.is_absolute():
            candidates.append(p)
        else:
            for base in (project_root, project_root / "modeling", produced_root):
                candidates.append(base / norm)

    if last_pdf_path:
        pdf_p = Path(_norm_slash(last_pdf_path))
        if pdf_p.parent.name and ROUND_DIR_RE.match(pdf_p.parent.name):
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
        "step_count": 0,
        "db_bytes": 0,
        "wal_active_recently": False,
        "rollover_recommended": False,
    }
    if not conversation_id:
        return res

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
        res["step_count"] >= step_rollover_limit or res["db_bytes"] >= DEFAULT_DB_BYTES_ROLLOVER_LIMIT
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
) -> tuple[str | None, int]:
    conv_dir = agy_home / "conversations"
    if not conv_dir.is_dir():
        return None, 0

    candidates = sorted(
        [p for p in conv_dir.glob("*.db") if p.is_file() and p.stat().st_mtime >= (since_epoch - 15.0)],
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    encoded_needles = [n.encode("utf-8") for n in needles if n]

    for db_path in candidates[:12]:
        conv_id = db_path.stem
        step_count = 0
        matched = False
        try:
            with closing(_connect_ro_sqlite(db_path)) as conn:
                cnt_row = conn.execute("SELECT COUNT(*) FROM steps").fetchone()
                step_count = int(cnt_row[0]) if cnt_row else 0
                rows = conn.execute("SELECT step_payload FROM steps ORDER BY idx ASC LIMIT 8").fetchall()
                blob = b"\n".join(bytes(r[0]) for r in rows if r[0] is not None)
                if any(en in blob for en in encoded_needles):
                    matched = True
        except sqlite3.Error:
            continue
        if matched:
            return conv_id, step_count

    return None, 0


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
) -> str:
    plan_label = f"{plan_id}({plan_title})" if plan_title else plan_id

    if action == "complete":
        lines = [
            "DISPATCH_MODE: thin",
            "ACTION: PLAN_COMPLETE_ONLY",
            f"- 대상 건물/모델: `{building}` · `{rhino_file}`",
            f"- 완료 대상 플랜: `{plan_label}` (현재 version_no={version_no or '?'}, status={db_status or '?'})",
            "- 작업 시작 전 `rhinobeyond` 스킬(`SKILL.md` 4절 완료 게이트)을 확인하고 정확한 공개 도구명(`plan_03-set_working`, `script_04-save_document`)만 사용하라.",
            "- 완료 처리만 수행하라: `plan_03-set_working(mode=\"complete\")` 1차 호출로 `cleanup_pending`/`cleanup_audit` 대상을 확인한 뒤, 해당 플랜 전용 Layout·Detail·NamedView·ClippingPlane·임시 검토 지오메트리를 정리하고 `script_04-save_document`로 저장한 다음, 2차 `cleanup_confirmed=true` + `completed_summary` + `cleanup_note`로 완료 확정하라.",
            "- 완료 회고 인터뷰, 후속 플랜 재작성, 범위 밖 추가 설계 변경, 백그라운드 워처(`wait_for_reply`) 등록을 하지 마라. 작업 후 Rhino GUI 창은 닫지 말고 열어 두라.",
        ]
        if instruction.strip():
            lines.extend(["", "[사용자 추가 지시 원문]", instruction.strip()])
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

    lines = [
        "DISPATCH_MODE: thin",
        "- 착수 전 `rhinobeyond` 스킬(`SKILL.md`)과 과업에 해당하는 `references/*.md`를 읽고, `context_01-get_policy`(`basic`·`script_preset`·`rhinocode`)의 전용 MCP 도구(하이픈 공개명)를 `script_02-run_rhino`보다 우선 사용하라.",
        "- 기본 용지는 `A4`이며(사용자가 명시 요청한 경우에만 `A3`), PDF·시트 검수는 `capture_05-zoom_image` 단계별 픽셀 확인을 사용하고, `<NN>/Feedback/` 폴더에는 이전 회차나 타 폴더의 피드백 파일 사본을 절대 복사·보관하지 마라(사용자 마크업 수신 전용).",
        "",
        "[대상 플랜 및 모델]",
        f"- 건물 슬러그: `{building}`",
        f"- 활성 모델(`.3dm`): `{rhino_file}`",
        f"- 활성 플랜: `{plan_label}` (DB version_no={version_no or '?'}, status={db_status or '?'})",
        "- 세부 목표·기준선·직전 회차 맥락은 `plan_05-get`으로 DB에서 직접 조회하고 모델을 실측해 판단하라.",
    ]
    if rollover_note:
        lines.append(f"- 세션 롤오버 복원: {rollover_note}")

    lines.extend(
        [
            "",
            "[익환 지시 원문 — 변형·누락 없이 반영]",
            instruction.strip(),
        ]
    )

    if feedback_paths:
        lines.append("")
        lines.append("[피드백 원본 경로 — 파일명 자체의 지시 여부 포함 원본 직접 판독]")
        for fp in feedback_paths:
            lines.append(f"- `{fp}`")

    if ref_paths:
        lines.append("")
        lines.append("[추가 참조 경로]")
        for rp in ref_paths:
            lines.append(f"- `{rp}`")

    lines.extend(
        [
            "",
            "[출력 및 종료 불변식]",
            "- 최종 답변 최상단 3줄을 아래 manifest 형식으로 고정 출력하라:",
            "  SAVE: OK | ERR(<사유>)",
            "  SHEETS: <N>매 · <PlanSection|ClippingView|Mixed> · A4 · <대상 플랜 시트만 포함 여부>",
            "  PDF: <검증 완료된 제출 PDF 절대경로>",
            "- 손글씨·화살표 피드백이 크롭 포함 2회 시도 후에도 판독 불가하거나 모달/잠금 등 사용자 조치가 필요하면 추측하지 말고 `STATUS: BLOCKED_USER`와 정확한 파일명·사유를 즉시 반환하라.",
            "- `-p` 실행에서 백그라운드 워처(`wait_for_reply` 등)를 걸지 말고, `script_04-save_document` 저장 후 Rhino GUI 창을 열어 둔 채 종료하라.",
        ]
    )
    return "\n".join(lines) + "\n"


def cmd_status(args: argparse.Namespace) -> int:
    project_root = Path(_norm_slash(args.project_root)).resolve()
    state_path, state = _load_state(project_root)
    scene_db = _resolve_scene_db(project_root, state)
    agy_home = Path(_norm_slash(args.agy_home)) if args.agy_home else _default_agy_cli_home()
    hermes_home = Path(_norm_slash(args.hermes_home)) if args.hermes_home else _default_hermes_profile_home()
    proc_results_dir = hermes_home / "logs" / "process-results"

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
            proc_result_exists = bool(proc_id and (proc_results_dir / f"{proc_id}.json").is_file())

            state_pdf = _norm_slash(b["last_pdf_path"]) if b.get("last_pdf_path") else None
            disk_pdf = disk_info.get("latest_pdf_on_disk")
            warnings: list[str] = []
            if state_pdf and not Path(state_pdf).is_file():
                warnings.append(f"state.last_pdf_path missing on disk: {state_pdf}")
            if disk_pdf and state_pdf and disk_pdf.lower() != state_pdf.lower():
                warnings.append(f"newer PDF found on disk ({Path(disk_pdf).name}) != state.last_pdf_path ({Path(state_pdf).name})")
            if b.get("status") == "AGY_RUNNING" and proc_result_exists:
                warnings.append(f"proc_id {proc_id} already has completed result JSON; run 'verify' now")

            title = db_info.get("title") or b.get("plan_title") or ""
            report_buildings[slug] = {
                "plan_label": f"{plan_id}({title})" if plan_id else None,
                "plan_id": plan_id,
                "plan_title": title,
                "rhino_file": _norm_slash(rhino_file) if rhino_file else None,
                "orchestrate_status": b.get("status"),
                "db_version_no": db_info.get("latest_version_no") or b.get("version_no"),
                "db_status": db_info.get("latest_status"),
                "proc_id": proc_id,
                "proc_completed_file_ready": proc_result_exists,
                "agy_session": agy_info,
                "last_pdf_path": state_pdf,
                "latest_pdf_on_disk": disk_pdf,
                "latest_round_dir": disk_info.get("latest_round"),
                "latest_feedback_files": disk_info.get("feedback_files", [])[:6],
                "db_pending_candidates_do_not_start": db_info.get("db_pending_candidates_do_not_start", []),
                "warnings": warnings,
            }
    finally:
        if db_conn is not None:
            db_conn.close()

    payload = {
        "timestamp": _iso_now(),
        "project_slug": state.get("project_slug"),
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
            f"[{payload['timestamp']}] project={payload['project_slug']} "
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
        instruction = Path(_norm_slash(args.instruction_file)).read_text(encoding="utf-8").strip()
    elif args.instruction is not None:
        instruction = args.instruction.strip()
    else:
        instruction = sys.stdin.read().strip()

    if args.action == "work" and not instruction:
        print("Error: non-empty --instruction or --instruction-file is required for work dispatch.", file=sys.stderr)
        return 2

    scene_db = _resolve_scene_db(project_root, state)
    agy_home = Path(_norm_slash(args.agy_home)) if args.agy_home else _default_agy_cli_home()
    hermes_home = Path(_norm_slash(args.hermes_home)) if args.hermes_home else _default_hermes_profile_home()
    proc_results_dir = hermes_home / "logs" / "process-results"

    prev_plan_id = b.get("plan_id")
    plan_id = (args.plan_id or prev_plan_id or "").strip()
    if not plan_id:
        print(f"Error: building {slug!r} has no active plan_id; pass --plan-id.", file=sys.stderr)
        return 2
    plan_changed = bool(prev_plan_id and plan_id != prev_plan_id)

    db_info: dict[str, Any] = {}
    if scene_db.is_file():
        with closing(_connect_ro_sqlite(scene_db)) as conn:
            db_info = _query_scene_db_for_building(conn, plan_id=plan_id, rhino_file=b.get("rhino_file"))

    plan_title = (args.plan_title or db_info.get("title") or (b.get("plan_title") if not plan_changed else "") or "").strip()
    rhino_file = _norm_slash(b.get("rhino_file") or "")
    version_no = db_info.get("latest_version_no") or (b.get("version_no") if not plan_changed else 1)
    db_status = db_info.get("latest_status")

    # 1. Concurrency / duplicate-run guard
    live_procs = _list_live_processes()
    existing_proc = b.get("proc_id")
    existing_agy_id = args.adopt_agy_id or (None if plan_changed else b.get("agy_conversation_id"))
    agy_info = _inspect_agy_session(agy_home, existing_agy_id, step_rollover_limit=args.step_rollover_limit)

    if not args.force:
        if b.get("status") == "AGY_RUNNING" and existing_proc:
            proc_done = (proc_results_dir / f"{existing_proc}.json").is_file()
            if not proc_done and live_procs["agy_pids"]:
                print(
                    json.dumps(
                        {
                            "error": "ERR_CONCURRENT_BUILDING_RUN",
                            "building": slug,
                            "active_proc_id": existing_proc,
                            "message": f"{slug} already has AGY_RUNNING ({existing_proc}) without completion JSON while agy.exe is active.",
                        },
                        ensure_ascii=False,
                    ),
                    file=sys.stderr,
                )
                return 2
        if existing_agy_id:
            colliding_pids = [
                item["pid"]
                for item in live_procs["agy_cmdlines"]
                if existing_agy_id.lower() in item["cmdline"].lower()
            ]
            if colliding_pids or (agy_info["wal_active_recently"] and live_procs["agy_pids"]):
                print(
                    json.dumps(
                        {
                            "error": "ERR_CONCURRENT_CONVERSATION_LOCK",
                            "building": slug,
                            "agy_conversation_id": existing_agy_id,
                            "colliding_pids": colliding_pids,
                            "wal_active_recently": agy_info["wal_active_recently"],
                            "message": f"agy conversation {existing_agy_id} is currently active in another process; wait or kill before dispatching.",
                        },
                        ensure_ascii=False,
                    ),
                    file=sys.stderr,
                )
                return 2

    # 2. Session continuity & automatic rollover (`3-1` policy)
    resume_agy_id: str | None = existing_agy_id
    rollover_triggered = False
    rollover_note: str | None = None

    if plan_changed or b.get("status") == "DONE" or args.force_new_session:
        resume_agy_id = None
    elif resume_agy_id and not agy_info["exists"] and not args.adopt_agy_id:
        resume_agy_id = None
    elif (
        resume_agy_id
        and args.action == "work"
        and not args.no_rollover
        and agy_info["rollover_recommended"]
    ):
        rollover_triggered = True
        old_steps = agy_info["step_count"]
        rollover_note = (
            f"직전 agy 세션(`{resume_agy_id}`, `{old_steps}` steps)이 장기 컨텍스트 재독취 임계치"
            f"(`{args.step_rollover_limit}` steps)를 넘어 새 세션으로 롤오버되었다. "
            f"`plan_05-get(plan_id=\"{plan_id}\")`으로 직전 회차의 `goal`·`grounding`·`takeaways`·`output_refs`·`feedback`을 먼저 읽어 기준선을 이어받아라."
        )
        resume_agy_id = None

    # 3. Optional auto-discovery of latest round Feedback/ paths (never OCRs)
    feedback_paths = [_norm_slash(p) for p in (args.feedback or []) if str(p).strip()]
    if args.auto_feedback and not feedback_paths and args.action == "work":
        plan_dir = _resolve_plan_dir(
            project_root,
            file_id=b.get("file_id") or db_info.get("file_id"),
            plan_id=plan_id,
            db_artifact_dir=db_info.get("artifact_dir"),
            last_pdf_path=b.get("last_pdf_path"),
        )
        disk_info = _scan_round_dirs(plan_dir)
        for fb in disk_info.get("feedback_files", []):
            feedback_paths.append(fb["path"])

    ref_paths = [_norm_slash(p) for p in (args.ref or []) if str(p).strip()]

    # 4. Write uncapped `thin` prompt to native OS temp directory (`C:/Users/.../AppData/Local/Temp`)
    ts_tag = _now_kst().strftime("%Y%m%d_%H%M%S")
    temp_dir = Path(tempfile.gettempdir()).resolve()
    prompt_path = temp_dir / f"agy_prompt_{slug}_{ts_tag}.txt"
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
    )
    prompt_path.write_text(prompt_text, encoding="utf-8", newline="\n")
    norm_prompt_path = _norm_slash(prompt_path)
    norm_project_root = _norm_slash(project_root)

    conv_flag = f"--conversation {resume_agy_id} " if resume_agy_id else ""
    model_name = args.model or DEFAULT_MODEL
    launch_command = (
        f'PROMPT_FILE="{norm_prompt_path}"; '
        f'cd "{norm_project_root}" && '
        f'env -u PYTHONPATH agy {conv_flag}-p "$(cat "$PROMPT_FILE")" '
        f"--model '{model_name}' --dangerously-skip-permissions"
    )

    # 5. Immediate atomic `state.json` update (`DISPATCHING` + `progress`)
    now_iso = _iso_now()
    if args.coordinator_session:
        state["active_coordinator_session"] = args.coordinator_session
    state["updated_at"] = now_iso

    b["plan_id"] = plan_id
    if plan_title:
        b["plan_title"] = plan_title
    if db_info.get("file_id") and not b.get("file_id"):
        b["file_id"] = db_info["file_id"]
    if version_no:
        b["version_no"] = version_no
    b["dispatch_mode"] = "thin"
    b["expected_action"] = args.action
    b["status"] = "DISPATCHING"
    b["subagent_id"] = None
    if rollover_triggered and existing_agy_id:
        b["previous_agy_conversation_id"] = existing_agy_id
    b["agy_conversation_id"] = resume_agy_id
    b["proc_id"] = None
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
    if feedback_paths:
        wrapper_entry.append(f"피드백 경로 전달 ({len(feedback_paths)}건)")
    progress.append({"wrapper": wrapper_entry, "cli": []})
    b["progress"] = progress

    _atomic_write_json(state_path, state)

    out = {
        "status": "DISPATCH_PREPARED",
        "building": slug,
        "plan_label": f"{plan_id}({plan_title})" if plan_title else plan_id,
        "action": args.action,
        "dispatch_mode": "thin",
        "resume_agy_conversation_id": resume_agy_id,
        "rollover_triggered": rollover_triggered,
        "prior_step_count": agy_info["step_count"],
        "prompt_file": norm_prompt_path,
        "prompt_chars": len(prompt_text),
        "workdir": norm_project_root,
        "launch_command": launch_command,
        "next_step": (
            f"Run launch_command via Hermes terminal(workdir='{norm_project_root}', background=true, notify=true), "
            f"then immediately run: orch_ctl.py bind --project-root \"{norm_project_root}\" --bind {slug}=<proc_id>"
        ),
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
    proc_id = (args.proc_id or b.get("proc_id") or b.get("last_proc_id") or "").strip() or None
    expected_action = b.get("expected_action") or "work"
    plan_id = b.get("plan_id") or ""
    rhino_file = b.get("rhino_file") or ""

    agy_home = Path(_norm_slash(args.agy_home)) if args.agy_home else _default_agy_cli_home()
    hermes_home = Path(_norm_slash(args.hermes_home)) if args.hermes_home else _default_hermes_profile_home()
    proc_results_dir = hermes_home / "logs" / "process-results"

    # 1. Immediately delete 1-time OS temp prompt file (never copy to brief/)
    temp_prompt = b.get("temp_prompt_file")
    temp_deleted = False
    if temp_prompt:
        tp = Path(_norm_slash(temp_prompt))
        if tp.is_file():
            tp.unlink(missing_ok=True)
            temp_deleted = True

    # 2. Parse Hermes background process output JSON
    proc_data: dict[str, Any] = {}
    if proc_id:
        pfile = proc_results_dir / f"{proc_id}.json"
        if pfile.is_file():
            proc_data = json.loads(pfile.read_text(encoding="utf-8"))

    exit_code = proc_data.get("exit_code")
    output_text = str(proc_data.get("output") or "")
    started_at = float(proc_data.get("started_at") or b.get("dispatched_epoch") or (_now_kst().timestamp() - 3600.0))

    # 3. Resolve agy_conversation_id & step count
    agy_id = args.agy_id or b.get("agy_conversation_id")
    step_count = 0
    if agy_id:
        s_info = _inspect_agy_session(agy_home, agy_id)
        step_count = s_info["step_count"]
    else:
        needles = [plan_id, Path(_norm_slash(rhino_file)).name]
        if temp_prompt:
            needles.append(Path(_norm_slash(temp_prompt)).name)
        agy_id, step_count = _find_matching_new_agy_session(agy_home, since_epoch=started_at, needles=needles)

    # 4. Query `scene.sqlite3` (`?mode=ro`)
    scene_db = _resolve_scene_db(project_root, state)
    db_info: dict[str, Any] = {}
    if scene_db.is_file():
        with closing(_connect_ro_sqlite(scene_db)) as conn:
            db_info = _query_scene_db_for_building(conn, plan_id=plan_id, rhino_file=rhino_file)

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
        last_pdf_path=pdf_val or b.get("last_pdf_path"),
    )
    disk_info = _scan_round_dirs(plan_dir)

    discrepancies: list[str] = []
    target_pdf_str = pdf_val
    if not target_pdf_str and expected_action == "work":
        discrepancies.append("MISSING_MANIFEST_PDF_LINE")
        if disk_info.get("latest_pdf_on_disk"):
            target_pdf_str = disk_info["latest_pdf_on_disk"]

    pdf_audit = _inspect_pdf_physical(Path(target_pdf_str)) if target_pdf_str else {"exists": False}

    if expected_action == "work":
        if not save_val:
            discrepancies.append("MISSING_MANIFEST_SAVE_LINE")
        elif not save_val.upper().startswith("OK"):
            discrepancies.append(f"SAVE_NOT_OK: {save_val}")
        if not sheets_val:
            discrepancies.append("MISSING_MANIFEST_SHEETS_LINE")
        if not pdf_audit.get("exists"):
            discrepancies.append(f"PDF_NOT_FOUND_ON_DISK: {target_pdf_str}")
        else:
            if sheets_val:
                m_cnt = SHEET_COUNT_RE.search(sheets_val)
                if m_cnt and pdf_audit.get("page_count") is not None:
                    declared_pages = int(m_cnt.group(1))
                    if declared_pages != pdf_audit["page_count"]:
                        discrepancies.append(
                            f"PAGE_COUNT_MISMATCH: declared {declared_pages} != actual {pdf_audit['page_count']}"
                        )
            if pdf_audit.get("all_a4") is False and "A3" not in (sheets_val or "").upper():
                discrepancies.append(f"NON_A4_MEDIABOX_DETECTED: {pdf_audit.get('paper_sizes')}")
            if target_pdf_str and db_output_refs:
                pdf_name = Path(target_pdf_str).name.lower()
                if not any(pdf_name in ref.lower() for ref in db_output_refs):
                    discrepancies.append(f"DB_OUTPUT_REFS_NOT_UPDATED_WITH_PDF: {Path(target_pdf_str).name}")
                if any("modeling/.almond/" in ref.replace("\\", "/").lower() for ref in db_output_refs):
                    discrepancies.append("DB_OUTPUT_REFS_HAS_REDUNDANT_MODELING_PREFIX (`modeling/.almond/...`)")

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

    live_procs = _list_live_processes()
    rhino_alive = len(live_procs["rhino_pids"]) > 0
    if os.name == "nt" and not rhino_alive:
        discrepancies.append("RHINO_GUI_NOT_RUNNING (reopen via connect_03-start_session if needed)")

    if explicit_status == "BLOCKED_USER" or "STATUS: BLOCKED_USER" in output_text:
        final_status = "BLOCKED_USER"
    elif proc_id and not proc_data:
        final_status = "FAILED"
        discrepancies.append(f"PROCESS_RESULT_JSON_NOT_FOUND: {proc_id}")
    elif exit_code not in (0, None):
        final_status = "FAILED"
        discrepancies.append(f"NON_ZERO_EXIT_CODE: {exit_code}")
    elif expected_action == "complete":
        if db_status == "completed":
            final_status = "DONE"
        else:
            final_status = "FAILED"
            discrepancies.append(f"COMPLETE_ACTION_DID_NOT_MARK_DB_COMPLETED (db_status={db_status!r})")
    else:
        if pdf_audit.get("exists") and (save_val or "").upper().startswith("OK"):
            final_status = "SUBMITTED"
        else:
            final_status = "FAILED"

    # 6. Write verification log `<NN>/verify/orch_verify_<YYYYMMDD_HHMMSS>.md`
    round_str = disk_info.get("latest_round") or f"{int(version_no):02d}"
    if target_pdf_str and Path(target_pdf_str).parent.name and ROUND_DIR_RE.match(Path(target_pdf_str).parent.name):
        round_str = Path(target_pdf_str).parent.name
        verify_dir = Path(target_pdf_str).parent / "verify"
    elif plan_dir:
        verify_dir = plan_dir / round_str / "verify"
    else:
        verify_dir = project_root / ".orchestrate" / "verify_fallback"

    verify_dir.mkdir(parents=True, exist_ok=True)
    ts_tag = _now_kst().strftime("%Y%m%d_%H%M%S")
    verify_log_path = verify_dir / f"orch_verify_{ts_tag}.md"

    md_lines = [
        f"# Orchestration Verification — `{slug}` (`{plan_id}`)",
        "",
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
        b["last_completed_agy_id"] = agy_id
        b["agy_conversation_id"] = None
    elif agy_id:
        b["agy_conversation_id"] = agy_id

    if pdf_audit.get("exists") and target_pdf_str:
        b["last_pdf_path"] = target_pdf_str

    cli_items: list[str] = []
    if final_status == "DONE":
        cli_items.append(f"완료 정리 확정 (DB status={db_status}, CLEANUP={cleanup_val or '확인'})")
    else:
        if save_val:
            cli_items.append(f"SAVE: {save_val}")
        if sheets_val:
            cli_items.append(f"SHEETS: {sheets_val}")
        if pdf_audit.get("exists") and target_pdf_str:
            cli_items.append(
                f"PDF 검증 완료: {Path(target_pdf_str).name} ({pdf_audit['page_count']}p, {','.join(pdf_audit['paper_sizes']) or 'PDF'})"
            )
    if agy_id:
        cli_items.append(f"agy={agy_id[:8]} ({step_count} steps)")
    for d in discrepancies:
        if not d.startswith("RHINO_GUI_NOT_RUNNING"):
            cli_items.append(f"경고: {d}")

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
        "rollover_next_round": step_count >= args.step_rollover_limit,
        "manifest": {
            "SAVE": save_val,
            "SHEETS": sheets_val,
            "PDF": b.get("last_pdf_path") if pdf_audit.get("exists") else target_pdf_str,
        },
        "pdf_audit": pdf_audit,
        "verify_log": _norm_slash(verify_log_path),
        "temp_prompt_deleted": temp_deleted,
        "rhino_gui_alive": rhino_alive,
        "discrepancies": discrepancies,
    }
    print(json.dumps(result_summary, indent=2, ensure_ascii=False))
    return 0 if final_status in ("SUBMITTED", "DONE", "BLOCKED_USER") else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Deterministic 1-hop controller for orchestrate-architecture.")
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

    sp_st = sub.add_parser("status", help="Read-only multi-building snapshot (state.json + scene.sqlite3 + agy steps)")
    sp_st.add_argument("--building", default=None, help="Filter to a single building slug")
    sp_st.add_argument("--format", choices=("json", "table"), default="json")

    sp_dp = sub.add_parser("dispatch", help="Validate locks/rollover, write OS temp thin prompt, and update state.json")
    sp_dp.add_argument("--building", required=True, help="Target building slug in state.json")
    sp_dp.add_argument("--action", choices=("work", "complete"), default="work", help="Normal work round or plan completion cleanup")
    sp_dp.add_argument("--plan-id", default=None, help="Switch to a new plan_id (automatically starts a fresh agy session)")
    sp_dp.add_argument("--plan-title", default=None, help="Optional plan title override if not yet in scene.sqlite3")
    sp_dp.add_argument("--instruction", default=None, help="Verbatim user instruction text")
    sp_dp.add_argument("--instruction-file", default=None, help="UTF-8 file containing verbatim user instruction")
    sp_dp.add_argument("--feedback", action="append", default=[], help="Feedback folder or image file path(s)")
    sp_dp.add_argument("--auto-feedback", action="store_true", help="Auto-attach files found in latest <NN>/Feedback/")
    sp_dp.add_argument("--ref", action="append", default=[], help="Additional reference path(s)")
    sp_dp.add_argument("--adopt-agy-id", default=None, help="Adopt an existing coordinator-started agy conversation UUID")
    sp_dp.add_argument("--force-new-session", action="store_true", help="Force starting a fresh agy session")
    sp_dp.add_argument("--no-rollover", action="store_true", help="Keep existing agy session even above step limit")
    sp_dp.add_argument("--model", default=DEFAULT_MODEL, help=f"agy model name (default: {DEFAULT_MODEL!r})")
    sp_dp.add_argument("--coordinator-session", default=None, help="Update active_coordinator_session in state.json")
    sp_dp.add_argument("--force", action="store_true", help="Bypass concurrent lock guard")

    sp_bd = sub.add_parser("bind", help="Atomically bind one or more <building>=<proc_id> background handles")
    sp_bd.add_argument("--bind", action="append", default=[], help="Pair '<building>=<proc_id>' (repeatable)")
    sp_bd.add_argument("--building", default=None, help="Single building slug")
    sp_bd.add_argument("--proc-id", default=None, help="Single Hermes background proc_id")

    sp_vf = sub.add_parser("verify", help="Verify finished proc_id, clean temp prompt, write verify log, update state.json")
    sp_vf.add_argument("--building", required=True, help="Target building slug")
    sp_vf.add_argument("--proc-id", default=None, help="Finished Hermes proc_id (defaults to state.json proc_id)")
    sp_vf.add_argument("--agy-id", default=None, help="Explicit agy conversation UUID override")

    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.subcommand == "status":
        return cmd_status(args)
    if args.subcommand == "dispatch":
        return cmd_dispatch(args)
    if args.subcommand == "bind":
        return cmd_bind(args)
    if args.subcommand == "verify":
        return cmd_verify(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
