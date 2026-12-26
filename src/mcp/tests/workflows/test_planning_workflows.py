from contextlib import closing
import asyncio
import json
import sqlite3
from types import SimpleNamespace

import pytest
from fastmcp import FastMCP

from rhinobeyond.plan.tools import register
from rhinobeyond.plan import workspace as plan_workspace
from rhinobeyond.plan.workspace import PlanArtifacts
from rhinobeyond.retrieval_store import RhinoBeyondStore
from rhinobeyond.scene import tools as scene_tools


CREATE = "plan_02-create"
GET = "plan_05-get"
LIST = "plan_08-list"
UPDATE = "plan_12-update"


def planning_server(database, **context):
    server = FastMCP("Planning workflow")
    register(server, SimpleNamespace(retrieval_store=RhinoBeyondStore(database), **context))
    return server


def test_plan_version_history_and_pause(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"
    server = planning_server(database)
    _, created = call_tool(
        server, CREATE,
        target="plan",
        title="Entrance review",
        grounding="Existing north porch has 1.2m clear width",
        goal="Review entrance circulation",
    )
    assert created["status"] == "executed"
    assert created["plan"]["version_no"] == 1
    assert "revision" not in created["plan"]
    plan = {"target": "plan", "plan_id": created["plan"]["plan_id"]}

    _, paused = call_tool(server, UPDATE, **plan, status="paused")
    assert paused["plan"]["status"] == "paused"
    _, saved = call_tool(
        server, UPDATE,
        **plan,
        status="running",
        grounding="North porch has 1.2m clear width with 150mm threshold",
        takeaways="Keep 1.2m clear path",
        design_rationale="Preserve existing stone sill",
        input_refs=["file: source/survey.md", "named view: Entrance: north"],
        output_refs=["layout: A-101", "file: drawings/entrance.png"],
    )
    assert saved["status"] == "updated"

    reopened = planning_server(database)
    for invalid in ({"add": ["layout: A-102"]}, '["layout: A-102"]', ["layout: A-102", 42]):
        response, error = call_tool(reopened, UPDATE, **plan, output_refs=invalid)
        assert response.is_error and error["status"] == "error"

    _, current = call_tool(reopened, GET, **plan, include_details=True)

    assert current["status"] == "running"
    assert current["version_no"] == 1
    assert "revision" not in current
    assert not current["read_only"]
    assert current["plan"]["grounding"] == "North porch has 1.2m clear width with 150mm threshold"
    assert current["plan"]["takeaways"] == "Keep 1.2m clear path"
    assert current["plan"]["design_rationale"] == "Preserve existing stone sill"
    assert current["plan"]["input_refs"] == ["file: source/survey.md", "named view: Entrance: north"]
    assert current["plan"]["output_refs"] == ["layout: A-101", "file: drawings/entrance.png"]

    _, cleared = call_tool(reopened, UPDATE, **plan, input_refs=None, output_refs=[])
    assert cleared["changed"] is True
    _, current = call_tool(reopened, GET, **plan, include_details=True)
    assert current["plan"]["input_refs"] == ["file: source/survey.md", "named view: Entrance: north"]
    assert current["plan"]["output_refs"] == []

    _, versions = call_tool(reopened, LIST, target="version", plan_id=plan["plan_id"])
    assert versions["version_no"] == 1
    assert len(versions["versions"]) == 1
    assert "revision" not in versions["versions"][0]


def test_legacy_request_wrapper_compatibility_for_plan_tools(tmp_path, call_tool):
    server = planning_server(tmp_path / "legacy-wrapper.sqlite3")
    _, created = call_tool(server, CREATE, request={"target": "plan", "title": "Legacy", "goal": "Verify wrapper"})
    assert created["status"] == "executed"
    plan_id = created["plan"]["plan_id"]

    _, updated = call_tool(server, UPDATE, request={"target": "plan", "plan_id": plan_id, "takeaways": "Wrapped ok"})
    assert updated["status"] == "updated"

    _, fetched = call_tool(server, GET, request={"target": "plan", "plan_id": plan_id, "include_details": True})
    assert fetched["plan"]["takeaways"] == "Wrapped ok"

    _, listed = call_tool(server, LIST, request={"target": "plan"})
    assert [row["plan_id"] for row in listed["plans"]] == [plan_id]


def test_step_target_is_rejected(tmp_path, call_tool):
    server = planning_server(tmp_path / "project.sqlite3")
    response, error = call_tool(server, LIST, target="step", plan_id="plan_1")
    assert response.is_error and error["error_code"] == "invalid_arguments"
    response, error = call_tool(server, GET, target="step", plan_id="plan_1", step_id="s1")
    assert response.is_error and error["error_code"] == "invalid_arguments"


def test_rename_artifact_folder_updates_only_file_refs(tmp_path):
    store = RhinoBeyondStore(tmp_path / "project.sqlite3")
    workspace = PlanArtifacts(
        store, tmp_path, tmp_path / "rename.json",
        lambda path: json.loads(path.read_text(encoding="utf-8")),
        lambda path, value: path.write_text(json.dumps(value), encoding="utf-8"),
    )
    plan = store.create_plan("Review entrance")
    pid = plan["plan_id"]
    working = workspace.set_working(pid, artifact_name="261208_before")
    version_dir = working["artifact_dir"]
    assert version_dir == ".rhinobeyond/produced/261208_before/01"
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
    replacement = destination + "/01/entrance.pdf"
    assert not source.exists() and (tmp_path / replacement).read_bytes() == b"artifact"
    assert updated["artifact_dir"] == destination + "/01"
    assert updated["input_refs"] == [replacement, "named view: " + ref]
    assert updated["output_refs"] == ["file: " + replacement, "layout: " + ref]
    assert updated["artifact_refs"] == [replacement]


def test_plan_file_edit_is_atomic(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"
    catalog = RhinoBeyondStore(database)
    for name in ("Existing.3dm", "Proposed.3dm", "Unrelated.3dm"):
        catalog.upsert_project_file(name)
    server = planning_server(database)
    _, created = call_tool(server, CREATE, target="plan", title="Survey",
                           goal="Record existing circulation", file_name=["Proposed.3dm", "Existing.3dm"])
    assert created["status"] == "executed", created
    plan = {"target": "plan", "plan_id": created["plan"]["plan_id"]}

    _, rejected = call_tool(server, UPDATE, **plan, title="Rejected title",
                            file_name=["Unrelated.3dm", "Missing.3dm"])
    assert rejected["status"] == "error"
    assert "Missing.3dm" in rejected["message"]
    _, saved = call_tool(planning_server(database), GET, **plan, include_details=True)
    assert saved["plan_id"] == plan["plan_id"]
    assert saved["name"] == "Survey"
    assert saved["file_name"] == ["Proposed.3dm", "Existing.3dm"]
    _, listed = call_tool(server, LIST, target="plan")
    row, = listed["plans"]
    assert row["file_name"] == saved["file_name"]
    assert len(RhinoBeyondStore(database).list_project_files()["files"]) == 3


def test_plan_file_replacement_and_history(tmp_path, call_tool):
    database = tmp_path / "project.sqlite3"
    catalog = RhinoBeyondStore(database)
    catalog.upsert_project_file("Site.3dm")
    server = planning_server(database)
    _, created = call_tool(server, CREATE, target="plan", title="Survey", goal="Review the site")
    plan = {"target": "plan", "plan_id": created["plan"]["plan_id"]}
    _, empty = call_tool(server, GET, **plan)
    assert empty["file_name"] == []

    _, linked = call_tool(server, UPDATE, **plan, file_name=["Site.3dm"], artifact_refs=["survey.pdf"])
    _, renamed = call_tool(server, UPDATE, **plan, title="Site survey")
    _, unchanged = call_tool(server, UPDATE, **plan, file_name=None)
    assert unchanged["status"] == "no_change"
    _, preserved = call_tool(server, GET, **plan)
    assert preserved["file_name"] == ["Site.3dm"]

    _, cleared = call_tool(server, UPDATE, **plan, file_name=[])
    assert cleared["changed"] is True
    reopened = planning_server(database)
    _, current = call_tool(reopened, GET, **plan, include_details=True)
    assert current["file_name"] == [] and current["plan"]["artifact_refs"] == ["survey.pdf"]


def test_phase_rejects_project_files(tmp_path, call_tool):
    server = planning_server(tmp_path / "project.sqlite3")
    phase = {"target": "phase", "name": "Survey", "description": "Review the site"}
    response, rejected = call_tool(server, CREATE, **phase, file_name=[])
    assert response.is_error and rejected["error_code"] == "invalid_arguments"

    _, created = call_tool(server, CREATE, **phase)
    query = {"target": "phase", "phase_id": created["phase"]["phase_id"]}
    response, rejected = call_tool(server, UPDATE, **query, name="Rejected", file_name=None)
    assert response.is_error and rejected["error_code"] == "invalid_arguments"

    _, current = call_tool(server, GET, **query, include_details=True)
    _, listed = call_tool(server, LIST, target="phase", field_groups=["description", "scope", "audit"])
    row, = listed["phases"]
    assert current["name"] == row["name"] == "Survey"
    assert row["description"] == phase["description"] and row["created_at"] and row["updated_at"]
    assert "file_name" not in current and "file_name" not in current["phase"] and "file_name" not in row


def test_saved_plan_holon_lookup(tmp_path, monkeypatch, call_tool):
    database = tmp_path / "project.sqlite3"
    object_id = "00000000-0000-0000-0000-000000000001"
    group_id = "00000000-0000-0000-0000-000000000002"
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Entrance.3dm"))
    store = RhinoBeyondStore(database)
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
    _, created = call_tool(server, CREATE, target="plan", title="Entrance review",
                           goal="Review canopy", scene_ids=[scene_id], holon_ids=[holon_id])

    def reject_native(_raw):
        raise AssertionError("Saved Plan and Holon lookup should use the stored data.")

    reopened = planning_server(database)
    scene_tools.register(reopened, SimpleNamespace(
        _send_and_receive=reject_native, retrieval_store=RhinoBeyondStore(database),
    ))
    _, plan = call_tool(reopened, GET, target="plan", plan_id=created["plan"]["plan_id"], include_details=True)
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
        RhinoBeyondStore(database)
    with closing(sqlite3.connect(database)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"generation_plans", "generation_plan_loops", "generation_plan_steps", "generation_loop_steps"} <= tables
        assert db.execute("SELECT plan_id FROM generation_plans").fetchall() == [("p_old",)]
        assert db.execute("SELECT loop_no FROM generation_plan_loops").fetchall() == [(1,)]


def test_completion_guide_requires_a_plan_status_transition(tmp_path, call_tool):
    store = RhinoBeyondStore(tmp_path / "project.sqlite3")
    artifacts = PlanArtifacts(
        store,
        tmp_path,
        tmp_path / "rename.json",
        lambda path: json.loads(path.read_text(encoding="utf-8")),
        lambda path, value: path.write_text(json.dumps(value), encoding="utf-8"),
    )
    server = planning_server(tmp_path / "project.sqlite3")
    plan_workspace.register(server, SimpleNamespace(workspace=artifacts), None)
    _, created = call_tool(server, CREATE, target="plan", title="Entrance review", goal="Review entrance circulation")
    plan = {"target": "plan", "plan_id": created["plan"]["plan_id"]}

    _, blocked = call_tool(server, UPDATE, **plan, status="completed")
    assert blocked["status"] == "error"
    assert blocked["error_code"] == "use_set_working_complete"
    assert "plan_03-set_working tool" in blocked["next_step_guide"]

    _, done = call_tool(
        server,
        "plan_03-set_working",
        plan_id=created["plan"]["plan_id"],
        mode="complete",
        completed_summary="현관 동선 검토 완료",
    )
    assert done["plan_status"] == "completed"
    assert "plan_05-get tool" in done["next_step_guide"]

    for changes in ({"title": "Already complete"}, {"status": "running"}):
        _, result = call_tool(server, UPDATE, **plan, **changes)
        assert "next_step_guide" not in result


def test_plan_03_complete_returns_cleanup_checklist_and_best_effort_audit(tmp_path, call_tool):
    store = RhinoBeyondStore(tmp_path / "project.sqlite3")
    artifacts = PlanArtifacts(
        store,
        tmp_path,
        tmp_path / "rename.json",
        lambda path: json.loads(path.read_text(encoding="utf-8")),
        lambda path, value: path.write_text(json.dumps(value), encoding="utf-8"),
    )
    runtime = SimpleNamespace(workspace=artifacts)
    plan_id = store.create_plan(title="Closeout review", goal="Audit layout and view cleanup")["plan_id"]

    # 1) Connected sender succeeds: cleanup_required, cleanup_checklist, and cleanup_audit are attached.
    seen_requests = []

    def ok_send(raw):
        req = json.loads(raw)
        seen_requests.append(req)
        return json.dumps({
            "status": "success",
            "layout_details": [{"name": f"A{i:03d}", "details": []} for i in range(35)],
            "named_views": [{"name": "Entrance"}, {"name": "TmpStudy"}],
            "clipping_planes": [],
        })

    server_ok = FastMCP("Complete audit ok")
    plan_workspace.register(server_ok, runtime, ok_send)
    set_working_tool = asyncio.run(server_ok.get_tool("plan_03-set_working"))

    start_res = set_working_tool.fn(plan_id=plan_id, mode="start").structured_content
    assert start_res["status"] == "executed"
    assert "cleanup_required" not in start_res
    assert "cleanup_checklist" not in start_res
    assert "cleanup_audit" not in start_res
    assert seen_requests == []

    # 1) Connected sender with active layouts/views enters 2-stage cleanup_pending first.
    pending_res = set_working_tool.fn(plan_id=plan_id, mode="complete").structured_content
    assert pending_res["status"] == "cleanup_pending"
    assert pending_res["working"] is True
    assert pending_res["plan_status"] == "running"
    assert pending_res["missing_completed_summary"] is True
    assert seen_requests == [{"type": "get_rhino_context", "sections": ["layout_details", "named_views", "clipping_planes"], "selection_limit": 0}]
    assert pending_res["cleanup_audit"]["layout_count"] == 35
    assert pending_res["cleanup_audit"]["named_view_count"] == 2
    assert pending_res["cleanup_audit"]["local_clipping_plane_count"] == 0
    assert pending_res["cleanup_audit"]["layout_names"] == [f"A{i:03d}" for i in range(30)]
    assert pending_res["cleanup_audit"]["named_view_names"] == ["Entrance", "TmpStudy"]
    assert len(pending_res["cleanup_audit"]["layout_references"]) == 30
    assert pending_res["cleanup_audit"]["local_clipping_planes"] == []
    assert pending_res["cleanup_audit"]["unreferenced_local_clipping_planes"] == []

    # Confirming cleanup completes cleanly with compact payload and cleanup_note.
    complete_res = set_working_tool.fn(
        plan_id=plan_id,
        mode="complete",
        completed_summary="최종 레이아웃 정리 및 제출 PDF 확정",
        cleanup_confirmed=True,
        cleanup_note="임시 Layout 삭제 완료, 제출용 A000-A034 유지",
    ).structured_content
    assert complete_res["status"] == "executed"
    assert complete_res["plan_status"] == "completed"
    assert complete_res["working"] is False
    assert complete_res["cleanup_note"] == "임시 Layout 삭제 완료, 제출용 A000-A034 유지"
    assert "grounding" not in complete_res and "goal" not in complete_res
    assert complete_res["cleanup_required"] is True
    assert len(complete_res["cleanup_checklist"]) == 5
    assert complete_res["cleanup_audit"]["layout_count"] == 35

    # 2) Failing sender still gates on missing summary unless cleanup_confirmed=True.
    def failing_send(_raw):
        raise RuntimeError("Bridge temporarily disconnected")

    plan_id_2 = store.create_plan(title="Offline closeout", goal="Must not fail when bridge fails")["plan_id"]
    server_fail = FastMCP("Complete audit fail")
    plan_workspace.register(server_fail, runtime, failing_send)
    fail_tool = asyncio.run(server_fail.get_tool("plan_03-set_working"))
    res_fail_pending = fail_tool.fn(plan_id=plan_id_2, mode="complete").structured_content
    assert res_fail_pending["status"] == "cleanup_pending"
    assert "cleanup_audit" not in res_fail_pending

    res_fail = fail_tool.fn(plan_id=plan_id_2, mode="complete", cleanup_confirmed=True).structured_content
    assert res_fail["status"] == "executed"
    assert res_fail["plan_status"] == "completed"
    assert res_fail["cleanup_required"] is True
    assert len(res_fail["cleanup_checklist"]) == 6
    assert "cleanup_audit" not in res_fail

    plan_id_3 = store.create_plan(title="CallTool closeout", goal="Boundary test")["plan_id"]
    reply, body = call_tool(server_fail, "plan_03-set_working", plan_id=plan_id_3, mode="complete", cleanup_confirmed=True)
    assert not reply.is_error
    assert body["status"] == "executed" and body["plan_status"] == "completed"

    # 3) send=None + completed_summary completes directly without extra roundtrip.
    plan_id_4 = store.create_plan(title="No sender", goal="No bridge")["plan_id"]
    server_none = FastMCP("Complete no sender")
    plan_workspace.register(server_none, runtime, None)
    none_tool = asyncio.run(server_none.get_tool("plan_03-set_working"))
    res_none = none_tool.fn(plan_id=plan_id_4, mode="complete", cleanup_confirmed=True).structured_content
    assert res_none["cleanup_required"] is True
    assert len(res_none["cleanup_checklist"]) == 6
    assert "cleanup_audit" not in res_none

    plan_id_5 = store.create_plan(title="With summary", goal="Closeout with summary")["plan_id"]
    res_summary = none_tool.fn(
        plan_id=plan_id_5,
        mode="complete",
        completed_summary="최종 대안 확정 및 제출 PDF 생성 완료",
    ).structured_content
    assert res_summary["status"] == "executed"
    assert res_summary["completed_summary"] == "최종 대안 확정 및 제출 PDF 생성 완료"
    assert "completed_summary" not in res_summary["next_step_guide"]
    assert len(res_summary["cleanup_checklist"]) == 5


def test_plan_completed_summary_lifecycle(tmp_path, monkeypatch, call_tool):
    from rhinobeyond.plan.output import PLAN_HANDOFF_FIELDS

    assert "completed_summary" in PLAN_HANDOFF_FIELDS
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    database = tmp_path / "project.sqlite3"
    store = RhinoBeyondStore(database)
    artifacts = PlanArtifacts(
        store,
        tmp_path,
        tmp_path / "rename.json",
        lambda path: json.loads(path.read_text(encoding="utf-8")),
        lambda path, value: path.write_text(json.dumps(value), encoding="utf-8"),
    )
    server = planning_server(database)
    plan_workspace.register(server, SimpleNamespace(workspace=artifacts), None)

    _, created = call_tool(server, CREATE, target="plan", title="Lobby staircase",
                           goal="Finalize stair width and landing")
    plan_id = created["plan"]["plan_id"]

    _, started = call_tool(server, "plan_03-set_working", plan_id=plan_id, mode="start")
    assert started["completed_summary"] == ""
    _, next_ver = call_tool(server, "plan_03-set_working", plan_id=plan_id, mode="next_version")
    assert next_ver["version_no"] == 2
    assert next_ver["completed_summary"] == ""

    summary_path = str((tmp_path / ".rhinobeyond/produced/review.pdf").resolve())
    _, completed = call_tool(
        server,
        "plan_03-set_working",
        plan_id=plan_id,
        mode="complete",
        completed_summary=f"계단 폭 1800mm 확정. 산출물: {summary_path}",
    )
    assert completed["plan_status"] == "completed"
    assert completed["completed_summary"] == f"계단 폭 1800mm 확정. 산출물: {summary_path}"

    _, fetched = call_tool(server, GET, target="plan", plan_id=plan_id, include_details=True)
    assert fetched["plan"]["completed_summary"] == f"계단 폭 1800mm 확정. 산출물: {summary_path}"

    _, listed = call_tool(server, LIST, target="plan")
    assert listed["plans"][0]["completed_summary"] == f"계단 폭 1800mm 확정. 산출물: {summary_path}"

    _, updated = call_tool(server, UPDATE, target="plan", plan_id=plan_id,
                           completed_summary="보완: 2층 참 난간 상세 추가")
    assert updated["status"] == "updated"
    _, refetched = call_tool(server, GET, target="plan", plan_id=plan_id, include_details=True)
    assert refetched["plan"]["completed_summary"] == "보완: 2층 참 난간 상세 추가"

    _, cleared = call_tool(server, UPDATE, target="plan", plan_id=plan_id, completed_summary="")
    assert cleared["changed"] is True
    _, after_clear = call_tool(server, GET, target="plan", plan_id=plan_id, include_details=True)
    assert after_clear["plan"]["completed_summary"] == ""
