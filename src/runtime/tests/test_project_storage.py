from contextlib import closing
import asyncio
import json
import os
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastmcp import Client, FastMCP

from almond_mcp.scene.tools import register as register_scenes
from almond_mcp.retrieval_store import AlmondStore
from mcp_server import main as run_worker
from project import (
    ExclusiveFile, SharedStorageLease, STORAGE_PROTOCOL, connection_paths, process_start_ticks, project_paths, read_json, write_json,
)
from native_request import RequestBatch
from shared_store import ArtifactGate, ProjectRuntime, StoreGate
from storage_cleanup import cleanup_retired_sessions, migrate_database
from workspace import Workspace


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Almond runtime uses Windows file leases")


def _connect(root, model_name, slot):
    model = root / model_name
    model.touch()
    token = uuid4().hex
    return token, connection_paths(model, slot, token, create=True)


def test_failed_worker_configure_releases_locks(tmp_path, monkeypatch):
    token, paths = _connect(tmp_path, "Study.3dm", "A")
    storage, session = Path(paths["storage"]), Path(paths["session_dir"])
    pid = os.getpid()
    port = 5501
    write_json(paths["ready_path"], {
        "schema": "almond-project", "token": token, "label": "A", "port": port,
        "storage_protocol": STORAGE_PROTOCOL, "valid": True, "document_serial": 1,
        "pid": pid, "process_start_ticks": process_start_ticks(pid),
        **{key: paths[key] for key in ("model_path", "storage", "temp", "session_dir", "ready_path")},
    })
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ALMOND_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("ALMOND_MODEL_PATH", paths["model_path"])

    async def reject_worker(mcp, args, binding, locations, runtime):
        # A worker adapter can use the shared DB gate after initialization.
        with StoreGate(storage, timeout=0):
            raise RuntimeError("Worker adapter refused the session")

    with pytest.raises(RuntimeError, match="Worker adapter refused the session"):
        run_worker(["--port", str(port), "--token", token, "--session", paths["ready_path"]], configure=reject_worker)

    with ExclusiveFile(session / "mcp.lock"), ExclusiveFile(storage / "mcp.lock"):
        receipt = read_json(session / "worker.json")
        assert receipt["token"] == token and receipt["closed"] is True


def test_retiring_one_connection_keeps_the_other_and_shared_work(tmp_path):
    token_a, paths_a = _connect(tmp_path, "Lobby.3dm", "A")
    _, paths_b = _connect(tmp_path, "Courtyard.3dm", "B")
    storage = Path(paths_a["storage"])
    proof = "the drawing belongs to this Version"

    with SharedStorageLease(storage), SharedStorageLease(storage), StoreGate(storage):
        first = Workspace(paths_a, AlmondStore(paths_a["state_db"]))
        second = Workspace(paths_b, AlmondStore(paths_b["state_db"]))
        plan_id = first.store.create_plan(goal="Record the lobby proposal")["plan_id"]
        first.set_working(plan_id, artifact_name="261126_lobby")
        second.set_working(plan_id)

        drawing = first.artifact_path() / "section.txt"
        drawing.write_text(proof, encoding="utf-8")
        first.set_working(plan_id, mode="next_version")
        assert second.store.get_plan(plan_id)["version_no"] == 2
        assert second.current()["version_no"] == 1
        assert second.current()["read_only"] is True
        with pytest.raises(ValueError, match="read-only"):
            second.artifact_path()

        scratch_a, scratch_b = Path(paths_a["call_root"]), Path(paths_b["call_root"])
        for scratch in (scratch_a, scratch_b):
            scratch.mkdir(parents=True)
            (scratch / "operation.txt").write_text(scratch.name, encoding="utf-8")
        write_json(paths_a["ready_path"], {"valid": False})
        assert cleanup_retired_sessions(storage) == [token_a]

        assert not scratch_a.exists()
        assert (scratch_b / "operation.txt").read_text(encoding="utf-8") == scratch_b.name
        assert drawing.read_text(encoding="utf-8") == proof
        second.set_working(plan_id)
        assert second.artifact_path() == drawing.parent.with_name("Version_02")


def test_set_working_switches_plan_and_versions(tmp_path):
    _, paths = _connect(tmp_path, "Study.3dm", "A")
    store = AlmondStore(paths["state_db"])
    workspace = Workspace(paths, store)
    first_id = store.create_plan(grounding="Lobby baseline", goal="Review lobby")["plan_id"]
    second_id = store.create_plan(grounding="Courtyard baseline", goal="Review courtyard")["plan_id"]

    v1 = workspace.set_working(first_id, artifact_name="261211_lobby")
    assert v1["version_no"] == 1
    assert v1["artifact_dir"] == ".almond/produced/261211_lobby/Version_01"
    assert (tmp_path / v1["artifact_dir"]).is_dir()
    assert workspace.current()["plan_id"] == first_id

    switched = workspace.set_working(second_id, artifact_name="261211_courtyard")
    assert switched["plan_id"] == second_id and switched["version_no"] == 1
    assert workspace.current()["plan_id"] == second_id

    v2 = workspace.set_working(first_id, mode="next_version", feedback="Widen entrance")
    assert v2["version_no"] == 2
    assert "revision" not in v2
    assert v2["grounding"] == "Lobby baseline" and v2["goal"] == "Review lobby"
    assert v2["feedback"] == ""
    assert store.get_plan(first_id, version_no=1)["feedback"] == "Widen entrance"
    assert v2["artifact_dir"] == ".almond/produced/261211_lobby/Version_02"
    assert (tmp_path / v2["artifact_dir"]).is_dir()
    with pytest.raises(ValueError, match="additional versions"):
        workspace.rename("261211_renamed", first_id)


def test_conflicting_artifact_rename_preserves_both_folders_and_references(tmp_path):
    _, paths = _connect(tmp_path, "Study.3dm", "A")
    store = AlmondStore(paths["state_db"])
    workspace = Workspace(paths, store)
    owner = store.create_plan(goal="Prepare the drawing")["plan_id"]
    reader = store.create_plan(goal="Review the drawing")["plan_id"]
    original = workspace.set_working(owner, artifact_name="261126_draft")["artifact_dir"]
    folder = workspace.artifact_path()
    (folder / "section.txt").write_text("owned drawing", encoding="utf-8")
    reference = f"{original}/section.txt"
    store.edit_plan(reader, artifact_refs=[reference])

    destination = folder.parent.with_name("261126_review")
    destination.mkdir()
    (destination / "notes.txt").write_text("existing review", encoding="utf-8")
    with pytest.raises(ValueError, match="already exists"):
        workspace.rename(destination.name)
    assert store.get_plan(reader)["artifact_refs"] == [reference]
    assert (folder / "section.txt").read_text(encoding="utf-8") == "owned drawing"
    assert (destination / "notes.txt").read_text(encoding="utf-8") == "existing review"

    renamed = workspace.rename("261126_issued")["artifact_dir"]
    assert not folder.exists()
    assert (tmp_path / renamed / "Version_01" / "section.txt").read_text(encoding="utf-8") == "owned drawing"
    assert store.get_plan(reader)["artifact_refs"] == [f"{renamed}/Version_01/section.txt"]


def test_legacy_database_migrates_exclusively_and_refuses_a_collision(tmp_path):
    token, paths = _connect(tmp_path, "Existing.3dm", "A")
    storage = Path(paths["storage"])
    legacy, current = storage / "DB", Path(paths["state_db"])
    with closing(sqlite3.connect(legacy)) as writer, writer:
        writer.execute('CREATE TABLE notes(label TEXT)')
        writer.execute('INSERT INTO notes VALUES ("existing survey")')

    with SharedStorageLease(storage), StoreGate(storage):
        with pytest.raises(OSError):
            ExclusiveFile(storage / "mcp.lock")
        with pytest.raises(TimeoutError):
            with StoreGate(storage, timeout=0):
                pytest.fail("A second connection entered the project write gate")
        assert not current.exists()

    with StoreGate(storage, timeout=0):
        assert migrate_database(paths, token)
        assert not legacy.exists()
        with closing(sqlite3.connect(current)) as migrated:
            assert migrated.execute("SELECT label FROM notes").fetchall() == [("existing survey",)]

        legacy.write_bytes(b"conflicting old database")
        before = current.read_bytes()
        with pytest.raises(RuntimeError, match="Both scene.sqlite3 and DB exist"):
            migrate_database(paths, token)
        assert legacy.read_bytes() == b"conflicting old database"
        assert current.read_bytes() == before


@pytest.mark.parametrize("settled_by", ["exact_receipt", "drain", "rhino_exit"])
def test_duplicate_timeout_fences_scene_add(tmp_path, monkeypatch, settled_by):
    token, paths = _connect(tmp_path, "Study.3dm", "A")
    session = Path(paths["session_dir"])
    identity = {"pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid())}
    write_json(session / "worker.json", identity)
    write_json(session / "ready.json", {"token": token, **identity})
    sender = ProjectRuntime(SimpleNamespace(token=token), identity, paths)
    monkeypatch.setattr(sender, "validate", lambda: None)
    object_id, other_id = str(uuid4()), str(uuid4())
    batch = RequestBatch(token, uuid4().hex)
    sender.scope.set(batch)
    wire = {}

    def loses_reply(raw):
        wire.update(json.loads(raw))
        marker = read_json(session / "duplicate-removal.json")
        assert marker["request_id"] == wire["request_id"] and marker["operation_id"] == wire["operation_id"]
        raise TimeoutError("The delegate may still run.")

    removal = {"type": "intersection_resolve", "operation": "remove_duplicate", "trim": {"object_id": object_id}}
    with StoreGate(paths["storage"]), pytest.raises(TimeoutError):
        sender.send(loses_reply, json.dumps(removal).encode("utf-8"))

    # Earlier idle acknowledgement from this same operation never releases a later frame.
    native = {"schema": "almond-native", "storage_protocol": STORAGE_PROTOCOL, "token": token,
              "operation_id": batch.operation_id, "request_id": uuid4().hex, "phase": "listening",
              "sequence": 1, "pending": 0, "completion_status": "completed"}
    write_json(session / "native.json", native)

    store = AlmondStore(tmp_path / "scene.sqlite3")

    def add_objects(model_name, requested, *, blocked=False):
        other_token, other_paths = _connect(tmp_path, model_name, "B")
        write_json(Path(other_paths["session_dir"]) / "worker.json", identity)
        receiver = ProjectRuntime(SimpleNamespace(token=other_token), identity, other_paths)
        monkeypatch.setattr(receiver, "validate", lambda: None)
        monkeypatch.setenv("ALMOND_MODEL_PATH", other_paths["model_path"])
        scene = store.create_scene("Review")
        native_calls = []

        def observe(raw):
            request = json.loads(raw)
            native_calls.append(request)
            if request["type"] == "get_rhino_context":
                return json.dumps({"status": "success", "capabilities": {"object_observation": 2}})
            assert request["type"] == "get_rhino_objects"
            return json.dumps({"status": "success", "model_path": other_paths["model_path"],
                               "editing": {"stable": True}, "complete": True,
                               "objects": [{"id": guid, "object_type": "Brep"} for guid in request["object_ids"]]})

        server = FastMCP("Scene admission")
        register_scenes(server, SimpleNamespace(retrieval_store=store, _send_and_receive=observe))
        server.add_middleware(receiver)

        async def request():
            async with Client(server) as client:
                return await client.call_tool("scene_01-add_objects", {"scene_id": scene["scene_id"],
                                              "object_ids": requested}, raise_on_error=False)

        reply = asyncio.run(request())
        assert reply.structured_content is not None
        evidence = reply.structured_content
        count = store.get_scene(scene["scene_id"])["direct_objects"]
        if blocked:
            assert reply.is_error and evidence["error_code"] == "duplicate_removal_pending"
            assert evidence["status"] == "error" and "end the earlier connection normally" in evidence["message"]
            assert native_calls == [] and count == 0
        else:
            assert not reply.is_error and evidence["status"] != "error"
            assert native_calls and count == 1

    add_objects("Study.3dm", [object_id.upper()], blocked=True)
    add_objects("Courtyard.3dm", [object_id])
    add_objects("Study.3dm", [other_id])

    if settled_by == "exact_receipt":
        native.update(request_id=wire["request_id"], sequence=2, pending=1, phase="sending")
        write_json(session / "native.json", native)
        add_objects("Study.3dm", [object_id], blocked=True)
        native.update(sequence=3, pending=0, phase="listening")
    elif settled_by == "drain":
        native.update(phase="stopped")
    else:
        monkeypatch.setattr("storage_cleanup.process_identity_alive", lambda record: False if record == identity else None)
    write_json(session / "native.json", native)
    add_objects("Study.3dm", [object_id])
    assert not (session / "duplicate-removal.json").exists()


@pytest.mark.parametrize("published", [True, False])
def test_retiring_duplicate_marker(tmp_path, published):
    token, paths = _connect(tmp_path, "Study.3dm", "A")
    storage, session = Path(paths["storage"]), Path(paths["session_dir"])
    identity = {"pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid())}
    write_json(paths["ready_path"], {"valid": False, "token": token, **identity})
    intent = {"schema": "almond-duplicate-removal", "storage_protocol": STORAGE_PROTOCOL, "token": token,
              "rhino": identity, "model_path": paths["model_path"], "object_id": str(uuid4()),
              "operation_id": uuid4().hex, "request_id": uuid4().hex}
    (session / ("duplicate-removal.json.new-" + uuid4().hex)).write_text("{", encoding="utf-8")
    if published:
        write_json(session / "duplicate-removal.json", intent)

    native = {"schema": "almond-native", "storage_protocol": STORAGE_PROTOCOL, "token": token,
              "operation_id": intent["operation_id"], "request_id": uuid4().hex, "phase": "listening",
              "pending": 0, "sequence": 1, "completion_status": "completed"}
    write_json(session / "native.json", native)
    with StoreGate(storage):
        if published:
            assert cleanup_retired_sessions(storage) == []
            assert (session / "duplicate-removal.json").exists()
            native.update(request_id=intent["request_id"], sequence=2)
            write_json(session / "native.json", native)
        assert cleanup_retired_sessions(storage) == [token]
        assert not session.exists()


def test_retiring_session_preserves_unowned_antigravity_files(tmp_path):
    token_retired, paths_retired = _connect(tmp_path, "Study.3dm", "A")
    token_active, paths_active = _connect(tmp_path, "Study.3dm", "B")
    storage = Path(paths_retired["storage"])
    retired_ws = Path(paths_retired["temp"]) / "antigravity" / token_retired / ".agents"
    active_ws = Path(paths_active["temp"]) / "antigravity" / token_active / ".agents"
    retired_ws.mkdir(parents=True)
    active_ws.mkdir(parents=True)
    authored = {
        retired_ws / "mcp_config.json": b'{"mcpServers":{}}',
        retired_ws.parent / "cli_settings.json": b'{"altScreenMode":"always"}',
        retired_ws.parent / "notes.3dm": b"authored fixture",
    }
    for path, content in authored.items():
        path.write_bytes(content)
    (active_ws / "mcp_config.json").write_text("{}", encoding="utf-8")

    write_json(paths_retired["ready_path"], {"valid": False})
    with StoreGate(storage):
        assert cleanup_retired_sessions(storage) == [token_retired]

    assert not Path(paths_retired["session_dir"]).exists()
    assert Path(paths_active["session_dir"]).is_dir()
    assert {path: path.read_bytes() for path in authored} == authored
    assert (active_ws / "mcp_config.json").is_file()


def _make_runtime_server(root, model_name, slot, *, store, monkeypatch, queue_timeout=1.0, tools=()):
    token, paths = _connect(root, model_name, slot)
    session = Path(paths["session_dir"])
    identity = {"pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid())}
    write_json(session / "worker.json", identity)
    write_json(session / "ready.json", {"token": token, **identity})
    runtime = ProjectRuntime(SimpleNamespace(token=token), identity, paths, queue_timeout=queue_timeout)
    runtime.workspace = Workspace(paths, store)
    monkeypatch.setattr(runtime, "validate", lambda: None)
    server = FastMCP(f"Test {model_name}")
    for tool_name, handler in tools:
        server.tool(name=tool_name)(handler)
    server.add_middleware(runtime)
    return token, paths, runtime, server


def test_parallel_sessions_run_db_and_artifact_tools_concurrently(tmp_path, monkeypatch):
    _, paths_seed = _connect(tmp_path, "Seed.3dm", "C")
    store = AlmondStore(paths_seed["state_db"])
    entered_a = asyncio.Event()
    entered_b = asyncio.Event()

    async def run_script_a() -> dict:
        entered_a.set()
        await asyncio.wait_for(entered_b.wait(), timeout=2.0)
        plan = store.create_plan(goal="Concurrent plan from A")
        return {"status": "executed", "plan_id": plan["plan_id"]}

    async def capture_b() -> dict:
        entered_b.set()
        await asyncio.wait_for(entered_a.wait(), timeout=2.0)
        plan = store.create_plan(goal="Concurrent plan from B")
        return {"status": "executed", "plan_id": plan["plan_id"]}

    _, paths_a, runtime_a, server_a = _make_runtime_server(
        tmp_path, "Lobby.3dm", "A", store=store, monkeypatch=monkeypatch,
        tools=[("script_02-run_rhino", run_script_a)],
    )
    _, paths_b, runtime_b, server_b = _make_runtime_server(
        tmp_path, "Courtyard.3dm", "B", store=store, monkeypatch=monkeypatch,
        tools=[("capture_02-inspection", capture_b)],
    )
    # Give each session an active working Plan so artifact_dir checks pass.
    plan_id = store.create_plan(goal="Shared working plan")["plan_id"]
    runtime_a.workspace.set_working(plan_id, artifact_name="261215_parallel")
    runtime_b.workspace.set_working(plan_id)

    async def run_both():
        # Holding StoreGate (startup/shutdown lock) must not block normal tool calls.
        with StoreGate(paths_a["storage"], timeout=0):
            with pytest.raises(TimeoutError, match="shared DB"):
                with StoreGate(paths_a["storage"], timeout=0):
                    pytest.fail("StoreGate must remain exclusive for startup/shutdown")
            async with Client(server_a) as client_a, Client(server_b) as client_b:
                return await asyncio.gather(
                    client_a.call_tool("script_02-run_rhino", {}),
                    client_b.call_tool("capture_02-inspection", {}),
                )

    res_a, res_b = asyncio.run(run_both())
    assert not res_a.is_error and not res_b.is_error
    assert res_a.structured_content["plan_id"] != res_b.structured_content["plan_id"]
    assert not (Path(paths_a["session_dir"]) / "artifact-write.json").exists()
    assert not (Path(paths_b["session_dir"]) / "artifact-write.json").exists()


def test_rename_artifact_folder_waits_exclusively_against_active_writers(tmp_path, monkeypatch):
    _, paths_seed = _connect(tmp_path, "Seed.3dm", "C")
    store = AlmondStore(paths_seed["state_db"])
    writer_entered = asyncio.Event()
    release_writer = asyncio.Event()
    rename_entered = asyncio.Event()

    async def slow_export() -> dict:
        writer_entered.set()
        await asyncio.wait_for(release_writer.wait(), timeout=3.0)
        return {"status": "executed"}

    async def rename_folder(name: str) -> dict:
        rename_entered.set()
        return {"status": "executed", "name": name}

    _, paths_a, runtime_a, server_a = _make_runtime_server(
        tmp_path, "Lobby.3dm", "A", store=store, monkeypatch=monkeypatch, queue_timeout=2.0,
        tools=[("drawing_07-export_layouts_pdf", slow_export)],
    )
    _, paths_b, runtime_b, server_b = _make_runtime_server(
        tmp_path, "Courtyard.3dm", "B", store=store, monkeypatch=monkeypatch, queue_timeout=2.0,
        tools=[("plan_09-rename_artifact_folder", rename_folder)],
    )
    _, _, _, server_timeout = _make_runtime_server(
        tmp_path, "Annex.3dm", "D", store=store, monkeypatch=monkeypatch, queue_timeout=0.1,
        tools=[("plan_09-rename_artifact_folder", rename_folder)],
    )
    plan_id = store.create_plan(goal="Rename lock check")["plan_id"]
    runtime_a.workspace.set_working(plan_id, artifact_name="261215_rename")
    runtime_b.workspace.set_working(plan_id)

    async def run_scenario():
        async with Client(server_a) as client_a, Client(server_b) as client_b, Client(server_timeout) as client_t:
            writer_task = asyncio.create_task(client_a.call_tool("drawing_07-export_layouts_pdf", {}))
            await asyncio.wait_for(writer_entered.wait(), timeout=2.0)

            # A short-timeout exclusive rename fails cleanly while the shared writer is active.
            with pytest.raises(Exception):
                await client_t.call_tool("plan_09-rename_artifact_folder", {"name": "261215_blocked"})
            assert not rename_entered.is_set()

            # A waiting rename stays blocked until the writer finishes, then succeeds.
            rename_task = asyncio.create_task(
                client_b.call_tool("plan_09-rename_artifact_folder", {"name": "261215_after"})
            )
            await asyncio.sleep(0.15)
            assert not rename_entered.is_set()

            release_writer.set()
            writer_reply, rename_reply = await asyncio.gather(writer_task, rename_task)
            return writer_reply, rename_reply

    writer_reply, rename_reply = asyncio.run(run_scenario())
    assert not writer_reply.is_error
    assert not rename_reply.is_error
    assert rename_entered.is_set()


def test_unconfirmed_artifact_write_still_blocks_other_session(tmp_path, monkeypatch):
    _, paths_seed = _connect(tmp_path, "Seed.3dm", "C")
    store = AlmondStore(paths_seed["state_db"])
    token_a, paths_a = _connect(tmp_path, "Lobby.3dm", "A")
    identity = {"pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid())}
    session_a = Path(paths_a["session_dir"])
    write_json(session_a / "worker.json", identity)
    write_json(session_a / "ready.json", {"token": token_a, **identity})
    write_json(session_a / "artifact-write.json", {
        "schema": "almond-operation", "storage_protocol": STORAGE_PROTOCOL,
        "token": token_a, "operation_id": uuid4().hex,
        "worker_pid": identity["pid"], "worker_start_ticks": identity["process_start_ticks"],
        "state": "unconfirmed", "artifact_write": True,
    })

    async def save_doc() -> dict:
        return {"status": "executed"}

    _, _, _, server_b = _make_runtime_server(
        tmp_path, "Courtyard.3dm", "B", store=store, monkeypatch=monkeypatch,
        tools=[("script_04-save_document", save_doc)],
    )

    async def call_save():
        async with Client(server_b) as client_b:
            await client_b.call_tool("script_04-save_document", {})

    with pytest.raises(Exception):
        asyncio.run(call_save())

    from shared_store import validate_artifact_writers
    with pytest.raises(RuntimeError, match="confirmed native drain"):
        validate_artifact_writers(paths_a["storage"], exclusive=False)

    # Confirm ArtifactGate shared/exclusive lease semantics directly.
    storage = Path(paths_a["storage"])
    with ArtifactGate(storage, shared=True, timeout=0):
        with ArtifactGate(storage, shared=True, timeout=0):
            with pytest.raises(TimeoutError, match="shared artifact folder"):
                with ArtifactGate(storage, shared=False, timeout=0):
                    pytest.fail("Exclusive ArtifactGate entered while shared leases were held")


def test_rhinocode_only_unconfirmed_allows_other_session_parallel_writes_but_blocks_rename(tmp_path, monkeypatch):
    _, paths_seed = _connect(tmp_path, "Seed.3dm", "C")
    store = AlmondStore(paths_seed["state_db"])
    token_a, paths_a = _connect(tmp_path, "Community.3dm", "A")
    identity = {"pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid())}
    session_a = Path(paths_a["session_dir"])
    write_json(session_a / "worker.json", identity)
    write_json(session_a / "ready.json", {"token": token_a, **identity})
    write_json(session_a / "native.json", {
        "schema": "almond-native", "storage_protocol": STORAGE_PROTOCOL,
        "token": token_a, "phase": "listening", "pending": 0,
    })
    write_json(session_a / "artifact-write.json", {
        "schema": "almond-operation", "storage_protocol": STORAGE_PROTOCOL,
        "token": token_a, "operation_id": uuid4().hex,
        "worker_pid": identity["pid"], "worker_start_ticks": identity["process_start_ticks"],
        "state": "unconfirmed", "artifact_write": True,
        "native_uncertain": False, "external_uncertain": True,
    })

    settled = {"value": False}
    monkeypatch.setattr("shared_store.rhinocode_settled", lambda _session: settled["value"])

    async def save_doc() -> dict:
        return {"status": "executed"}

    _, _, _, server_b = _make_runtime_server(
        tmp_path, "Outpost.3dm", "B", store=store, monkeypatch=monkeypatch,
        tools=[("script_04-save_document", save_doc)],
    )

    async def call_save():
        async with Client(server_b) as client_b:
            return await client_b.call_tool("script_04-save_document", {})

    # While Session A's >60s RhinoCode script is still running with a live worker,
    # Session B's normal file/save tool must NOT be blocked.
    res = asyncio.run(call_save())
    assert not res.is_error

    # Exclusive folder rename must still be blocked while Session A's RhinoCode is unsettled.
    from shared_store import validate_artifact_writers
    with pytest.raises(RuntimeError, match="earlier RhinoCode execution"):
        validate_artifact_writers(paths_a["storage"], exclusive=True)

    # Once Session A's RhinoCode script settles (even before Session A calls script_03-get_execution
    # and while Session A's Rhino native bridge is still listening), neither shared writes nor
    # exclusive folder renames should be blocked.
    settled["value"] = True
    validate_artifact_writers(paths_a["storage"], exclusive=False)
    validate_artifact_writers(paths_a["storage"], exclusive=True)


def test_workspace_dir_promotion_keeps_project_dir_and_storage_at_model_parent(tmp_path):
    project_root = tmp_path / "PortfolioProject"
    (project_root / "PROJECT_CONTEXT").mkdir(parents=True)
    model_dir = project_root / "Projects" / "01_design" / "01_scheme"
    model_dir.mkdir(parents=True)
    model = model_dir / "Tower.3dm"
    model.touch()

    promoted = project_paths(model)
    assert promoted["project_dir"] == str(model_dir.resolve())
    assert promoted["storage"] == str((model_dir / ".almond").resolve())
    assert promoted["workspace_dir"] == str(project_root.resolve())

    kb_root = tmp_path / "DataAndKbProject"
    (kb_root / "(data)").mkdir(parents=True)
    (kb_root / "Knowledge-Base").mkdir(parents=True)
    kb_model_dir = kb_root / "a" / "b"
    kb_model_dir.mkdir(parents=True)
    kb_model = kb_model_dir / "Site.3dm"
    kb_model.touch()
    assert project_paths(kb_model)["workspace_dir"] == str(kb_root.resolve())

    too_deep_root = tmp_path / "TooDeep"
    (too_deep_root / "PROJECT_CONTEXT").mkdir(parents=True)
    deep_dir = too_deep_root / "1" / "2" / "3" / "4" / "5" / "6"
    deep_dir.mkdir(parents=True)
    deep_model = deep_dir / "Deep.3dm"
    deep_model.touch()
    deep_paths = project_paths(deep_model)
    assert deep_paths["workspace_dir"] == str(deep_dir.resolve())
    assert deep_paths["project_dir"] == str(deep_dir.resolve())
