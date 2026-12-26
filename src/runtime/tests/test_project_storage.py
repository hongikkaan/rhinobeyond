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
from mcp.shared.exceptions import MCPError

from rhinobeyond.scene.tools import register as register_scenes
from rhinobeyond.retrieval_store import RhinoBeyondStore
from mcp_server import main as run_worker
from project import (
    ExclusiveFile, SharedStorageLease, STORAGE_PROTOCOL, connection_paths, process_start_ticks, project_paths, read_binding, read_json, write_json,
)
from native_request import RequestBatch
from shared_store import ArtifactGate, ProjectRuntime, StoreGate
from storage_cleanup import cleanup_retired_sessions, migrate_database
from workspace import Workspace


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="RhinoBeyond runtime uses Windows file leases")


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
        "schema": "rhinobeyond-project", "token": token, "label": "A", "port": port,
        "storage_protocol": STORAGE_PROTOCOL, "valid": True, "document_serial": 1,
        "pid": pid, "process_start_ticks": process_start_ticks(pid),
        **{key: paths[key] for key in ("model_path", "storage", "temp", "session_dir", "ready_path")},
    })
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", paths["model_path"])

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
        first = Workspace(paths_a, RhinoBeyondStore(paths_a["state_db"]))
        second = Workspace(paths_b, RhinoBeyondStore(paths_b["state_db"]))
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
        assert second.artifact_path() == drawing.parent.with_name("02")


def test_set_working_switches_plan_and_versions(tmp_path):
    _, paths = _connect(tmp_path, "Study.3dm", "A")
    store = RhinoBeyondStore(paths["state_db"])
    workspace = Workspace(paths, store)
    first_id = store.create_plan(grounding="Lobby baseline", goal="Review lobby")["plan_id"]
    second_id = store.create_plan(grounding="Courtyard baseline", goal="Review courtyard")["plan_id"]

    v1 = workspace.set_working(first_id, artifact_name="261211_lobby")
    assert v1["version_no"] == 1
    assert v1["artifact_dir"] == ".rhinobeyond/produced/261211_lobby/01"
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
    assert v2["artifact_dir"] == ".rhinobeyond/produced/261211_lobby/02"
    assert (tmp_path / v2["artifact_dir"]).is_dir()
    with pytest.raises(ValueError, match="additional versions"):
        workspace.rename("261211_renamed", first_id)


def test_conflicting_artifact_rename_preserves_both_folders_and_references(tmp_path):
    _, paths = _connect(tmp_path, "Study.3dm", "A")
    store = RhinoBeyondStore(paths["state_db"])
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
    assert (tmp_path / renamed / "01" / "section.txt").read_text(encoding="utf-8") == "owned drawing"
    assert store.get_plan(reader)["artifact_refs"] == [f"{renamed}/01/section.txt"]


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
    native = {"schema": "rhinobeyond-native", "storage_protocol": STORAGE_PROTOCOL, "token": token,
              "operation_id": batch.operation_id, "request_id": uuid4().hex, "phase": "listening",
              "sequence": 1, "pending": 0, "completion_status": "completed"}
    write_json(session / "native.json", native)

    store = RhinoBeyondStore(tmp_path / "scene.sqlite3")

    def add_objects(model_name, requested, *, blocked=False):
        other_token, other_paths = _connect(tmp_path, model_name, "B")
        write_json(Path(other_paths["session_dir"]) / "worker.json", identity)
        receiver = ProjectRuntime(SimpleNamespace(token=other_token), identity, other_paths)
        monkeypatch.setattr(receiver, "validate", lambda: None)
        monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", other_paths["model_path"])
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
    intent = {"schema": "rhinobeyond-duplicate-removal", "storage_protocol": STORAGE_PROTOCOL, "token": token,
              "rhino": identity, "model_path": paths["model_path"], "object_id": str(uuid4()),
              "operation_id": uuid4().hex, "request_id": uuid4().hex}
    (session / ("duplicate-removal.json.new-" + uuid4().hex)).write_text("{", encoding="utf-8")
    if published:
        write_json(session / "duplicate-removal.json", intent)

    native = {"schema": "rhinobeyond-native", "storage_protocol": STORAGE_PROTOCOL, "token": token,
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


def _make_runtime_server(root, model_name, slot, *, store, monkeypatch, queue_timeout=1.0,
                         lock_wait_timeout=None, lock_poll_interval=2.0,
                         lock_retry_interval=0.0, lock_retry_attempts=0, tools=()):
    token, paths = _connect(root, model_name, slot)
    session = Path(paths["session_dir"])
    identity = {"pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid())}
    write_json(session / "worker.json", identity)
    write_json(session / "ready.json", {"token": token, **identity})
    runtime = ProjectRuntime(
        SimpleNamespace(token=token),
        identity,
        paths,
        queue_timeout=queue_timeout,
        lock_wait_timeout=lock_wait_timeout,
        lock_poll_interval=lock_poll_interval,
        lock_retry_interval=lock_retry_interval,
        lock_retry_attempts=lock_retry_attempts,
    )
    runtime.workspace = Workspace(paths, store)
    monkeypatch.setattr(runtime, "validate", lambda: None)
    server = FastMCP(f"Test {model_name}")
    for tool_name, handler in tools:
        server.tool(name=tool_name)(handler)
    server.add_middleware(runtime)
    return token, paths, runtime, server


def test_parallel_sessions_run_db_and_artifact_tools_concurrently(tmp_path, monkeypatch):
    _, paths_seed = _connect(tmp_path, "Seed.3dm", "C")
    store = RhinoBeyondStore(paths_seed["state_db"])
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
    store = RhinoBeyondStore(paths_seed["state_db"])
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
        lock_wait_timeout=2.0, lock_poll_interval=0.04,
        tools=[("plan_09-rename_artifact_folder", rename_folder)],
    )
    _, _, _, server_timeout = _make_runtime_server(
        tmp_path, "Annex.3dm", "D", store=store, monkeypatch=monkeypatch, queue_timeout=0.1,
        lock_wait_timeout=0.1, lock_poll_interval=0.04,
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
    store = RhinoBeyondStore(paths_seed["state_db"])
    token_a, paths_a = _connect(tmp_path, "Lobby.3dm", "A")
    identity = {"pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid())}
    session_a = Path(paths_a["session_dir"])
    write_json(session_a / "worker.json", identity)
    write_json(session_a / "ready.json", {"token": token_a, **identity})
    write_json(session_a / "artifact-write.json", {
        "schema": "rhinobeyond-operation", "storage_protocol": STORAGE_PROTOCOL,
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


def test_artifact_lock_silent_retry_succeeds_without_wait_output(tmp_path, monkeypatch):
    _, paths_seed = _connect(tmp_path, "Seed.3dm", "C")
    store = RhinoBeyondStore(paths_seed["state_db"])
    token_a, paths_a = _connect(tmp_path, "Lobby.3dm", "A")
    identity = {"pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid())}
    session_a = Path(paths_a["session_dir"])
    write_json(session_a / "worker.json", identity)
    write_json(session_a / "ready.json", {"token": token_a, **identity})
    lock_file = session_a / "artifact-write.json"
    write_json(lock_file, {
        "schema": "rhinobeyond-operation", "storage_protocol": STORAGE_PROTOCOL,
        "token": token_a, "operation_id": uuid4().hex,
        "worker_pid": identity["pid"], "worker_start_ticks": identity["process_start_ticks"],
        "state": "unconfirmed", "artifact_write": True,
    })

    async def save_doc() -> dict:
        return {"status": "executed", "saved": True}

    _, _, _, server_b = _make_runtime_server(
        tmp_path, "Courtyard.3dm", "B", store=store, monkeypatch=monkeypatch,
        lock_retry_interval=0.05, lock_retry_attempts=10,
        tools=[("script_04-save_document", save_doc)],
    )

    async def run_scenario():
        async def clear_lock_soon():
            await asyncio.sleep(0.12)
            lock_file.unlink(missing_ok=True)

        async with Client(server_b) as client_b:
            clear_task = asyncio.create_task(clear_lock_soon())
            reply = await client_b.call_tool("script_04-save_document", {})
            await clear_task
            return reply

    reply = asyncio.run(run_scenario())
    assert not reply.is_error
    text_out = " ".join(getattr(b, "text", "") for b in reply.content)
    assert "wait" not in text_out.lower()
    assert "retry" not in text_out.lower()
    assert "lock" not in text_out.lower()
    assert reply.structured_content == {"status": "executed", "saved": True}


def test_rhinocode_only_unconfirmed_allows_other_session_parallel_writes_but_blocks_rename(tmp_path, monkeypatch):
    _, paths_seed = _connect(tmp_path, "Seed.3dm", "C")
    store = RhinoBeyondStore(paths_seed["state_db"])
    token_a, paths_a = _connect(tmp_path, "Community.3dm", "A")
    identity = {"pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid())}
    session_a = Path(paths_a["session_dir"])
    write_json(session_a / "worker.json", identity)
    write_json(session_a / "ready.json", {"token": token_a, **identity})
    write_json(session_a / "native.json", {
        "schema": "rhinobeyond-native", "storage_protocol": STORAGE_PROTOCOL,
        "token": token_a, "phase": "listening", "pending": 0,
    })
    write_json(session_a / "artifact-write.json", {
        "schema": "rhinobeyond-operation", "storage_protocol": STORAGE_PROTOCOL,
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
    assert promoted["storage"] == str((model_dir / ".rhinobeyond").resolve())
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


def test_unconfirmed_native_lock_blocks_until_drained_then_reconciles_via_read_only(tmp_path):
    token, paths = _connect(tmp_path, "Study.3dm", "A")
    session = Path(paths["session_dir"])
    pid = os.getpid()
    identity = {"pid": pid, "process_start_ticks": process_start_ticks(pid)}
    write_json(session / "worker.json", identity)
    ready_payload = {
        "schema": "rhinobeyond-project", "token": token, "label": "A", "port": 5501,
        "storage_protocol": STORAGE_PROTOCOL, "valid": True, "document_serial": 1,
        **identity, **{k: paths[k] for k in ("model_path", "storage", "temp", "session_dir", "ready_path")},
    }
    write_json(paths["ready_path"], ready_payload)
    binding, locations = read_binding(paths["ready_path"], token)
    store = RhinoBeyondStore(paths["state_db"])
    runtime = ProjectRuntime(SimpleNamespace(token=token, session=paths["ready_path"]), binding, locations)
    runtime.workspace = Workspace(locations, store)

    calls = {"script": 0, "inspect": 0, "save": 0}
    timeout_once = {"raise": True}

    def fake_sender(payload_bytes):
        envelope = json.loads(payload_bytes)
        if timeout_once["raise"]:
            timeout_once["raise"] = False
            raise TimeoutError("Bridge reply timed out.")
        write_json(session / "native.json", {
            "schema": "rhinobeyond-native",
            "storage_protocol": STORAGE_PROTOCOL,
            "token": token,
            "operation_id": envelope["operation_id"],
            "request_id": envelope["request_id"],
            "phase": "listening",
            "pending": 0,
            "sequence": 2,
            "completion_status": "completed",
        })
        return json.dumps({
            "schema": "rhinobeyond-native-response",
            "storage_protocol": STORAGE_PROTOCOL,
            "token": token,
            "operation_id": envelope["operation_id"],
            "request_id": envelope["request_id"],
            "completion_status": "completed",
            "native_sequence": 2,
            "payload": json.dumps({"status": "success"}),
        })

    async def run_script() -> dict:
        calls["script"] += 1
        runtime.send(fake_sender, json.dumps({"type": "execute"}).encode("utf-8"))
        return {"status": "executed"}

    async def inspect_objects() -> dict:
        calls["inspect"] += 1
        runtime.send(fake_sender, json.dumps({"type": "get_objects"}).encode("utf-8"))
        return {"status": "executed", "objects": []}

    async def save_doc() -> dict:
        calls["save"] += 1
        return {"status": "executed", "saved": True}

    server = FastMCP("Unconfirmed recovery")
    server.tool(name="script_02-run_rhino")(run_script)
    server.tool(name="inspect_02-get_objects")(inspect_objects)
    server.tool(name="script_04-save_document")(save_doc)
    server.add_middleware(runtime)

    async def call(tool_name):
        async with Client(server) as client:
            return await client.call_tool(tool_name, {})

    # 1. Native request times out -> runtime becomes unconfirmed and writes markers.
    with pytest.raises(Exception):
        asyncio.run(call("script_02-run_rhino"))
    assert runtime.unconfirmed is True
    timed_out_op = runtime.last["operation_id"]
    assert read_json(session / "operation.json")["state"] == "unconfirmed"
    assert (session / "artifact-write.json").is_file()

    # 2. Without native.json (or while pending=1/running or wrong operation_id), both read-only and mutations fail.
    for state in (
        None,
        {"schema": "rhinobeyond-native", "storage_protocol": STORAGE_PROTOCOL, "token": token,
         "operation_id": timed_out_op, "phase": "running", "pending": 1, "sequence": 1},
        {"schema": "rhinobeyond-native", "storage_protocol": STORAGE_PROTOCOL, "token": token,
         "operation_id": uuid4().hex, "phase": "listening", "pending": 0, "sequence": 1},
    ):
        if state is None:
            (session / "native.json").unlink(missing_ok=True)
        else:
            write_json(session / "native.json", state)
        with pytest.raises(RuntimeError, match="previous native result is unconfirmed"):
            runtime.validate()
        with pytest.raises(Exception):
            asyncio.run(call("inspect_02-get_objects"))
        with pytest.raises(Exception):
            asyncio.run(call("script_04-save_document"))
    assert calls == {"script": 1, "inspect": 0, "save": 0}

    # 3. Once native.json drains, mutations give actionable read-only guidance without running.
    write_json(session / "native.json", {
        "schema": "rhinobeyond-native", "storage_protocol": STORAGE_PROTOCOL, "token": token,
        "operation_id": timed_out_op, "phase": "listening", "pending": 0, "sequence": 1,
        "completion_status": "completed",
    })
    with pytest.raises(RuntimeError, match="Run a read-only inspect/context tool first"):
        runtime.validate()
    with pytest.raises(Exception):
        asyncio.run(call("script_04-save_document"))
    assert calls["save"] == 0

    # 4. Read-only reconciliation succeeds, unlocks runtime, updates operation.json, unlinks artifact-write.json, and warns.
    reconcile_reply = asyncio.run(call("inspect_02-get_objects"))
    assert not reconcile_reply.is_error
    assert calls["inspect"] == 1
    assert runtime.unconfirmed is False
    assert read_json(session / "operation.json")["state"] == "completed"
    assert "native_uncertain" not in read_json(session / "operation.json")
    assert not (session / "artifact-write.json").exists()
    assert any("verify whether the prior operation took effect" in w
               for w in reconcile_reply.structured_content.get("warnings", []))
    assert any(block.type == "text" and "verify whether the prior operation took effect" in block.text
               for block in reconcile_reply.content)

    # 5. Subsequent mutation succeeds normally without re-running the timed-out script.
    save_reply = asyncio.run(call("script_04-save_document"))
    assert not save_reply.is_error
    assert calls == {"script": 1, "inspect": 1, "save": 1}


def test_unconfirmed_external_rhinocode_still_blocks_read_only_reconciliation(tmp_path, monkeypatch):
    token, paths = _connect(tmp_path, "Study.3dm", "A")
    session = Path(paths["session_dir"])
    pid = os.getpid()
    identity = {"pid": pid, "process_start_ticks": process_start_ticks(pid)}
    write_json(session / "worker.json", identity)
    ready_payload = {
        "schema": "rhinobeyond-project", "token": token, "label": "A", "port": 5501,
        "storage_protocol": STORAGE_PROTOCOL, "valid": True, "document_serial": 1,
        **identity, **{k: paths[k] for k in ("model_path", "storage", "temp", "session_dir", "ready_path")},
    }
    write_json(paths["ready_path"], ready_payload)
    binding, locations = read_binding(paths["ready_path"], token)
    runtime = ProjectRuntime(SimpleNamespace(token=token, session=paths["ready_path"]), binding, locations)
    op_id = uuid4().hex
    runtime.unconfirmed = True
    runtime.last = {
        "pending": True, "uncertain": True, "operation_id": op_id,
        "native_pending": False, "native_uncertain": False,
        "external_pending": True, "external_uncertain": True,
    }
    write_json(session / "native.json", {
        "schema": "rhinobeyond-native", "storage_protocol": STORAGE_PROTOCOL, "token": token,
        "operation_id": op_id, "phase": "listening", "pending": 0, "sequence": 1,
    })
    monkeypatch.setattr("shared_store.rhinocode_settled", lambda _session: False)

    async def inspect_objects() -> dict:
        return {"status": "executed", "objects": []}

    server = FastMCP("External unconfirmed")
    server.tool(name="inspect_02-get_objects")(inspect_objects)
    server.add_middleware(runtime)

    async def call():
        async with Client(server) as client:
            return await client.call_tool("inspect_02-get_objects", {})

    with pytest.raises(RuntimeError, match="previous native result is unconfirmed"):
        runtime.validate()
    with pytest.raises(Exception):
        asyncio.run(call())
    assert runtime.unconfirmed is True


def test_artifact_write_lock_is_scoped_per_model_for_parallel_writers(tmp_path, monkeypatch):
    _, paths_seed = _connect(tmp_path, "Seed.3dm", "C")
    store = RhinoBeyondStore(paths_seed["state_db"])
    token_a, paths_a = _connect(tmp_path, "Lobby.3dm", "A")
    identity = {"pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid())}
    session_a = Path(paths_a["session_dir"])
    write_json(session_a / "worker.json", identity)
    write_json(session_a / "ready.json", {"token": token_a, **identity})
    write_json(session_a / "artifact-write.json", {
        "schema": "rhinobeyond-operation", "storage_protocol": STORAGE_PROTOCOL,
        "token": token_a, "operation_id": uuid4().hex,
        "model_path": paths_a["model_path"],
        "worker_pid": identity["pid"], "worker_start_ticks": identity["process_start_ticks"],
        "state": "unconfirmed", "artifact_write": True,
    })

    async def save_doc() -> dict:
        return {"status": "executed", "saved": True}

    _, _, _, server_b = _make_runtime_server(
        tmp_path, "Courtyard.3dm", "B", store=store, monkeypatch=monkeypatch,
        lock_wait_timeout=0.0, lock_poll_interval=0.02,
        tools=[("script_04-save_document", save_doc)],
    )

    async def call_b():
        async with Client(server_b) as client_b:
            return await client_b.call_tool("script_04-save_document", {})

    # Different model B must proceed without waiting for stalled model A.
    reply_b = asyncio.run(call_b())
    assert not reply_b.is_error
    assert reply_b.structured_content == {"status": "executed", "saved": True}

    # Exclusive folder rename across the shared storage must still be blocked by model A.
    from shared_store import validate_artifact_writers
    with pytest.raises(RuntimeError):
        validate_artifact_writers(paths_a["storage"], exclusive=True)

    # Another session targeting the same model A must still be blocked.
    with pytest.raises(RuntimeError):
        validate_artifact_writers(paths_a["storage"], exclusive=False, model_path=paths_a["model_path"])


def test_same_model_write_gate_serializes_concurrent_waiters_and_times_out(tmp_path, monkeypatch):
    from shared_store import ModelWriteGate

    _, paths_seed = _connect(tmp_path, "Seed.3dm", "C")
    store = RhinoBeyondStore(paths_seed["state_db"])
    active = 0
    max_active = 0
    order = []

    def make_save(label):
        async def save_doc() -> dict:
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            order.append(f"enter:{label}")
            await asyncio.sleep(0.08)
            order.append(f"exit:{label}")
            active -= 1
            return {"status": "executed", "label": label}
        return save_doc

    _, paths_a, _, server_1 = _make_runtime_server(
        tmp_path, "SharedModel.3dm", "A", store=store, monkeypatch=monkeypatch,
        lock_wait_timeout=2.0, lock_poll_interval=0.04,
        tools=[("script_04-save_document", make_save("1"))],
    )
    _, _, _, server_2 = _make_runtime_server(
        tmp_path, "SharedModel.3dm", "B", store=store, monkeypatch=monkeypatch,
        lock_wait_timeout=2.0, lock_poll_interval=0.04,
        tools=[("script_04-save_document", make_save("2"))],
    )

    async def run_both():
        # Hold the OS-exclusive per-model gate briefly so both waiters poll simultaneously.
        gate = ModelWriteGate(paths_a["storage"], paths_a["model_path"], timeout=0.2)
        await gate.__aenter__()
        async def release_soon():
            await asyncio.sleep(0.12)
            gate.close()

        async with Client(server_1) as c1, Client(server_2) as c2:
            rel = asyncio.create_task(release_soon())
            r1, r2 = await asyncio.gather(
                c1.call_tool("script_04-save_document", {}),
                c2.call_tool("script_04-save_document", {}),
            )
            await rel
            return r1, r2

    r1, r2 = asyncio.run(run_both())
    assert not r1.is_error and not r2.is_error
    assert max_active == 1
    assert len(order) == 4
    # First entered must exit before second enters.
    assert order[1].startswith("exit:") and order[2].startswith("enter:")

    # When the lock is never released, polling fails cleanly after the configured timeout.
    _, _, _, server_timeout = _make_runtime_server(
        tmp_path, "SharedModel.3dm", "D", store=store, monkeypatch=monkeypatch,
        lock_wait_timeout=0.12, lock_poll_interval=0.04,
        tools=[("script_04-save_document", make_save("timeout"))],
    )

    async def run_timeout():
        with ModelWriteGate(paths_a["storage"], paths_a["model_path"], timeout=0.2):
            async with Client(server_timeout) as ct:
                return await ct.call_tool("script_04-save_document", {})

    import time
    t0 = time.monotonic()
    with pytest.raises(Exception):
        asyncio.run(run_timeout())
    assert time.monotonic() - t0 >= 0.10



@pytest.mark.parametrize("block_finish", [False, True])
def test_operation_publication_failure_never_replays_work(tmp_path, monkeypatch, block_finish):
    calls = []
    readers = []
    old_temp = os.environ["TEMP"]

    async def observe() -> dict:
        calls.append("invoked")
        readers.append(path.open("rb"))
        return {"value": 1}

    _, paths, runtime, server = _make_runtime_server(
        tmp_path, "Scope.3dm", "A", store=None, monkeypatch=monkeypatch,
        tools=[("scene_04-get", observe)],
    )
    runtime.workspace = None
    path = Path(paths["session_dir"]) / "operation.json"
    write_json(path, {"state": "previous"})
    if not block_finish:
        readers.append(path.open("rb"))

    async def run():
        async with Client(server) as client:
            with pytest.raises(MCPError, match="Internal server error"):
                await client.call_tool("scene_04-get", {})

    try:
        asyncio.run(run())
    finally:
        for reader in readers:
            reader.close()
    assert calls == (["invoked"] if block_finish else [])
    assert read_json(path)["state"] == ("running" if block_finish else "previous")
    assert runtime.unconfirmed is block_finish
    assert not runtime.operation_active and os.environ["TEMP"] == old_temp
    assert not list(path.parent.glob("operation.json.new-*"))
