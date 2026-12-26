import asyncio

import pytest

from offline_rhino import (
    ATTACH, DETACH, EXECUTE, OBSERVE, RECOVER, Execution, OfflineRhino, broker_for, rejected, value,
)
from project import STORAGE_PROTOCOL, read_json, write_json


FIRST_REPLY_SECONDS = 0.25


@pytest.fixture
def execution_root(tmp_path_factory):
    # Leave space for the journal's full identifiers and atomic-write suffix.
    return tmp_path_factory.mktemp("e")


def test_compact_receipts_fit_deep_generation_and_preserve_completion(execution_root):
    # Former staging name had 37 extra characters, reaching 262 UTF-16 units.
    sample = execution_root / "한" / ("a" * 32) / ("rc-" + "b" * 12) / "request.json"
    padding = max(0, 225 - len(str(sample).encode("utf-16-le")) // 2)
    root = execution_root / ("한" + "x" * padding)
    binding = dict(token="a" * 32, call_root=root, pid=1, process_start_ticks="1",
                   document_serial=1, model_path=str(execution_root / "model.3dm"))
    execution = Execution(binding, publish=True)
    manifest = execution.directory / "request.json"
    assert read_json(manifest)["request_id"] == execution.request_id
    execution.finish({"answer": 42})
    completion = execution.directory / "complete.json"
    original = completion.read_bytes()
    with pytest.raises(FileExistsError):
        execution.finish({"answer": 0})
    assert completion.read_bytes() == original
    assert read_json(execution.directory / "result.json") == {"answer": 42}
    assert not list(execution.directory.glob("*.new"))


def test_cancel_before_dispatch_keeps_session_usable(execution_root):
    async def scenario():
        target = OfflineRhino(execution_root / "model", "drawing", pid=2999911)
        async with broker_for(execution_root / "host", [target]) as broker:
            connection_id = (await value(broker, ATTACH, **target.attach_args))["connection_id"]
            target.begin_gate = asyncio.Event()
            canceled = asyncio.create_task(broker.call(OBSERVE, {"connection_id": connection_id}))
            await target.begin_received.wait()
            canceled.cancel()
            with pytest.raises(asyncio.CancelledError):
                await canceled

            target.begin_gate.set()
            assert (await value(broker, OBSERVE, connection_id=connection_id))["model"] == "drawing.3dm"
            assert target.worker.calls == [{}]

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_timeout_recovers_exact_result_and_fences_until_worker_returns(execution_root):
    async def scenario():
        target = OfflineRhino(execution_root / "model", "drawing", pid=2999912)
        data = execution_root / "host"
        async with broker_for(data, [target], call_timeout=FIRST_REPLY_SECONDS) as broker:
            connection_id = (await value(broker, ATTACH, **target.attach_args))["connection_id"]
            binding = target.binding
            target.worker.gate = asyncio.Event()
            initial = await value(broker, EXECUTE, connection_id=connection_id, code="result = 42")
            execution = target.worker.execution
            assert initial["request_id"] == execution.request_id and not initial["completed"]
            assert target.reservation == target.worker.caller_request_id
            assert target.reservation and target.reservation != execution.request_id
            args = {"request_id": execution.request_id, "connection_id": connection_id}
            blocked = await rejected(broker, "script_02-run_rhino", connection_id=connection_id,
                                     language="command", script="_Cancel")
            assert "script_03-get_execution" in blocked and execution.request_id in blocked
            expected = {"answer": 42}
            execution.finish(expected)

            durable = await value(broker, RECOVER, **args)
            assert durable["completed"] and durable["result"] == expected
            assert target.reservation == target.worker.caller_request_id
            await rejected(broker, OBSERVE, connection_id=connection_id)
            await rejected(broker, RECOVER, **{**args, "connection_id": "a" * 32})

            target.worker.gate.set()
            await target.worker.returned.wait()
            observed = await value(broker, RECOVER, **args)
            assert observed["completed"] and observed["result"] == expected
            assert target.reservation is None
            assert (await value(broker, OBSERVE, connection_id=connection_id))["model"] == "drawing.3dm"

        async with broker_for(data, [target]) as restarted:
            retained = await value(restarted, RECOVER, **args)
            assert retained["result"] == expected and retained["requires_reconnect"]
            diagnostic = retained["diagnostics"]
            assert diagnostic["target_identity"]["model_path"] == str(target.model)
            assert diagnostic["target_identity"]["document_serial"] == target.serial
            assert diagnostic["target_identity"]["pid"] == binding["pid"]
            assert "rhino_process_alive" in diagnostic
            await rejected(restarted, RECOVER, **{**args, "connection_id": "b" * 32})
            write_json(
                binding["ready_path"], {**binding, "document_serial": target.serial + 1},
            )
            assert "target changed" in await rejected(restarted, RECOVER, **args)

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_recovered_logs_report_read_and_capture_limits(execution_root):
    async def scenario():
        target = OfflineRhino(execution_root / "model", "drawing", pid=2999915)
        async with broker_for(execution_root / "host", [target]) as broker:
            connection_id = (await value(broker, ATTACH, **target.attach_args))["connection_id"]
            initial = await value(broker, EXECUTE, connection_id=connection_id, code="result = 42")
            execution = target.worker.execution
            execution.finish(42)

            (execution.directory / "stdout.txt").write_bytes(b"only the beginning")
            # A retained path of the wrong type fails its read on every platform.
            (execution.directory / "stderr.txt").mkdir()
            receipt_path = execution.directory / "complete.json"
            receipt = read_json(receipt_path)
            capture = {"retained_bytes": 18, "total_bytes": 25, "truncated": True}
            write_json(receipt_path, {**receipt, "stdout_capture": capture})

            args = {"request_id": initial["request_id"], "connection_id": connection_id}
            result = await value(broker, RECOVER, **args, include_stdout=True)
            assert result["result"] == 42 and result["stdout"] == "only the beginning"
            assert result["diagnostics"]["stdout_capture"] == capture
            assert result["diagnostics"]["stderr_display_error"]
            assert "stderr" not in result

            compact = await value(broker, RECOVER, **args)
            assert "stdout" not in compact
            assert not {"stdout_capture", "stderr_display_error"} & compact.get("diagnostics", {}).keys()

    asyncio.run(asyncio.wait_for(scenario(), 10))


@pytest.mark.parametrize("evidence", ["missing-manifest", "stale-operation"])
def test_timeout_with_unproven_identity_keeps_session_fenced(execution_root, evidence):
    async def scenario():
        target = OfflineRhino(execution_root / "model", "drawing", pid=2999913)
        async with broker_for(execution_root / "host", [target], call_timeout=FIRST_REPLY_SECONDS) as broker:
            connection_id = (await value(broker, ATTACH, **target.attach_args))["connection_id"]
            target.worker.gate = asyncio.Event()
            target.worker.publish_manifest = evidence != "missing-manifest"
            target.worker.stale_operation = evidence == "stale-operation"
            error = await rejected(broker, EXECUTE, connection_id=connection_id, code="result = 42")
            assert "outcome is unknown" in error
            await rejected(broker, OBSERVE, connection_id=connection_id)
            assert target.worker.calls == []

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_cancel_after_dispatch_preserves_execution_and_blocks_replay(execution_root):
    async def scenario():
        target = OfflineRhino(execution_root / "model", "drawing", pid=2999914)
        async with broker_for(execution_root / "host", [target]) as broker:
            connection_id = (await value(broker, ATTACH, **target.attach_args))["connection_id"]
            target.worker.gate = asyncio.Event()
            invocation = {"connection_id": connection_id, "code": "change_model()"}
            caller = asyncio.create_task(broker.call(EXECUTE, invocation))
            await target.worker.entered.wait()
            caller.cancel()
            with pytest.raises(asyncio.CancelledError):
                await caller

            execution = target.worker.execution
            execution.finish({"changes": 1})
            target.worker.gate.set()
            await rejected(broker, EXECUTE, **invocation)

            retained = await value(
                broker, RECOVER, connection_id=connection_id, request_id=execution.request_id,
            )
            assert retained["completed"] and retained["result"] == {"changes": 1}
            assert (await value(broker, OBSERVE, connection_id=connection_id))["model"] == "drawing.3dm"

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_unconfirmed_connection_reconciles_once_native_drains(execution_root):
    async def scenario():
        target = OfflineRhino(execution_root / "model", "drawing", pid=2999916)
        async with broker_for(execution_root / "host", [target]) as broker:
            connection_id = (await value(broker, ATTACH, **target.attach_args))["connection_id"]
            conn = broker.connections[connection_id]
            session = execution_root / "host"
            assert session.exists()
            session_dir = conn.binding["session_dir"]
            conn.state = "unconfirmed"
            conn.reason = "Previous native call timed out."

            # Undrained native.json keeps blocking read-only and mutation tools.
            write_json(f"{session_dir}/native.json", {
                "schema": "rhinobeyond-native", "storage_protocol": STORAGE_PROTOCOL,
                "token": conn.token, "phase": "running", "pending": 1, "sequence": 1,
            })
            await rejected(broker, OBSERVE, connection_id=connection_id)
            await rejected(broker, EXECUTE, connection_id=connection_id, code="result = 1")

            # Drained native.json + connected Rhino status still rejects mutation first, then reconciles on read-only.
            write_json(f"{session_dir}/native.json", {
                "schema": "rhinobeyond-native", "storage_protocol": STORAGE_PROTOCOL,
                "token": conn.token, "phase": "listening", "pending": 0, "sequence": 2,
            })
            mutation_error = await rejected(broker, EXECUTE, connection_id=connection_id, code="result = 1")
            assert "Run a read-only inspect/context tool first" in mutation_error
            assert conn.state == "unconfirmed"

            observed = await value(broker, OBSERVE, connection_id=connection_id)
            assert observed["model"] == "drawing.3dm"
            assert conn.state == "ready"
            assert target.worker.calls == [{}]

            # connect_02-session also reconciles an unconfirmed connection once drained.
            conn.state = "unconfirmed"
            conn.reason = "Previous native call timed out."
            reconnected = await value(broker, ATTACH, **target.attach_args)
            assert reconnected == {"connection_id": connection_id, "state": "ready"}
            assert await value(broker, DETACH, connection_id=connection_id) == {"released": True}

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_progress_observes_one_call_without_replay_or_waiting_for_delivery(execution_root, monkeypatch):
    import beyond_host

    monkeypatch.setattr(beyond_host, "WAIT_INTERVAL", 0.01)

    async def scenario():
        target = OfflineRhino(execution_root / "model", "drawing", pid=2999941)
        async with broker_for(execution_root / "host", [target]) as broker:
            connection_id = (await value(broker, ATTACH, **target.attach_args))["connection_id"]
            target.begin_gate = asyncio.Event()
            target.worker.gate = asyncio.Event()
            messages = asyncio.Queue()

            async def notify(elapsed, message):
                messages.put_nowait((elapsed, message))
                if "동일함" in message:
                    await asyncio.Event().wait()

            call = asyncio.create_task(broker.call(EXECUTE, {"connection_id": connection_id}, notify=notify))
            await target.begin_received.wait()
            elapsed, message = await messages.get()
            assert "실행 준비" in message
            target.begin_gate.set()
            await target.worker.entered.wait()
            while True:
                current, message = await messages.get()
                assert current > elapsed
                elapsed = current
                if "RhinoCode" in message and "동일함" in message:
                    break
            assert "정지 여부 미확인" in message
            execution = target.worker.execution
            execution.finish({"answer": 42})
            target.worker.gate.set()
            result = await asyncio.wait_for(call, 1)
            assert result.structured_content["request_id"] == execution.request_id
            assert not result.is_error

    asyncio.run(asyncio.wait_for(scenario(), 10))
