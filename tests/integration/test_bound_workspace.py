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
PLAN_GROUNDING = "Existing vestibule wall meets the east stair."
PLAN_GOAL = "Review the entrance"
PLAN_HANDOFF = {
    "grounding": PLAN_GROUNDING,
    "takeaways": r"Z:\review\entrance",
    "design_rationale": "Consult the section first.\nCheck the stair landing.",
}


async def call(client, tool_name, /, **arguments):
    result = await client.call_tool(tool_name, arguments)
    assert not result.is_error, result.content
    value = payload(result)
    assert value.get("status") != "error", value
    return value


def payload(result):
    assert result.content == [] and result.structured_content is not None, result
    return result.structured_content


async def start_plan(client, model, folder):
    created = await call(client, "plan_02-create", target="plan", title=model,
                         grounding=PLAN_GROUNDING, goal=PLAN_GOAL)
    plan_id = created["plan"]["plan_id"]
    return plan_id, await call(client, "plan_03-set_working", plan_id=plan_id, artifact_name=folder)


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


async def save_capture(client, model, directory, plan_id, root):
    view = await call(client, "inspect_03-get_document_context", sections=["display_modes"])
    # This fixture imitates an older Bridge that only supplies a mode identity.
    assert "대표 뷰" in view["display_modes"][0]["description"]
    result = await client.call_tool("capture_04-defined_view", {
        "target_kind": "named_view", "target": "Entrance", "scale_percent": FULL_SCALE, "expected_model_path": model,
        "display_mode": view["display_modes"][0]["id"], "include_usage": True,
        "save_mode": "save", "file_name": "entrance_plan_check", "include_image": True,
    })
    assert not result.is_error, result.content
    saved = result.structured_content["image_file"]
    assert saved["status"] == "saved" and saved["lifetime"] == "plan"
    path = saved["path"]
    assert Path(path).as_posix() == f".rhinobeyond/produced/{directory}/captures/entrance_plan_check.png"
    image, = result.content
    assert image.type == "image"
    assert (root / path).read_bytes() == base64.b64decode(image.data)
    usage = result.structured_content["usage"]
    assert result.structured_content == {"status": "executed", "image_file": saved, "usage": usage}
    assert usage["width"] == usage["height"] == CAPTURE_SIZE
    await call(client, "plan_12-update", target="plan", plan_id=plan_id,
               output_refs=[f"file: {path}", "named view: Entrance"])
    return path


async def plan_refs(client, plan_id):
    result = await call(client, "plan_05-get", target="plan", plan_id=plan_id, include_details=True)
    return result["plan"]["output_refs"]


async def current_work(client, *, include_ids=False):
    response = await call(client, "context_04-get_project_info",
                          option=["current_working_plan"], include_ids=include_ids)
    assert set(response) == {"status", "current_working_plan"}
    return response["current_working_plan"]


async def assert_project_page(client, models, working, folder):
    file_ids = {}
    for model in models:
        result = await call(client, "context_05-upsert_project_file", file_name=model)
        fid = result.pop("file_id")
        assert isinstance(fid, str) and fid
        file_ids[model] = fid
        assert result == {
            "status": "executed",
            "file_name": model,
            "description": None,
            "required_attachments": [],
            "notes": None,
        }

    query = {"option": ["project", "document", "current_working_plan"], "files_limit": 1}
    first = await call(client, "context_04-get_project_info", **query)
    second = await call(client, "context_04-get_project_info", **query, files_offset=1, include_ids=True)
    assert set(first) == set(second) == {
        "status", "project", "document", "current_working_plan", "layer_tree", "named_views", "layouts",
    }
    assert first["status"] == second["status"] == "executed"
    for offset, (page, model) in enumerate(zip((first, second), sorted(models), strict=True)):
        assert page["project"]["files"] == [{
            "file_name": model,
            "file_id": file_ids[model],
            "description": None,
            "required_attachments": [],
            "notes": None,
        }]
        assert page["project"]["files_page"] == {"total": len(models), "offset": offset}
        assert page["project"]["worksession_files"] == []
        assert page["project"]["missing_required_attachments"] == []
    assert "runtime_serial_number" not in first["document"]
    assert second["document"]["runtime_serial_number"] == 1
    plan = {"name": models[0], "goal": PLAN_GOAL, "feedback": "", **PLAN_HANDOFF}
    directory = f".rhinobeyond/produced/{folder}"
    expected = {
        "database": ".rhinobeyond/scene.sqlite3",
        "version_no": working["version_no"],
        "read_only": False,
        "plan": plan,
        "produced_location": {"plan_artifact_dir": directory, "artifact_dir": f"{directory}/01"},
    }
    assert first["current_working_plan"] == expected
    assert second["current_working_plan"] == {
        **expected, "plan": {**plan, "id": working["plan_id"]},
    }


async def assert_worksession(client, root, model_name, registered_names):
    fixture = (root / model_name).with_suffix(".worksession.json")
    paths = ("structure/link.3dm", "envelope/link.3dm")
    fixture.write_text(json.dumps([{"file_path": str(root / path)} for path in paths]), encoding="utf-8")

    result = await call(client, "context_04-get_project_info", option=["project"])
    project = result["project"]
    assert project["is_bound_document"] is True
    assert [{k: v for k, v in item.items() if k != "file_id"} for item in project["files"]] == [
        {"file_name": name, "description": None, "required_attachments": [], "notes": None}
        for name in sorted(registered_names)
    ]
    assert all(isinstance(item.get("file_id"), str) and item["file_id"] for item in project["files"])
    assert project["worksession_files"] == [{"file_path": path} for path in paths]
    assert project["missing_required_attachments"] == []

    fixture.write_text("null", encoding="utf-8")
    incomplete = await call(client, "context_04-get_project_info", option=["project"])
    assert incomplete["project"] == {**project, "worksession_files": None, "missing_required_attachments": None}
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
                params.env.update(RHINOBEYOND_TEST_SLOT=slot, RHINOBEYOND_TEST_TOKEN=prefix * 32)
                client, _ = await stack.enter_async_context(open_stdio(params))
                clients.append(client)

            entrance, courtyard = clients
            assert await current_work(entrance, include_ids=True) == {
                "database": ".rhinobeyond/scene.sqlite3", "plan": None,
                "produced_location": {"plan_artifact_dir": None, "artifact_dir": None},
            }
            entrance_plan, v1 = await start_plan(entrance, models[0], folders[0])
            assert v1["working"] is True and v1["version_no"] == 1
            assert (await current_work(courtyard))["plan"] is None
            assert (await current_work(entrance, include_ids=True))["plan"]["id"] == entrance_plan
            courtyard_plan, _ = await start_plan(courtyard, models[1], folders[1])
            await call(entrance, "plan_12-update", request={
                "target": "plan", "plan_id": entrance_plan, **PLAN_HANDOFF,
            })
            await assert_document_catalogs(entrance)
            await assert_project_page(entrance, models, v1, folders[0])
            await assert_worksession(courtyard, tmp_path, models[1], models)
            await assert_scripts(entrance, tmp_path / models[0], f".rhinobeyond/produced/{folders[0]}/01")
            invalid = await entrance.call_tool("analysis_04-export_structural_report", {
                "path": "rejected/report.md", "unknown_field": True,
            })
            assert invalid.is_error
            assert not (tmp_path / ".rhinobeyond" / "produced" / folders[0] / "01" / "rejected").exists()
            first = await save_capture(entrance, models[0], f"{folders[0]}/01", entrance_plan, tmp_path)
            second = await save_capture(courtyard, models[1], f"{folders[1]}/01", courtyard_plan, tmp_path)
            assert await plan_refs(courtyard, entrance_plan) == [f"file: {first}", "named view: Entrance"]
            assert await plan_refs(entrance, courtyard_plan) == [f"file: {second}", "named view: Entrance"]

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

            # One connection keeps its original version while another starts a new Version.
            original_work = await current_work(entrance, include_ids=True)
            v2 = await call(courtyard, "plan_03-set_working", plan_id=entrance_plan, mode="next_version",
                            feedback="Verify courtyard interface")
            assert v2["version_no"] == 2
            await call(courtyard, "plan_12-update", request={
                "target": "plan", "plan_id": entrance_plan, "goal": "Review the courtyard",
                "takeaways": "Updated for Version 2",
            })
            assert (await current_work(courtyard))["plan"]["takeaways"] == "Updated for Version 2"
            expected_original = {
                **original_work,
                "read_only": True,
                "plan": {**original_work["plan"], "feedback": "Verify courtyard interface"},
            }
            assert await current_work(entrance, include_ids=True) == expected_original

    asyncio.run(run())


@pytest.mark.parametrize("route", ("terminal", "beyond"))
def test_plan_version_workflow(tmp_path, route):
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
            phase = await call(client, "plan_02-create", **routing, target="phase", name="Review",
                               previous_id="phase_future")
            created = await call(client, "plan_02-create", **routing, target="plan", title="Entrance",
                                 grounding=PLAN_GROUNDING, goal=PLAN_GOAL, phase_id=phase["phase"]["phase_id"],
                                 previous_id="plan_future", depends_on=["plan_future"])
            plan_id = created["plan"]["plan_id"]
            v1 = await call(client, "plan_03-set_working", **routing, plan_id=plan_id)
            assert v1["working"] is True and v1["version_no"] == 1
            root = tmp_path / "model" if route == "beyond" else tmp_path
            cleanup_log = root / "fixture-temp-cleanup.txt"
            assert not cleanup_log.exists()

            queried = await call(client, "plan_05-get", **routing, target="plan",
                                 plan_id=plan_id, include_details=True)
            assert queried["version_no"] == 1
            assert queried["plan"]["grounding"] == PLAN_GROUNDING and queried["plan"]["goal"] == PLAN_GOAL

            blocked_complete = await client.call_tool("plan_12-update", {
                **routing,
                "target": "plan", "plan_id": plan_id, "status": "completed",
            })
            assert blocked_complete.structured_content["error_code"] == "use_set_working_complete"

            updated = await call(client, "plan_12-update", **routing, target="plan",
                                 plan_id=plan_id, **PLAN_HANDOFF)
            assert updated["changed"]

            artifact = v1["artifact_dir"]
            report = root / artifact / "drawing.txt"
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text("drawing for Version 1", encoding="utf-8")

            v2 = await call(client, "plan_03-set_working", **routing, plan_id=plan_id,
                            mode="next_version", feedback="Refine west jamb", cleanup_temp=True)
            assert v2["working"] is True and v2["version_no"] == 2
            assert v2["feedback"] == ""
            assert cleanup_log.read_text(encoding="utf-8").splitlines() == ["cleanup"]
            assert report.read_text(encoding="utf-8") == "drawing for Version 1"

            hist = await call(client, "plan_05-get", **routing, request={
                "target": "plan", "plan_id": plan_id, "version_no": 1, "include_details": True,
            })
            assert hist["read_only"] is True
            assert hist["plan"]["takeaways"] == PLAN_HANDOFF["takeaways"]
            assert hist["plan"]["feedback"] == "Refine west jamb"

            versions = await call(client, "plan_08-list", **routing, target="version", plan_id=plan_id)
            assert [item["version_no"] for item in versions["versions"]] == [1, 2]

            done = await call(
                client,
                "plan_03-set_working",
                **routing,
                plan_id=plan_id,
                mode="complete",
                completed_summary="Integration review completed",
                cleanup_confirmed=True,
                cleanup_note="Integration test cleanup verified",
            )
            assert done["plan_status"] == "completed" and done["working"] is False

    asyncio.run(run())


@pytest.mark.parametrize("route", ("terminal", "beyond"))
@pytest.mark.parametrize("case", (
    "normal", "completed_writable", "peer_new_version", "version_file", "parent_file", "linked_parent", "reconnect",
))
def test_script_output_and_version_fencing(tmp_path, route, case):
    root = tmp_path / "model" if route == "beyond" else tmp_path
    params = stdio_parameters(route, tmp_path)
    if route == "beyond":
        assert params.env is not None
        params.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
        params.env["PYTHONPATH"] += os.path.join(os.path.sep) if False else os.pathsep + str(ROOT / "src/runtime/beyond/tests")

    async def attach(client):
        if route == "terminal":
            return {}
        value = await call(client, "connect_02-session", host_id="disposable",
                           model_path=str(root / "disposable.3dm"))
        return {"connection_id": value["connection_id"]}

    async def probe(client, routing, directory, label, *, allowed):
        for tool, field in (("script_01-run_project_python", "code"), ("script_02-run_rhino", "script")):
            filename = f"{label}-{field}.txt"
            body = json.dumps({"fixture_output": filename})
            reply = await client.call_tool(tool, {**routing, field: body})
            value = payload(reply)
            if not allowed:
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
            created = await call(client, "plan_02-create", **routing, request={
                "target": "plan", "title": "Final drawings", "goal": PLAN_GOAL,
            })
            plan_id = created["plan"]["plan_id"]
            v1 = await call(client, "plan_03-set_working", **routing, plan_id=plan_id)
            directory = root / v1["artifact_dir"]
            await probe(client, routing, directory, "active", allowed=True)
            assert directory.exists()

            if case == "completed_writable":
                await call(client, "plan_03-set_working", **routing, plan_id=plan_id,
                           mode="complete", completed_summary="Completed", cleanup_confirmed=True)
                await probe(client, routing, directory, "after-complete", allowed=True)
                return

            if case in {"version_file", "parent_file"}:
                shutil_target = directory if case == "version_file" else directory.parent
                if shutil_target.exists():
                    for child in sorted(shutil_target.rglob("*"), reverse=True):
                        if child.is_file():
                            child.unlink()
                        else:
                            child.rmdir()
                    shutil_target.rmdir()
                shutil_target.parent.mkdir(parents=True, exist_ok=True)
                shutil_target.write_bytes(b"existing file")
                await reject_collision(client, routing, shutil_target, "not a directory")
                assert shutil_target.read_bytes() == b"existing file"
                return

            if case == "linked_parent":
                for child in sorted(directory.parent.rglob("*"), reverse=True):
                    if child.is_file():
                        child.unlink()
                    else:
                        child.rmdir()
                directory.parent.rmdir()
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

            if case == "peer_new_version":
                peer = stdio_parameters("terminal", tmp_path / "peer")
                assert peer.env is not None
                peer.env.update(RHINOBEYOND_TEST_ROOT=str(root), RHINOBEYOND_TEST_TOKEN="b" * 32, RHINOBEYOND_TEST_SLOT="B")
                async with open_stdio(peer) as (other, _):
                    v2 = await call(other, "plan_03-set_working", plan_id=plan_id, mode="next_version",
                                    feedback="Peer iteration")
                    assert v2["version_no"] == 2
                    await probe(client, routing, directory, "superseded", allowed=False)
                    await probe(other, {}, root / v2["artifact_dir"], "v2-active", allowed=True)
                return

            if case == "reconnect":
                if route == "beyond":
                    await call(client, "connect_04-disconnect", **routing)
                    fresh = await attach(client)
                    resumed = await call(client, "plan_03-set_working", **fresh, plan_id=plan_id, mode="start")
                    assert resumed["version_no"] == 1
                    await probe(client, fresh, directory, "reconnected", allowed=True)
                    return

        if case == "reconnect":
            restart = params.model_copy(update={"env": dict(params.env or {}, RHINOBEYOND_TEST_TOKEN="b" * 32)})
            async with open_stdio(restart) as (client, _):
                resumed = await call(client, "plan_03-set_working", plan_id=plan_id, mode="start")
                assert resumed["version_no"] == 1
                await probe(client, {}, directory, "restarted", allowed=True)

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


@pytest.mark.parametrize(("route", "fault"), (
    ("terminal", "native_reply"), ("beyond", "native_reply"),
    ("beyond", "no_correlation"), ("beyond", "lost_worker_reply"),
))
def test_set_working_cleanup_after_lost_reply(tmp_path, route, fault):
    async def run():
        async with lost_reply_session(tmp_path, route, fault) as (client, routing, root):
            created = await call(client, "plan_02-create", **routing, request={
                "target": "plan", "title": "Unconfirmed Temp", "goal": PLAN_GOAL,
            })
            plan_id = created["plan"]["plan_id"]
            await call(client, "plan_03-set_working", **routing, plan_id=plan_id)
            (root / "fixture-drop-temp-reply").touch()
            tool = "plan_03-set_working"
            args = {**routing, "plan_id": plan_id, "mode": "next_version", "cleanup_temp": True}
            result = await client.call_tool(tool, args)
            text = reply_text(result)
            await assert_unconfirmed_retry(client, tool, args)

            db = root / ".rhinobeyond" / "scene.sqlite3"
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
                versions = [r[0] for r in conn.execute(
                    "SELECT version_no FROM plan_versions WHERE plan_id=? ORDER BY version_no", (plan_id,))]
            assert versions == [1, 2]
            assert (root / "fixture-temp-cleanup.txt").read_text(encoding="utf-8").splitlines() == ["cleanup"]
            if route == "beyond":
                assert_native_reply_lost(root, [True, False])
                listing = await call(client, "connect_01-list_up")
                target = next(item for item in listing["targets"] if item["connection_id"] == routing["connection_id"])
                assert target["state"] == "unconfirmed"

            if fault != "native_reply":
                assert result.is_error and "temp_cleanup_failed" not in text
                assert "unconfirmed" in text or "lost the worker" in text
                return

            failed = payload(result)
            assert failed["status"] == "error" and failed["error_code"] == "temp_cleanup_failed"
            assert failed["changed"] and failed["cleanup_state"] == "unknown" and failed["requires_reconciliation"]
            assert failed["plan_id"] == plan_id and failed["version_no"] == 2
            assert failed["working"] is True
            assert "Resolve Temp" in failed["next_step_guide"] and "plan_05-get" in failed["next_step_guide"]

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
            assert defined.content == []
            evidence = defined.structured_content
            assert evidence["status"] == "executed"
            assert evidence["usage"]["width"] == evidence["usage"]["height"] == CAPTURE_SIZE
            saved = evidence["image_file"]
            assert saved["status"] == "saved" and saved["lifetime"] == "temp"
            assert (root / saved["path"]).is_file()

            current = await client.call_tool("capture_03-current_view", {
                **routing, "scale_percent": FULL_SCALE, "display_mode": view["display_modes"][0]["id"],
                "include_image": True,
            })
            assert not current.is_error and current.structured_content["status"] == "executed"
            image, = current.content
            assert image.type == "image"
            assert current.structured_content["warnings"] == ["Fixture: some labels were clipped."]
            assert "usage" not in current.structured_content

            camera = await client.call_tool("view_01-manipulate", {**routing, "operation": "zoom", "factor": 2})
            assert camera.is_error
            evidence = payload(camera)
            assert evidence["error_code"] == "view_manipulation_bridge_error"
            assert "Verify the current viewport" in evidence["message"]
            assert evidence["mutation_applied"] is None and evidence["requires_reconciliation"] is True

    asyncio.run(check())
