"""Explicit, backup-protected migration for Plan artifact folders and DB refs.

Moves existing `.almond/produced/<legacy_dir>/vNN` (or Version_NN) folders into
canonical hierarchical `.almond/produced/<ancestor_plan_ids...>/<plan_id>/NN`
using primary `parent_plan[0]` (cycle-safe), rewrites ALL DB path references across
all `plan_versions`, optionally drops legacy `plan_revisions`, and verifies SQLite
integrity + foreign keys.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime
import json
import ntpath
from pathlib import Path
import re
import shutil
import sqlite3
import uuid

from almond_mcp.managed_paths import project_path, relative_path
from almond_mcp.plan.workspace import ARTIFACT_ROOT, version_folder_name
from almond_mcp.store_common import _decode, _json, _utc_now


def _canonical_plan_dirs(
    rows: list[sqlite3.Row],
    primary_file_ids: dict[str, str] | None = None,
) -> dict[str, str]:
    """Compute canonical hierarchical [file_id/]<ancestor_plan_ids...>/<plan_id> artifact_dir."""
    by_id = {row["plan_id"]: row for row in rows}
    parents_of: dict[str, str] = {}
    for pid, row in by_id.items():
        plist = _decode(row["parent_plan_json"], [])
        primary = next((p for p in plist if isinstance(p, str) and p in by_id and p != pid), "")
        parents_of[pid] = primary

    file_ids = primary_file_ids or {}
    resolved: dict[str, str] = {}
    for pid in by_id:
        chain: list[str] = []
        seen: set[str] = set()
        cur = pid
        while cur and cur not in seen:
            seen.add(cur)
            chain.append(cur)
            cur = parents_of.get(cur, "")
        chain.reverse()
        root_fid = (file_ids.get(chain[0]) or "").strip()
        base = f"{ARTIFACT_ROOT}/{root_fid}" if root_fid else ARTIFACT_ROOT
        resolved[pid] = base + "/" + "/".join(chain)
    return resolved


def _rewrite_path(ref: str, mapping: list[tuple[str, str]], root: Path) -> str:
    if not isinstance(ref, str) or not ref.strip():
        return ref
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", ref) and not re.match(r"^[A-Za-z]:[/\\]", ref):
        return ref
    try:
        value = ntpath.normpath(relative_path(ref, str(root))).replace("\\", "/")
    except Exception:
        return ref
    key = ntpath.normcase(value)
    for old_prefix, new_prefix in mapping:
        old_key = ntpath.normcase(old_prefix)
        if key == old_key or key.startswith(old_key + "/") or key.startswith(old_key + "\\"):
            return new_prefix + value[len(old_prefix):]
    return ref


def _rewrite_typed_ref(ref: str, mapping: list[tuple[str, str]], root: Path) -> str:
    if not isinstance(ref, str):
        return ref
    kind, marker, value = ref.partition(":")
    if not marker or re.match(r"^[A-Za-z]:[/\\]", ref):
        return _rewrite_path(ref, mapping, root)
    if kind.strip().casefold() not in {"file", "파일"}:
        return ref
    stripped = value.lstrip()
    if not stripped:
        return ref
    return kind + marker + value[: len(value) - len(stripped)] + _rewrite_path(stripped, mapping, root)


def migrate_project_plans(
    project_root: str | Path,
    *,
    db_path: str | Path | None = None,
    drop_legacy_revisions: bool = False,
    dry_run: bool = False,
    backup: bool = True,
) -> dict:
    """Safely migrate a project's Plan folders and DB refs into hierarchical [<file_id>/]<plan_id>/NN layout."""
    root = Path(project_root).resolve()
    database = Path(db_path).resolve() if db_path else (root / ".almond" / "scene.sqlite3")
    if not database.is_file():
        raise FileNotFoundError(f"Project SQLite DB not found: {database}")

    with closing(sqlite3.connect(database)) as con:
        con.row_factory = sqlite3.Row
        plan_rows = con.execute(
            "SELECT plan_id, artifact_dir, parent_plan_json FROM generation_plans ORDER BY plan_id"
        ).fetchall()
        version_rows = con.execute(
            "SELECT plan_id, version_no, artifact_dir, input_refs_json, output_refs_json, artifact_refs_json "
            "FROM plan_versions ORDER BY plan_id, version_no"
        ).fetchall()
        primary_file_ids: dict[str, str] = {}
        pf_cols = {r[1] for r in con.execute("PRAGMA table_info(project_files)")}
        if "file_id" in pf_cols:
            for prow in con.execute(
                """SELECT pf.plan_id, f.file_id
                   FROM generation_plan_files pf
                   JOIN project_files f ON f.file_name = pf.file_name
                   WHERE f.file_id IS NOT NULL AND trim(f.file_id) != ''
                   ORDER BY pf.plan_id, pf.position"""
            ):
                if prow["plan_id"] not in primary_file_ids:
                    primary_file_ids[prow["plan_id"]] = str(prow["file_id"]).strip()

    canonical_plans = _canonical_plan_dirs(plan_rows, primary_file_ids=primary_file_ids)
    # Build exact old -> new directory mappings (longest prefixes first so version dirs rewrite before parent dirs).
    version_moves: list[tuple[str, str, str, int]] = []  # (old_ver_dir, new_ver_dir, plan_id, version_no)
    plan_moves: list[tuple[str, str, str]] = []  # (old_plan_dir, new_plan_dir, plan_id)
    rewrite_pairs: list[tuple[str, str]] = []

    for row in version_rows:
        pid = row["plan_id"]
        vno = row["version_no"]
        new_plan_dir = canonical_plans[pid]
        new_ver_dir = f"{new_plan_dir}/{version_folder_name(vno)}"
        old_ver_dir = (row["artifact_dir"] or "").replace("\\", "/").rstrip("/")
        if old_ver_dir and old_ver_dir.lower() != new_ver_dir.lower():
            version_moves.append((old_ver_dir, new_ver_dir, pid, vno))
            rewrite_pairs.append((old_ver_dir, new_ver_dir))

    for row in plan_rows:
        pid = row["plan_id"]
        old_plan_dir = (row["artifact_dir"] or "").replace("\\", "/").rstrip("/")
        new_plan_dir = canonical_plans[pid]
        if old_plan_dir and old_plan_dir.lower() != new_plan_dir.lower():
            plan_moves.append((old_plan_dir, new_plan_dir, pid))
            rewrite_pairs.append((old_plan_dir, new_plan_dir))

    # Longest prefix first avoids partial prefix replacement.
    rewrite_pairs.sort(key=lambda pair: len(pair[0]), reverse=True)

    summary = {
        "project_root": str(root),
        "database": str(database),
        "dry_run": dry_run,
        "backup_path": None,
        "plan_dir_changes": [{"plan_id": pid, "from": old, "to": new} for old, new, pid in plan_moves],
        "version_dir_changes": [
            {"plan_id": pid, "version_no": vno, "from": old, "to": new}
            for old, new, pid, vno in version_moves
        ],
        "moved_version_folders": 0,
        "moved_extra_plan_items": 0,
        "rewritten_version_rows": 0,
        "dropped_plan_revisions": False,
    }
    if dry_run:
        return summary

    # 1. Create timestamped SQLite backup first when requested (per AGENTS.md DB align rule).
    backup_path: Path | None = None
    if backup:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = database.with_name(f"{database.name}.bak-{stamp}")
        shutil.copy2(database, backup_path)
        summary["backup_path"] = str(backup_path)

    # 2. Two-phase filesystem move via staging directory so parent/child overlap never collides.
    produced_root = project_path(ARTIFACT_ROOT, base=root)
    stage_root = produced_root / f".migrate-stage-{uuid.uuid4().hex[:8]}"
    staged_items: list[tuple[Path, Path]] = []  # (staged_path, final_dest)
    moved_sources: list[tuple[Path, Path]] = []  # (original_src, staged_path) for rollback

    try:
        for old_ver_dir, new_ver_dir, pid, vno in version_moves:
            src = project_path(old_ver_dir, base=root)
            dst = project_path(new_ver_dir, base=root)
            if not src.exists():
                continue
            stage_root.mkdir(parents=True, exist_ok=True)
            staged = stage_root / f"{pid}_v{vno:02d}"
            src.rename(staged)
            moved_sources.append((src, staged))
            staged_items.append((staged, dst))

        # Move any remaining non-version files/folders sitting directly inside old plan dirs (e.g. 00_공통이력).
        for old_plan_dir, new_plan_dir, pid in plan_moves:
            src_plan = project_path(old_plan_dir, base=root)
            dst_plan = project_path(new_plan_dir, base=root)
            if not src_plan.is_dir():
                continue
            for child in list(src_plan.iterdir()):
                stage_root.mkdir(parents=True, exist_ok=True)
                staged = stage_root / f"{pid}_extra_{uuid.uuid4().hex[:6]}_{child.name}"
                child.rename(staged)
                moved_sources.append((child, staged))
                staged_items.append((staged, dst_plan / child.name))
                summary["moved_extra_plan_items"] += 1

        # Remove now-empty legacy plan directories.
        for old_plan_dir, _, _ in sorted(plan_moves, key=lambda x: len(x[0]), reverse=True):
            src_plan = project_path(old_plan_dir, base=root)
            if src_plan.is_dir() and not any(src_plan.iterdir()):
                src_plan.rmdir()

        # Place staged folders into final canonical hierarchical locations.
        for staged, dst in staged_items:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                raise FileExistsError(f"Migration target already exists: {dst}")
            staged.rename(dst)
            if dst.name.isdigit() or dst.name.startswith("Version_"):
                summary["moved_version_folders"] += 1

        if stage_root.exists() and not any(stage_root.iterdir()):
            stage_root.rmdir()

        # 3. Update SQLite DB atomically and verify PRAGMA integrity_check & foreign_key_check.
        now = _utc_now()
        with closing(sqlite3.connect(database)) as con:
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA foreign_keys = ON")
            con.execute("BEGIN IMMEDIATE")
            for pid, new_plan_dir in canonical_plans.items():
                current_dir = con.execute(
                    "SELECT artifact_dir FROM generation_plans WHERE plan_id = ?", (pid,)
                ).fetchone()["artifact_dir"]
                if current_dir:
                    con.execute(
                        "UPDATE generation_plans SET artifact_dir = ?, updated_at = ? WHERE plan_id = ?",
                        (new_plan_dir, now, pid),
                    )
            for row in version_rows:
                pid, vno = row["plan_id"], row["version_no"]
                old_ver_dir = (row["artifact_dir"] or "").replace("\\", "/").rstrip("/")
                new_ver_dir = f"{canonical_plans[pid]}/{version_folder_name(vno)}" if old_ver_dir else ""
                old_in = _decode(row["input_refs_json"], [])
                old_out = _decode(row["output_refs_json"], [])
                old_art = _decode(row["artifact_refs_json"], [])
                new_in = [_rewrite_typed_ref(r, rewrite_pairs, root) for r in old_in]
                new_out = [_rewrite_typed_ref(r, rewrite_pairs, root) for r in old_out]
                new_art = [_rewrite_path(r, rewrite_pairs, root) for r in old_art]
                if (new_ver_dir, new_in, new_out, new_art) != (old_ver_dir, old_in, old_out, old_art):
                    con.execute(
                        """
                        UPDATE plan_versions
                        SET artifact_dir = ?, input_refs_json = ?, output_refs_json = ?,
                            artifact_refs_json = ?, updated_at = ?
                        WHERE plan_id = ? AND version_no = ?
                        """,
                        (new_ver_dir, _json(new_in), _json(new_out), _json(new_art), now, pid, vno),
                    )
                    summary["rewritten_version_rows"] += 1
            if drop_legacy_revisions:
                existed = con.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='plan_revisions'"
                ).fetchone()
                if existed:
                    con.execute("DROP TABLE plan_revisions")
                    summary["dropped_plan_revisions"] = True
            con.commit()

            integrity = con.execute("PRAGMA integrity_check").fetchall()
            fk_issues = con.execute("PRAGMA foreign_key_check").fetchall()
            if [r[0] for r in integrity] != ["ok"] or fk_issues:
                raise RuntimeError(f"SQLite verification failed: integrity={integrity}, fk={fk_issues}")
    except BaseException:
        # Best-effort restore from backup if DB was touched after partial move.
        if backup_path is not None and backup_path.exists():
            shutil.copy2(backup_path, database)
        raise

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate Plan artifact folders to hierarchical plan_id/NN.")
    parser.add_argument("project_root", help="Project root folder containing .almond/scene.sqlite3")
    parser.add_argument("--db", dest="db_path", default=None, help="Optional explicit SQLite DB path")
    parser.add_argument("--drop-revisions", action="store_true", help="Also drop legacy plan_revisions table")
    parser.add_argument("--dry-run", action="store_true", help="Inspect planned moves without modifying files or DB")
    parser.add_argument("--no-backup", action="store_true", help="Skip creating a .bak SQLite backup before migration")
    args = parser.parse_args(argv)
    result = migrate_project_plans(
        args.project_root,
        db_path=args.db_path,
        drop_legacy_revisions=args.drop_revisions,
        dry_run=args.dry_run,
        backup=not args.no_backup,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
