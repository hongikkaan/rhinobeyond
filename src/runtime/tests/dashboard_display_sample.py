"""Serve the same JS with fixture-only display definitions and saved values."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

from rhinobeyond.retrieval_store import RhinoBeyondStore
from dashboard.display import FILTERS, LABELS, PLAN_STORAGE, STATUS_TONES, VIEWS, item
from dashboard_sample import add_version_display_sample, create_sample, serve_database


LIST_FIXTURES = (
    ("files", "project_files", "File evidence", "Lobby.3dm"),
    ("scenes", "scenes", "Scene evidence", "로비 입구"),
    ("holons", "ontological_holons", "Holon evidence", "Entry wall"),
    ("phases", "generation_phases", "Phase evidence", "기본 설계"),
)
LITERAL = '<b data-display-probe>literal</b>'
GROUNDING = """## 진입 동선

**기존 입구** 폭 1200mm
1F~2F YM5~YM7

1. 북측 개구부 검토
   - `A-101` 확인
2. [도면 검토](https://example.com/review)

> 보행 축 유지

| 위치 | 폭 |
| --- | --- |
| 북측 | 1.2m |"""


def _display_sample(path, plan, scene):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            """INSERT INTO ontological_holons(ontological_id,file_name,rhino_group_id,name,created_at,updated_at)
               VALUES ('wall','Courtyard.3dm','group','Entry wall','','')"""
        )
        db.execute("INSERT INTO ontological_scene_context(ontological_id,scene_id) VALUES ('wall',?)", (scene,))
        for view, table, label, name in LIST_FIXTURES:
            name_key = "file_name" if view == "files" else "name"
            db.execute(f"ALTER TABLE {table} ADD COLUMN evidence TEXT")
            db.execute(f"ALTER TABLE {table} ADD COLUMN private_marker TEXT DEFAULT 'Keep private'")
            db.execute(f"UPDATE {table} SET evidence=? WHERE {name_key}=?", (f"**검토**\n\n{LITERAL}", name))
            VIEWS[view]["columns"].append(item("evidence", label, stored=True))
            VIEWS[view]["detail"].append(item("evidence", label + " detail"))
        db.execute("ALTER TABLE generation_plans ADD COLUMN plan_evidence TEXT")
        db.execute("UPDATE generation_plans SET plan_evidence='Live plan only' WHERE plan_id=?", (plan,))
        db.execute("ALTER TABLE plan_versions ADD COLUMN version_evidence TEXT")
        db.execute("ALTER TABLE plan_versions ADD COLUMN private_marker TEXT DEFAULT 'Keep private'")
        db.execute(
            "UPDATE plan_versions SET grounding=?, design_rationale=?, version_evidence=? WHERE plan_id=? AND version_no=2",
            (GROUNDING, '[차단](javascript:void(0)) ![사진](https://example.com/photo.jpg)\n\n'
             '```\n**원문**\n```', json.dumps(["**Live version only**"]), plan),
        )
        db.execute(
            """UPDATE plan_revisions
               SET snapshot_json=json_set(snapshot_json, '$.version_evidence', json('["**Saved version only**"]'),
                                        '$.private_marker', 'Keep private')
               WHERE plan_id=? AND version_no=1""",
            (plan,),
        )
    PLAN_STORAGE["plan"]["plan_evidence"] = "plan_evidence"
    PLAN_STORAGE["version"]["version_evidence"] = "version_evidence"
    VIEWS["tasks"]["body"].append(item("version_evidence", "Version list evidence", format="json", owner="version"))
    VIEWS["tasks"]["meta"].append(item("version_no", "Revision evidence", separator=" "))
    LABELS["copy"]["version_number"] = "Ver {value}"
    LABELS["plan_relations"]["next"] = "Next evidence"
    LABELS["file_relations"]["assigned"] = "Assignment evidence"
    LABELS["statuses"]["running"] = "Status evidence"
    STATUS_TONES["running"] = "active"
    FILTERS["phase"].update(label="Phase filter evidence", all="Any phase evidence")


if __name__ == "__main__":
    database = Path(sys.argv[1])
    plan, phase, scene = create_sample(database)
    RhinoBeyondStore(database).upsert_project_file("로비 A+#&=.3dm")
    add_version_display_sample(database, plan)
    _display_sample(database, plan, scene)
    original = database.read_bytes()
    with serve_database(database) as server:
        print(json.dumps({"url": server.url, "plan": plan, "phase": phase}), flush=True)
        sys.stdin.read()
    assert database.read_bytes() == original
