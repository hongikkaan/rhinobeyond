"""The old installation is evidence, never a dispatch or cleanup authority."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import process_identity
import rhinocode
from execution_recovery import ExecutionRecoveryStore, read_bound_execution, retained_locations
from offline_rhino import ATTACH, Execution, OfflineRhino, broker_for, rejected
from owned_process import read_owned_identity
from project import connection_paths, read_json, write_json
from retained_records import session_environment
from session_close import SessionCloser


def test_child_does_not_inherit_either_generation_of_credentials():
    environment = dict(RHINO_MCP_LIBRARY_DIR="library", RHINOBEYOND_PROJECT_ROOT="root")
    stale = ["ALMONDRHINO_SESSION_TOKEN", "ALMONDRHINO_CATALOG_ID", "ALMOND_SESSION_FOLDER",
             "ALMOND_SESSION_TOKEN", "RHINOBEYOND_SESSION_TOKEN", "RHINOBEYOND_SESSION_FOLDER",
             "RHINOBEYOND_WORKER_SESSION_TOKEN", "RHINOBEYOND_WORKER_CATALOG_ID", "ALMOND_V2_RUN"]
    source = {**environment, **dict.fromkeys(stale, "fixture")}
    assert session_environment(source) == environment
    assert all(source[k] == "fixture" for k in stale)


def test_legacy_storage_prevents_early_launch_and_attach(tmp_path):
    from session_start import RhinoStart

    target = OfflineRhino(tmp_path / "model", "drawing", pid=2999903)
    previous = target.model.parent / ".almond"
    previous.mkdir()
    (previous / "retained").write_bytes(b"existing project")
    with pytest.raises(ValueError, match="Previous project storage"):
        RhinoStart(str(target.model), tmp_path, settings_path=tmp_path / "unused.json",
                   process_factory=lambda *_a, **_k: pytest.fail("unexpected launch"))

    async def attempt():
        async with broker_for(tmp_path / "host", [target]) as broker:
            assert "Previous project storage" in await rejected(broker, ATTACH, **target.attach_args)

    asyncio.run(attempt())
    assert target.binding is None and not (target.model.parent / ".rhinobeyond").exists()
    assert (previous / "retained").read_bytes() == b"existing project"


def test_previous_execution_is_readable_before_and_after_move(tmp_path_factory, monkeypatch):
    tmp_path = tmp_path_factory.mktemp("e")
    monkeypatch.setattr(process_identity, "process_identity_alive", lambda _: False)
    monkeypatch.setattr(rhinocode, "_process_alive", lambda _: False)
    model = tmp_path / "m.3dm"
    model.touch()
    paths = connection_paths(model, "A", "1" * 32, recovery=True)
    old = tmp_path / ".almond"
    new = tmp_path / ".rhinobeyond"
    binding = dict({k: v.replace(str(new), str(old)) for k, v in paths.items()},
                   schema="almond-project", label="A", token="1" * 32, storage_protocol=2,
                   pid=1, process_start_ticks="1", document_serial=1)
    Path(binding["session_dir"]).mkdir(parents=True)
    write_json(binding["ready_path"], binding)
    execution = Execution(binding, publish=True)
    manifest = execution.directory / "request.json"
    manifest.write_text(json.dumps(dict(read_json(manifest), schema="almond-rhinocode-execution")), encoding="utf-8")
    store = ExecutionRecoveryStore(tmp_path / "host")
    store.directory.mkdir(parents=True)
    locator = store.directory / (binding["token"] + ".json")
    write_json(locator, dict(schema="almond-execution-locator", version=1, binding=binding, connection_id="one"))
    original = locator.read_bytes()
    args = {"request_id": execution.request_id}

    def query():
        found = store.find_binding(execution.request_id, connection_id="one")
        return read_bound_execution(found, args)

    assert query()["pending"]
    assert not new.exists()
    with pytest.raises(ValueError):
        store.find_binding(execution.request_id, connection_id="other")
    with pytest.raises(ValueError):
        retained_locations(dict(binding, call_root=str(tmp_path)))
    execution.finish({"answer": 42})
    receipt = execution.directory / "complete.json"
    receipt.write_text(json.dumps(dict(read_json(receipt), schema="almond-rhinocode-completion")), encoding="utf-8")
    assert query()["result"] == {"answer": 42}
    old.rename(new)
    assert query()["status"] == "executed"
    assert not old.exists() and locator.read_bytes() == original
    old.mkdir()
    with pytest.raises(ValueError, match="Conflicting"):
        retained_locations(binding)


def test_old_close_fences_reconnect_and_never_dispatches_again(tmp_path, monkeypatch):
    monkeypatch.setattr("session_close.process_identity_alive", lambda _: False)
    closer = SessionCloser(tmp_path, exit_factory=lambda: pytest.fail("unexpected Exit"))
    target = dict(pid=1, process_start_ticks="1", document_serial=1, model_path=str(tmp_path / "m.3dm"))
    paths = connection_paths(target["model_path"], "A", "a" * 32, recovery=True)
    binding = dict(paths, **{k: v for k, v in target.items() if k != "model_path"},
                   schema="almond-project", label="A", token="a" * 32, storage_protocol=2)
    record = dict(schema="almond-session-close", version=1, request_id="previous",
                  connection_id="one", status="unconfirmed", stage="saving",
                  target=target, binding=binding, save_request_id="1" * 32)
    directory = closer.directory("previous")
    directory.mkdir(parents=True)
    path = directory / "request.json"
    write_json(path, record)
    marker = closer.target_path(target)
    marker.parent.mkdir()
    write_json(marker, dict(target=target, request_id="previous"))
    original = path.read_bytes()
    broker = SimpleNamespace(connections={})
    with pytest.raises(RuntimeError, match="close is retained"):
        closer.reject_pending(target)
    with pytest.raises(RuntimeError, match="another connection"):
        asyncio.run(closer.run(broker, "other", request_id="previous"))
    reply = asyncio.run(closer.run(broker, "one", request_id="previous"))
    assert reply == {"status": "unconfirmed", "save_request_id": "1" * 32}
    assert path.read_bytes() == original and closer.pending_for(target) == "previous"


def test_old_process_receipt_still_requires_exact_owner(tmp_path):
    owner = {"request_id": "1" * 32}
    child = dict(pid=1, process_start_ticks="1")
    write_json(tmp_path / "child.json", dict(schema="almond-owned-process", owner=owner, child=child))
    assert read_owned_identity(tmp_path, owner) == child
    with pytest.raises(ValueError, match="exact request owner"):
        read_owned_identity(tmp_path, {"request_id": "2" * 32})
