from contextlib import closing
import json
import sqlite3
from types import SimpleNamespace

import pytest
from fastmcp import FastMCP

from almond_mcp.plan.tools import register
from almond_mcp.plan.workspace import PlanArtifacts
from almond_mcp.retrieval_store import AlmondStore
from almond_mcp.scene import tools as scene_tools


CREATE = "plan_02-create"
GET = "plan_05-get"
LIST = "plan_08-list"
UPDATE = "plan_12-update"


def planning_server(database, **context):
    server = FastMCP("Planning workflow")
    register(server, SimpleNamespace(retrieval_store=AlmondStore(database), **context))
    return server


def test_plan_version_history_and_pause(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"
    server = planning_server(database)
    _, created = call_tool(server, CREATE, request={
        "target": "plan",
        "title": "Entrance review",
        "grounding": "Existing north porch has 1.2m clear width",
        "goal": "Review entrance circulation",
    })
    assert created["status"] == "executed"
    assert created["plan"]["version_no"] == 1
    assert "revision" not in created["plan"]
    plan = {"target": "plan", "plan_id": created["plan"]["plan_id"]}

    _, paused = call_tool(server, UPDATE, request={**plan, "status": "paused"})
    assert paused["plan"]["status"] == "paused"
    _, saved = call_tool(server, UPDATE, request={
        **plan,
        "status": "running",
        "grounding": "North porch has 1.2m clear width with 150mm threshold",
        "takeaways": "Keep 1.2m clear path",
        "design_rationale": "Preserve existing stone sill",
        "input_refs": ["file: source/survey.md", "named view: Entrance: north"],
        "output_refs": ["layout: A-101", "file: drawings/entrance.png"],
    })
    assert saved["status"] == "updated"

    reopened = planning_server(database)
    for invalid in ({"add": ["layout: A-102"]}, '["layout: A-102"]', ["layout: A-102", 42]):
        response, error = call_tool(reopened, UPDATE, request={**plan, "output_refs": invalid})
        assert response.is_error and error["status"] == "error"

    _, current = call_tool(reopened, GET, request={**plan, "include_details": True})

    assert current["status"] == "running"
    assert current["version_no"] == 1
    assert "revision" not in current
    assert not current["read_only"]
    assert current["plan"]["grounding"] == "North porch has 1.2m clear width with 150mm threshold"
    assert current["plan"]["takeaways"] == "Keep 1.2m clear path"
    assert current["plan"]["design_rationale"] == "Preserve existing stone sill"
    assert current["plan"]["input_refs"] == ["file: source/survey.md", "named view: Entrance: north"]
    assert current["plan"]["output_refs"] == ["layout: A-101", "file: drawings/entrance.png"]

    _, cleared = call_tool(reopened, UPDATE, request={**plan, "input_refs": None, "output_refs": []})
    assert cleared["changed"] is True
    _, current = call_tool(reopened, GET, request={**plan, "include_details": True})
    assert current["plan"]["input_refs"] == ["file: source/survey.md", "named view: Entrance: north"]
    assert current["plan"]["output_refs"] == []

    _, versions = call_tool(reopened, LIST, request={"target": "version", "plan_id": plan["plan_id"]})
    assert versions["version_no"] == 1
    assert len(versions["versions"]) == 1
    assert "revision" not in versions["versions"][0]


def test_step_target_is_rejected(tmp_path, call_tool):
    server = planning_server(tmp_path / "project.sqlite3")
    response, error = call_tool(server, LIST, request={"target": "step", "plan_id": "plan_1"})
    assert response.is_error and error["error_code"] == "invalid_arguments"
    response, error = call_tool(server, GET, request={"target": "step", "plan_id": "plan_1", "step_id": "s1"})
    assert response.is_error and error["error_code"] == "invalid_arguments"


def test_rename_artifact_folder_updates_only_file_refs(tmp_path):
    store = AlmondStore(tmp_path / "project.sqlite3")
    workspace = PlanArtifacts(
        store, tmp_path, tmp_path / "rename.json",
        lambda path: json.loads(path.read_text(encoding="utf-8")),
        lambda path, value: path.write_text(json.dumps(value), encoding="utf-8"),
    )
    plan = store.create_plan("Review entrance")
    pid = plan["plan_id"]
    working = workspace.set_working(pid, artifact_name="261208_before")
    version_dir = working["artifact_dir"]
    assert version_dir == ".almond/produced/261208_before/Version_01"
    source = tmp_path / version_dir / "entrance.pdf"
    source.write_bytes(b"artifact")
    ref = version_dir + "/entrance.pdf"
    store.edit_plan(
        pid,
        input_refs=[ref, "named view: " + ref],
        output_refs=["file: " + ref, "layout: " + ref],
        artifact_refs=[ref],
    )
    destination = workspace.rename("261208_after", pid)["artifact_dir"]
    updated = store.get_plan(pid)
    replacement = destination + "/Version_01/entrance.pdf"
    assert not source.exists() and (tmp_path / replacement).read_bytes() == b"artifact"
    assert updated["artifact_dir"] == destination + "/Version_01"
    assert updated["input_refs"] == [replacement, "named view: " + ref]
    assert updated["output_refs"] == ["file: " + replacement, "layout: " + ref]
    assert updated["artifact_refs"] == [replacement]


def test_plan_file_edit_is_atomic(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"
    catalog = AlmondStore(database)
    for name in ("Existing.3dm", "Proposed.3dm", "Unrelated.3dm"):
        catalog.upsert_project_file(name)
    server = planning_server(database)
    _, created = call_tool(server, CREATE, request={
        "target": "plan", "title": "Survey", "goal": "Record existing circulation",
        "file_name": ["Proposed.3dm", "Existing.3dm"],
    })
    assert created["status"] == "executed", created
    plan = {"target": "plan", "plan_id": created["plan"]["plan_id"]}

    _, rejected = call_tool(server, UPDATE, request={
        **plan, "title": "Rejected title", "file_name": ["Unrelated.3dm", "Missing.3dm"],
    })
    assert rejected["status"] == "error"
    assert "Missing.3dm" in rejected["message"]
    _, saved = call_tool(planning_server(database), GET, request={**plan, "include_details": True})
    assert saved["plan_id"] == plan["plan_id"]
    assert saved["name"] == "Survey"
    assert saved["file_name"] == ["Proposed.3dm", "Existing.3dm"]
    _, listed = call_tool(server, LIST, request={"target": "plan"})
    row, = listed["plans"]
    assert row["file_name"] == saved["file_name"]
    assert len(AlmondStore(database).list_project_files()["files"]) == 3


def test_plan_file_replacement_and_history(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"
    catalog = AlmondStore(database)
    catalog.upsert_project_file("Site.3dm")
    server = planning_server(database)
    _, created = call_tool(server, CREATE, request={
        "target": "plan", "title": "Survey", "goal": "Review the site",
    })
    plan = {"target": "plan", "plan_id": created["plan"]["plan_id"]}
    _, empty = call_tool(server, GET, request=plan)
    assert empty["file_name"] == []

    _, linked = call_tool(server, UPDATE, request={
        **plan, "file_name": ["Site.3dm"], "artifact_refs": ["survey.pdf"],
    })
    _, renamed = call_tool(server, UPDATE, request={**plan, "title": "Site survey"})
    _, unchanged = call_tool(server, UPDATE, request={**plan, "file_name": None})
    assert unchanged["status"] == "no_change"
    _, preserved = call_tool(server, GET, request=plan)
    assert preserved["file_name"] == ["Site.3dm"]

    _, cleared = call_tool(server, UPDATE, request={**plan, "file_name": []})
    assert cleared["changed"] is True
    reopened = planning_server(database)
    _, current = call_tool(reopened, GET, request={**plan, "include_details": True})
    assert current["file_name"] == [] and current["plan"]["artifact_refs"] == ["survey.pdf"]


def test_phase_rejects_project_files(tmp_path, call_tool):
    server = planning_server(tmp_path / "project.sqlite3")
    phase = {"target": "phase", "name": "Survey", "description": "Review the site"}
    response, rejected = call_tool(server, CREATE, request={**phase, "file_name": []})
    assert response.is_error and rejected["error_code"] == "invalid_arguments"

    _, created = call_tool(server, CREATE, request=phase)
    query = {"target": "phase", "phase_id": created["phase"]["phase_id"]}
    response, rejected = call_tool(server, UPDATE, request={**query, "name": "Rejected", "file_name": None})
    assert response.is_error and rejected["error_code"] == "invalid_arguments"

    _, current = call_tool(server, GET, request={**query, "include_details": True})
    _, listed = call_tool(server, LIST, request={"target": "phase", "field_groups": ["description", "scope", "audit"]})
    row, = listed["phases"]
    assert current["name"] == row["name"] == "Survey"
    assert row["description"] == phase["description"] and row["created_at"] and row["updated_at"]
    assert "file_name" not in current and "file_name" not in current["phase"] and "file_name" not in row


def test_saved_plan_holon_lookup(tmp_path, monkeypatch, call_tool):
    database = tmp_path / "project.sqlite3"
    object_id = "00000000-0000-0000-0000-000000000001"
    group_id = "00000000-0000-0000-0000-000000000002"
    monkeypatch.setenv("ALMOND_MODEL_PATH", str(tmp_path / "Entrance.3dm"))
    store = AlmondStore(database)
    scene_id = store.create_scene("Entrance")["scene_id"]
    server = planning_server(database)

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {
                "design_components": 1, "component_registry": 2, "component_scene_membership": 1,
            }})

        if request["action"] == "change_membership":
            assert request["operation"] == "add" and request["scene_id"] == scene_id
            return json.dumps({**request, "status": "success", "model_path": request["expected_model_path"],
                               "scene_ids": [scene_id], "changed": True, "mutation_applied": True})

        assert request["action"] == "upsert"
        return json.dumps({"status": "success", "component": {
            **request, "model_path": request["expected_model_path"], "complete": True,
            "rhino_group_id": group_id, "scene_ids": [],
            "objects": [{"rhino_guid": object_id, "component_id": request["component_id"],
                         "object_type": "Brep", "bounds_mm": [0, 0, 0, 10, 10, 10]}],
        }})

    scene_tools.register(server, SimpleNamespace(_send_and_receive=bridge, retrieval_store=store))
    _, holon = call_tool(server, "scene_13-upsert_holon", name="Canopy", object_ids=[object_id])
    assert holon["status"] == "executed", holon
    holon_id = holon["holon"]["holon_id"]
    _, linked = call_tool(server, "scene_14-change_holon_membership", scene_id=scene_id,
                          holon_id=holon_id, operation="add")
    assert linked["status"] == "executed" and linked["changed"], linked
    _, created = call_tool(server, CREATE, request={
        "target": "plan", "title": "Entrance review", "goal": "Review canopy",
        "scene_ids": [scene_id], "holon_ids": [holon_id],
    })

    def reject_native(_raw):
        raise AssertionError("Saved Plan and Holon lookup should use the stored data.")

    reopened = planning_server(database)
    scene_tools.register(reopened, SimpleNamespace(
        _send_and_receive=reject_native, retrieval_store=AlmondStore(database),
    ))
    _, plan = call_tool(reopened, GET, request={
        "target": "plan", "plan_id": created["plan"]["plan_id"], "include_details": True,
    })
    assert plan["plan"]["scene_ids"] == [scene_id]
    assert plan["plan"]["holon_ids"] == [holon_id]
    _, details = call_tool(reopened, "scene_05-get_holon", holon_id=plan["plan"]["holon_ids"][0])
    assert details["holon"]["name"] == "Canopy"


def test_legacy_plan_tables_are_not_auto_purged(tmp_path):
    database = tmp_path / "legacy.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        db.executescript("""
            CREATE TABLE scenes (
                scene_id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                units TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            INSERT INTO scenes VALUES ('s1', 'Lobby', '', 'millimeters', 1, '2026-01-01T00:00', '2026-01-01T00:00');
            CREATE TABLE generation_plans (
                plan_id TEXT PRIMARY KEY, scene_id TEXT, scope TEXT NOT NULL,
                goal TEXT NOT NULL, status TEXT NOT NULL, loop_no INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            INSERT INTO generation_plans VALUES ('p_old', 's1', 'house', 'Old', 'running', 1, '2026', '2026');
            CREATE TABLE generation_plan_loops (
                plan_id TEXT NOT NULL, loop_no INTEGER NOT NULL, feedback TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL, PRIMARY KEY (plan_id, loop_no)
            );
            INSERT INTO generation_plan_loops VALUES ('p_old', 1, 'old feedback', '2026');
            CREATE TABLE generation_plan_steps (
                plan_id TEXT NOT NULL, step_id TEXT NOT NULL, position INTEGER NOT NULL,
                kind TEXT NOT NULL, depends_on_json TEXT NOT NULL, PRIMARY KEY (plan_id, step_id)
            );
            INSERT INTO generation_plan_steps VALUES ('p_old', 'st1', 0, 'reason', '[]');
            CREATE TABLE generation_loop_steps (
                plan_id TEXT NOT NULL, loop_no INTEGER NOT NULL, step_id TEXT NOT NULL,
                status TEXT NOT NULL, PRIMARY KEY (plan_id, loop_no, step_id)
            );
            INSERT INTO generation_loop_steps VALUES ('p_old', 1, 'st1', 'running');
        """)

    with pytest.raises(ValueError, match="Legacy generation_plans schema"):
        AlmondStore(database)
    with closing(sqlite3.connect(database)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"generation_plans", "generation_plan_loops", "generation_plan_steps", "generation_loop_steps"} <= tables
        assert db.execute("SELECT plan_id FROM generation_plans").fetchall() == [("p_old",)]
        assert db.execute("SELECT loop_no FROM generation_plan_loops").fetchall() == [(1,)]


def test_completion_guide_requires_a_plan_status_transition(tmp_path, call_tool):
    server = planning_server(tmp_path / "project.sqlite3")
    _, created = call_tool(server, CREATE, request={
        "target": "plan", "title": "Entrance review", "goal": "Review entrance circulation",
    })
    plan = {"target": "plan", "plan_id": created["plan"]["plan_id"]}

    _, rejected = call_tool(server, UPDATE, request={
        **plan, "status": "completed", "expected_revision": 999,
    })
    assert rejected["status"] == "error" and "next_step_guide" not in rejected

    _, done = call_tool(server, UPDATE, request={**plan, "status": "completed"})
    assert done["plan"]["status"] == "completed"
    assert "Named View" in done["next_step_guide"] and "PDF" not in done["next_step_guide"]

    for changes in ({"status": "completed"}, {"title": "Already complete"}, {"status": "running"}):
        _, result = call_tool(server, UPDATE, request={**plan, **changes})
        assert "next_step_guide" not in result
