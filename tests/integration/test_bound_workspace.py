"""Exercise shared Plan records and separate capture folders across bound workers."""
import asyncio
import base64
from contextlib import AsyncExitStack, asynccontextmanager, closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import pytest
from mcp.shared.exceptions import MCPError

from bound_server_fixture import LAYOUT, LOST_REPLY, METADATA_IDS, NAMED_VIEW
from render_tool_declarations import ROOT, open_stdio, stdio_parameters


CAPTURE_SIZE = 128
FULL_SCALE = 100
PLAN_GOAL = "Review the entrance"
STEP_HANDOFF = {
    "takeaways": r"Z:\review\entrance",
    "design_rationale": "Consult the section first.\nCheck the stair landing.",
}


async def call(client, name, **arguments):
    result = await client.call_tool(name, arguments)
    assert not result.is_error, result.content
    value = payload(result)
    assert value.get("status") != "error", value
    return value


def payload(result):
    assert result.content == [] and result.structured_content is not None, result
    return result.structured_content


async def start_plan(client, model, folder):
    created = await call(client, "plan_02-create", request={
        "target": "plan", "title": model, "goal": PLAN_GOAL,
    })
    plan_id = created["plan"]["plan_id"]
    return plan_id, await call(client, "plan_03-execute_looping", plan_id=plan_id, artifact_name=folder)


def selected_step(plan_id, loop):
    step = {"plan_id": plan_id, "loop_no": loop["loop_no"], "step_id": loop["next_step_id"]}
    assert loop["current_step"]["step_id"] == step["step_id"]
    assert loop["current_step"]["status"] == "running"
    return step


async def assert_scripts(client, model, artifact, **routing):
    user_data = {"reference": r"Z:\catalog\A.3dm", "status": "success",
                 "nested": [{"object_id": "custom", "status": "success"}],
                 "raw": '{"status":"success"}'}
    for tool, field in (("script_01-run_project_python", "code"), ("script_02-run_rhino", "script")):
        receipt = await client.call_tool(tool, {**routing, field: json.dumps(user_data)})
        assert not receipt.is_error, receipt.content
        body = payload(receipt)
        assert body["result"] == user_data and body["completed"] is True
        if field == "code":
            assert Path(body["artifact_dir"]).as_posix() == artifact

    saved = await client.call_tool("script_04-save_document", routing)
    assert not saved.is_error, saved.content
    assert payload(saved) == {"status": "executed", "saved": True, "modified": False}
    assert model.read_bytes() == b"saved once"

    unclear = await client.call_tool("script_04-save_document", routing)
    evidence = payload(unclear)
    assert evidence["error_code"] == "save_result_unconfirmed"
    assert evidence["saved"] is None and evidence["requires_reconciliation"] is True
    assert model.read_bytes() == b"saved twice"


async def save_capture(client, model, directory, step, root):
    view = await call(client, "inspect_03-get_document_context", sections=["display_modes"])
    # This fixture imitates an older Bridge that only supplies a mode identity.
    assert "대표 뷰" in view["display_modes"][0]["description"]
    result = await client.call_tool("capture_04-defined_view", {
        "target_kind": "named_view", "target": "Entrance", "scale_percent": FULL_SCALE, "expected_model_path": model,
        "display_mode": view["display_modes"][0]["id"], "include_usage": True,
    })
    assert not result.is_error, result.content
    saved = result.structured_content["image_file"]
    assert saved["status"] == "saved" and saved["lifetime"] == "plan"
    path = saved["path"]
    assert Path(path).parent.as_posix() == f".almond/produced/{directory}/captures"
    image, = result.content
    assert image.type == "image"
    assert (root / path).read_bytes() == base64.b64decode(image.data)
    usage = result.structured_content["usage"]
    assert result.structured_content == {"status": "executed", "image_file": saved, "usage": usage}
    assert usage["width"] == usage["height"] == CAPTURE_SIZE
    await call(client, "plan_12-update", request={
        "target": "step", **step, "output_refs": [f"file: {path}", "named view: Entrance"],
    })
    return path


async def step_refs(client, step):
    result = await call(client, "plan_05-get", request={"target": "step", **step, "include_details": True})
    return result["step"]["output_refs"]


async def current_work(client, *, include_ids=False):
    response = await call(client, "context_04-get_project_info",
                          option=["current_plan_loop_step"], include_ids=include_ids)
    assert set(response) == {"status", "current_plan_loop_step"}
    return response["current_plan_loop_step"]


async def assert_project_page(client, models, step, folder):
    for model in models:
        result = await call(client, "context_05-upsert_project_file", file_name=model)
        assert result == {"status": "executed", "file_name": model, "description": None}

    query = {"option": ["project", "document", "current_plan_loop_step"], "files_limit": 1}
    first = await call(client, "context_04-get_project_info", **query)
    second = await call(client, "context_04-get_project_info", **query, files_offset=1, include_ids=True)
    assert set(first) == set(second) == {
        "status", "project", "document", "current_plan_loop_step", "layer_tree", "named_views", "layouts",
    }
    assert first["status"] == second["status"] == "executed"
    for offset, (page, model) in enumerate(zip((first, second), sorted(models), strict=True)):
        assert page["project"]["files"] == [{"file_name": model, "description": None}]
        assert page["project"]["files_page"] == {"total": len(models), "offset": offset}
        assert page["project"]["worksession_files"] == []
    assert "runtime_serial_number" not in first["document"]
    assert second["document"]["runtime_serial_number"] == 1
    plan = {"name": models[0], "goal": PLAN_GOAL}
    step_summary = {"name": "programme", "goal": "", **STEP_HANDOFF}
    directory = f".almond/produced/{folder}"
    expected = {
        "database": ".almond/scene.sqlite3",
        "loop_no": step["loop_no"],
        "read_only": False,
        "plan": plan,
        "step": step_summary,
        "produced_location": {"plan_artifact_dir": directory, "artifact_dir": f"{directory}/01"},
    }
    assert first["current_plan_loop_step"] == expected
    assert second["current_plan_loop_step"] == {
        **expected, "plan": {**plan, "id": step["plan_id"]}, "step": {**step_summary, "id": step["step_id"]},
    }


async def assert_worksession(client, root, model_name, registered_names):
    fixture = (root / model_name).with_suffix(".worksession.json")
    paths = ("structure/link.3dm", "envelope/link.3dm")
    fixture.write_text(json.dumps([{"file_path": str(root / path)} for path in paths]), encoding="utf-8")

    result = await call(client, "context_04-get_project_info", option=["project"])
    project = result["project"]
    assert project["is_bound_document"] is True
    assert project["files"] == [{"file_name": name, "description": None} for name in sorted(registered_names)]
    assert project["worksession_files"] == [{"file_path": path} for path in paths]

    fixture.write_text("null", encoding="utf-8")
    incomplete = await call(client, "context_04-get_project_info", option=["project"])
    assert incomplete["project"] == {**project, "worksession_files": None}
    assert any(warning.startswith("worksession_files:") for warning in incomplete["warnings"])


async def assert_document_catalogs(client):
    tool = "context_04-get_project_info"
    tree = {
        "건축": {"error": {"object_id": {}}},
        r"Z:\models\facade": {"__proto__": {}},
    }
    names = {
        "layouts": [{"name": LAYOUT["name"]}],
        "named_views": [{"name": NAMED_VIEW["name"]}],
        "layer_tree": tree,
    }
    document_only = await call(client, tool, option=["document"])
    assert set(document_only) == {"status", "document", *names}
    assert {key: document_only[key] for key in names} == names
    mixed = await call(client, tool, option=["document", "layouts"], include_ids=True)
    assert {key: mixed[key] for key in names} == names

    catalogues = {"layouts": [LAYOUT], "named_views": [NAMED_VIEW], "layer_tree": tree}
    standalone = await call(client, tool, option=list(catalogues))
    assert standalone == {"status": "executed", **catalogues}
    default = await call(client, tool)
    assert {key: default[key] for key in catalogues} == catalogues
    inspect = await call(client, "inspect_03-get_document_context", sections=["layer_tree"])
    assert inspect["layer_tree"] == "건축\n  error\n    object_id\nZ:\\models\\facade\n  __proto__"


def test_bound_workspace_isolation(tmp_path):
    async def run():
        models = ("entrance.3dm", "courtyard.3dm")
        folders = ("261126_entrance", "261126_courtyard")
        async with AsyncExitStack() as stack:
            clients = []
            for model, slot, prefix in zip(models, ("A", "B"), ("a", "b"), strict=True):
                params = stdio_parameters("terminal", tmp_path, model_name=model)
                params.env.update(ALMOND_TEST_SLOT=slot, ALMOND_TEST_TOKEN=prefix * 32)
                client, _ = await stack.enter_async_context(open_stdio(params))
                clients.append(client)

            entrance, courtyard = clients
            assert await current_work(entrance, include_ids=True) == {
                "database": ".almond/scene.sqlite3", "plan": None, "step": None,
                "produced_location": {"plan_artifact_dir": None, "artifact_dir": None},
            }
            entrance_plan, loop = await start_plan(entrance, models[0], folders[0])
            entrance_step = selected_step(entrance_plan, loop)
            blocked_step = {**entrance_step, "step_id": loop["steps"][1]["step_id"]}
            start = await entrance.call_tool("plan_12-update", {"request": {"target": "step", "status": "running", **blocked_step}})
            error = payload(start)
            assert error["status"] == "error" and error["error_code"] == "step_predecessor_incomplete"
            assert entrance_step["step_id"] in error["message"]
            assert (await current_work(courtyard))["plan"] is None
            assert (await current_work(entrance, include_ids=True))["step"]["id"] == entrance_step["step_id"]
            courtyard_plan, next_loop = await start_plan(courtyard, models[1], folders[1])
            courtyard_step = selected_step(courtyard_plan, next_loop)
            await call(entrance, "plan_12-update", request={"target": "step", **entrance_step, **STEP_HANDOFF})
            await assert_document_catalogs(entrance)
            await assert_project_page(entrance, models, entrance_step, folders[0])
            await assert_worksession(courtyard, tmp_path, models[1], models)
            await assert_scripts(entrance, tmp_path / models[0], f".almond/produced/{folders[0]}/01")
            invalid = await entrance.call_tool("analysis_04-export_structural_report", {
                "path": "rejected/report.md", "unknown_field": True,
            })
            assert invalid.is_error
            assert not (tmp_path / ".almond" / "produced" / folders[0] / "01" / "rejected").exists()
            first = await save_capture(entrance, models[0], f"{folders[0]}/01", entrance_step, tmp_path)
            second = await save_capture(courtyard, models[1], f"{folders[1]}/01", courtyard_step, tmp_path)
            assert await step_refs(courtyard, entrance_step) == [f"file: {first}", "named view: Entrance"]
            assert await step_refs(entrance, courtyard_step) == [f"file: {second}", "named view: Entrance"]

            assert (tmp_path / first).read_bytes() != (tmp_path / second).read_bytes()

            rejected = await entrance.call_tool("capture_04-defined_view", {
                "target_kind": "layout", "target": "Entrance", "scale_percent": FULL_SCALE,
                "width": CAPTURE_SIZE, "height": CAPTURE_SIZE,
            })
            assert rejected.is_error
            value = rejected.structured_content
            assert set(value) == {"status", "message", "error_code"}
            assert value["status"] == "error" and value["error_code"] == "invalid_arguments"
            assert rejected.is_error and rejected.content == []

            # One connection keeps its original selection while another advances the Plan.
            original_work = await current_work(entrance, include_ids=True)
            plan_id = entrance_step["plan_id"]
            for _ in next_loop["steps"]:
                await call(courtyard, "plan_11-next_step")
            new_loop = await call(courtyard, "plan_03-execute_looping", plan_id=plan_id)
            new_step = selected_step(plan_id, new_loop)
            assert new_step["step_id"] == entrance_step["step_id"]
            await call(courtyard, "plan_12-update", request={
                "target": "plan", "plan_id": plan_id, "loop_no": new_loop["loop_no"], "goal": "Review the courtyard",
            })
            await call(courtyard, "plan_12-update", request={
                "target": "step", **new_step, "takeaways": "Updated for the next Loop",
            })
            assert (await current_work(courtyard))["step"]["takeaways"] == "Updated for the next Loop"
            assert await current_work(entrance, include_ids=True) == {**original_work, "read_only": True}

    asyncio.run(run())


@pytest.mark.parametrize("route", ("terminal", "beyond"))
@pytest.mark.parametrize("publish", ("normal", "receipt_failed"))
def test_plan_step_handoff(tmp_path, route, publish):
    async def run():
        params = stdio_parameters(route, tmp_path)
        if route == "beyond":
            params.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
            params.env["PYTHONPATH"] += os.pathsep + str(ROOT / "src/runtime/beyond/tests")
        async with open_stdio(params) as (client, _):
            routing = {}
            if route == "beyond":
                connection = await call(client, "connect_02-session", host_id="disposable",
                                        model_path=str(tmp_path / "model" / "disposable.3dm"))
                routing = {"connection_id": connection["connection_id"]}
            phase = await call(client, "plan_02-create", **routing, request={
                "target": "phase", "name": "Review", "previous_id": "phase_future",
            })
            created = await call(client, "plan_02-create", **routing, request={
                "target": "plan", "title": "Entrance", "goal": PLAN_GOAL, "phase_id": phase["phase"]["phase_id"],
                "previous_id": "plan_future", "depends_on": ["plan_future"], "scope": "drawing",
            })
            plan_id = created["plan"]["plan_id"]
            loop = await call(client, "plan_03-execute_looping", **routing, plan_id=plan_id)
            first, second = [s["step_id"] for s in loop["steps"][:2]]
            assert loop["current_step"]["step_id"] == first
            assert loop["current_step"]["status"] == "running"
            for target in (plan_id, "plan_other"):
                duplicate = await client.call_tool("plan_03-execute_looping", {**routing, "plan_id": target})
                denial = payload(duplicate)
                assert denial["error_code"] == "loop_already_active" and denial["plan_id"] == plan_id
            queried = await call(client, "plan_05-get", **routing, request={"target": "plan", "plan_id": plan_id})
            assert (queried["loop_no"], queried["revision"]) == (loop["loop_no"], loop["revision"])
            blocked = await client.call_tool("plan_12-update", {**routing, "request": {
                "target": "step", "plan_id": plan_id, "step_id": second, "status": "completed",
            }})
            error = payload(blocked)
            assert error["status"] == "error" and error["error_code"] == "step_predecessor_incomplete"
            assert first in error["message"]

            root = tmp_path / "model" if route == "beyond" else tmp_path
            cleanup_log = root / "fixture-temp-cleanup.txt"
            active_step = {"target": "step", "plan_id": plan_id, "step_id": first}
            before = await call(client, "plan_05-get", **routing, request={**active_step, "include_details": True})
            blocked = await client.call_tool("plan_12-update", {**routing, "request": {
                **active_step, "status": "completed", "takeaways": "Must not be saved",
            }})
            error = payload(blocked)
            assert error["error_code"] == "active_step_requires_next_step"
            assert not error["changed"] and error["cleanup_state"] == "not_started"
            assert "plan_11-next_step tool" in error["next_step_guide"]
            assert await call(client, "plan_05-get", **routing, request={**active_step, "include_details": True}) == before
            assert not cleanup_log.exists()

            await call(client, "plan_12-update", **routing, request={
                **active_step, **STEP_HANDOFF,
            })
            artifact = loop["artifact_dir"]
            report = root / artifact / "drawing.txt"
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text("drawing for the report", encoding="utf-8")
            next_step = await call(client, "plan_11-next_step", **routing)
            assert STEP_HANDOFF.items() <= next_step["completed_step"].items()
            assert next_step["completed_step"]["status"] == "completed"
            assert next_step["current_step"]["step_id"] == second
            assert next_step["current_step"]["status"] == "running"
            assert cleanup_log.read_text(encoding="utf-8").splitlines() == ["cleanup"]
            inactive = await call(client, "plan_12-update", **routing, request={
                **active_step, "status": "completed", "takeaways": "Reviewed for the report",
            })
            assert inactive["changed"] and inactive["step"]["status"] == "completed"
            assert cleanup_log.read_text(encoding="utf-8").splitlines() == ["cleanup"]
            guide = {"workflow": "inspection"}
            assert (await call(client, "context_01-get_policy", **guide))["selected_guide"] == guide
            for _ in loop["steps"][1:-1]:
                next_step = await call(client, "plan_11-next_step", **routing)
            last = loop["steps"][-1]["step_id"]
            assert next_step["current_step"]["step_id"] == last

            # Editing an earlier Step must not let the last Step falsely finish the Loop.
            await call(client, "plan_12-update", **routing, request={**active_step, "status": "pending"})
            plan_request = {"target": "plan", "plan_id": plan_id, "include_details": True}
            before = await call(client, "plan_05-get", **routing, request=plan_request)
            state, = (root / ".almond/.sessions").glob("*/work.json")
            selection = state.read_bytes()
            cleanup = cleanup_log.read_bytes()
            blocked = await client.call_tool("plan_11-next_step", routing)
            error = payload(blocked)
            assert error["error_code"] == "step_predecessor_incomplete" and first in error["message"]
            assert not error["changed"] and error["cleanup_state"] == "not_started"
            assert "plan_05-get tool" in error["next_step_guide"]
            assert "loop_finished" not in error and "artifact_dir" not in error
            assert await call(client, "plan_05-get", **routing, request=plan_request) == before
            assert state.read_bytes() == selection and cleanup_log.read_bytes() == cleanup

            # The existing edit path can resolve the reopened Step before normal completion.
            await call(client, "plan_12-update", **routing, request={**active_step, "status": "completed"})
            if publish == "receipt_failed":
                cleanup = cleanup_log.read_bytes()
                with closing(sqlite3.connect(root / ".almond/scene.sqlite3")) as db, db:
                    db.execute("""CREATE TRIGGER fail_receipt BEFORE INSERT ON workspace_loop_transitions
                                  BEGIN SELECT RAISE(ABORT, 'receipt failed'); END""")
                blocked = await client.call_tool("plan_11-next_step", routing)
                assert blocked.structured_content is not None
                error = blocked.structured_content
                assert error["error_code"] == "step_selection_unconfirmed" and error["cleanup_state"] == "confirmed"
                assert "loop_finished" not in error and "artifact_dir" not in error
                assert state.read_bytes() == selection
                assert cleanup_log.read_bytes().splitlines() == [*cleanup.splitlines(), b"cleanup"]
                queried = await call(client, "plan_05-get", **routing, request={**plan_request, "loop_no": loop["loop_no"]})
                assert queried["plan"]["loop_artifact_dir"] == artifact and queried["status"] == loop["plan_status"]
                assert all(step["status"] == "completed" for step in queried["plan"]["steps"])
                assert report.read_text(encoding="utf-8") == "drawing for the report"
                return
            next_step = await call(client, "plan_11-next_step", **routing)
            assert next_step["loop_finished"] and next_step["current_step"] is None
            assert next_step["artifact_dir"] == artifact and report.read_text(encoding="utf-8") == "drawing for the report"
            assert "If there are drawings, use artifact_dir" in next_step["next_step_guide"]
            assert next_step["completed_step"]["step_id"] == loop["steps"][-1]["step_id"]
            state, = (root / ".almond/.sessions").glob("*/work.json")
            assert json.loads(state.read_text(encoding="utf-8")) == {
                "step_id": loop["steps"][-1]["step_id"], "loop_no": loop["loop_no"],
            }
            work = await call(client, "context_04-get_project_info", **routing, option=["current_plan_loop_step"])
            assert work["current_plan_loop_step"]["plan"] is None
            queried = await call(client, "plan_05-get", **routing, request={"target": "plan", "plan_id": plan_id})
            assert queried["status"] == loop["plan_status"]
            closed = await call(client, "plan_12-update", **routing, request={
                "target": "plan", "plan_id": plan_id, "status": "completed",
            })
            assert "PDF" in closed["next_step_guide"]

    asyncio.run(run())


@pytest.mark.parametrize("route", ("terminal", "beyond"))
def test_overlapping_next_step(tmp_path, route):
    root = tmp_path / "model" if route == "beyond" else tmp_path
    params = stdio_parameters(route, tmp_path)
    if route == "beyond":
        assert params.env is not None
        params.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
        params.env["PYTHONPATH"] += os.pathsep + str(ROOT / "src/runtime/beyond/tests")

    async def run():
        async with open_stdio(params) as (client, _):
            routing = {}
            if route == "beyond":
                bound = await call(client, "connect_02-session", host_id="disposable",
                                   model_path=str(root / "disposable.3dm"))
                routing = {"connection_id": bound["connection_id"]}
            plan = await call(client, "plan_02-create", **routing, request={
                "target": "plan", "title": "Overlapping Steps", "goal": PLAN_GOAL, "scope": "drawing",
            })
            plan_id = plan["plan"]["plan_id"]
            loop = await call(client, "plan_03-execute_looping", **routing, plan_id=plan_id)
            logs = root / "fixture-temp-cleanup.txt"
            (root / "fixture-pause-admission").touch()
            first = asyncio.create_task(call(client, "plan_11-next_step", **routing))
            try:
                async with asyncio.timeout(10):
                    while not (root / "fixture-admission-paused").is_file():
                        await asyncio.sleep(0.02)
                assert not first.done() and not logs.exists()
                second = asyncio.create_task(client.call_tool("plan_11-next_step", routing))
                done, _ = await asyncio.wait({second}, timeout=2)
                if done:
                    assert not logs.exists()
            finally:
                (root / "fixture-release-admission").touch()

            advanced, duplicate = await asyncio.gather(first, second)
            value = payload(duplicate)
            current = await call(client, "plan_05-get", **routing, request={
                "target": "plan", "plan_id": plan_id, "loop_no": loop["loop_no"], "include_details": True,
            })
            states = [step["status"] for step in current["plan"]["steps"]]
            assert duplicate.is_error and value["error_code"] == "step_transition_in_progress", (value, states)
            assert duplicate.structured_content == value and done
            assert states[:3] == ["completed", "running", "pending"]
            assert logs.read_bytes().splitlines() == [b"cleanup"]
            next_result = await call(client, "plan_11-next_step", **routing)
            assert next_result["completed_step"]["step_id"] == advanced["current_step"]["step_id"]
            assert logs.read_bytes().splitlines() == [b"cleanup", b"cleanup"]

    asyncio.run(run())


@pytest.mark.parametrize("route", ("terminal", "beyond"))
@pytest.mark.parametrize("ending", (
    "normal", "first_python", "first_rhino", "publication_failed", "cleanup_unknown", "newer_loop", "reopened",
    "loop_file", "parent_file", "linked_parent", "repeat_python", "repeat_rhino", "repeat_publish", "repeat_temp",
    "resume_before", "resume_after", "repeat_resume_after", "resume_feedback",
    "peer_before", "peer_after", "repeat_peer_after", "phase_rename", "phase_reassigned", "approval_read_fault",
))
def test_final_script_output(tmp_path, route, ending):
    root = tmp_path / "model" if route == "beyond" else tmp_path
    params = stdio_parameters(route, tmp_path)
    if route == "beyond":
        assert params.env is not None
        params.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
        params.env["PYTHONPATH"] += os.pathsep + str(ROOT / "src/runtime/beyond/tests")

    async def attach(client):
        if route == "terminal":
            return {}
        value = await call(client, "connect_02-session", host_id="disposable",
                           model_path=str(root / "disposable.3dm"))
        return {"connection_id": value["connection_id"]}

    async def probe(client, routing, directory, label, *, allowed):
        tools = (("script_01-run_project_python", "code"), ("script_02-run_rhino", "script"))
        rhino_first = ending in {"first_rhino", "repeat_rhino", "resume_after", "repeat_resume_after"}
        for tool, field in reversed(tools) if rhino_first else tools:
            filename = f"{label}-{field}.txt"
            body = json.dumps({"fixture_output": filename})
            reply = await client.call_tool(tool, {**routing, field: body})
            value = payload(reply)
            if not allowed and field == "code":
                assert value.get("error_code") == "invalid_arguments", value
            else:
                assert not reply.is_error, value
                received = value["result"]
                expected = directory.relative_to(root).as_posix() if allowed else ""
                assert received["artifact_dir"] == expected
                if field == "code":
                    assert Path(received["working_directory"]) == directory
                    assert Path(value["artifact_dir"]).as_posix() == expected
                else:
                    assert received["working_directory"] is None
            if allowed:
                assert (directory / filename).read_bytes() == b"fixture render, not a PDF"
            else:
                assert not (directory / filename).exists()

    resume_check = ending in {"resume_before", "resume_after", "repeat_resume_after"}

    async def reject_collision(client, routing, path, reason):
        for tool, field in (("script_01-run_project_python", "code"), ("script_02-run_rhino", "script")):
            reply = await client.call_tool(tool, {**routing, field: '{"fixture_output":"blocked.txt"}'})
            value = payload(reply)
            assert reply.is_error and value["error_code"] == "invalid_arguments", value
            assert reason in value["message"], value
        assert not (path / "blocked.txt").exists()

    async def run():
        async with open_stdio(params) as (client, _):
            routing = await attach(client)
            plan_request = {"target": "plan", "title": "Final drawings", "goal": PLAN_GOAL, "scope": "drawing"}
            if ending in {"phase_rename", "phase_reassigned"}:
                phase = await call(client, "plan_02-create", **routing, request={"target": "phase", "name": "Draft"})
                plan_request["phase_id"] = phase["phase"]["phase_id"]
            plan_id = (await call(client, "plan_02-create", **routing, request=plan_request))["plan"]["plan_id"]
            loop = await call(client, "plan_03-execute_looping", **routing, plan_id=plan_id)
            repeated = ending.startswith("repeat_")
            approval = {"target": "plan", "plan_id": plan_id, "status": "completed"}
            previous = None
            previous_loop = None
            implicit = None
            if repeated:
                for _ in loop["steps"]:
                    await call(client, "plan_11-next_step", **routing)
                first = await call(client, "plan_12-update", **routing, request={**approval, "loop_no": loop["loop_no"]})
                assert first["changed"]
                previous_loop = first["plan"]["loop_no"]
                previous = root / loop["artifact_dir"]
                await probe(client, routing, previous, "previous", allowed=True)
                loop = await call(client, "plan_03-execute_looping", **routing, plan_id=plan_id)
                assert loop["loop_no"] == previous_loop + 1
            directory = root / loop["artifact_dir"]

            async def check_resume(session, connection, **changes):
                query = {"target": "plan", "plan_id": plan_id, "loop_no": loop["loop_no"], "include_details": True}
                before = await call(session, "plan_05-get", **connection, request=query)
                resumed = await call(session, "plan_03-execute_looping", **connection,
                                     plan_id=plan_id, resume=True, **changes)
                assert resumed["current_step"] is None and resumed["loop_no"] == loop["loop_no"]
                assert resumed["artifact_dir"] == loop["artifact_dir"]
                after = await call(session, "plan_05-get", **connection, request=query)
                if changes:
                    assert resumed["revision"] > finished["revision"]
                    assert after != before and resumed["feedback"] == changes["feedback"]
                    assert after["revision"] == resumed["revision"]
                    assert after["plan"]["steps"] == before["plan"]["steps"]
                else:
                    assert after == before
                work = await call(session, "context_04-get_project_info", **connection, option=["current_plan_loop_step"])
                assert work["current_plan_loop_step"]["plan"] is None

            warm = ending in {"normal", "newer_loop", "reopened"}
            if warm:
                await probe(client, routing, directory, "active", allowed=True)
            assert directory.exists() == warm
            for _ in loop["steps"][1:]:
                await call(client, "plan_11-next_step", **routing)

            failed_publish = ending in {"publication_failed", "repeat_publish"}
            failed_cleanup = ending in {"cleanup_unknown", "repeat_temp"}
            succeeded = not (failed_publish or failed_cleanup)
            if succeeded:
                finished = await call(client, "plan_11-next_step", **routing)
                assert finished["loop_finished"]
                assert "with this loop_no" in finished["next_step_guide"]
            else:
                marker = root / ("fixture-work-publication-failure" if failed_publish
                                 else "fixture-temp-cleanup-unknown")
                marker.touch()
                reply = await client.call_tool("plan_11-next_step", routing)
                marker.unlink()
                expected = "step_selection_unconfirmed" if failed_publish else "step_temp_cleanup_failed"
                assert payload(reply)["error_code"] == expected

            work = await call(client, "context_04-get_project_info", **routing, option=["current_plan_loop_step"])
            if not failed_cleanup:
                # Even when failure recovery publishes the same selection, it cannot authorize output.
                assert work["current_plan_loop_step"]["plan"] is None
                state, = (root / ".almond/.sessions").glob("*/work.json")
                assert json.loads(state.read_bytes()) == {"loop_no": loop["loop_no"], "step_id": loop["steps"][-1]["step_id"]}
            if ending == "resume_before":
                await check_resume(client, routing)
            await probe(client, routing, directory, "unapproved", allowed=False)
            assert directory.exists() == warm

            async def peer_feedback():
                peer = stdio_parameters("terminal", tmp_path / "p")
                assert peer.env is not None
                peer.env.update(ALMOND_TEST_ROOT=str(root), ALMOND_TEST_TOKEN="c" * 32, ALMOND_TEST_SLOT="C")
                async with open_stdio(peer) as (other, _):
                    await check_resume(other, {}, feedback="Changed on a separate connection")

            if ending == "peer_before":
                await peer_feedback()
            if ending == "phase_rename":
                renamed = await call(client, "plan_12-update", **routing, request={
                    "target": "phase", "phase_id": plan_request["phase_id"], "name": "Review",
                })
                assert renamed["changed"]
            if previous_loop is not None:
                wrong_loop = await client.call_tool("plan_12-update", {
                    **routing, "request": {**approval, "loop_no": previous_loop},
                })
                assert payload(wrong_loop)["status"] == "error"
                implicit = await call(client, "plan_12-update", **routing, request=approval)
                assert implicit["status"] == "no_change"
                await probe(client, routing, directory, "implicit", allowed=False)
                if succeeded:
                    peer = stdio_parameters("terminal", tmp_path / "peer")
                    assert peer.env is not None
                    peer.env.update(ALMOND_TEST_ROOT=str(root), ALMOND_TEST_TOKEN="b" * 32, ALMOND_TEST_SLOT="B")
                    async with open_stdio(peer) as (other, _):
                        peer_ack = await call(other, "plan_12-update", request={**approval, "loop_no": loop["loop_no"]})
                        assert peer_ack["status"] == "no_change" and "next_step_guide" not in peer_ack
                        await probe(other, {}, directory, "peer-approval", allowed=False)
                        await probe(client, routing, directory, "after-peer", allowed=False)
            approval_request = {**approval, "loop_no": loop["loop_no"]}
            if ending == "phase_reassigned":
                phase = await call(client, "plan_02-create", **routing, request={"target": "phase", "name": "Final"})
                approval_request["phase_id"] = phase["phase"]["phase_id"]
            if ending == "approval_read_fault":
                state, = (root / ".almond/.sessions").glob("*/work.json")
                original = state.read_bytes()
                state.write_bytes(b"incomplete JSON")
                try:
                    receipt = await call(client, "plan_12-update", **routing, request=approval_request)
                finally:
                    state.write_bytes(original)
                stored = await call(client, "plan_05-get", **routing, request={"target": "plan", "plan_id": plan_id})
                assert receipt["status"] == "updated" and receipt["changed"] is True
                assert receipt["plan"]["status"] == stored["status"] == "completed"
                assert receipt["plan"]["revision"] == stored["revision"]
                assert "출력 승인을 확인하지 못했습니다" in receipt["message"]
                assert "PDF" not in receipt.get("next_step_guide", "")
                await probe(client, routing, directory, "unconfirmed", allowed=False)
                assert not directory.exists()
                return
            approved = await call(client, "plan_12-update", **routing, request=approval_request)
            if previous is not None and implicit is not None:
                assert approved["status"] == "no_change" and approved["plan"] == implicit["plan"]
                assert ("PDF" in approved.get("next_step_guide", "")) == succeeded
                again = await call(client, "plan_12-update", **routing,
                                   request={**approval, "loop_no": loop["loop_no"]})
                assert again["status"] == "no_change" and again["plan"] == approved["plan"]
                assert "next_step_guide" not in again
                for field in ("code", "script"):
                    assert (previous / f"previous-{field}.txt").read_bytes() == b"fixture render, not a PDF"
            else:
                assert approved["changed"] and approved["plan"]["status"] == "completed"
                can_export = succeeded and ending not in {"peer_before", "phase_reassigned"}
                assert ("PDF" in approved["next_step_guide"]) == can_export
            if ending == "phase_reassigned":
                await probe(client, routing, directory, "reassigned", allowed=False)
                assert not directory.exists()
                return
            if ending in {"peer_before", "peer_after", "repeat_peer_after"}:
                if ending != "peer_before":
                    await probe(client, routing, directory, "approved-before-peer", allowed=True)
                    await peer_feedback()
                await probe(client, routing, directory, "stale-direct", allowed=False)
                await check_resume(client, routing)
                await probe(client, routing, directory, "stale-after-resume", allowed=False)
                retried = await call(client, "plan_12-update", **routing,
                                     request={**approval, "loop_no": loop["loop_no"]})
                assert retried["status"] == "no_change" and "next_step_guide" not in retried
                await probe(client, routing, directory, "stale-after-reapproval", allowed=False)
                expected = {"approved-before-peer-code.txt", "approved-before-peer-script.txt"}
                if ending == "peer_before":
                    assert not directory.exists()
                else:
                    assert {file.name for file in directory.iterdir()} == expected
                return
            if ending in {"resume_after", "repeat_resume_after"}:
                await check_resume(client, routing)
            if ending == "resume_feedback":
                await check_resume(client, routing, feedback="Changed after approval")
                await probe(client, routing, directory, "changed-revision", allowed=False)
                assert not directory.exists()
                return
            assert directory.exists() == warm
            if ending in {"loop_file", "parent_file"}:
                conflict = directory if ending == "loop_file" else directory.parent
                conflict.parent.mkdir(parents=True, exist_ok=True)
                conflict.write_bytes(b"existing file")
                await reject_collision(client, routing, directory, "not a directory")
                assert conflict.read_bytes() == b"existing file"
                return
            if ending == "linked_parent":
                other = tmp_path.parent / f"{tmp_path.name}-other"
                other.mkdir()
                (other / "existing.txt").write_bytes(b"other project")
                link = directory.parent
                link.parent.mkdir(parents=True, exist_ok=True)
                if os.name == "nt":
                    subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(other)],
                                   check=True, capture_output=True)
                else:
                    link.symlink_to(other, target_is_directory=True)
                await reject_collision(client, routing, directory, "filesystem links")
                assert {item.name for item in other.iterdir()} == {"existing.txt"}
                assert (other / "existing.txt").read_bytes() == b"other project"
                return
            if succeeded and not warm:
                reply = await client.call_tool("script_02-run_rhino", {**routing, "script": '{"fixture_no_write":true}'})
                assert not reply.is_error
                assert payload(reply)["result"] == {"fixture_no_write": True}
                assert not directory.exists()
            await probe(client, routing, directory, "approved", allowed=succeeded)
            assert directory.exists() == (warm or succeeded)
            if warm:
                assert (directory / "active-code.txt").read_bytes() == b"fixture render, not a PDF"
                assert (directory / "active-script.txt").read_bytes() == b"fixture render, not a PDF"
            if not succeeded:
                return

            if ending in {"newer_loop", "reopened"}:
                peer = stdio_parameters("terminal", tmp_path / "peer")
                assert peer.env is not None
                peer.env.update(ALMOND_TEST_ROOT=str(root), ALMOND_TEST_TOKEN="b" * 32, ALMOND_TEST_SLOT="B")
                async with open_stdio(peer) as (other, _):
                    await probe(other, {}, directory, "other-connection", allowed=False)
                    if ending == "reopened":
                        step = {"target": "step", "plan_id": plan_id, "step_id": loop["steps"][0]["step_id"]}
                        await call(other, "plan_12-update", request={**step, "status": "pending"})
                        await call(other, "plan_12-update", request={**step, "status": "completed"})
                        await check_resume(client, routing)
                        await probe(client, routing, directory, "recompleted", allowed=False)
                    else:
                        latest = await call(other, "plan_03-execute_looping", plan_id=plan_id)
                        assert latest["loop_no"] == loop["loop_no"] + 1
                        await probe(client, routing, directory, "historical", allowed=False)
                        await probe(other, {}, root / latest["artifact_dir"], "new-loop", allowed=True)
                return

            if route == "beyond":
                await call(client, "connect_04-disconnect", **routing)
                fresh = await attach(client)
                assert fresh != routing
                if repeated:
                    fresh_ack = await call(client, "plan_12-update", **fresh,
                                           request={**approval, "loop_no": loop["loop_no"]})
                    assert fresh_ack["status"] == "no_change" and "next_step_guide" not in fresh_ack
                if resume_check:
                    await check_resume(client, fresh)
                await probe(client, fresh, directory, "reconnected", allowed=False)
                return

        restart = params.model_copy(update={"env": dict(params.env or {}, ALMOND_TEST_ATTACHED="1")})
        async with open_stdio(restart) as (client, _):
            if repeated:
                fresh_ack = await call(client, "plan_12-update", request={**approval, "loop_no": loop["loop_no"]})
                assert fresh_ack["status"] == "no_change" and "next_step_guide" not in fresh_ack
            if resume_check:
                await check_resume(client, {})
            await probe(client, {}, directory, "restarted", allowed=False)

    asyncio.run(run())


@pytest.mark.parametrize(("route", "fault"), (
    ("terminal", "native_reply"), ("beyond", "native_reply"),
    ("beyond", "no_correlation"), ("beyond", "lost_worker_reply"),
))
def test_next_step_after_lost_reply(tmp_path, route, fault):
    async def run():
        async with lost_reply_session(tmp_path, route, fault) as (client, routing, root):
            created = await call(client, "plan_02-create", **routing, request={
                "target": "plan", "title": "Unconfirmed Temp", "goal": PLAN_GOAL,
            })
            plan_id = created["plan"]["plan_id"]
            loop = await call(client, "plan_03-execute_looping", **routing, plan_id=plan_id)
            first, second = [step["step_id"] for step in loop["steps"][:2]]
            (root / "fixture-drop-temp-reply").touch()
            tool = "plan_11-next_step"
            result = await client.call_tool(tool, routing)
            text = reply_text(result)
            await assert_unconfirmed_retry(client, tool, routing)

            db = root / ".almond" / "scene.sqlite3"
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
                rows = dict(conn.execute("SELECT step_id, status FROM generation_loop_steps WHERE plan_id=? AND loop_no=?",
                                         (plan_id, loop["loop_no"])))
            assert rows[first] == "completed" and rows[second] == "pending"
            assert (root / "fixture-temp-cleanup.txt").read_text(encoding="utf-8").splitlines() == ["cleanup"]
            if route == "beyond":
                assert_native_reply_lost(root, [True, False])
                listing = await call(client, "connect_01-list_up")
                target = next(item for item in listing["targets"] if item["connection_id"] == routing["connection_id"])
                assert target["state"] == "unconfirmed"

            if fault != "native_reply":
                assert result.is_error and "step_temp_cleanup_failed" not in text
                assert "unconfirmed" in text or "lost the worker" in text
                return

            failed = payload(result)
            assert failed["status"] == "error" and failed["error_code"] == "step_temp_cleanup_failed"
            assert failed["changed"] and failed["cleanup_state"] == "unknown" and failed["requires_reconciliation"]
            assert failed["plan"]["plan_id"] == plan_id and failed["plan"]["loop_no"] == loop["loop_no"]
            assert failed["step"]["step_id"] == first and failed["step"]["status"] == "completed"
            assert "Do not repeat" in failed["next_step_guide"] and "Resolve the cleanup" in failed["next_step_guide"]

    asyncio.run(run())


@asynccontextmanager
async def lost_reply_session(tmp_path, route, fault):
    params = stdio_parameters(route, tmp_path)
    root = tmp_path
    if route == "beyond":
        assert params.env is not None
        params.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
        params.env["PYTHONPATH"] += os.pathsep + str(ROOT / "src/runtime/beyond/tests")
        params.env[LOST_REPLY] = fault
        root = tmp_path / "model"
    async with open_stdio(params) as (client, _):
        routing = {}
        if route == "beyond":
            connected = await call(client, "connect_02-session", host_id="disposable",
                                   model_path=str(root / "disposable.3dm"))
            routing = {"connection_id": connected["connection_id"]}
        yield client, routing, root


async def assert_unconfirmed_retry(client, tool, routing):
    try:
        result = await client.call_tool(tool, routing)
    except MCPError as exc:
        message = str(exc)
    else:
        assert result.is_error
        message = reply_text(result)
    assert "unconfirmed" in message, message


def assert_native_reply_lost(root, acknowledged):
    state = json.loads((root / "fixture-worker-uncertainty.json").read_text(encoding="utf-8"))
    assert state["native_uncertain"] and state["operation_active"] is False
    assert [entry["acknowledged"] for entry in state["transport"]["requests"]] == acknowledged


def reply_text(result):
    return payload(result)["message"]


def test_beyond_save_after_lost_reply(tmp_path):
    async def run():
        async with lost_reply_session(tmp_path, "beyond", "native_reply") as (client, routing, root):
            (root / "fixture-drop-save-reply").touch()
            tool = "script_04-save_document"
            result = await client.call_tool(tool, routing)
            assert result.is_error and "Rhino execution outcome is unconfirmed" in reply_text(result)
            await assert_unconfirmed_retry(client, tool, routing)
            assert_native_reply_lost(root, [True, False])
            assert (root / "disposable.3dm").read_bytes() == b"saved once"

    asyncio.run(run())


@pytest.mark.parametrize("route", ("terminal", "beyond"))
def test_cleanup_unknown_after_reopen(tmp_path, route):
    async def run():
        root = tmp_path / "model" if route == "beyond" else tmp_path
        params = stdio_parameters(route, tmp_path)
        if route == "beyond":
            assert params.env is not None
            params.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
            params.env["PYTHONPATH"] += os.pathsep + str(ROOT / "src/runtime/beyond/tests")
        async with open_stdio(params) as (client, _):
            routing = {}
            if route == "beyond":
                connected = await call(client, "connect_02-session", host_id="disposable",
                                       model_path=str(root / "disposable.3dm"))
                routing = {"connection_id": connected["connection_id"]}
            created = await call(client, "plan_02-create", **routing, request={
                "target": "plan", "title": "Reopened Step", "goal": PLAN_GOAL,
            })
            plan_id = created["plan"]["plan_id"]
            loop = await call(client, "plan_03-execute_looping", **routing, plan_id=plan_id)
            for _ in loop["steps"]:
                await call(client, "plan_11-next_step", **routing)
            first = loop["steps"][0]["step_id"]
            await call(client, "plan_12-update", **routing, request={
                "target": "step", "plan_id": plan_id, "step_id": first, "status": "pending",
            })
            resumed = await call(client, "plan_03-execute_looping", **routing, plan_id=plan_id, resume=True)
            assert resumed["step_id"] == first
            (root / "fixture-temp-cleanup-unknown").touch()
            reply = await client.call_tool("plan_11-next_step", routing)
            failed = payload(reply)
            assert failed["error_code"] == "step_temp_cleanup_failed" and failed["cleanup_state"] == "unknown"
            guide = failed["next_step_guide"]
            assert "Temp" in guide and "Do not repeat" in guide and "resume=true" not in guide
            request = {"target": "plan", "plan_id": plan_id, "include_details": True}
            plan = await call(client, "plan_05-get", **routing, request=request)
            assert plan["loop_no"] == loop["loop_no"] and all(s["status"] == "completed" for s in plan["plan"]["steps"])
            cleanup = root / "fixture-temp-cleanup.txt"
            assert cleanup.read_text(encoding="utf-8").splitlines() == ["cleanup"] * (len(loop["steps"]) + 1)
            repeated = await client.call_tool("plan_11-next_step", routing)
            assert repeated.structured_content is not None
            assert repeated.structured_content["error_code"] == "step_not_running"
            assert cleanup.read_text(encoding="utf-8").splitlines() == ["cleanup"] * (len(loop["steps"]) + 1)

    asyncio.run(run())


@pytest.mark.parametrize("route", ("terminal", "beyond"))
def test_inspection_reports_results(tmp_path, route):
    async def run():
        params = stdio_parameters(route, tmp_path)
        if route == "beyond":
            assert params.env is not None
            params.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
            params.env["PYTHONPATH"] += os.pathsep + str(ROOT / "src/runtime/beyond/tests")

        async with open_stdio(params) as (client, _):
            routing = {}
            if route == "beyond":
                bound = await call(client, "connect_02-session", host_id="disposable",
                                   model_path=str(tmp_path / "model" / "disposable.3dm"))
                routing = {"connection_id": bound["connection_id"]}
            created = await call(client, "plan_02-create", **routing, request={
                "target": "plan", "title": "Opening inspection", "goal": PLAN_GOAL, "scope": "inspection",
            })
            plan_id = created["plan"]["plan_id"]
            loop = await call(client, "plan_03-execute_looping", **routing, plan_id=plan_id)
            result = loop
            for _ in loop["steps"]:
                result = await call(client, "plan_11-next_step", **routing)
            assert result["loop_finished"] and result["artifact_dir"] == loop["artifact_dir"]
            guide = result["next_step_guide"]
            assert "Report the actual results once and stop" in guide
            assert all(item in guide for item in ("If there are drawings", "feedback_reporting", "user confirmation"))
            plan = await call(client, "plan_05-get", **routing, request={"target": "plan", "plan_id": plan_id})
            assert plan["status"] == loop["plan_status"]

    asyncio.run(run())


@pytest.mark.parametrize("route", ("terminal", "beyond"))
@pytest.mark.parametrize("cleanup", ("confirmed", "unknown"))
def test_new_connection_resumes_explicitly(tmp_path, route, cleanup):
    async def run():
        params = stdio_parameters(route, tmp_path)
        model_root = tmp_path
        if route == "beyond":
            assert params.env is not None
            params.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
            params.env["PYTHONPATH"] += os.pathsep + str(ROOT / "src/runtime/beyond/tests")
            model_root = tmp_path / "model"
        sessions = model_root / ".almond/.sessions"
        cleanup_log = model_root / "fixture-temp-cleanup.txt"

        async def attach(client):
            if route == "terminal":
                return {}
            result = await call(client, "connect_02-session", host_id="disposable",
                                model_path=str(model_root / "disposable.3dm"))
            return {"connection_id": result["connection_id"]}

        async def begin(client, routing):
            created = await call(client, "plan_02-create", **routing, request={
                "target": "plan", "title": "Entrance", "goal": PLAN_GOAL, "scope": "inspection",
            })
            plan_id = created["plan"]["plan_id"]
            started = await call(client, "plan_03-execute_looping", **routing, plan_id=plan_id, feedback="Keep evidence")
            if cleanup == "confirmed":
                advanced = await call(client, "plan_11-next_step", **routing)
            else:
                (model_root / "fixture-temp-cleanup-unknown").touch()
                reply = await client.call_tool("plan_11-next_step", routing)
                advanced = payload(reply)
                assert advanced["error_code"] == "step_temp_cleanup_failed" and advanced["cleanup_state"] == "unknown"
                assert advanced["step"]["status"] == "completed"
                assert "Only after resolving" in advanced["next_step_guide"]
                following = await call(client, "plan_05-get", **routing, request={
                    "target": "step", "plan_id": plan_id, "step_id": started["steps"][1]["step_id"],
                })
                assert following["status"] == "pending"
            assert cleanup_log.read_text(encoding="utf-8").splitlines() == ["cleanup"]
            state, = sessions.glob("*/work.json")
            artifact = model_root / started["artifact_dir"] / "evidence.txt"
            artifact.parent.mkdir(parents=True, exist_ok=True)
            artifact.write_bytes(b"original evidence")
            if cleanup == "confirmed":
                # Model the legacy selection without an active Step.
                state.write_text(json.dumps({"plan_id": plan_id, "step_id": "", "loop_no": started["loop_no"]}), encoding="utf-8")
            return started, advanced, state, artifact

        async def resume(client, routing, started, advanced, old_state, artifact):
            project = await call(client, "context_04-get_project_info", **routing, option=["current_plan_loop_step"])
            assert project["current_plan_loop_step"]["plan"] is None
            resumed = await call(client, "plan_03-execute_looping", **routing, plan_id=started["plan_id"], resume=True)
            assert resumed["feedback"] == "Keep evidence"
            assert resumed["loop_no"] == started["loop_no"]
            if cleanup == "confirmed":
                assert resumed["current_step"] == advanced["current_step"] and resumed["revision"] == advanced["revision"]
            else:
                assert resumed["current_step"]["step_id"] == started["steps"][1]["step_id"]
                assert resumed["current_step"]["status"] == "running"
            assert cleanup_log.read_text(encoding="utf-8").splitlines() == ["cleanup"]
            assert resumed["artifact_dir"] == started["artifact_dir"] and artifact.read_bytes() == b"original evidence"
            new_state, = (p for p in sessions.glob("*/work.json") if p != old_state)
            assert new_state.parent.name != old_state.parent.name
            assert json.loads(new_state.read_text(encoding="utf-8"))["step_id"] == resumed["step_id"]

        async with open_stdio(params) as (client, _):
            first = await attach(client)
            evidence = await begin(client, first)
            if route == "beyond":
                await call(client, "connect_04-disconnect", **first)
                second = await attach(client)
                assert second != first
                await resume(client, second, *evidence)
                return

        second_params = params.model_copy(update={"env": dict(params.env or {}, ALMOND_TEST_TOKEN="b" * 32)})
        async with open_stdio(second_params) as (client, _):
            await resume(client, {}, *evidence)

    asyncio.run(run())


@pytest.mark.parametrize("route", ("terminal", "beyond"))
@pytest.mark.parametrize("case", ("advanced", "published", "history_direct", "history_query"))
def test_stale_start_stdio(tmp_path, route, case):
    async def run():
        params = stdio_parameters(route, tmp_path)
        root = tmp_path
        if route == "beyond":
            assert params.env is not None
            params.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
            params.env["PYTHONPATH"] += os.pathsep + str(ROOT / "src/runtime/beyond/tests")
            root = tmp_path / "model"
        peer = stdio_parameters("terminal", tmp_path / "peer")
        assert peer.env is not None
        peer.env.update(ALMOND_TEST_ROOT=str(root), ALMOND_TEST_TOKEN="b" * 32, ALMOND_TEST_SLOT="B")
        fault = root / "fixture-work-publication-failure"

        async with open_stdio(params) as (a, _):
            routing = {}
            if route == "beyond":
                bound = await call(a, "connect_02-session", host_id="disposable", model_path=str(root / "disposable.3dm"))
                routing = {"connection_id": bound["connection_id"]}
            item = await call(a, "plan_02-create", **routing, request={
                "target": "plan", "title": "Entrance", "goal": PLAN_GOAL,
            })
            plan_id = item["plan"]["plan_id"]
            request = {"target": "plan", "plan_id": plan_id}
            start = {**routing, "plan_id": plan_id, "feedback": "Keep evidence"}
            sessions = root / ".almond/.sessions"
            selected = None
            if case == "published":
                await call(a, "plan_03-execute_looping", **start)
                saved, = sessions.glob("*/work.json")
                selected = saved.read_bytes()
            else:
                fault.touch()
                failed = await a.call_tool("plan_03-execute_looping", start)
                assert failed.is_error and "work selection publication failed" in reply_text(failed)
                fault.unlink()
                intent, = sessions.glob("*/workspace-loop.json")
                saved = intent.with_name("work.json")
                assert not saved.exists()

            async with open_stdio(peer) as (b, _):
                if case in ("history_direct", "history_query"):
                    history = {**request, "loop_no": 1, "include_details": True}
                    prior = await call(b, "plan_05-get", request=history)
                    artifact = prior["plan"]["loop_artifact_dir"]
                    marker = root / artifact / "old-report.txt"
                    marker.parent.mkdir(parents=True, exist_ok=True)
                    marker.write_text("previous inspection", encoding="utf-8")
                    latest = await call(b, "plan_03-execute_looping", plan_id=plan_id)
                    assert latest["loop_no"] == 2 and latest["artifact_dir"] != artifact
                    baseline = await call(b, "plan_05-get", request=request)

                    async def check_history():
                        info = await call(a, "context_04-get_project_info", **routing, option=["current_plan_loop_step"])
                        assert info["current_plan_loop_step"]["plan"] is None and not saved.exists()
                        snapshot = await call(a, "plan_05-get", **routing, request=history)
                        assert snapshot["plan"]["loop_artifact_dir"] == artifact
                        assert marker.read_text(encoding="utf-8") == "previous inspection"

                    if case == "history_query":
                        await check_history()
                    for _ in range(2):
                        for tool, args in (("plan_03-execute_looping", start), ("plan_11-next_step", routing)):
                            error = payload(await a.call_tool(tool, args))
                            assert error["error_code"] == "stale_loop"
                            guide = error["next_step_guide"]
                            assert "resume=true" in guide
                            assert "plan_05-get" in guide and "loop_no=1" in guide
                        await check_history()
                    assert await call(b, "plan_05-get", request=request) == baseline
                    assert not (root / "fixture-temp-cleanup.txt").exists()
                    denied = await a.call_tool("script_01-run_project_python", {**routing, "code": "print('not active')"})
                    assert denied.structured_content and denied.structured_content["error_code"] == "invalid_arguments"
                    return

                resumed = await call(b, "plan_03-execute_looping", plan_id=plan_id, resume=True)
                advanced = await call(b, "plan_11-next_step")
                assert advanced["completed_step"]["step_id"] == resumed["step_id"]
                assert advanced["current_step"]["step_id"] == resumed["steps"][1]["step_id"]
                assert advanced["artifact_dir"] == resumed["artifact_dir"]
                baseline = await call(b, "plan_05-get", request=request)

                if selected is not None:
                    for _ in range(2):
                        error = payload(await a.call_tool("plan_11-next_step", routing))
                        assert error["error_code"] == "step_not_running"
                        assert "Nothing was changed" in error["message"]
                        guide = error["next_step_guide"]
                        assert all(text in guide for text in ("plan_05-get", "Rhino", "Temp", "resume=true", "unfinished"))
                        error = payload(await a.call_tool("plan_03-execute_looping", {**start, "resume": True}))
                        assert error["error_code"] == "loop_already_active"
                    assert saved.read_bytes() == selected
                    assert await call(b, "plan_05-get", request=request) == baseline
                    assert (root / "fixture-temp-cleanup.txt").read_text(encoding="utf-8").splitlines() == ["cleanup"]
                    return

                if route == "beyond":
                    current = await call(a, "context_04-get_project_info", **routing, option=["current_plan_loop_step"])
                    assert current["current_plan_loop_step"]["plan"] is None
                for _ in range(2):
                    reply = await a.call_tool("plan_03-execute_looping", start)
                    error = payload(reply)
                    assert error["error_code"] == "stale_loop" and "resume=true" in error["next_step_guide"]
                    assert not saved.exists()

                # The completed Step is not active on A; a no-op completion must not run Temp cleanup again.
                edited = await call(a, "plan_12-update", **routing, request={
                    "target": "step", "plan_id": plan_id, "step_id": resumed["step_id"], "status": "completed",
                })
                assert not edited["changed"] and not saved.exists()
                assert await call(b, "plan_05-get", request=request) == baseline
                assert (root / "fixture-temp-cleanup.txt").read_text(encoding="utf-8").splitlines() == ["cleanup"]

    asyncio.run(run())


def test_terminal_reads_late_receipt(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "src/runtime/beyond/tests"))
    from offline_rhino import Execution
    from project import connection_paths, read_json

    async def run():
        model = tmp_path / "disposable.3dm"
        params = stdio_parameters("terminal", tmp_path)
        async with open_stdio(params) as (client, _):
            locations = connection_paths(model, "A", "a" * 32)
            # Simulate the CLI exiting before Rhino writes its completion receipt.
            execution = Execution({**read_json(locations["ready_path"]), **locations}, publish=True)
            args = {"request_id": execution.request_id}
            pending = await call(client, "script_03-get_execution", **args)
            assert pending["request_id"] == execution.request_id and pending["pending"]
            assert not pending["completed"]

            value = {"rows": [{"object_id": "user value", "label": r"Z:\한글\view"}]}
            execution.finish(value)
            result = await call(client, "script_03-get_execution", **args, include_diagnostics=True)
            assert result["status"] == "executed" and result["completed"]
            assert result["result"] == value
            assert result["diagnostics"]["operation_id"] == execution.operation_id

            (execution.directory / "result.json").write_bytes(b"0")
            unreadable = await call(client, "script_03-get_execution", **args)
            assert unreadable["request_id"] == execution.request_id and unreadable["completed"]
            assert "result_display_error" in unreadable and "result" not in unreadable

    asyncio.run(run())

@pytest.mark.parametrize("route", ("terminal", "beyond"))
def test_partial_observations_and_camera(tmp_path, route):
    async def check():
        async with lost_reply_session(tmp_path, route, "") as (client, routing, root):
            nested = await client.call_tool("inspect_01-analyze_nested_blocks", {
                **routing, "mode": "resolve-block", "options": {"path": METADATA_IDS[:2]}, "include_ids": True,
            })
            assert not nested.is_error, nested.content
            data = payload(nested)["data"]
            assert data["id"] == METADATA_IDS[1] and data["definition_impact"] == {
                "complete": False, "observed_occurrence_count": 1, "occurrence_count": None,
            }

            sheet = await client.call_tool("capture_02-inspection", {
                **routing, "views": [{"direction": "current", "object_ids": []},
                                     {"direction": "top", "object_ids": METADATA_IDS}],
                "width": CAPTURE_SIZE, "height": CAPTURE_SIZE,
            })
            assert not sheet.is_error, sheet.content
            body = sheet.structured_content
            assert body["status"] == "executed"
            assert [tile["status"] for tile in body["tiles"]] == ["executed", "error"]
            assert body["complete"] is False and body["tiles"][1]["error_code"] == "scope_filter_unverified"
            image, = sheet.content
            assert image.type == "image" and body["image_file"]["status"] == "saved"
            assert (root / body["image_file"]["path"]).read_bytes() == base64.b64decode(image.data)

            view = await call(client, "inspect_03-get_document_context", **routing, sections=["display_modes"])
            defined = await client.call_tool("capture_04-defined_view", {
                **routing, "target_kind": "named_view", "target": "Entrance", "include_usage": True,
                "scale_percent": FULL_SCALE, "display_mode": view["display_modes"][0]["id"],
            })
            assert not defined.is_error
            image, = defined.content
            evidence = defined.structured_content
            assert image.type == "image" and evidence["status"] == "executed"
            assert evidence["usage"]["width"] == evidence["usage"]["height"] == CAPTURE_SIZE
            saved = evidence["image_file"]
            assert saved["status"] == "saved" and (root / saved["path"]).read_bytes() == base64.b64decode(image.data)

            current = await client.call_tool("capture_03-current_view", {
                **routing, "scale_percent": FULL_SCALE, "display_mode": view["display_modes"][0]["id"],
            })
            assert not current.is_error and current.structured_content["status"] == "executed"
            image, = current.content
            assert image.type == "image"
            assert current.structured_content["warnings"] == ["Fixture: some labels were clipped."]
            assert "usage" not in current.structured_content

            camera = await client.call_tool("capture_05-manipulate_view", {**routing, "operation": "zoom", "factor": 2})
            assert camera.is_error
            evidence = payload(camera)
            assert evidence["error_code"] == "view_manipulation_bridge_error"
            assert "Verify the current viewport" in evidence["message"]
            assert evidence["mutation_applied"] is None and evidence["requires_reconciliation"] is True

    asyncio.run(check())
