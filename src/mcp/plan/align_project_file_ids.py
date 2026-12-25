"""Explicit offline CLI to add project_files.file_id (UUID), migrate produced/ folders under <file_id>/,
and optionally rename Version_NN -> NN with strict pre/post integrity & byte-parity auditing.

Never runs automatically at runtime.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import shutil
import sqlite3
import uuid

_PRODUCED_MARKER = ".almond/produced/"
_VERSION_DIR_RE = re.compile(r"^Version_(\d+)$", re.IGNORECASE)
_VERSION_SEG_RE = re.compile(r"/Version_(\d+)(?=/|$)", re.IGNORECASE)
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


def _tree_stats(root: Path) -> tuple[int, int]:
    if not root.exists():
        return 0, 0
    files = 0
    total_bytes = 0
    for p in root.rglob("*"):
        if p.is_file():
            files += 1
            total_bytes += p.stat().st_size
    return files, total_bytes


def _extract_produced_rel(raw: str) -> tuple[str, str, str] | None:
    """Split a ref string into (prefix, produced_rel_path_fwd, suffix) or None if it has no .almond/produced/."""
    if not isinstance(raw, str):
        return None
    idx_fwd = raw.lower().find(_PRODUCED_MARKER)
    idx_bwd = raw.lower().find(".almond\\produced\\")
    if idx_fwd >= 0 and (idx_bwd < 0 or idx_fwd < idx_bwd):
        idx = idx_fwd
    elif idx_bwd >= 0:
        idx = idx_bwd
    else:
        return None
    prefix = raw[:idx]
    rest = raw[idx:]
    # Trim trailing prose/whitespace/brackets if any (e.g., "file: .almond/produced/a.pdf (note)")
    norm_rest = rest.replace("\\", "/")
    return prefix, norm_rest, ""


def _rewrite_ref_string(
    raw: str,
    prefix_map: dict[str, str],
    *,
    rename_versions: bool,
) -> str:
    if not isinstance(raw, str):
        return raw
    uses_backslash = "\\.almond\\produced\\" in raw.lower() or "\\almond\\produced\\" in raw.lower() or (
        "\\" in raw and "/" not in raw
    )
    parts = _extract_produced_rel(raw)
    if parts is None:
        return raw
    prefix, norm_rest, _ = parts
    updated = norm_rest
    # Apply longest matching old prefix first so nested paths rewrite cleanly.
    for old_p, new_p in sorted(prefix_map.items(), key=lambda kv: len(kv[0]), reverse=True):
        if updated == old_p or updated.startswith(old_p + "/"):
            updated = new_p + updated[len(old_p):]
            break
    if rename_versions:
        updated = _VERSION_SEG_RE.sub(lambda m: f"/{int(m.group(1)):02d}", updated)
    if uses_backslash:
        updated = updated.replace("/", "\\")
    return prefix + updated


def _resolve_ref_to_path(raw: str, project_root: Path) -> Path | None:
    """Resolve a DB ref string referencing .almond/produced/ into a local Path (None if not a produced ref)."""
    parts = _extract_produced_rel(raw)
    if parts is None:
        return None
    _, norm_rest, _ = parts
    # Strip any trailing parenthetical annotation like " (9매 A4)" if present.
    cleaned = norm_rest.strip().strip('"').strip("'")
    return project_root / cleaned


def _audit_refs(conn: sqlite3.Connection, project_root: Path) -> list[dict]:
    missing = []
    for row in conn.execute("SELECT plan_id, artifact_dir FROM generation_plans WHERE artifact_dir IS NOT NULL AND trim(artifact_dir) != ''"):
        p = _resolve_ref_to_path(row["artifact_dir"], project_root)
        if p is not None and not p.exists():
            missing.append({"table": "generation_plans", "id": row["plan_id"], "col": "artifact_dir", "path": row["artifact_dir"]})
    for row in conn.execute("SELECT plan_id, version_no, artifact_dir, input_refs_json, output_refs_json, artifact_refs_json FROM plan_versions"):
        if row["artifact_dir"] and row["artifact_dir"].strip():
            p = _resolve_ref_to_path(row["artifact_dir"], project_root)
            if p is not None and not p.exists():
                missing.append({"table": "plan_versions", "id": f"{row['plan_id']}:v{row['version_no']}", "col": "artifact_dir", "path": row["artifact_dir"]})
        for col in ("input_refs_json", "output_refs_json", "artifact_refs_json"):
            if col not in row.keys():
                continue
            raw = row[col]
            if not raw:
                continue
            try:
                items = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, str):
                    continue
                p = _resolve_ref_to_path(item, project_root)
                if p is not None and not p.exists():
                    missing.append({"table": "plan_versions", "id": f"{row['plan_id']}:v{row['version_no']}", "col": col, "path": item})
    return missing


def _build_existing_uuid_top_map(produced_root: Path, known_file_ids: set[str]) -> dict[str, list[str]]:
    """Map legacy flat top-level dir name -> list of existing <file_id>/<top> relative prefixes."""
    mapping: dict[str, list[str]] = {}
    if not produced_root.exists():
        return mapping
    for fid_dir in sorted(produced_root.iterdir()):
        if not (fid_dir.is_dir() and fid_dir.name.lower() in known_file_ids and _UUID_RE.match(fid_dir.name)):
            continue
        for child in sorted(fid_dir.iterdir()):
            if child.is_dir():
                mapping.setdefault(child.name, []).append(f"{_PRODUCED_MARKER}{fid_dir.name}/{child.name}")
    return mapping


def _resolve_stale_ref(
    raw: str,
    prefix_map: dict[str, str],
    *,
    rename_versions: bool,
    project_root: Path,
    uuid_top_map: dict[str, list[str]],
    plan_file_id: str,
) -> str:
    """Rewrite a ref using prefix_map first, then fall back to already-migrated <file_id>/ folders on disk."""
    rewritten_prefix = _rewrite_ref_string(raw, prefix_map, rename_versions=False)
    if rewritten_prefix != raw:
        return _rewrite_ref_string(raw, prefix_map, rename_versions=rename_versions)
    parts = _extract_produced_rel(raw)
    if parts is None:
        return raw
    uses_backslash = "\\.almond\\produced\\" in raw.lower() or "\\almond\\produced\\" in raw.lower() or (
        "\\" in raw and "/" not in raw
    )
    prefix, norm_rest, _ = parts
    tail = norm_rest[len(_PRODUCED_MARKER):]
    top = tail.split("/", 1)[0]
    if _UUID_RE.match(top):
        updated = _VERSION_SEG_RE.sub(lambda m: f"/{int(m.group(1)):02d}", norm_rest) if rename_versions else norm_rest
        if updated != norm_rest and (project_root / updated).exists():
            return prefix + (updated.replace("/", "\\") if uses_backslash else updated)
        return raw
    candidates = uuid_top_map.get(top, [])
    if not candidates:
        return raw
    ordered = sorted(
        candidates,
        key=lambda c: (0 if plan_file_id and f"/{plan_file_id}/" in c else 1, c),
    )
    suffix = tail[len(top):]
    for base in ordered:
        cand = base + suffix
        if rename_versions:
            cand = _VERSION_SEG_RE.sub(lambda m: f"/{int(m.group(1)):02d}", cand)
        if (project_root / cand).exists():
            return prefix + (cand.replace("/", "\\") if uses_backslash else cand)
    return raw


def _find_version_dirs_deepest_first(produced_root: Path) -> list[Path]:
    if not produced_root.exists():
        return []
    found = [d for d in produced_root.rglob("*") if d.is_dir() and _VERSION_DIR_RE.match(d.name)]
    return sorted(found, key=lambda p: len(p.parts), reverse=True)


def align_database(
    db_path: Path,
    *,
    backup: bool = False,
    dry_run: bool = False,
    migrate_folders: bool = False,
    rename_version_dirs: bool = False,
    extra_owners: dict[str, str] | None = None,
) -> dict:
    db_path = db_path.expanduser().resolve(strict=True)
    project_root = db_path.parent.parent if db_path.parent.name.lower() == ".almond" else db_path.parent
    produced_root = project_root / ".almond" / "produced"

    pre_files, pre_bytes = _tree_stats(produced_root)
    report: dict = {
        "db_path": str(db_path),
        "project_root": str(project_root),
        "dry_run": dry_run,
        "backup_path": None,
        "added_column": False,
        "assigned_ids": 0,
        "pre_produced_files": pre_files,
        "pre_produced_bytes": pre_bytes,
        "planned_top_moves": [],
        "planned_version_renames": [],
        "unmapped_top_dirs": [],
        "collisions": [],
    }

    uri = db_path.as_uri() + ("?mode=ro" if dry_run else "")
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        cols = [dict(r) for r in conn.execute("PRAGMA table_info(project_files)")]
        col_names = {c["name"] for c in cols}
        if any(c["name"] == "file_id" and c["pk"] for c in cols):
            raise ValueError("Database uses legacy file_id PRIMARY KEY schema; run standard key migration first.")

        pre_missing = _audit_refs(conn, project_root)
        report["pre_missing_refs_count"] = len(pre_missing)
        report["pre_missing_refs"] = pre_missing

        # Deterministic planned file_ids (reuse existing if present).
        file_id_map: dict[str, str] = {}
        for row in conn.execute("SELECT file_name" + (", file_id" if "file_id" in col_names else "") + " FROM project_files"):
            existing_id = (row["file_id"] if "file_id" in col_names else None) or ""
            file_id_map[row["file_name"]] = existing_id.strip() or str(uuid.uuid4())
            if not existing_id.strip():
                report["assigned_ids"] += 1
        report["added_column"] = "file_id" not in col_names

        # Build top-level folder move plan (flat .almond/produced/<name> -> .almond/produced/<file_id>/<name>).
        prefix_map: dict[str, str] = {}
        known_file_ids = {fid.lower() for fid in file_id_map.values()}
        if migrate_folders:
            plans = conn.execute(
                """SELECT p.plan_id, p.artifact_dir,
                          (SELECT f.file_name FROM generation_plan_files pf
                           JOIN project_files f ON f.file_name = pf.file_name
                           WHERE pf.plan_id = p.plan_id ORDER BY pf.position LIMIT 1) AS primary_file
                   FROM generation_plans p
                   WHERE p.artifact_dir IS NOT NULL AND trim(p.artifact_dir) != ''"""
            ).fetchall()

            top_owner: dict[str, str] = {}
            for plan in plans:
                norm_dir = plan["artifact_dir"].replace("\\", "/").rstrip("/")
                if not norm_dir.startswith(_PRODUCED_MARKER):
                    continue
                tail = norm_dir[len(_PRODUCED_MARKER):]
                top = tail.split("/", 1)[0]
                if top.lower() in known_file_ids and _UUID_RE.match(top):
                    continue
                pfile = plan["primary_file"]
                if not pfile or pfile not in file_id_map:
                    continue
                fid = file_id_map[pfile]
                if top in top_owner and top_owner[top] != fid:
                    report["collisions"].append({"type": "conflicting_file_owner", "top_dir": top, "fids": [top_owner[top], fid]})
                else:
                    top_owner[top] = fid

            for folder_name, fname in (extra_owners or {}).items():
                if fname not in file_id_map:
                    raise ValueError(f"Unknown project file in --extra-owner: {fname}")
                fid = file_id_map[fname]
                if folder_name in top_owner and top_owner[folder_name] != fid:
                    report["collisions"].append({"type": "conflicting_extra_owner", "top_dir": folder_name, "fids": [top_owner[folder_name], fid]})
                else:
                    top_owner[folder_name] = fid

            if produced_root.exists():
                for child in sorted(produced_root.iterdir()):
                    if not child.is_dir():
                        report["unmapped_top_dirs"].append(f"[FILE] {child.name}")
                        continue
                    if child.name.lower() in known_file_ids and _UUID_RE.match(child.name):
                        continue
                    if child.name not in top_owner:
                        report["unmapped_top_dirs"].append(child.name)

            for top, fid in sorted(top_owner.items()):
                old_rel = f"{_PRODUCED_MARKER}{top}"
                new_rel = f"{_PRODUCED_MARKER}{fid}/{top}"
                src = project_root / old_rel
                dst = project_root / new_rel
                if dst.exists() and src.exists():
                    report["collisions"].append({"type": "dst_exists", "old": old_rel, "new": new_rel})
                prefix_map[old_rel] = new_rel
                report["planned_top_moves"].append({"old": old_rel, "new": new_rel, "src_exists": src.exists()})

        if rename_version_dirs:
            for vd in _find_version_dirs_deepest_first(produced_root):
                m = _VERSION_DIR_RE.match(vd.name)
                if not m:
                    continue
                new_name = f"{int(m.group(1)):02d}"
                dst = vd.with_name(new_name)
                rel_old = vd.relative_to(project_root).as_posix()
                rel_new = dst.relative_to(project_root).as_posix()
                if dst.exists():
                    report["collisions"].append({"type": "version_dst_exists", "old": rel_old, "new": rel_new})
                report["planned_version_renames"].append({"old": rel_old, "new": rel_new})

        pv_cols = {r[1] for r in conn.execute("PRAGMA table_info(plan_versions)")}
        has_artifact_refs = "artifact_refs_json" in pv_cols
        existing_uuid_top_map = _build_existing_uuid_top_map(produced_root, known_file_ids)
        plan_primary_fid: dict[str, str] = {}
        for prow in conn.execute(
            """SELECT pf.plan_id, pf.file_name FROM generation_plan_files pf
               ORDER BY pf.plan_id, pf.position"""
        ):
            if prow["plan_id"] not in plan_primary_fid and prow["file_name"] in file_id_map:
                plan_primary_fid[prow["plan_id"]] = file_id_map[prow["file_name"]]

        if dry_run:
            report["ok"] = (len(report["unmapped_top_dirs"]) == 0 and len(report["collisions"]) == 0)
            return report

        if report["unmapped_top_dirs"] or report["collisions"]:
            raise RuntimeError(
                f"Migration aborted by preflight guard: unmapped={report['unmapped_top_dirs']}, collisions={report['collisions']}"
            )

    if backup:
        backup_path = db_path.with_suffix(db_path.suffix + ".before_file_id")
        shutil.copy2(db_path, backup_path)
        report["backup_path"] = str(backup_path)

    moved_pairs: list[tuple[Path, Path]] = []
    try:
        # 1. Perform filesystem moves (top-level <file_id>/ first, then deepest-first Version_NN -> NN).
        if migrate_folders:
            for move in report["planned_top_moves"]:
                src = project_root / move["old"]
                dst = project_root / move["new"]
                if src.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    src.rename(dst)
                    moved_pairs.append((src, dst))

        renamed_version_count = 0
        if rename_version_dirs:
            for vd in _find_version_dirs_deepest_first(produced_root):
                m = _VERSION_DIR_RE.match(vd.name)
                if not m:
                    continue
                dst = vd.with_name(f"{int(m.group(1)):02d}")
                if dst.exists():
                    raise RuntimeError(f"Version rename collision: {vd} -> {dst}")
                vd.rename(dst)
                moved_pairs.append((vd, dst))
                renamed_version_count += 1
        report["renamed_version_dirs"] = renamed_version_count

        # 2. Apply DB updates inside a single transaction.
        with closing(sqlite3.connect(db_path)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            if "file_id" not in col_names:
                conn.execute("ALTER TABLE project_files ADD COLUMN file_id TEXT")
            for fname, fid in file_id_map.items():
                conn.execute("UPDATE project_files SET file_id = ? WHERE file_name = ? AND (file_id IS NULL OR trim(file_id) = '')", (fid, fname))
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_project_files_file_id ON project_files(file_id)")

            if migrate_folders or rename_version_dirs:
                for row in conn.execute("SELECT plan_id, artifact_dir FROM generation_plans WHERE artifact_dir IS NOT NULL AND trim(artifact_dir) != ''").fetchall():
                    new_dir = _rewrite_ref_string(row["artifact_dir"], prefix_map, rename_versions=rename_version_dirs)
                    if new_dir != row["artifact_dir"]:
                        conn.execute("UPDATE generation_plans SET artifact_dir = ? WHERE plan_id = ?", (new_dir, row["plan_id"]))

                pv_ref_cols = [c for c in ("input_refs_json", "output_refs_json", "artifact_refs_json") if c in pv_cols]
                pv_select = ", ".join(["plan_id", "version_no", "artifact_dir", *pv_ref_cols])
                for ver in conn.execute(f"SELECT {pv_select} FROM plan_versions").fetchall():
                    updates = {}
                    plan_fid = plan_primary_fid.get(ver["plan_id"], "")
                    if ver["artifact_dir"] and ver["artifact_dir"].strip():
                        new_vdir = _resolve_stale_ref(
                            ver["artifact_dir"],
                            prefix_map,
                            rename_versions=rename_version_dirs,
                            project_root=project_root,
                            uuid_top_map=existing_uuid_top_map,
                            plan_file_id=plan_fid,
                        )
                        if new_vdir != ver["artifact_dir"]:
                            updates["artifact_dir"] = new_vdir
                    for col in pv_ref_cols:
                        raw = ver[col]
                        if not raw:
                            continue
                        items = json.loads(raw)
                        if isinstance(items, list):
                            new_items = [
                                _resolve_stale_ref(
                                    x,
                                    prefix_map,
                                    rename_versions=rename_version_dirs,
                                    project_root=project_root,
                                    uuid_top_map=existing_uuid_top_map,
                                    plan_file_id=plan_fid,
                                )
                                if isinstance(x, str)
                                else x
                                for x in items
                            ]
                            if new_items != items:
                                updates[col] = json.dumps(new_items, ensure_ascii=False)
                    if updates:
                        sets = ", ".join(f"{k}=?" for k in updates)
                        conn.execute(
                            f"UPDATE plan_versions SET {sets} WHERE plan_id=? AND version_no=?",
                            (*updates.values(), ver["plan_id"], ver["version_no"]),
                        )

            integrity = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
            fk_issues = [tuple(r) for r in conn.execute("PRAGMA foreign_key_check").fetchall()]
            if integrity != ["ok"]:
                raise RuntimeError(f"PRAGMA integrity_check failed: {integrity}")
            if fk_issues:
                raise RuntimeError(f"PRAGMA foreign_key_check failed: {fk_issues}")

            post_missing = _audit_refs(conn, project_root)
            conn.commit()
    except Exception:
        # Best-effort rollback of filesystem moves in reverse order.
        for src, dst in reversed(moved_pairs):
            if dst.exists() and not src.exists():
                dst.rename(src)
        raise

    post_files, post_bytes = _tree_stats(produced_root)
    remaining_flat = []
    if migrate_folders and produced_root.exists():
        for child in sorted(produced_root.iterdir()):
            if not (child.is_dir() and child.name.lower() in known_file_ids and _UUID_RE.match(child.name)):
                remaining_flat.append(child.name)
    remaining_version_dirs = [str(d.relative_to(project_root).as_posix()) for d in _find_version_dirs_deepest_first(produced_root)] if rename_version_dirs else []

    pre_missing_keys = {(m["table"], m["id"], m["col"]) for m in report["pre_missing_refs"]}
    newly_broken = [m for m in post_missing if (m["table"], m["id"], m["col"]) not in pre_missing_keys]

    report.update({
        "integrity_check": integrity,
        "foreign_key_check": fk_issues,
        "post_produced_files": post_files,
        "post_produced_bytes": post_bytes,
        "file_count_parity": pre_files == post_files,
        "byte_parity": pre_bytes == post_bytes,
        "remaining_flat_dirs": remaining_flat,
        "remaining_version_dirs": remaining_version_dirs,
        "post_missing_refs_count": len(post_missing),
        "newly_broken_refs": newly_broken,
    })
    if not (
        report["file_count_parity"]
        and report["byte_parity"]
        and not remaining_flat
        and not remaining_version_dirs
        and not newly_broken
    ):
        raise RuntimeError(f"Post-migration strict audit failed: {json.dumps(report, ensure_ascii=False)}")
    report["ok"] = True
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Align project_files with UUID file_id and migrate produced/ folders.")
    parser.add_argument("--db", required=True, type=Path, help="Path to scene.sqlite3")
    parser.add_argument("--backup", action="store_true", help="Create .before_file_id copy before modifying DB")
    parser.add_argument("--dry-run", action="store_true", help="Preview moves and check collisions without modifying anything")
    parser.add_argument("--migrate-folders", action="store_true", help="Move flat produced/<dir> folders under <file_id>/")
    parser.add_argument("--rename-version-dirs", action="store_true", help="Rename Version_NN folders to pure numeric NN (01, 02...)")
    parser.add_argument("--extra-owner", action="append", default=[], help="Explicit mapping folder=file_name for orphan top-level produced/ dirs")
    args = parser.parse_args(argv)
    extra_owners: dict[str, str] = {}
    for entry in args.extra_owner:
        if "=" not in entry:
            parser.error(f"--extra-owner must be folder=file_name: {entry}")
        folder_name, fname = entry.split("=", 1)
        extra_owners[folder_name.strip()] = fname.strip()
    print(json.dumps(
        align_database(
            args.db,
            backup=args.backup,
            dry_run=args.dry_run,
            migrate_folders=args.migrate_folders,
            rename_version_dirs=args.rename_version_dirs,
            extra_owners=extra_owners,
        ),
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
