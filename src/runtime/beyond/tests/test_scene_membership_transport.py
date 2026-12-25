"""Beyond returns callable Scene and Holon guides through its routed boundary."""
import asyncio

import pytest

import offline_rhino
from execution_invocation import json_result
from offline_rhino import ATTACH, OfflineRhino, broker_for, value


TOOL = "scene_14-change_holon_membership"


@pytest.mark.parametrize("outcome", ["success", "conflict", "lost"])
def test_membership_guide_uses_only_a_ready_connection(tmp_path, monkeypatch, outcome):
    tools = [{"name": name, "inputSchema": {"type": "object"}} for name in (TOOL, "scene_11-sync_holon")]
    monkeypatch.setattr(offline_rhino, "CATALOG", {
        "tools": [*offline_rhino.CATALOG["tools"], *tools],
    })

    async def scenario():
        target = OfflineRhino(tmp_path / "model", "atrium", pid=2999951)
        async with broker_for(tmp_path / "host", [target]) as broker:
            connection = (await value(broker, ATTACH, **target.attach_args))["connection_id"]
            request = {"scene_id": "scene_entry", "holon_id": "component_canopy", "operation": "add"}
            if outcome == "success":
                guide = {"tool": "scene_04-get", "arguments": {"scene_id": request["scene_id"]}, "reason": "Verify."}
            else:
                guide = {"tool": "scene_11-sync_holon", "arguments": {"holon_id": request["holon_id"]},
                         "reason": "Reconcile."}
            attempts = []

            async def worker_call(name, arguments):
                attempts.append((name, arguments))
                if outcome == "lost":
                    raise RuntimeError("Lost the worker reply.")
                result = json_result({"status": "executed" if outcome == "success" else "error",
                                      "next_step_guide": guide})
                result.is_error = outcome == "conflict"
                return result

            monkeypatch.setattr(target.worker, "call", worker_call)
            result = await broker.call(TOOL, {**request, "connection_id": connection})
            assert result.content == []
            body = result.structured_content
            assert result.is_error == (outcome != "success")
            assert body["next_step_guide"]["tool"] == guide["tool"]
            if outcome == "lost":
                assert body["next_step_guide"]["arguments"] == guide["arguments"]
                assert body["requires_reconciliation"] and body["mutation_applied"] is None
                assert body["requires_reconnect"]
                assert "Lost the worker reply." in body["message"]
                blocked = await broker.call(guide["tool"], {**guide["arguments"], "connection_id": connection})
                assert blocked.is_error and "Connection is unconfirmed" in blocked.structured_content["message"]
            else:
                assert body["next_step_guide"]["arguments"] == {**guide["arguments"], "connection_id": connection}
            assert attempts == [(TOOL, request)]

    asyncio.run(scenario())
