import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace

import pytest
from fastmcp import FastMCP

from almond_mcp.plan.tools import register
from almond_mcp.retrieval_store import AlmondStore


def test_independent_plan_files(tmp_path):
    database = tmp_path / 'project.sqlite3'
    store = AlmondStore(database)
    for name in ('Hall.3dm', 'Entry.3dm'):
        store.upsert_project_file(name)
    phase = store.create_phase('Survey')
    plan = store.create_plan('Inspect hall', phase_id=phase['phase_id'],
                             file_name=['entry.3dm', 'Hall.3dm', 'Entry.3dm'])
    plan_id = plan['plan_id']
    assert plan['file_name'] == ['Entry.3dm', 'Hall.3dm']
    assert store.create_plan('Independent', phase_id=phase['phase_id'])['file_name'] == []

    # Detaching a Plan from its Phase must preserve its canonical filenames.
    assert not store.edit_plan(plan_id, file_name=['entry.3dm', 'hall.3dm']).changed
    assert store.edit_plan(plan_id, phase_id='').record['file_name'] == plan['file_name']


def test_migrate_phase_file_targets(tmp_path, call_tool):
    database = tmp_path / 'project.sqlite3'
    store = AlmondStore(database)
    files = ['Existing.3dm', 'Proposed.3dm']
    for name in [*files, 'Site.3dm']:
        store.upsert_project_file(name)
    phase_id = store.create_phase('Alternatives')['phase_id']
    empty_id = store.create_phase('Future work')['phase_id']
    scene = store.create_scene('Proposal', file_name=files[1])
    existing = store.create_plan('대상 파일: Existing.3dm\nExisting.3dm 평면을 수정한다.\nProposed.3dm은 수정 대상에서 제외',
                                 phase_id=phase_id, scene_id=scene['scene_id'])
    proposed = store.create_plan('Inspect proposal geometry', phase_id=phase_id, scene_id=scene['scene_id'])
    store.update_plan_step(proposed['plan_id'], proposed['steps'][0]['step_id'], takeaways='대상 파일: Proposed.3dm')
    proposed = store.get_plan(proposed['plan_id'])
    moved_scene = store.create_plan('Survey existing geometry', phase_id=phase_id, scene_id=scene['scene_id'])
    both = store.create_plan('대상 파일: Proposed.3dm\n대상 파일: Existing.3dm', phase_id=phase_id)
    excluded = store.create_plan('대상 파일: Existing.3dm\n대상 파일: Proposed.3dm\nProposed.3dm은 수정 대상에서 제외')
    unclear = store.create_plan('Compare to Existing.3dm for reference', phase_id=phase_id)
    unphased = store.create_plan('대상 모델: Site.3dm')
    outside_phase = store.create_plan('Target file: Site.3dm', phase_id=phase_id)
    copies = store.create_plan('Export presentation copies', phase_id=phase_id)
    store.update_plan_step(copies['plan_id'], copies['steps'][0]['step_id'],
                           input_refs=['Existing.3dm'], output_refs=['exports/Proposed.3dm'])
    copies = store.get_plan(copies['plan_id'])
    source_model = str(tmp_path / 'source' / 'Site.3dm')
    edited = store.create_plan('Save repaired original')
    store.update_plan_step(edited['plan_id'], edited['steps'][0]['step_id'], output_refs=[source_model])
    edited = store.get_plan(edited['plan_id'])
    conflict = store.create_plan('대상 파일: Existing.3dm')
    store.update_plan_step(conflict['plan_id'], conflict['steps'][0]['step_id'], output_refs=[source_model])
    conflict = store.get_plan(conflict['plan_id'])

    # Reproduce the preceding on-disk contract including an immutable revision
    # from before Plan file assignments could be recorded.
    with closing(sqlite3.connect(database)) as db, db:
        db.execute('DROP TABLE generation_plan_files')
        db.execute('DROP TABLE _legacy_phase_file_candidates')
        db.execute('''CREATE TABLE generation_phase_files(
            phase_id TEXT REFERENCES generation_phases(phase_id), file_name TEXT REFERENCES project_files(file_name),
            position INTEGER NOT NULL, PRIMARY KEY(phase_id,file_name), UNIQUE(phase_id,position))''')
        db.execute('ALTER TABLE generation_phases ADD COLUMN file_name TEXT REFERENCES project_files(file_name)')
        db.executemany('INSERT INTO generation_phase_files VALUES(?,?,?)',
                       [(owner, name, pos) for owner in (phase_id, empty_id) for pos, name in enumerate(files)])
        db.execute('UPDATE generation_phases SET file_name=?', (files[0],))
        db.execute('INSERT INTO _project_file_locations(file_name,model_path) VALUES(?,?)', ('Site.3dm', source_model))
        db.execute("UPDATE generation_plan_revisions SET snapshot_json=json_remove(snapshot_json,'$.file_name')")

    with ThreadPoolExecutor(max_workers=2) as workers:
        migrated, reopened = workers.map(AlmondStore, [database, database])
    expected = [(existing, files[:1]), (proposed, files[1:]), (both, files[::-1]), (excluded, files[:1]), (unclear, []),
                (unphased, ['Site.3dm']), (outside_phase, ['Site.3dm']), (copies, []),
                (moved_scene, []), (edited, ['Site.3dm']), (conflict, [])]
    for original, matched in expected:
        assert migrated.get_plan(original['plan_id'])['file_name'] == matched
        assert 'file_name' not in migrated.get_plan(original['plan_id'], revision=original['revision'])
        assert reopened.get_plan(original['plan_id'])['revision'] == original['revision'] + int(bool(matched))
    assert migrated.create_plan('New', phase_id=empty_id)['file_name'] == []
    assert migrated.get_phase(empty_id)['legacy_file_candidates'] == files
    assert migrated.get_phase(phase_id)['legacy_file_candidates'] == files

    # Public details expose the original evidence for a manual decision.
    server = FastMCP('Legacy review')
    register(server, SimpleNamespace(retrieval_store=migrated))
    _, detail = call_tool(server, 'plan_05-get', request={
        'target': 'phase', 'phase_id': phase_id, 'include_details': True,
    })
    assert detail['phase']['legacy_file_candidates'] == files

    changed = migrated.edit_plan(existing['plan_id'], file_name=[]).record
    assert AlmondStore(database).get_plan(existing['plan_id']) == changed
    assert [row['file_name'] for row in migrated.list_project_files()['files']] == [*files, 'Site.3dm']


def test_legacy_file_ids_are_preserved(tmp_path):
    database = tmp_path / 'legacy.sqlite3'
    with closing(sqlite3.connect(database)) as db, db:
        db.executescript("""
            CREATE TABLE project_files(file_id TEXT PRIMARY KEY, file_name TEXT NOT NULL);
            CREATE TABLE generation_phases(
                phase_id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, project_file_id TEXT REFERENCES project_files(file_id));
            CREATE TABLE generation_phase_files(
                phase_id TEXT REFERENCES generation_phases(phase_id), file_id TEXT REFERENCES project_files(file_id),
                position INTEGER, PRIMARY KEY(phase_id,file_id), UNIQUE(phase_id,position));
            INSERT INTO project_files VALUES('b','B.3dm'),('a','A.3dm');
            INSERT INTO generation_phases VALUES('phase_legacy','Survey','','2026','2026','b');
            INSERT INTO generation_phase_files VALUES('phase_legacy','a',1),('phase_legacy','b',0);
        """)
    store = AlmondStore(database)
    assert store.get_phase('phase_legacy')['legacy_file_candidates'] == ['B.3dm', 'A.3dm']
    assert store.create_plan('Continue survey', phase_id='phase_legacy')['file_name'] == []


def test_legacy_ledger_backup(tmp_path):
    database = tmp_path / "project.sqlite3"
    model = str(tmp_path / "Hall.3dm")
    # Legacy registries stored geometry on individual rows beside component identities.
    with closing(sqlite3.connect(database)) as db, db:
        db.executescript("""
            CREATE TABLE components (
                component_id TEXT PRIMARY KEY, model_path TEXT NOT NULL,
                rhino_group_id TEXT NOT NULL, name TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                parent_component_id TEXT REFERENCES components(component_id) ON DELETE RESTRICT,
                UNIQUE(component_id, model_path), UNIQUE(model_path, rhino_group_id)
            );
            CREATE TABLE document_objects (
                id INTEGER PRIMARY KEY AUTOINCREMENT, model_path TEXT NOT NULL,
                rhino_guid TEXT NOT NULL, component_id TEXT, object_type TEXT NOT NULL,
                min_x REAL NOT NULL, max_x REAL NOT NULL, min_y REAL NOT NULL, max_y REAL NOT NULL,
                min_z REAL NOT NULL, max_z REAL NOT NULL, observed_at TEXT NOT NULL,
                UNIQUE(model_path, rhino_guid),
                FOREIGN KEY(component_id, model_path) REFERENCES components(component_id, model_path)
            );
        """)
        db.execute("INSERT INTO components VALUES('hall',?,'hall-group','Entrance hall','2026','2026',NULL)", (model,))
        db.execute("""INSERT INTO document_objects VALUES
                   (7,?,'legacy-object','hall','Brep',0,1100,0,2400,0,3500,'2026')""", (model,))

    migrated = AlmondStore(database).get_component("hall")
    assert migrated["name"] == "Entrance hall"
    assert migrated["object_count"] == 1
    assert migrated["bounds_mm"] == [0, 0, 0, 1100, 2400, 3500]
    backup, = tmp_path.glob("project.sqlite3.before-object-retirement-*.bak")
    with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("SELECT name FROM components").fetchall() == [("Entrance hall",)]
        assert db.execute("SELECT id, rhino_guid, component_id FROM document_objects").fetchall() == [(7, "legacy-object", "hall")]
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert AlmondStore(database).get_component("hall") == migrated
    assert list(tmp_path.glob("*.bak")) == [backup]


def test_filename_collision(tmp_path):
    database = tmp_path / "project.sqlite3"
    original = r"C:\original\Hall.3dm"
    duplicate = r"D:\relocated\HALL.3dm"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("CREATE TABLE components(component_id TEXT PRIMARY KEY, model_path TEXT NOT NULL)")
        db.executemany("INSERT INTO components VALUES(?,?)", [("hall", original), ("separate-hall", duplicate)])
    before = database.read_bytes()

    with pytest.raises(ValueError, match="unique filenames") as error:
        AlmondStore(database)

    assert original in str(error.value) and duplicate in str(error.value)
    assert database.read_bytes() == before
