"""Serve the same JS with fixture-only display definitions and saved values."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

from dashboard.display import FILTERS, LABELS, PLAN_STORAGE, STATUS_TONES, VIEWS, item
from dashboard_sample import add_loop_display_sample, create_sample, serve_database


LIST_FIXTURES = (
    ("files", "project_files", "File evidence", "Lobby.3dm"),
    ("scenes", "scenes", "Scene evidence", "로비 입구"),
    ("holons", "ontological_holons", "Holon evidence", "Entry wall"),
    ("phases", "generation_phases", "Phase evidence", "기본 설계"),
)
LITERAL = '<b data-display-probe>literal</b>'


def _display_sample(path, plan, step, scene):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""INSERT INTO ontological_holons(ontological_id,file_name,rhino_group_id,name,created_at,updated_at)
                      VALUES ('wall','Courtyard.3dm','group','Entry wall','','')""")
        db.execute("INSERT INTO ontological_scene_context(ontological_id,scene_id) VALUES ('wall',?)", (scene,))
        for view, table, label, name in LIST_FIXTURES:
            name_key = "file_name" if view == "files" else "name"
            db.execute(f"ALTER TABLE {table} ADD COLUMN evidence TEXT")
            db.execute(f"ALTER TABLE {table} ADD COLUMN private_marker TEXT DEFAULT 'Keep private'")
            db.execute(f"UPDATE {table} SET evidence=? WHERE {name_key}=?", (LITERAL, name))
            VIEWS[view]["columns"].append(item("evidence", label, stored=True))
            VIEWS[view]["detail"].append(item("evidence", label + " detail"))
        db.execute("ALTER TABLE generation_plans ADD COLUMN plan_evidence TEXT")
        db.execute("UPDATE generation_plans SET plan_evidence='Live plan only' WHERE plan_id=?", (plan,))
        db.execute("ALTER TABLE generation_plan_loops ADD COLUMN loop_evidence TEXT")
        db.execute("UPDATE generation_plan_loops SET loop_evidence=? WHERE plan_id=? AND loop_no=2",
                   (json.dumps(["Live loop only"]), plan))
        db.execute("ALTER TABLE generation_loop_steps ADD COLUMN step_evidence TEXT")
        db.execute("ALTER TABLE generation_plan_steps ADD COLUMN step_evidence TEXT DEFAULT 'Not Loop evidence'")
        db.execute("ALTER TABLE generation_loop_steps ADD COLUMN private_marker TEXT DEFAULT 'Keep private'")
        db.execute("UPDATE generation_loop_steps SET step_evidence='Live step only' WHERE plan_id=? AND step_id=? AND loop_no=2",
                   (plan, step))
        # The saved Step uses arrays. An unmatched field must not be filled from live storage.
        db.execute("""UPDATE generation_plan_revisions
                      SET snapshot_json=json_set(snapshot_json, '$.steps[0].step_evidence', 'Saved step only',
                                               '$.steps[0].depends_on', json('["saved-predecessor"]'),
                                               '$.steps[0].private_marker', 'Keep private')
                      WHERE plan_id=? AND loop_no=1""", (plan,))
    PLAN_STORAGE["plan"]["plan_evidence"] = "plan_evidence"
    PLAN_STORAGE["loop"]["loop_evidence"] = "loop_evidence"
    VIEWS["tasks"]["detail"] = [item("goal", "Plan goal evidence", format="value"),
                                 item("feedback", "Loop feedback evidence", format="value"),
                                 item("loop_evidence", "Loop list evidence", format="json")]
    VIEWS["steps"]["body"].append(item("step_evidence", "Step evidence", format="value", owner="loop"))
    VIEWS["tasks"]["meta"][0]["label"] = "Revision evidence"
    LABELS["copy"]["loop_number"] = "Cycle {value}"
    LABELS["plan_relations"]["next"] = "Next evidence"
    LABELS["file_relations"]["assigned"] = "Assignment evidence"
    LABELS["statuses"]["pending"] = "Status evidence"
    STATUS_TONES["pending"] = "active"
    FILTERS["phase"].update(label="Phase filter evidence", all="Any phase evidence")


def _legacy_sample(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE generation_plans (plan_id TEXT, title TEXT, status TEXT);
            INSERT INTO generation_plans VALUES ('old-plan', 'Old plan', 'pending');
            CREATE TABLE generation_plan_steps (
                plan_id TEXT, step_id TEXT, name TEXT, kind TEXT, position INTEGER,
                status TEXT, input_refs_json TEXT, output_refs_json TEXT, private_marker TEXT
            );
            INSERT INTO generation_plan_steps VALUES ('old-plan', 'old-step', 'Old step', 'design', 0,
                'pending', 'unparsed legacy text', '["https://example.com/legacy.pdf"]', 'Keep private');
        """)


if __name__ == "__main__":
    database = Path(sys.argv[1])
    legacy = database.with_name("legacy.sqlite3")
    plan, step, phase, scene = create_sample(database)
    add_loop_display_sample(database, plan)
    _display_sample(database, plan, step, scene)
    _legacy_sample(legacy)
    original = database.read_bytes(), legacy.read_bytes()
    with serve_database(database) as server, serve_database(legacy) as old_server:
        print(json.dumps({"url": server.url, "legacyUrl": old_server.url, "plan": plan,
                          "step": step, "phase": phase}), flush=True)
        sys.stdin.read()
    assert (database.read_bytes(), legacy.read_bytes()) == original
