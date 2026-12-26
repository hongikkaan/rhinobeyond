"""Tests for B5 & Wave-2: project_files.file_id (UUID), <file_id>/<plan_id>/<NN> nesting, and strict migration."""
from contextlib import closing
import json
import sqlite3
from uuid import UUID

from rhinobeyond.plan.align_project_file_ids import align_database
from rhinobeyond.plan.migrate_plan_folders import _canonical_plan_dirs
from rhinobeyond.plan.workspace import hierarchical_plan_dir, version_folder_name
from rhinobeyond.scene.schema import _is_legacy_file_id_pk


def _create_current_schema_without_file_id(db_path):
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """CREATE TABLE project_files(
                file_name TEXT PRIMARY KEY NOT NULL COLLATE NOCASE,
                description TEXT,
                registered INTEGER NOT NULL CHECK(registered IN (0,1)),
                required_attachments_json TEXT NOT NULL DEFAULT '[]',
                notes TEXT
            )"""
        )
        conn.execute(
            """CREATE TABLE generation_plans(
                plan_id TEXT PRIMARY KEY,
                artifact_dir TEXT,
                parent_plan_json TEXT NOT NULL DEFAULT '[]'
            )"""
        )
        conn.execute(
            """CREATE TABLE generation_plan_files(
                plan_id TEXT NOT NULL REFERENCES generation_plans(plan_id) ON DELETE CASCADE,
                file_name TEXT NOT NULL REFERENCES project_files(file_name) ON DELETE RESTRICT,
                position INTEGER NOT NULL,
                PRIMARY KEY(plan_id, file_name)
            )"""
        )
        conn.execute(
            """CREATE TABLE plan_versions(
                plan_id TEXT NOT NULL,
                version_no INTEGER NOT NULL,
                artifact_dir TEXT,
                input_refs_json TEXT NOT NULL DEFAULT '[]',
                output_refs_json TEXT NOT NULL DEFAULT '[]',
                artifact_refs_json TEXT NOT NULL DEFAULT '[]',
                PRIMARY KEY(plan_id, version_no)
            )"""
        )
        conn.execute("INSERT INTO project_files VALUES('museum.3dm', NULL, 1, '[]', NULL)")
        conn.execute("INSERT INTO generation_plans VALUES('plan_old', '.rhinobeyond/produced/plan_old', '[]')")
        conn.execute("INSERT INTO generation_plan_files VALUES('plan_old', 'museum.3dm', 0)")
        conn.execute(
            "INSERT INTO plan_versions VALUES('plan_old', 1, '.rhinobeyond/produced/plan_old/Version_01', ?, ?, ?)",
            (
                json.dumps(["file: .rhinobeyond/produced/plan_old/Version_01/old.pdf"]),
                json.dumps(["modeling/.rhinobeyond/produced/plan_old/Version_01/old.pdf"]),
                json.dumps(["file: .rhinobeyond/produced/plan_old/Version_01/old.pdf"]),
            ),
        )


def test_file_id_align_dry_run_migrate_and_rename_versions(tmp_path):
    assert version_folder_name(1) == "01"
    assert version_folder_name(12) == "12"

    project_root = tmp_path / "proj"
    rhinobeyond = project_root / ".rhinobeyond"
    old_dir = rhinobeyond / "produced" / "plan_old" / "Version_01"
    old_dir.mkdir(parents=True)
    pdf_bytes = b"%PDF-1.4 sample"
    (old_dir / "old.pdf").write_bytes(pdf_bytes)
    db_path = rhinobeyond / "scene.sqlite3"
    _create_current_schema_without_file_id(db_path)

    # Dry-run leaves DB and filesystem untouched.
    dry = align_database(db_path, dry_run=True, migrate_folders=True, rename_version_dirs=True)
    assert dry["ok"] is True
    assert len(dry["planned_top_moves"]) == 1
    assert len(dry["planned_version_renames"]) == 1
    assert old_dir.exists()

    # Without file_id column, runtime falls back cleanly to flat path and does not alter schema.
    with closing(sqlite3.connect(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        assert not _is_legacy_file_id_pk(conn)
        conn.execute("INSERT INTO generation_plans VALUES('plan_new', '', '[]')")
        conn.execute("INSERT INTO generation_plan_files VALUES('plan_new', 'museum.3dm', 0)")
        assert hierarchical_plan_dir(conn, "plan_new") == ".rhinobeyond/produced/plan_new"

    # Full migration (5-2 + W2-1 + W3-1) with backup and strict parity checks.
    report = align_database(db_path, backup=True, migrate_folders=True, rename_version_dirs=True)
    assert report["ok"] is True
    assert report["added_column"] is True
    assert report["assigned_ids"] == 1
    assert report["file_count_parity"] is True
    assert report["byte_parity"] is True
    assert report["remaining_flat_dirs"] == []
    assert report["remaining_version_dirs"] == []
    assert report["newly_broken_refs"] == []
    assert report["integrity_check"] == ["ok"]
    assert report["foreign_key_check"] == []
    assert (db_path.with_suffix(".sqlite3.before_file_id")).exists()

    with closing(sqlite3.connect(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        assert not _is_legacy_file_id_pk(conn)
        file_id = conn.execute("SELECT file_id FROM project_files WHERE file_name='museum.3dm'").fetchone()[0]
        assert UUID(file_id).int != 0
        migrated_pdf = rhinobeyond / "produced" / file_id / "plan_old" / "01" / "old.pdf"
        assert migrated_pdf.read_bytes() == pdf_bytes
        row = conn.execute("SELECT artifact_dir, input_refs_json, output_refs_json, artifact_refs_json FROM plan_versions WHERE plan_id='plan_old'").fetchone()
        assert row["artifact_dir"] == f".rhinobeyond/produced/{file_id}/plan_old/01"
        assert json.loads(row["input_refs_json"]) == [f"file: .rhinobeyond/produced/{file_id}/plan_old/01/old.pdf"]
        assert json.loads(row["output_refs_json"]) == [f"modeling/.rhinobeyond/produced/{file_id}/plan_old/01/old.pdf"]
        assert json.loads(row["artifact_refs_json"]) == [f"file: .rhinobeyond/produced/{file_id}/plan_old/01/old.pdf"]
        conn.execute("INSERT INTO generation_plans VALUES('plan_new', '', '[]')")
        conn.execute("INSERT INTO generation_plan_files VALUES('plan_new', 'museum.3dm', 0)")
        assert hierarchical_plan_dir(conn, "plan_new") == f".rhinobeyond/produced/{file_id}/plan_new"

        # Verify migrate_plan_folders._canonical_plan_dirs matches <file_id>/ hierarchy.
        plan_rows = conn.execute("SELECT plan_id, artifact_dir, parent_plan_json FROM generation_plans").fetchall()
        canon = _canonical_plan_dirs(plan_rows, primary_file_ids={"plan_old": file_id, "plan_new": file_id})
        assert canon["plan_new"] == f".rhinobeyond/produced/{file_id}/plan_new"


def test_file_id_align_repairs_stale_artifact_refs_on_already_migrated_db(tmp_path):
    project_root = tmp_path / "proj"
    rhinobeyond = project_root / ".rhinobeyond"
    file_id = "11111111-2222-3333-4444-555555555555"
    target_dir = rhinobeyond / "produced" / file_id / "plan_old" / "01"
    target_dir.mkdir(parents=True)
    (target_dir / "note.md").write_text("ok", encoding="utf-8")
    db_path = rhinobeyond / "scene.sqlite3"
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute(
            """CREATE TABLE project_files(
                file_name TEXT PRIMARY KEY NOT NULL COLLATE NOCASE,
                file_id TEXT UNIQUE,
                description TEXT,
                registered INTEGER NOT NULL CHECK(registered IN (0,1)),
                required_attachments_json TEXT NOT NULL DEFAULT '[]',
                notes TEXT
            )"""
        )
        conn.execute("CREATE TABLE generation_plans(plan_id TEXT PRIMARY KEY, artifact_dir TEXT, parent_plan_json TEXT NOT NULL DEFAULT '[]')")
        conn.execute("CREATE TABLE generation_plan_files(plan_id TEXT NOT NULL, file_name TEXT NOT NULL, position INTEGER NOT NULL, PRIMARY KEY(plan_id, file_name))")
        conn.execute("CREATE TABLE plan_versions(plan_id TEXT NOT NULL, version_no INTEGER NOT NULL, artifact_dir TEXT, input_refs_json TEXT NOT NULL DEFAULT '[]', output_refs_json TEXT NOT NULL DEFAULT '[]', artifact_refs_json TEXT NOT NULL DEFAULT '[]', PRIMARY KEY(plan_id, version_no))")
        conn.execute("INSERT INTO project_files VALUES('museum.3dm', ?, NULL, 1, '[]', NULL)", (file_id,))
        conn.execute("INSERT INTO generation_plans VALUES('plan_old', ?, '[]')", (f".rhinobeyond/produced/{file_id}/plan_old",))
        conn.execute("INSERT INTO generation_plan_files VALUES('plan_old', 'museum.3dm', 0)")
        conn.execute(
            "INSERT INTO plan_versions VALUES('plan_old', 1, ?, '[]', '[]', ?)",
            (f".rhinobeyond/produced/{file_id}/plan_old/01", json.dumps(["file: .rhinobeyond/produced/plan_old/Version_01/note.md"])),
        )

    report = align_database(db_path, backup=False, migrate_folders=True, rename_version_dirs=True)
    assert report["ok"] is True
    assert report["backup_path"] is None
    assert report["post_missing_refs_count"] == 0
    with closing(sqlite3.connect(db_path)) as conn:
        val = json.loads(conn.execute("SELECT artifact_refs_json FROM plan_versions WHERE plan_id='plan_old'").fetchone()[0])
        assert val == [f"file: .rhinobeyond/produced/{file_id}/plan_old/01/note.md"]
