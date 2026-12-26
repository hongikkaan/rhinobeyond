import asyncio
import json
import os
import sys
from types import SimpleNamespace
from uuid import UUID, uuid4

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
import mcp_types as types
import pytest

import antigravity_host
import beyond_host
import codex_host
import dot_host
import host_runtime
import offline_rhino
from beyond_host import SessionAdapter
from offline_rhino import (
    ATTACH, CATALOG, CLOSE, DETACH, LIST, OBSERVE, RECOVER, START, OfflineRhino, broker_for, rejected, value,
)
from session_start import RhinoStart
from tools import verify_integration_connection


def test_policy_read_failure_has_structured_error(monkeypatch, tmp_path):
    def unavailable(**_):
        raise FileNotFoundError("Policy source is unavailable.")

    monkeypatch.setattr(beyond_host, "policy_result", unavailable)
    adapter = SessionAdapter(CATALOG, data=tmp_path)
    result = asyncio.run(adapter.call("context_01-get_policy", {"policy": "metadata"}))
    assert result.is_error and result.content == []
    assert result.structured_content == {"status": "error", "error_code": "tool_call_failed",
                                         "message": "Policy source is unavailable."}


def test_same_window_document_switch_requires_fresh_connection(tmp_path):
    async def scenario():
        window = OfflineRhino(tmp_path / "modeling", "first", pid=2999948)
        async with broker_for(tmp_path / "host", [window]) as broker:
            original = window.attach_args
            old = (await value(broker, ATTACH, **original))["connection_id"]
            assert (await value(broker, DETACH, connection_id=old))["released"]
            assert not window.closed

            # Simulate the user's Worksession activation in that same process.
            window.serial += 1
            window.model = window.model.with_name("second.3dm")
            window.model.write_bytes(b"second fixture")
            target, = (await value(broker, LIST))["targets"]
            assert target == {"state": "available", **window.attach_args}
            assert target["host_id"] == original["host_id"]
            await rejected(broker, ATTACH, **original)
            new = (await value(broker, ATTACH, **window.attach_args))["connection_id"]
            assert new != old
            await rejected(broker, OBSERVE, connection_id=old)
            assert (await value(broker, OBSERVE, connection_id=new))["model"] == "second.3dm"
            assert window.binding["document_serial"] == window.serial
            assert not window.closed

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_attachments_route_and_release_by_document(tmp_path):
    async def scenario():
        first = OfflineRhino(tmp_path / "a", "a", pid=2999901)
        second = OfflineRhino(tmp_path / "b", "b", pid=2999902)
        data = tmp_path / "host"
        async with broker_for(data, [first, second]) as broker, broker_for(data, [first, second]) as other:
            assert await value(broker, LIST) == {"targets": [
                {"state": "available", **first.attach_args},
                {"state": "available", **second.attach_args},
            ]}
            connection = await value(broker, ATTACH, **first.attach_args)
            a = connection["connection_id"]
            assert connection == {"connection_id": a, "state": "ready"}
            assert (await value(broker, ATTACH, **first.attach_args))["connection_id"] == a
            assert "owned by another" in await rejected(other, ATTACH, **first.attach_args)
            b = (await value(broker, ATTACH, **second.attach_args))["connection_id"]
            assert b != a
            assert (await value(broker, OBSERVE, connection_id=a))["model"] == "a.3dm"
            assert (await value(broker, OBSERVE, connection_id=b))["model"] == "b.3dm"
            assert "different model" in await rejected(
                broker, ATTACH, host_id="a", model_path=str(second.model),
            )
            broker.connections[a].state = "unconfirmed"
            broker.connections[a].reason = "Inspect the retained execution."
            retained = await value(broker, ATTACH, **first.attach_args)
            assert retained == {"connection_id": a, "state": "unconfirmed", "reason": "Inspect the retained execution."}
            assert (await value(broker, LIST))["targets"][0] == {**retained, **first.attach_args}
            await rejected(broker, OBSERVE, connection_id=a)

            assert await value(broker, DETACH, connection_id=a) == {"released": True}
            assert not first.closed and first.binding is None
            await rejected(broker, OBSERVE, connection_id=a)
            assert (await value(broker, OBSERVE, connection_id=b))["model"] == "b.3dm"
            fresh = await value(other, ATTACH, **first.attach_args)
            assert fresh["connection_id"] != a

    asyncio.run(asyncio.wait_for(scenario(), 10))



def test_start_retry_attaches_only_to_launched_process(tmp_path):
    async def scenario():
        target = OfflineRhino(tmp_path / "model", "target", pid=2999903)
        settings = tmp_path / "settings.json"
        settings.write_text(json.dumps({"rhino_exe": str(target.model)}), encoding="utf-8")
        launched = []
        stale = {**target.advertisement, "host_id": "stale", "process_start_ticks": "2"}
        advertisements = [stale]

        def launch(arguments, *, startup_script=None, **_):
            launched.append((arguments[-1], startup_script))
            return SimpleNamespace(pid=target.advertisement["pid"], poll=lambda: None)

        def starter(model_path, data):
            return RhinoStart(
                model_path, data, settings_path=settings, process_factory=launch,
                host_reader=lambda _: advertisements,
                identity_reader=lambda pid: {"pid": pid, "process_start_ticks": "1"},
                timeout=0,
            )

        async with broker_for(tmp_path / "host", [target], starter_factory=starter) as broker:
            arguments = {"model_path": str(target.model), "request_id": "start-model"}
            pending = await rejected(broker, START, **arguments)
            assert "startup not confirmed" in pending and "request_id=start-model" in pending
            assert all("connection_id" not in row for row in (await value(broker, LIST))["targets"])
            advertisements.append(target.advertisement)
            connected = await value(broker, START, **arguments)
            assert set(connected) == {"connection_id", "state"} and connected["state"] == "ready"
            assert await value(broker, START, **arguments) == connected
            assert launched == [(str(target.model), None)]
            assert target.model.read_bytes() == b"saved model"

    asyncio.run(asyncio.wait_for(scenario(), 10))



def test_close_requires_writable_document_and_never_replays_exit(tmp_path):
    async def scenario():
        target = OfflineRhino(tmp_path / "model", "drawing", pid=2999904)
        target.read_only = True
        data = tmp_path / "host"
        async with broker_for(data, [target]) as broker:
            broker.session_closer.exit_factory = target.exit_boundary
            broker.session_closer.wait_seconds = 0
            connected = await value(broker, ATTACH, **target.attach_args)
            connection_id = connected["connection_id"]

            denied = await value(broker, CLOSE, connection_id=connection_id, request_id="read-only")
            assert denied["status"] == "rejected" and set(denied) == {"status", "reason"}
            assert target.model.read_bytes() == b"saved model"
            assert target.exit_count == 0

            target.read_only = False
            args = {"connection_id": connection_id, "request_id": "close-model"}
            pending = await value(broker, CLOSE, **args)
            assert pending["status"] == "unconfirmed" and set(pending) == {"status", "reason"}
            await rejected(broker, DETACH, connection_id=connection_id)
            await rejected(broker, OBSERVE, connection_id=connection_id)
            target.closed = True
            complete = await value(broker, CLOSE, **args)
            assert complete == {"status": "completed"}

        async with broker_for(data, [target]) as restarted:
            assert await value(restarted, CLOSE, **args) == complete
            await rejected(restarted, CLOSE, **{**args, "connection_id": "b" * 32})
        assert target.worker.save_count == target.exit_count == 1

    asyncio.run(asyncio.wait_for(scenario(), 10))



def test_display_mode_menu_keeps_fields_available(monkeypatch, tmp_path):
    current_view = "capture_03-current_view"
    inspection = "capture_02-inspection"
    catalog = {"tools": [*CATALOG["tools"], *(
        {"name": name, "inputSchema": {"type": "object", "properties": {
            "views": {"items": {}}} if name == inspection else {}}}
        for name in (current_view, inspection)
    )]}
    initial_guid, later_guid = uuid4().hex, str(uuid4())
    hosts = []
    monkeypatch.setattr(beyond_host, "read_hosts", lambda _: hosts)
    adapter = SessionAdapter(catalog, data=tmp_path)
    fields = {tool.name: tool.input_schema["properties"] for tool in adapter.tools}
    assert fields[current_view]["display_mode"]["type"] == "string"
    assert fields[inspection]["views"]["items"]["properties"]["display_mode"]["type"] == "string"

    async def check_new_mode():
        async def accept(name, args):
            assert name == current_view and args["display_mode"] == later_guid
            return SimpleNamespace(is_error=False)

        adapter.broker = SimpleNamespace(call=accept)
        assert not (await adapter.call(current_view, {
            "connection_id": uuid4().hex, "display_mode": later_guid,
        })).is_error

    hosts.append({"display_mode_ids": [initial_guid]})
    next_adapter = SessionAdapter(catalog, data=tmp_path)
    next_fields = next(tool.input_schema["properties"] for tool in next_adapter.tools
                       if tool.name == current_view)
    assert next_fields["display_mode"]["examples"] == [str(UUID(initial_guid))]
    assert "enum" not in next_fields["display_mode"]
    asyncio.run(check_new_mode())


def test_invalid_local_input_never_opens_broker(monkeypatch, tmp_path):
    monkeypatch.setattr(beyond_host, "read_hosts", lambda _: [])
    adapter = SessionAdapter(CATALOG, data=tmp_path)
    disallowed = asyncio.run(rejected(adapter, LIST, host_id="unexpected"))
    assert "host_id" in disallowed and adapter.broker is None
    private_flag = asyncio.run(rejected(adapter, RECOVER, connection_id="a" * 32, _initial_result=True))
    assert "_initial_result" in private_flag and adapter.broker is None


def test_material_inputs_validate_before_dispatch(monkeypatch, tmp_path):
    name = "model_01-assign_material"
    catalog = {"tools": [*CATALOG["tools"], {"name": name, "inputSchema": {"type": "object"}}]}
    monkeypatch.setattr(offline_rhino, "CATALOG", catalog)
    monkeypatch.setattr(beyond_host, "read_hosts", lambda _: [])

    async def scenario():
        target = OfflineRhino(tmp_path / "model", "structure", pid=2999952)
        data = tmp_path / "host"
        async with broker_for(data, [target]) as broker:
            adapter = SessionAdapter(catalog, data=data, broker_factory=lambda *_args, **_kwargs: broker)
            connection = await value(adapter, ATTACH, **target.attach_args)
            arguments = {
                "connection_id": connection["connection_id"], "guids": [str(UUID(int=1))],
                "material_id": "wood-oak", "floor": ["2F", "3F"],
            }
            for fields in ({"structural_role": ""}, {"structural_role": "joist"},
                           {"structural_role": "bespoke-member"}, {"structural_role": "column", "floor": ["2F", 3]}):
                reply = await adapter.call(name, arguments | fields)
                assert not target.begin_received.is_set()
                assert reply.is_error
                assert reply.content == [] and reply.structured_content["error_code"] == "invalid_arguments"

            async def echo(tool, forwarded):
                assert tool == name
                return forwarded

            adapter.broker = SimpleNamespace(call=echo)
            for valid in (
                arguments,
                arguments | {"structural_role": "column"},
                {"connection_id": connection["connection_id"], "guids": [str(UUID(int=1))], "material_id": "wood-oak"},
            ):
                assert await adapter.call(name, valid) == valid

    asyncio.run(asyncio.wait_for(scenario(), 10))



def test_integration_probe_uses_exact_advertisement(monkeypatch, tmp_path):
    async def scenario():
        prior = OfflineRhino(tmp_path / "prior", "prior", pid=2999905)
        target = OfflineRhino(tmp_path / "model", "drawing", pid=2999906)
        # A listing can include other Rhino windows; only the exact start identity qualifies.
        monkeypatch.setattr(verify_integration_connection, "read_hosts", lambda _: [
            {**prior.advertisement, "pid": 2999906, "process_start_ticks": "0"},
            target.advertisement,
        ])
        async with broker_for(tmp_path / "host", [prior, target]) as broker:
            client = SimpleNamespace(call_tool=broker.call)
            with pytest.raises(RuntimeError, match="connection_id"):
                await verify_integration_connection.call(client, OBSERVE, {})
            result = await verify_integration_connection.verify_connection(
                client, target.advertisement["pid"], target.advertisement["process_start_ticks"], target.model,
            )
            assert result["host_id"] == target.advertisement["host_id"] and result["released"]
            assert target.worker is not None and target.binding is None and prior.worker is None

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_format_tool_result_switches_between_structured_only_and_include_text():
    payload = {"targets": [], "note": "한글"}
    encoded = json.dumps(payload, ensure_ascii=False)
    image = types.ImageContent(type="image", data="AA==", mimeType="image/png")
    duplicate = types.TextContent(type="text", text=encoded)
    plain = types.TextContent(type="text", text="plain note")
    structured_only_result = types.CallToolResult(content=[image], structured_content=payload)
    duplicated_result = types.CallToolResult(content=[duplicate, image], structured_content=payload)
    plain_only_result = types.CallToolResult(content=[plain])

    codex_view = beyond_host.format_tool_result(
        duplicated_result, response_mode=beyond_host.RESPONSE_STRUCTURED_ONLY,
    )
    assert codex_view.content == [image]
    assert codex_view.structured_content == payload

    for sample in (structured_only_result, duplicated_result):
        ag_view = beyond_host.format_tool_result(
            sample, response_mode=beyond_host.RESPONSE_INCLUDE_TEXT,
        )
        assert ag_view.structured_content == payload
        assert len(ag_view.content) == 2
        assert ag_view.content[0].type == "text"
        assert json.loads(ag_view.content[0].text) == payload
        assert ag_view.content[1] == image

    unstructured = beyond_host.format_tool_result(
        plain_only_result, response_mode=beyond_host.RESPONSE_INCLUDE_TEXT,
    )
    assert unstructured == plain_only_result

    with pytest.raises(ValueError, match="Unsupported response_mode"):
        beyond_host.format_tool_result(structured_only_result, response_mode="invalid")


def test_host_wrappers_expose_expected_response_modes_over_stdio(tmp_path):
    assert codex_host.RESPONSE_MODE == beyond_host.RESPONSE_STRUCTURED_ONLY
    assert dot_host.RESPONSE_MODE == beyond_host.RESPONSE_STRUCTURED_ONLY
    assert antigravity_host.RESPONSE_MODE == beyond_host.RESPONSE_INCLUDE_TEXT

    async def inspect_wrapper(wrapper_path, *, include_text):
        env = dict(os.environ, RHINOBEYOND_BEYOND_DATA=str(tmp_path / wrapper_path.stem))
        # Isolate the advertisement directory without editing the checkout.
        runner = (
            "from pathlib import Path; import os, sys; "
            f"sys.path.insert(0, {str(host_runtime.ROOT)!r}); "
            "import beyond_host; "
            "beyond_host.DATA = Path(os.environ['RHINOBEYOND_BEYOND_DATA']); "
            "beyond_host.DATA.mkdir(parents=True, exist_ok=True); "
            f"import {wrapper_path.stem} as host; "
            "host.main(data=beyond_host.DATA)"
        )
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", "-X", "utf8", "-u", "-c", runner],
            env=env,
            cwd=str(host_runtime.CHECKOUT),
        )
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer, read_timeout_seconds=30.0) as client:
                await client.initialize()
                listed = await client.call_tool("connect_01-list_up", {})
                assert not listed.is_error
                assert listed.structured_content == {"targets": []}
                if include_text:
                    assert len(listed.content) == 1
                    assert listed.content[0].type == "text"
                    assert json.loads(listed.content[0].text) == {"targets": []}
                else:
                    assert listed.content == []

                basic = await client.call_tool("context_01-get_policy", {"policy": "basic"})
                assert not basic.is_error
                assert basic.structured_content["selected_policy"] == "basic"
                if include_text:
                    assert len(basic.content) == 1
                    assert basic.content[0].type == "text"
                    assert json.loads(basic.content[0].text) == basic.structured_content
                else:
                    assert basic.content == []

                about = await client.call_tool("context_01-get_policy", {"policy": "about-rhino"})
                assert not about.is_error
                assert about.structured_content["selected_policy"] == "about-rhino"
                if include_text:
                    assert len(about.content) == 1
                    assert about.content[0].type == "text"
                    assert json.loads(about.content[0].text) == about.structured_content
                else:
                    assert about.content == []

    async def scenario():
        for wrapper, include_text in (
            (host_runtime.ROOT / "codex_host.py", False),
            (host_runtime.ROOT / "dot_host.py", False),
            (host_runtime.ROOT / "antigravity_host.py", True),
        ):
            await inspect_wrapper(wrapper, include_text=include_text)

    asyncio.run(asyncio.wait_for(scenario(), 60))


def test_in_use_metadata_idle_takeover_and_busy_refusal(tmp_path):
    async def scenario():
        target = OfflineRhino(tmp_path / "model", "shared", pid=2999981)
        data = tmp_path / "host"
        async with broker_for(data, [target]) as owner, broker_for(data, [target]) as newcomer:
            conn_a = await value(owner, ATTACH, **target.attach_args)
            a_id = conn_a["connection_id"]
            listed = await value(newcomer, LIST)
            row = listed["targets"][0]
            assert row["state"] == "in_use"
            assert row["model_path"] == str(target.model)
            assert row["owner_pid"] == os.getpid()
            assert row["owner_busy"] is False
            assert row["takeover_eligible"] is True

            # Busy connection must refuse takeover.
            key = beyond_host._host_lock_key(target.advertisement)
            owner._write_conn_meta(owner.connections[a_id], busy=True)
            busy_err = await rejected(newcomer, ATTACH, **target.attach_args, takeover=True)
            assert "busy" in busy_err.lower()

            # Idle connection cleanly yields on takeover=True.
            owner._write_conn_meta(owner.connections[a_id], busy=False)
            conn_b = await value(newcomer, ATTACH, **target.attach_args, takeover=True)
            assert conn_b["state"] == "ready" and conn_b["connection_id"] != a_id
            assert a_id not in owner.connections

    asyncio.run(asyncio.wait_for(scenario(), 10))


def test_detached_process_uses_wmi_fallback_when_job_breakaway_denied(monkeypatch, tmp_path):
    import detached_process

    monkeypatch.setattr(detached_process.kernel, "CreateProcessW", lambda *_: 0)
    monkeypatch.setattr(detached_process.ctypes, "get_last_error", lambda: 5)
    monkeypatch.setenv("RHINOBEYOND_SESSION_TOKEN", "parent-only")

    def fake_run(*args, env, **kwargs):
        assert "RHINOBEYOND_SESSION_TOKEN" not in env
        assert env["RB_WMI_CWD"] == str(tmp_path)
        return SimpleNamespace(returncode=0, stdout="43210\n", stderr="")

    monkeypatch.setattr(detached_process.subprocess, "run", fake_run)
    monkeypatch.setattr(detached_process.kernel, "OpenProcess", lambda *_args: 999)
    monkeypatch.setattr(detached_process, "in_job", lambda _handle: False)
    closed = []
    monkeypatch.setattr(detached_process.kernel, "CloseHandle", lambda h: closed.append(h) or True)

    proc = detached_process.launch_detached(["C:/Rhino.exe", "model.3dm"], cwd=str(tmp_path), env={})
    assert proc.pid == 43210
    proc.close()
    assert closed == [999]


@pytest.mark.parametrize("output", ["", "43210"])
def test_uncertain_wmi_launch_never_starts_a_second_instance(monkeypatch, tmp_path, output):
    import detached_process

    monkeypatch.setattr(detached_process.subprocess, "run", lambda *_, **__: SimpleNamespace(
        returncode=0, stdout=output, stderr="",
    ))
    monkeypatch.setattr(detached_process.kernel, "OpenProcess", lambda *_: 0)
    monkeypatch.setattr(detached_process.kernel, "CreateProcessW", lambda *_: pytest.fail("second launch"))
    with pytest.raises(RuntimeError, match="unexpected output|OpenProcess failed"):
        detached_process.launch_detached(["C:/Rhino.exe"], cwd=str(tmp_path), env={})


def test_confirmed_wmi_refusal_allows_breakaway_attempt(monkeypatch, tmp_path):
    import detached_process

    monkeypatch.setattr(detached_process.subprocess, "run", lambda *_, **__: SimpleNamespace(
        returncode=1, stdout="declined:2", stderr="",
    ))
    monkeypatch.setattr(detached_process.kernel, "CreateProcessW", lambda *_: 0)
    with pytest.raises(RuntimeError, match="failed both"):
        detached_process.launch_detached(["C:/Rhino.exe"], cwd=str(tmp_path), env={})
