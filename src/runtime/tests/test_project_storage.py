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
    ExclusiveFile, SharedStorageLease, STORAGE_PROTOCOL, connection_paths, process_start_ticks, read_json, write_json,
)
from native_request import RequestBatch
from shared_store import ProjectRuntime, StoreGate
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
    proof = "the drawing belongs to this Loop"

    with SharedStorageLease(storage), SharedStorageLease(storage), StoreGate(storage):
        first = Workspace(paths_a, AlmondStore(paths_a["state_db"]))
        second = Workspace(paths_b, AlmondStore(paths_b["state_db"]))
        plan_id = first.store.create_plan(goal="Record the lobby proposal")["plan_id"]
        first.execute_looping(plan_id, artifact_name="261126_lobby")
        second.select(plan_id)

        drawing = first.artifact_path() / "section.txt"
        drawing.parent.mkdir(parents=True)
        drawing.write_text(proof, encoding="utf-8")
        first.store.execute_looping(plan_id)
        assert second.store.get_plan(plan_id)["loop_no"] == 2
        assert second.current()["loop_no"] == 1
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
        second.select(plan_id)
        assert second.artifact_path() == drawing.parent.with_name("02")


def test_step_selection_uses_immediate_current_predecessor(tmp_path):
    _, paths = _connect(tmp_path, "Study.3dm", "A")
    store = AlmondStore(paths["state_db"])
    workspace = Workspace(paths, store)
    plan_id = store.create_plan(goal="Review the entrance")["plan_id"]
    loop = workspace.execute_looping(plan_id)
    first, second, third = [row["step_id"] for row in loop["steps"][:3]]
    selected = workspace.select(plan_id, first)
    assert "previous_step" not in selected

    with pytest.raises(ValueError, match=first):
        workspace.select(plan_id, second)
    assert workspace.current()["step_id"] == first
    assert store.get_plan(plan_id)["revision"] == selected["revision"]

    original = "  볼트 M16\n\tKeep dimensions  "
    store.update_plan_step(plan_id, first, "completed", takeaways=original)
    assert workspace.select(plan_id, second)["previous_step"] == {"takeaways": original}
    store.update_plan_step(plan_id, second, "completed", design_rationale="Use the existing wall.")
    store.update_plan_step(plan_id, first, "paused")
    assert workspace.select(plan_id, third)["previous_step"] == {"design_rationale": "Use the existing wall."}

    _, new_paths = _connect(tmp_path, "Study.3dm", "B")
    workspace = Workspace(new_paths, store)
    next_loop = workspace.execute_looping(plan_id)
    with pytest.raises(ValueError):
        workspace.select(plan_id, second, loop_no=loop["loop_no"])
    with pytest.raises(ValueError, match=first):
        workspace.select(plan_id, second, loop_no=next_loop["loop_no"])
    store.update_plan_step(plan_id, first, "completed")
    assert "previous_step" not in workspace.select(plan_id, second)
    assert store.get_step(plan_id, first, loop_no=loop["loop_no"])["step"]["takeaways"] == original


def test_pre_loop_database_keeps_step_history_and_files(tmp_path):
    _, paths = _connect(tmp_path, "Existing.3dm", "A")
    plan_id = "plan_survey"
    reference = "survey.txt"
    (tmp_path / reference).write_text("retained survey", encoding="utf-8")

    # Original Step rows held execution state and used the role as their ID.
    with closing(sqlite3.connect(paths["state_db"])) as db, db:
        db.executescript("""
            CREATE TABLE generation_plans(plan_id TEXT PRIMARY KEY, scene_id TEXT,
                scope TEXT NOT NULL, goal TEXT NOT NULL, status TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            CREATE TABLE generation_plan_steps(plan_id TEXT NOT NULL, step_id TEXT NOT NULL,
                position INTEGER NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL,
                depends_on_json TEXT NOT NULL, input_refs_json TEXT NOT NULL, output_refs_json TEXT NOT NULL,
                PRIMARY KEY(plan_id, step_id));
        """)
        db.execute("INSERT INTO generation_plans VALUES(?,NULL,'house','Survey','paused',?,?)",
                   (plan_id, "2020-01-01T00:00", "2020-01-01T00:00"))
        db.executemany("INSERT INTO generation_plan_steps VALUES(?,?,?,'task',?,'[]','[]',?)", [
            (plan_id, "observe", 0, "completed", json.dumps([reference])),
            (plan_id, "review", 1, "pending", "[]"),
        ])

    store = AlmondStore(paths["state_db"])
    workspace = Workspace(paths, store)
    before = store.get_plan(plan_id)
    first, second = [item["step_id"] for item in before["steps"]]
    workspace.execute_looping(plan_id)
    with pytest.raises(ValueError, match=first):
        workspace.select(plan_id, second)
    saved = AlmondStore(paths["state_db"]).get_step(plan_id, first, loop_no=0, revision=before["revision"])
    assert saved["step"]["step_type"] == "observe"
    assert saved["step"]["output_refs"] == [reference]
    assert (tmp_path / reference).read_text(encoding="utf-8") == "retained survey"


def test_failed_loop_keeps_selected_step_and_revision(tmp_path):
    _, paths = _connect(tmp_path, "Study.3dm", "A")
    store = AlmondStore(paths["state_db"])
    workspace = Workspace(paths, store)
    current = workspace.current()
    other = store.create_plan(goal="Try another Loop")

    # Refuse the final receipt so the whole transition must roll back.
    with closing(sqlite3.connect(paths["state_db"])) as db:
        db.execute("""CREATE TRIGGER fail_receipt BEFORE INSERT ON workspace_loop_transitions
                      BEGIN SELECT RAISE(ABORT, 'receipt failed'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="receipt failed"):
        workspace.execute_looping(other["plan_id"])

    reopened = Workspace(paths, AlmondStore(paths["state_db"]))
    assert reopened.current() == current
    assert reopened.store.get_plan(other["plan_id"]) == other
    assert not (tmp_path / ".almond" / "produced").exists()


@pytest.mark.parametrize("superseded", (False, True))
def test_retry_recovers_loop_after_selection_publication_fails(tmp_path, monkeypatch, superseded):
    _, paths = _connect(tmp_path, "Study.3dm", "A")
    store = AlmondStore(paths["state_db"])
    workspace = Workspace(paths, store)
    plan_id = store.create_plan(goal="Recover once")["plan_id"]

    # Block only the connection-local write after the SQLite commit.
    selection = Path(paths["session_dir"]) / "work.json"

    def fail_publish(path, payload):
        if path == selection:
            raise OSError("selection publication failed")
        write_json(path, payload)

    with monkeypatch.context() as fault:
        fault.setattr("workspace.write_json", fail_publish)
        with pytest.raises(OSError, match="publication failed"):
            workspace.execute_looping(plan_id, feedback="Keep the section")
    committed = store.get_plan(plan_id)
    first, second = [item["step_id"] for item in committed["steps"][:2]]
    # A blocked Step must leave the pending publication for the Loop retry.
    with pytest.raises(ValueError, match=first):
        workspace.select(plan_id, second)
    if superseded:
        _, other_paths = _connect(tmp_path, "Study.3dm", "B")
        current = Workspace(other_paths, store).execute_looping(plan_id)
        assert current["loop_no"] == 2

    reopened = Workspace(paths, AlmondStore(paths["state_db"]))
    retry = reopened.execute_looping(plan_id, feedback="Keep the section")
    if superseded:
        assert retry["error_code"] == "stale_loop" and retry["plan_id"] == plan_id
        assert reopened.current()["plan_id"] == "" and not selection.exists()
        assert reopened.store.get_plan(plan_id, loop_no=1)["loop_artifact_dir"] == committed["loop_artifact_dir"]
        assert reopened.store.get_plan(plan_id)["loop_no"] == 2
        return
    assert retry["loop_no"] == committed["loop_no"] == 1
    assert retry["revision"] == committed["revision"]
    assert reopened.current()["artifact_dir"] == retry["artifact_dir"]
    assert committed["steps"][0]["status"] == "running"
    assert reopened.current()["step_id"] == first == retry["step_id"]
    assert reopened.execute_looping(plan_id)["error_code"] == "loop_already_active"


@pytest.mark.parametrize("first_call", ["retry", "query", "completion"])
def test_advanced_start_receipt(tmp_path, monkeypatch, first_call):
    _, a_paths = _connect(tmp_path, "Study.3dm", "A")
    _, b_paths = _connect(tmp_path, "Study.3dm", "B")
    monkeypatch.setenv("ALMOND_MODEL_PATH", a_paths["model_path"])
    store = AlmondStore(a_paths["state_db"])
    a = Workspace(a_paths, store)
    b = Workspace(b_paths, store)
    plan_id = store.create_plan(goal="Keep the evidence")["plan_id"]
    work_file = Path(a_paths["session_dir"]) / "work.json"

    def fail_publish(path, payload):
        if path == work_file:
            raise OSError("selection publication failed")
        write_json(path, payload)

    with monkeypatch.context() as fault:
        fault.setattr("workspace.write_json", fail_publish)
        with pytest.raises(OSError, match="publication failed"):
            a.execute_looping(plan_id, feedback="Keep the section")
    started = store.get_plan(plan_id)
    first, second = [step["step_id"] for step in started["steps"][:2]]
    calls = []

    def native(payload, **kwargs):
        kind = json.loads(payload)["type"]
        calls.append(kind)
        if kind == "get_rhino_context":
            return '{"status":"success","capabilities":{"step_temp_cleanup":1}}'
        assert kind == "cleanup_step_temp"
        return '{"status":"success","cleanup":{"deleted_layers":0,"deleted_objects":0}}'

    assert a.step_selection()["step_id"] == first
    assert b.execute_looping(plan_id, resume=True)["step_id"] == first
    moved = b.next_step(native)["current_step"]
    assert isinstance(moved, dict) and moved["step_id"] == second
    current = store.get_plan(plan_id)
    assert current["steps"][0]["status"] == "completed"
    if first_call == "query":
        assert a.current()["plan_id"] == ""
    if first_call == "completion":
        assert not a.step_selection().get("step_id")

    for _ in range(2):
        rejected = a.execute_looping(plan_id, feedback="Keep the section")
        assert rejected["error_code"] == "stale_loop"
        assert "plan_05-get" in rejected["next_step_guide"] and "resume=true" in rejected["next_step_guide"]
        assert a.current()["plan_id"] == "" and not work_file.exists()
    assert a.next_step(native)["error_code"] == "stale_loop"
    assert store.get_plan(plan_id) == current
    assert calls == ["get_rhino_context", "cleanup_step_temp"]


@pytest.mark.parametrize(("cleanup_state", "position"), [
    ("unknown", "first"), ("not_started", "first"), ("unknown", "last"),
])
def test_failed_cleanup_stops_loop(tmp_path, monkeypatch, cleanup_state, position):
    _, paths = _connect(tmp_path, "Study.3dm", "A")
    store = AlmondStore(paths["state_db"])
    workspace = Workspace(paths, store)
    monkeypatch.setenv("ALMOND_MODEL_PATH", paths["model_path"])
    plan_id = store.create_plan(goal="Verify the entrance", scope="inspection")["plan_id"]
    started = workspace.execute_looping(plan_id)
    step_ids = [step["step_id"] for step in started["steps"]]
    completed, *remaining = step_ids
    calls = []

    def success(payload, **kwargs):
        if json.loads(payload)["type"] == "get_rhino_context":
            return '{"status":"success","capabilities":{"step_temp_cleanup":1}}'
        return '{"status":"success","cleanup":{"deleted_layers":0,"deleted_objects":0}}'

    if position == "last":
        for step_id in remaining:
            selected = workspace.next_step(success)["current_step"]
            assert isinstance(selected, dict) and selected["step_id"] == step_id
        completed, remaining = step_ids[-1], []

    def send(payload, **kwargs):
        operation = json.loads(payload)["type"]
        calls.append(operation)
        if cleanup_state == "unknown" and operation == "get_rhino_context":
            return success(payload)
        raise TimeoutError("Fixture lost the native reply")

    failed = workspace.next_step(send)
    assert failed["error_code"] == "step_temp_cleanup_failed" and failed["cleanup_state"] == cleanup_state
    assert failed["changed"] and failed["requires_reconciliation"]
    assert "saved as completed" in str(failed["message"])
    guide = str(failed["next_step_guide"])
    assert all(text in guide for text in ("Do not repeat", "plan_05-get tool", "layer_tree", "before changing connections"))
    if remaining:
        assert "Only after resolving" in guide and "resume=true" in guide
    else:
        assert "Do not start a new Loop or complete the Plan automatically" in guide
    assert store.get_step(plan_id, completed)["step"]["status"] == "completed"
    assert all(store.get_step(plan_id, step)["step"]["status"] == "pending" for step in remaining)
    assert workspace.current()["step_id"] == completed
    assert workspace.next_step(send)["error_code"] == "step_not_running"
    assert workspace.execute_looping(plan_id, resume=True)["error_code"] == "loop_already_active"
    assert calls == (["get_rhino_context", "cleanup_step_temp"] if cleanup_state == "unknown" else ["get_rhino_context"])
    plan = store.get_plan(plan_id)
    assert plan["loop_no"] == started["loop_no"] and plan["status"] == started["plan_status"]


@pytest.mark.parametrize(("fault", "last"), [
    ("intent", False), ("intent", True), ("receipt", False), ("publish", False), ("publish", True),
    ("later_loop", True), ("later_revision", True), ("during_cleanup", True),
])
def test_selection_after_cleanup(tmp_path, monkeypatch, fault, last):
    _, paths = _connect(tmp_path, "Study.3dm", "A")
    _, other_paths = _connect(tmp_path, "Study.3dm", "B")
    store = AlmondStore(paths["state_db"])
    work, other = Workspace(paths, store), Workspace(other_paths, store)
    monkeypatch.setenv("ALMOND_MODEL_PATH", paths["model_path"])
    plan_id = store.create_plan(goal="Verify the entrance", scope="inspection")["plan_id"]
    loop = work.execute_looping(plan_id)
    first, second, *tail = [step["step_id"] for step in loop["steps"]]
    active = tail[-1] if last else first
    calls = []
    during_cleanup = False

    def send(payload, **kwargs):
        if json.loads(payload)["type"] == "get_rhino_context":
            return '{"status":"success","capabilities":{"step_temp_cleanup":1}}'
        calls.append("cleanup")
        if during_cleanup:
            store.update_plan_step(plan_id, first, "pending")
        return '{"status":"success","cleanup":{"deleted_layers":0,"deleted_objects":0}}'

    if last:
        for expected in (second, *tail):
            current_step = work.next_step(send)["current_step"]
            assert isinstance(current_step, dict) and current_step["step_id"] == expected
    calls.clear()
    state_path = Path(paths["session_dir"]) / "work.json"
    intent_path = state_path.with_name("workspace-loop.json")
    selected = state_path.read_bytes()
    during_cleanup = fault == "during_cleanup"

    def fail_write(path, payload):
        if ((fault == "intent" and path == intent_path)
                or (fault in {"publish", "later_loop", "later_revision"} and path == state_path)):
            raise OSError("Fixture refused the selection write")
        write_json(path, payload)

    with closing(sqlite3.connect(paths["state_db"])) as db, db:
        if fault == "receipt":
            db.execute("""CREATE TRIGGER fail_receipt BEFORE INSERT ON workspace_loop_transitions
                          BEGIN SELECT RAISE(ABORT, 'receipt failed'); END""")
    with monkeypatch.context() as injection:
        injection.setattr("workspace.write_json", fail_write)
        failure = work.next_step(send)
    during_cleanup = False

    assert failure["error_code"] == "step_selection_unconfirmed"
    assert failure["cleanup_state"] == "confirmed" and calls == ["cleanup"]
    completed = failure["step"]
    assert isinstance(completed, dict) and completed == {"step_id": active, "status": "completed"}
    assert "loop_finished" not in failure and "artifact_dir" not in failure
    guide = str(failure["next_step_guide"])
    assert all(text in guide for text in ("Do not repeat Temp cleanup", "loop_artifact_dir", "resume=true"))
    assert state_path.read_bytes() == selected
    with closing(sqlite3.connect(paths["state_db"])) as db, db:
        db.execute("DROP TRIGGER IF EXISTS fail_receipt")

    if fault == "later_loop":
        latest = other.execute_looping(plan_id)
        assert latest["loop_no"] != loop["loop_no"]
    elif fault == "later_revision":
        store.update_plan_step(plan_id, first, "pending")
    historical = store.get_plan(plan_id, loop_no=loop["loop_no"])
    assert historical["loop_artifact_dir"] == loop["artifact_dir"]
    assert historical["status"] == loop["plan_status"]

    # Querying settles only a matching committed receipt; it never runs cleanup.
    current = work.current()
    assert calls == ["cleanup"]
    if fault == "publish":
        assert current["step_id"] == ("" if last else second)
        assert current["plan_id"] == ("" if last else plan_id)
        assert not intent_path.exists()
        return

    assert current["step_id"] == active and current["plan_id"] == plan_id
    if fault == "later_loop":
        assert current["read_only"]
        assert work.next_step(send)["error_code"] == "stale_loop"
    else:
        assert work.next_step(send)["error_code"] == "step_not_running"
        assert work.execute_looping(plan_id, resume=True)["error_code"] == "loop_already_active"
        if not last:
            assert historical["steps"][1]["status"] == "pending"
            resumed = other.execute_looping(plan_id, resume=True)
            assert resumed["current_step"]["step_id"] == second
            assert resumed["loop_no"] == loop["loop_no"] and resumed["artifact_dir"] == loop["artifact_dir"]
        elif fault in {"during_cleanup", "later_revision"}:
            assert historical["steps"][0]["status"] == "pending"
    assert calls == ["cleanup"]


def test_conflicting_artifact_rename_preserves_both_folders_and_references(tmp_path):
    _, paths = _connect(tmp_path, "Study.3dm", "A")
    store = AlmondStore(paths["state_db"])
    workspace = Workspace(paths, store)
    owner = store.create_plan(goal="Prepare the drawing")["plan_id"]
    reader = store.create_plan(goal="Review the drawing")["plan_id"]
    original = workspace.select(owner, artifact_name="261126_draft")["artifact_dir"]
    folder = workspace.artifact_path()
    folder.mkdir(parents=True)
    (folder / "section.txt").write_text("owned drawing", encoding="utf-8")
    reference = f"{original}/section.txt"
    store.edit_plan(reader, artifact_refs=[reference])

    destination = folder.with_name("261126_review")
    destination.mkdir()
    (destination / "notes.txt").write_text("existing review", encoding="utf-8")
    with pytest.raises(ValueError, match="already exists"):
        workspace.rename(destination.name)
    assert store.get_plan(reader)["artifact_refs"] == [reference]
    assert (folder / "section.txt").read_text(encoding="utf-8") == "owned drawing"
    assert (destination / "notes.txt").read_text(encoding="utf-8") == "existing review"

    renamed = workspace.rename("261126_issued")["artifact_dir"]
    assert not folder.exists()
    assert (tmp_path / renamed / "section.txt").read_text(encoding="utf-8") == "owned drawing"
    assert store.get_plan(reader)["artifact_refs"] == [f"{renamed}/section.txt"]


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
