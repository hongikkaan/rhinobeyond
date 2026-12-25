from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
from types import SimpleNamespace

from fastmcp import FastMCP

from almond_mcp.scene import tools as scene_tools
from almond_mcp.plan.tools import register
from almond_mcp.retrieval_store import AlmondStore


CREATE = "plan_02-create"
GET = "plan_05-get"
LIST = "plan_08-list"
UPDATE = "plan_12-update"


def planning_server(database, **context):
    server = FastMCP("Planning workflow")
    register(server, SimpleNamespace(retrieval_store=AlmondStore(database), **context))
    return server


def create_step(call_tool, server):
    _, result = call_tool(server, CREATE, request={
        "target": "plan", "scope": "inspection", "title": "Entrance review", "goal": "Review entrance circulation",
    })
    plan = {"plan_id": result["plan"]["plan_id"]}
    _, rows = call_tool(server, LIST, request={"target": "step", **plan})
    step = {**plan, "target": "step", "step_id": rows["steps"][0]["step_id"]}
    return {**plan, "target": "plan"}, step


def test_step_history_and_pause(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"
    server = planning_server(database)
    plan, step = create_step(call_tool, server)
    _, paused = call_tool(server, UPDATE, request={**plan, "status": "paused"})
    paused_revision = paused["plan"]["revision"]
    _, saved = call_tool(server, UPDATE, request={
        **step, "expected_revision": paused_revision, "status": "running",
        "input_refs": {"add": ["survey.md"]}, "output_refs": {"add": ["entrance.png"]},
    })
    assert saved["plan"]["revision"] == paused_revision + 1

    reopened = planning_server(database)
    _, rejected = call_tool(reopened, UPDATE, request={
        **step, "expected_revision": paused_revision, "output_refs": {"remove": ["entrance.png"]},
    })
    assert rejected["status"] == "error"
    _, current = call_tool(reopened, GET, request={**step, "include_details": True})
    _, previous = call_tool(reopened, GET, request={
        **step, "revision": paused_revision, "include_details": True,
    })
    _, selected_plan = call_tool(reopened, GET, request=plan)

    assert selected_plan["status"] == "paused"
    assert selected_plan["plan_id"] == plan["plan_id"]
    assert current["step_id"] == previous["step_id"] == step["step_id"]
    assert current["status"] == "running" and current["revision"] == paused_revision + 1
    assert current["step"]["input_refs"] == ["survey.md"]
    assert current["step"]["output_refs"] == ["entrance.png"]
    assert previous["read_only"] and previous["step"]["output_refs"] == []


def test_phase_edit_is_atomic(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"
    catalog = AlmondStore(database)
    for name in ("Existing.3dm", "Proposed.3dm", "Unrelated.3dm"):
        catalog.upsert_project_file(name)
    server = planning_server(database)
    _, created = call_tool(server, CREATE, request={
        "target": "phase", "name": "Survey", "description": "Record existing circulation",
        "file_name": ["Proposed.3dm", "Existing.3dm"],
    })
    phase = {"target": "phase", "phase_id": created["phase"]["phase_id"]}

    _, rejected = call_tool(server, UPDATE, request={
        **phase, "name": "Rejected name", "file_name": ["Unrelated.3dm", "Missing.3dm"],
    })
    assert rejected["status"] == "error"
    assert "Missing.3dm" in rejected["message"]
    _, saved = call_tool(planning_server(database), GET, request={**phase, "include_details": True})
    assert saved["phase_id"] == phase["phase_id"]
    assert saved["name"] == "Survey"
    assert saved["phase"]["file_name"] == ["Proposed.3dm", "Existing.3dm"]
    _, listed = call_tool(server, LIST, request={"target": "phase", "field_groups": ["description", "scope", "audit"]})
    row, = listed["phases"]
    assert row["description"] == "Record existing circulation"
    assert row["file_name"] == saved["phase"]["file_name"]
    assert row["created_at"] and row["updated_at"]
    assert len(AlmondStore(database).list_project_files()["files"]) == 3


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
    assert holon["status"] == "success", holon
    holon_id = holon["holon"]["holon_id"]
    _, linked = call_tool(server, "scene_14-change_holon_membership", scene_id=scene_id,
                          holon_id=holon_id, operation="add")
    assert linked["status"] == "success" and linked["changed"], linked
    _, created = call_tool(server, CREATE, request={
        "target": "plan", "scope": "inspection", "title": "Entrance review", "goal": "Review canopy",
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


def test_lost_step_cleanup_reply(tmp_path, monkeypatch, call_tool):
    database = tmp_path / "project.sqlite3"
    model = str(tmp_path / "entrance.3dm")
    monkeypatch.setenv("ALMOND_MODEL_PATH", model)
    observed = []

    def bridge(raw, **_options):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"step_temp_cleanup": 1}})

        assert request["type"] == "cleanup_step_temp"
        assert request["expected_model_path"] == model
        saved = AlmondStore(database).get_step(step["plan_id"], step["step_id"])
        observed.append(saved["step"]["status"])
        raise TimeoutError("Cleanup acknowledgement lost")

    server = planning_server(database, _send_and_receive=bridge)
    _, step = create_step(call_tool, server)
    before = call_tool(server, GET, request=step)[1]["revision"]
    _, result = call_tool(server, UPDATE, request={
        **step, "status": "completed", "takeaways": "Keep the clear path at the entrance",
    })

    assert result["cleanup_state"] == "unknown" and result["requires_reconciliation"]
    assert result["changed"]
    reopened = planning_server(database, _send_and_receive=bridge)
    _, saved = call_tool(reopened, GET, request={**step, "include_details": True})
    assert saved["revision"] == before + 1 and saved["status"] == "completed"
    assert saved["step"]["takeaways"] == "Keep the clear path at the entrance"
    _, retry = call_tool(reopened, UPDATE, request={**step, "status": "completed"})
    assert retry["status"] == "no_change"
    assert observed == ["completed"]


def test_rejected_step_does_not_clean_rhino(tmp_path, monkeypatch, call_tool):
    database = tmp_path / "project.sqlite3"
    monkeypatch.setenv("ALMOND_MODEL_PATH", str(tmp_path / "entrance.3dm"))
    requests = []

    def bridge(raw, **_):
        requests.append(json.loads(raw)["type"])
        raise AssertionError("A blocked Step must not contact Rhino")

    server = planning_server(database, _send_and_receive=bridge)
    plan, first = create_step(call_tool, server)
    current = AlmondStore(database).execute_looping(plan["plan_id"])
    second = {**first, "step_id": current["steps"][1]["step_id"], "loop_no": current["loop_no"]}
    def attempt(status):
        reopened = planning_server(database, _send_and_receive=bridge)
        return call_tool(reopened, UPDATE, request={**second, "status": status, "takeaways": "Not yet"})[1]

    statuses = ("running", "completed")
    with ThreadPoolExecutor(max_workers=len(statuses)) as workers:
        for result in workers.map(attempt, statuses):
            assert result["error_code"] == "step_predecessor_incomplete" and first["step_id"] in result["message"]
    assert not requests
    _, saved = call_tool(planning_server(database), GET, request={**second, "include_details": True})
    assert saved["status"] == "pending" and saved["revision"] == current["revision"]
    assert not saved["step"]["takeaways"]


def test_completion_db_failure_preserves_step(tmp_path, monkeypatch, call_tool):
    database = tmp_path / "project.sqlite3"
    monkeypatch.setenv("ALMOND_MODEL_PATH", str(tmp_path / "entrance.3dm"))
    sent = []
    server = planning_server(database, _send_and_receive=sent.append)
    _, step = create_step(call_tool, server)
    before = call_tool(server, GET, request={**step, "include_details": True})[1]

    with closing(sqlite3.connect(database)) as db:
        db.execute("""CREATE TRIGGER fail_revision BEFORE INSERT ON generation_plan_revisions
                      BEGIN SELECT RAISE(ABORT, 'revision failed'); END""")
    _, error = call_tool(server, UPDATE, request={**step, "status": "completed", "takeaways": "Unsaved"})

    assert error["error_code"] == "step_completion_db_failed"
    assert error["cleanup_state"] == "not_started" and not error["changed"] and not sent
    reopened = planning_server(database)
    assert call_tool(reopened, GET, request={**step, "include_details": True})[1] == before
