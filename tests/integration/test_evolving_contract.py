"""Check the changed contracts through both real stdio entrypoints."""
import asyncio
import json
from uuid import UUID

import pytest
from jsonschema import Draft202012Validator

from bound_server_fixture import ASSET_INSTANCE, LAYOUT, METADATA_IDS, NAMED_VIEW


def _catalogue(project, variable, library):
    root = project / variable
    root.mkdir(exist_ok=True)
    (root / "marker.svg").write_text("<svg/>", encoding="utf-8")
    (root / "manifest.json").write_text(json.dumps({"library_id": library, "assets": [
        {"asset_id": "marker", "name": "Marker", "file": "marker.svg",
         "dimensions_mm": {"width": 20, "depth": 1, "height": 30}},
    ]}), encoding="utf-8")


async def _place(call, native_log):
    details = await call("asset_01-get", name="Marker")
    guide = details["next_step_guide"]
    assert all(value in guide for value in ('asset_02-place tool', 'space="ModelSpace"', 'space="PageSpace"', 'layout_id', 'MainViewport'))
    for name, guid_key, ok in (("asset_02-place", "rhino_guid", "executed"),
                               ("diagram_03-place", "object_guid", "success")):
        selection = {"asset_id": details["asset"]["asset_id"]}
        for wrong in ({}, {"space": "PageSpace"}, {"space": "ModelSpace", "layout_id": LAYOUT["id"]},
                      {"space": "ModelSpace", "layout_id": None}):
            rejected = await call(name, **selection, **wrong)
            assert rejected["error_code"] == "invalid_arguments"

        for layout in (NAMED_VIEW["id"], "not-a-guid"):
            rejected = await call(name, **selection, space="PageSpace", layout_id=layout)
            assert rejected["error_code"] == "invalid_placement_destination"
            assert rejected["mutation_state"] == "not_started" and not rejected["mutation_applied"]
            assert not rejected.get(guid_key)

        page = await call(name, **selection, space="PageSpace", layout_id=LAYOUT["id"], x=12, y=15, z=2)
        model = await call(name, **selection, space="ModelSpace")
        assert page["status"] == model["status"] == ok
        assert UUID(page[guid_key]) != UUID(model[guid_key])
        assert page["space"] == "PageSpace" and page["layout_id"] == LAYOUT["id"]
        assert model["space"] == "ModelSpace" and "layout_id" not in model
        if name == "diagram_03-place":
            assert page["definition_created"] is True and model["definition_created"] is False
            destination = {**selection, "space": "PageSpace", "layout_id": LAYOUT["id"]}
            for x, code in ((-1, "asset_placement_unconfirmed"), (-2, "fixture_native_reason")):
                pending = await call(name, **destination, x=x)
                assert pending["status"] == "error" and pending["object_guid"] == ASSET_INSTANCE
                assert pending["error_code"] == code
                assert pending["mutation_state"] == "unknown" and pending["mutation_applied"] is None
                assert pending["requires_reconciliation"] and "Inspect Rhino before retrying." in pending["message"]
                assert {"space", "layout_id", "next_step_guide"}.isdisjoint(pending)
        else:
            pending = await call(name, **selection, space="PageSpace", layout_id=LAYOUT["id"], x=-1)
            guid = pending[guid_key]
            assert UUID(guid) and pending["error_code"] == "asset_placement_unconfirmed"
            assert pending["requires_reconciliation"] and "space" not in pending and "layout_id" not in pending
            guide = pending["next_step_guide"]
            assert all(value in guide for value in (guid, "ModelSpace", "Layouts", "before retrying"))
            assert "inspect_02-get_objects" not in guide

    attempts = [json.loads(line) for line in native_log.read_text(encoding="utf-8").splitlines()]
    # A well-formed but unknown Layout needs native validation; malformed inputs do not.
    assert [(row["position"][0], row.get("layout_id")) for row in attempts] == [
        (0, NAMED_VIEW["id"]), (12, LAYOUT["id"]), (0, None), (-1, LAYOUT["id"]), (-2, LAYOUT["id"]),
    ]


async def _plan(call):
    result = await call("plan_02-create", request={"target": "plan", "title": "Entrance", "goal": "Review the entrance"})
    assert "plan" in result, result
    plan = {"plan_id": result["plan"]["plan_id"]}
    first_loop = await call("plan_03-execute_looping", **plan)
    current = {**plan, "loop_no": first_loop["loop_no"]}
    steps = [{**current, "step_id": item["step_id"]} for item in first_loop["steps"][:3]]
    selected = await call("plan_10-set_working", **steps[0])
    assert "previous_step" not in selected

    blocked = await call("plan_10-set_working", **steps[1])
    assert blocked["error_code"] == "step_predecessor_incomplete"
    observed = await call("context_04-get_project_info", option=["current_plan_loop_step"], include_ids=True)
    assert observed["current_plan_loop_step"]["step"]["id"] == steps[0]["step_id"]
    before = await call("plan_05-get", request={"target": "step", **steps[1]})
    assert before["revision"] == selected["revision"] and before["status"] == "pending"

    notes = {"takeaways": "  볼트 M16\n ", "design_rationale": "Existing wall.\n\tKeep."}
    completed = await call("plan_12-update", request={"target": "step", **steps[0], "status": "completed", **notes})
    assert completed["status"] == "updated"
    stale = await call("plan_12-update", request={"target": "step", **steps[1], "status": "running",
                                                  "expected_revision": before["revision"]})
    assert stale["status"] == "error"
    selected = await call("plan_10-set_working", **steps[1])
    assert selected["previous_step"] == notes
    running = await call("plan_12-update", request={"target": "step", **steps[1], "status": "running"})
    assert running["status"] == "updated"
    still_blocked = await call("plan_10-set_working", **steps[2])
    assert steps[1]["step_id"] in still_blocked["message"]

    next_loop = await call("plan_03-execute_looping", **plan)
    old = await call("plan_05-get", request={"target": "step", **steps[0], "include_details": True})
    assert old["read_only"] and all(old["step"][key] == value for key, value in notes.items())
    blocked = await call("plan_10-set_working", **{**steps[1], "loop_no": next_loop["loop_no"]})
    assert blocked["error_code"] == "step_predecessor_incomplete"


@pytest.mark.parametrize("route", ["terminal", "beyond_asset_fixture"])
def test_evolving_contract_roundtrip(tmp_path, route, bound_stdio):
    project = tmp_path if route == "terminal" else tmp_path / "worker"
    project.mkdir(exist_ok=True)
    _catalogue(project, "RHINO_MCP_DRAWING_ASSET_DIR", "drawing_assets")
    _catalogue(project, "RHINO_MCP_DIAGRAM_ASSET_DIR", "diagram_assets")

    async def check():
        async with bound_stdio() as (client, connection):
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}

            async def call(name, /, **args):
                response = await client.call_tool(name, {**args, **connection})
                wire = response.structured_content
                assert wire is not None, response.content
                schema = tools[name].output_schema
                assert schema is not None
                Draft202012Validator(schema).validate(wire)
                content = response.content[0]
                assert content.type == "text"
                body = json.loads(content.text)
                assert wire == body or json.loads(wire["result"]) == body
                if body.get("status") != "error":
                    assert not response.is_error, body
                return body

            await _place(call, project / "fixture-diagram-calls.jsonl")
            await _plan(call)
            for state, guids in zip(("missing", "blank", "populated"),
                                    (METADATA_IDS[:1], METADATA_IDS[1:3], METADATA_IDS[3:]), strict=True):
                body = await call("inspect_02-get_objects", scope="document", include_ids=True,
                                  filters={"user_text": [{"key": "construction_detail", "value_state": state}]})
                assert body["objects"] == [{"id": guid} for guid in guids]

    asyncio.run(check())
