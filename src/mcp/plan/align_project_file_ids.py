"""Explicit offline CLI to add project_files.file_id (UUID), migrate produced/ folders under <file_id>/,
and optionally rename Version_NN -> NN with strict pre/post integrity & byte-parity auditing.

Never runs automatically at runtime.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sqlite3
import uuid

from rhinobeyond.plan.maintenance import FILE_ID, component, locations, maintenance

_PRODUCED_MARKER = ".rhinobeyond/produced/"
_VERSION_DIR_RE = re.compile(r"^Version_(\d+)$", re.IGNORECASE)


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
    """Split a ref string into (prefix, produced_rel_path_fwd, suffix) or None if it has no .rhinobeyond/produced/."""
    if not isinstance(raw, str):
        return None
    if re.match(r"^(layout|named view):", raw, re.I):
        return None
    idx_fwd = raw.lower().find(_PRODUCED_MARKER)
    idx_bwd = raw.lower().find(".rhinobeyond\\produced\\")
    if idx_fwd >= 0 and (idx_bwd < 0 or idx_fwd < idx_bwd):
        idx = idx_fwd
    elif idx_bwd >= 0:
        idx = idx_bwd
    else:
        return None
    prefix = raw[:idx]
    rest = raw[idx:]
    # Trim trailing prose/whitespace/brackets if any (e.g., "file: .rhinobeyond/produced/a.pdf (note)")
    norm_rest = rest.replace("\\", "/")
    return prefix, norm_rest, ""


def _resolve_ref_to_path(raw: str, project_root: Path) -> Path | None:
    """Resolve a DB ref string referencing .rhinobeyond/produced/ into a local Path (None if not a produced ref)."""
    parts = _extract_produced_rel(raw)
    if parts is None:
        return None
    _, norm_rest, _ = parts
    # Strip any trailing parenthetical annotation like " (9매 A4)" if present.
    cleaned = norm_rest.strip().strip('"').strip("'")
    return project_root / cleaned


def _reference_exists(raw: str, path: Path) -> bool:
    if re.match(r"^(?:file|파일):", raw, re.I):
        return path.is_file()
    return path.exists()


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
                if p is not None and not _reference_exists(item, p):
                    missing.append({"table": "plan_versions", "id": f"{row['plan_id']}:v{row['version_no']}", "col": col, "path": item})
    return missing


def _plan_reference_updates(conn, root, inventory, pairs, file_ids, rename_versions, collisions):
    """Resolve references once against the preflight snapshot, before any rename or SQL update."""
    owners = {}
    ids = {name.casefold(): fid for name, fid in file_ids.items()}
    for pid, name in conn.execute(
        "SELECT plan_id, file_name FROM generation_plan_files ORDER BY plan_id, position"
    ):
        owners.setdefault(pid, ids[name.casefold()])

    # Moves run deepest first. A version and its containing plan may both move.
    moves = dict(pairs)

    def destination(path):
        result = path
        for parent in (path, *path.parents):
            if parent in moves:
                result = moves[parent] / result.relative_to(parent)
        return result

    def spellings(path):
        for item in {path, destination(path)}:
            rel = item.relative_to(root)
            yield rel
            if len(rel.parts) > 3 and FILE_ID.fullmatch(rel.parts[2]):
                yield Path(*rel.parts[:2], *rel.parts[3:])

    # Normalize only registered version directories, never arbitrary descendants.
    boundaries = {root / directory: (pid, None) for pid, directory in
                  conn.execute("SELECT plan_id, artifact_dir FROM generation_plans") if directory}
    version_aliases = set()
    for pid, number, directory in conn.execute("SELECT plan_id, version_no, artifact_dir FROM plan_versions"):
        if not directory:
            continue
        boundaries[root / directory] = (pid, number)
        if rename_versions:
            for alias in spellings(root / directory):
                version_aliases.add(alias.with_name(f"{number:02d}"))

    def owned_by(source, pid, number):
        # A nested plan starts a new ownership boundary even below a version.
        registration = next((boundaries[p] for p in (source, *source.parents) if p in boundaries), None)
        owner = owners.get(pid)
        top = destination(source).relative_to(root).parts[2]
        return (registration == (pid, number) and owner is not None
                and (not FILE_ID.fullmatch(top) or top.lower() == owner.lower()))

    def key(rel):
        for part in (rel, *rel.parents):
            match = _VERSION_DIR_RE.fullmatch(part.name)
            if match:
                numeric = part.with_name(f"{int(match[1]):02d}")
                if numeric in version_aliases:
                    return numeric / rel.relative_to(part)
        return rel

    # A flat name is a lookup hint only, never proof of ownership.
    candidates = None

    def lookup(rel):
        nonlocal candidates
        if candidates is None:
            candidates = {}
            for source in inventory:
                for alias in spellings(source):
                    candidates.setdefault(key(alias), set()).add(source)
        return candidates.get(key(rel))

    def rewrite(raw, row=None, column=None, index=None):
        parts = _extract_produced_rel(raw)
        if not parts:
            return raw
        prefix, rel, _ = parts
        original = root / rel
        if original in inventory:
            # Preserve real cross-plan references, including those moved by this command.
            source = original
        else:
            if row is None:
                raise ValueError(f"Managed directory absent from inventory: {rel}")
            matches = lookup(Path(rel))
            if not matches:
                return raw
            pid = row["plan_id"]
            source = next(iter(matches)) if len(matches) == 1 else None
            if source is None or not owned_by(source, pid, row["version_no"]):
                paths = sorted(matches)
                collisions.append({
                    "type": "unproven_reference", "table": "plan_versions",
                    "plan_id": pid, "version_no": row["version_no"], "column": column,
                    "index": index, "path": raw,
                    "candidates": [p.relative_to(root).as_posix() for p in paths],
                    "targets": [destination(p).relative_to(root).as_posix() for p in paths],
                })
                return raw
            # Check kind only after ambiguity and ownership, and only for recovery.
            if not _reference_exists(raw, source):
                return raw
        target = destination(source)
        if target == original:
            return raw
        updated = target.relative_to(root).as_posix()
        if raw[len(prefix):].startswith(".rhinobeyond\\"):
            updated = updated.replace("/", "\\")
        return prefix + updated

    plans = []
    for pid, directory in conn.execute("SELECT plan_id, artifact_dir FROM generation_plans"):
        updated = rewrite(directory)
        if directory != updated:
            plans.append((updated, pid))

    versions = []
    for row in conn.execute("SELECT * FROM plan_versions"):
        changes = {}
        updated = rewrite(row["artifact_dir"])
        if updated != row["artifact_dir"]:
            changes["artifact_dir"] = updated
        for column in ("input_refs_json", "output_refs_json", "artifact_refs_json"):
            items = json.loads(row[column])
            values = [rewrite(item, row, column, i) for i, item in enumerate(items)]
            if values != items:
                changes[column] = json.dumps(values, ensure_ascii=False)
        if changes:
            versions.append((row["plan_id"], row["version_no"], changes))
    return plans, versions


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
    project_root, db_path = locations(db_path)
    if extra_owners and (not migrate_folders or len({component(k).casefold() for k in extra_owners}) != len(extra_owners)):
        raise ValueError("Use distinct --extra-owner folders with --migrate-folders")
    with maintenance(db_path, dry_run) as (conn, moves):
        produced_root = moves.produced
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

        # Build top-level folder move plan (flat .rhinobeyond/produced/<name> -> .rhinobeyond/produced/<file_id>/<name>).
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
                if top.lower() in known_file_ids and FILE_ID.fullmatch(top):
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
                if (component(folder_name).casefold() in known_file_ids or FILE_ID.fullmatch(folder_name)
                        or not (produced_root / folder_name).is_dir()):
                    raise ValueError(f"Invalid --extra-owner folder: {folder_name}")
                component(fname)
                if fname not in file_id_map:
                    raise ValueError(f"Unknown project file in --extra-owner: {fname}")
                fid = file_id_map[fname]
                if folder_name.casefold() in {top.casefold() for top in top_owner}:
                    raise ValueError(f"Duplicate owner: {folder_name}")
                top_owner[folder_name] = fid

            if produced_root.exists():
                for child in sorted(produced_root.iterdir()):
                    if not child.is_dir():
                        report["unmapped_top_dirs"].append(f"[FILE] {child.name}")
                        continue
                    if child.name.lower() in known_file_ids and FILE_ID.fullmatch(child.name):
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
                report["planned_top_moves"].append({"old": old_rel, "new": new_rel, "src_exists": src.exists()})

        if rename_version_dirs:
            managed_versions = {
                project_root / row[0] for row in conn.execute("SELECT artifact_dir FROM plan_versions") if row[0]
            }
            for vd in _find_version_dirs_deepest_first(produced_root):
                if vd not in managed_versions:
                    raise ValueError(f"Version directory is not owned by a plan version: {vd}")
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

        pairs = [(project_root / entry["old"], project_root / entry["new"])
                 for entry in report["planned_version_renames"] + report["planned_top_moves"]]
        if not report["collisions"]:
            moves.preflight(pairs)
        plan_updates, version_updates = [], []
        if migrate_folders or rename_version_dirs:
            plan_updates, version_updates = _plan_reference_updates(
                conn, project_root, moves.expected, pairs, file_id_map, rename_version_dirs, report["collisions"]
            )
        if dry_run:
            report["ok"] = (len(report["unmapped_top_dirs"]) == 0 and len(report["collisions"]) == 0)
            return report

        if report["unmapped_top_dirs"] or report["collisions"]:
            raise RuntimeError(
                f"Migration aborted by preflight guard: unmapped={report['unmapped_top_dirs']}, collisions={report['collisions']}"
            )

        if backup:
            report["backup_path"] = moves.backup(db_path, db_path.with_suffix(db_path.suffix + ".before_file_id"))

        # Rename versions before moving their containing plan, reversing that order on failure.
        for src, dst in pairs:
            moves.move(src, dst)
        report["renamed_version_dirs"] = len(report["planned_version_renames"])

        if "file_id" not in col_names:
            conn.execute("ALTER TABLE project_files ADD COLUMN file_id TEXT")
        for fname, fid in file_id_map.items():
            conn.execute("UPDATE project_files SET file_id = ? WHERE file_name = ? AND (file_id IS NULL OR trim(file_id) = '')", (fid, fname))
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_project_files_file_id ON project_files(file_id)")

        for directory, pid in plan_updates:
            conn.execute("UPDATE generation_plans SET artifact_dir = ? WHERE plan_id = ?", (directory, pid))
        for pid, number, updates in version_updates:
            sets = ", ".join(f"{k}=?" for k in updates)
            conn.execute(
                f"UPDATE plan_versions SET {sets} WHERE plan_id=? AND version_no=?",
                (*updates.values(), pid, number),
            )

        integrity = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
        fk_issues = [tuple(r) for r in conn.execute("PRAGMA foreign_key_check").fetchall()]
        if integrity != ["ok"]:
            raise RuntimeError(f"PRAGMA integrity_check failed: {integrity}")
        if fk_issues:
            raise RuntimeError(f"PRAGMA foreign_key_check failed: {fk_issues}")

        post_missing = _audit_refs(conn, project_root)

        post_files, post_bytes = _tree_stats(produced_root)
        remaining_flat = []
        if migrate_folders and produced_root.exists():
            for child in sorted(produced_root.iterdir()):
                if not (child.is_dir() and child.name.lower() in known_file_ids and FILE_ID.fullmatch(child.name)):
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
        if not folder_name.strip() or not fname.strip() or folder_name.strip().casefold() in {
            name.casefold() for name in extra_owners
        }:
            parser.error("Empty or duplicate --extra-owner")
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
