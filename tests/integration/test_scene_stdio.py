"""Pass Scene and Holon results directly to the next stdio call."""
import asyncio
import json
import os
from uuid import UUID

from jsonschema import Draft202012Validator
import pytest

from render_tool_declarations import ROOT, open_stdio, stdio_parameters


@pytest.mark.parametrize("route", ["terminal", "beyond"])
def test_scene_and_holon_contract(tmp_path, route):
    async def run():
        parameters = stdio_parameters(route, tmp_path)
        if route == "beyond":
            parameters.args[-2:] = [str(ROOT / "tests/integration/bound_server_fixture.py"), "--beyond"]
            parameters.env["PYTHONPATH"] += os.pathsep + str(ROOT / "src/runtime/beyond/tests")
        async with open_stdio(parameters) as (client, _):
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            routing = {}
            if route == "beyond":
                result = await client.call_tool("connect_02-session", {
                    "host_id": "disposable", "model_path": str(tmp_path / "model" / "disposable.3dm"),
                })
                assert not result.is_error, result.content
                routing = {"connection_id": result.structured_content["connection_id"]}

            async def call(tool, *, error=False, **arguments):
                reply = await client.call_tool(tool, {**routing, **arguments})
                assert reply.is_error == error, reply.content
                result = reply.structured_content
                schema = tools[tool].output_schema
                Draft202012Validator(schema).validate(result)
                assert result["result"] == reply.content[0].text
                payload = json.loads(result["result"])
                Draft202012Validator(schema["properties"]["result"]["contentSchema"]).validate(payload)
                return payload

            description = r"Z:\records\gallery"
            meaning = r"Z:\records\access"
            scene = (await call("scene_02-create", name="Gallery", description=description))["scene"]
            scene_id = scene["scene_id"]
            edited = await call("scene_12-update", scene_id=scene_id, name="Entry gallery")
            assert edited["scene"]["revision"] > scene["revision"]
            rows = (await call("scene_07-list"))["scenes"]
            assert [(row["name"], row["description"]) for row in rows] == [("Entry gallery", description)]

            upsert, change = "scene_13-upsert_holon", "scene_14-change_holon_membership"
            object_ids = [str(UUID(int=1))]
            rejected = await call(upsert, error=True, name="Bridge", object_ids=object_ids, scene_ids=[scene_id])
            assert rejected["error_code"] == "invalid_arguments"
            holon_id = (await call(upsert, name="Bridge", object_ids=object_ids, meaning=meaning))["holon"]["holon_id"]
            added = await call(change, scene_id=scene_id, holon_id=holon_id, operation="add")
            assert added["changed"] is True
            guide = added["next_step_guide"]
            assert guide["arguments"] == {**routing, "scene_id": scene_id}
            detail = (await call(guide["tool"], **guide["arguments"]))["scene"]
            assert detail["description"] == description
            assert detail["direct_holons"] == [{"holon_id": holon_id, "name": "Bridge", "meaning": meaning}]
            other = (await call("scene_02-create", name="Stair landing"))["scene"]["scene_id"]
            await call(change, scene_id=other, holon_id=holon_id, operation="add")
            focus = await call("scene_03-focus_holons", holon_ids=[holon_id])
            assert focus["failed_stage"] == "zoom_selected" and focus["requires_reconciliation"]
            assert focus["mutation_applied"] is None and focus["focus_observation"]["target_count"] == 1
            assert focus["view_change"] == {"selection_changed": True, "isolated": True, "zoom_selected": None}
            removed = await call(change, scene_id=scene_id, operation="remove",
                                 holon_id=detail["direct_holons"][0]["holon_id"])
            assert removed["changed"] is True
            assert (await call("scene_04-get", scene_id=scene_id))["scene"]["direct_holons"] == []
            assert (await call("scene_04-get", scene_id=other))["scene"]["direct_holons"] == detail["direct_holons"]
            await call(change, scene_id=other, holon_id=holon_id, operation="remove")
            assert (await call("scene_05-get_holon", holon_id=holon_id))["holon"]["meaning"] == meaning

    asyncio.run(run())
