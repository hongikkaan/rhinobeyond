"""Check the changed contracts through both real stdio entrypoints."""
import asyncio
import json
from uuid import UUID

import pytest
from jsonschema import Draft202012Validator

from bound_server_fixture import ASSET_INSTANCE, DISPLAY_MODE_ID, LAYOUT, METADATA_IDS, NAMED_VIEW
from render_tool_declarations import ROOT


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
                               ("diagram_03-place", "object_guid", "executed")):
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
    goal = "Review the entrance"
    file_name = "disposable.3dm"
    await call("context_05-upsert_project_file", file_name=file_name)
    result = await call("plan_02-create", request={
        "target": "plan", "title": "Entrance", "goal": goal, "file_name": [file_name], "scope": "spatial_development",
    })
    assert "plan" in result, result
    plan = {"plan_id": result["plan"]["plan_id"]}
    first_loop = await call("plan_03-execute_looping", **plan)
    current = {**plan, "loop_no": first_loop["loop_no"]}
    steps = [{**current, "step_id": item["step_id"]} for item in first_loop["steps"][:3]]
    assert first_loop["current_step"]["step_id"] == steps[0]["step_id"]
    blocked = await call("plan_12-update", request={"target": "step", **steps[1], "status": "running"})
    assert blocked["error_code"] == "step_predecessor_incomplete"
    observed = await call("context_04-get_project_info", option=["current_plan_loop_step"], include_ids=True)
    assert observed["current_plan_loop_step"]["step"]["id"] == steps[0]["step_id"]
    before = await call("plan_05-get", request={"target": "step", **steps[1]})
    assert before["revision"] == first_loop["revision"] and before["status"] == "pending"

    notes = {"takeaways": "  볼트 M16\n ", "design_rationale": "Existing wall.\n\tKeep."}
    await call("plan_12-update", request={"target": "step", **steps[0], **notes})
    advanced = await call("plan_11-next_step")
    assert notes.items() <= advanced["completed_step"].items()
    assert advanced["current_step"]["step_id"] == steps[1]["step_id"]
    stale = await call("plan_12-update", request={"target": "step", **steps[1], "status": "running",
                                                  "expected_revision": before["revision"]})
    assert stale["status"] == "error"
    still_blocked = await call("plan_12-update", request={"target": "step", **steps[2], "status": "running"})
    assert steps[1]["step_id"] in still_blocked["message"]

    feedback = "Correct the entrance labels"
    for _ in first_loop["steps"][1:]:
        advanced = await call("plan_11-next_step")
    assert advanced["loop_finished"]
    next_loop = await call("plan_03-execute_looping", **plan, feedback=feedback)
    assert next_loop["goal"] == goal and next_loop["feedback"] == feedback
    old = await call("plan_05-get", request={"target": "step", **steps[0], "include_details": True})
    assert old["read_only"] and all(old["step"][key] == value for key, value in notes.items())
    blocked = await call("plan_12-update", request={"target": "step", **steps[1], "loop_no": next_loop["loop_no"],
                                                   "status": "running"})
    assert blocked["error_code"] == "step_predecessor_incomplete"

    # The client records an agreed change before asking the server for another Loop.
    updated_goal = "Review accessible approaches to both entrances"
    changed = await call("plan_12-update", request={"target": "plan", **plan, "goal": updated_goal})
    assert changed["status"] == "updated"
    for _ in next_loop["steps"]:
        await call("plan_11-next_step")
    revised = await call("plan_03-execute_looping", **plan, feedback="Include the east entrance")
    assert revised["goal"] == updated_goal and revised["loop_no"] == next_loop["loop_no"] + 1
    assert revised["plan_artifact_dir"] == next_loop["plan_artifact_dir"]
    saved = await call("plan_05-get", request={"target": "plan", **plan})
    assert saved["file_name"] == [file_name]


@pytest.mark.parametrize("route", ["terminal", "beyond_asset_fixture"])
def test_evolving_contract_roundtrip(tmp_path, route, bound_stdio):
    project = tmp_path if route == "terminal" else tmp_path / "worker"
    project.mkdir(exist_ok=True)
    _catalogue(project, "RHINO_MCP_DRAWING_ASSET_DIR", "drawing_assets")
    _catalogue(project, "RHINO_MCP_DIAGRAM_ASSET_DIR", "diagram_assets")
    materials = project / "RHINO_MCP_MATERIAL_DIR"
    materials.mkdir(exist_ok=True)
    manifest = materials / "manifest.json"
    manifest.write_bytes((ROOT / "src/mcp/profiles/material/manifest.json").read_bytes())
    construction = project / "RHINO_MCP_CONSTRUCTION_DIR"
    construction.mkdir(exist_ok=True)
    (construction / "manifest.json").write_bytes(
        (ROOT / "src/mcp/profiles/construction_system/manifest.json").read_bytes())

    async def check():
        async with bound_stdio() as (client, connection):
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            for name in ("plan_02-create", "plan_12-update"):
                schema = json.dumps(tools[name].input_schema, ensure_ascii=False)
                assert "이 Plan에서 무엇이 어디까지 성립하거나 확인되면 끝낼 수 있는지" in schema

            async def call(name, /, **args):
                response = await client.call_tool(name, {**args, **connection})
                wire = response.structured_content
                assert wire is not None, response.content
                schema = tools[name].output_schema
                assert schema is not None
                Draft202012Validator(schema).validate(wire)
                assert response.content == []
                body = wire
                if body.get("status") != "error":
                    assert not response.is_error, body
                return body

            await _place(call, project / "fixture-diagram-calls.jsonl")
            await _plan(call)
            material = tools["model_01-assign_material"].input_schema
            assert "생략 시 기존 값을 유지하고 없는 키는 만들지 않음" in json.dumps(material, ensure_ascii=False)
            rejected = await client.call_tool("model_01-assign_material", {
                **connection, "material_id": "wood-oak", "guids": [ASSET_INSTANCE],
                "floor": "L1", "structural_role": "", "construction_reference": "legacy",
            })
            assert rejected.is_error and rejected.content == []
            error = rejected.structured_content
            assert error is not None
            assert error["status"] == "error" and error["error_code"] == "invalid_arguments"
            applied = await call("model_01-assign_material", material_id="wood-oak", guids=[ASSET_INSTANCE],
                                 floor="L1", structural_role="column")
            assert applied["status"] == "executed" and applied["rhino_material_name"] == "Oak"
            assert applied["applied_guids"] == [ASSET_INSTANCE]
            assert applied["material_metadata_attached"] is True and "result" not in applied
            for query, expected in [("wood-oak", ["wood-oak"]), ("not-in-fixture", [])]:
                result = await call("model_04-list_materials", query=query)
                assert "status" not in result
                assert [row["material_id"] for row in result["materials"]] == expected
                guide = result["next_step_guide"]
                assert str(manifest) in guide and "materials[]" in guide and "UTF-8" not in guide
            display = await call("inspect_03-get_document_context", sections=["display_modes"])
            mode, = display["display_modes"]
            assert mode["id"] == DISPLAY_MODE_ID and mode["name"] and "대표 뷰" in mode["description"]
            guidance = await call("research_01-get_construction_guidance", system_id="wood-joist-floor",
                                  field_groups=["rules"])
            system, = guidance["systems"]
            assert system["system_id"] == "wood-joist-floor" and system["construction_detail"]
            for state, guids in zip(("missing", "blank", "populated"),
                                    (METADATA_IDS[:1], METADATA_IDS[1:3], METADATA_IDS[3:]), strict=True):
                body = await call("inspect_02-get_objects", scope="document", include_ids=True,
                                  filters={"user_text": [{"key": "construction_detail", "value_state": state}]})
                assert body["objects"] == [{"id": guid} for guid in guids]

    asyncio.run(check())


@pytest.mark.parametrize("route", ["terminal", "beyond_asset_fixture"])
@pytest.mark.parametrize("manifest_state", ["missing", "empty", "registered"])
def test_first_material_guide(tmp_path, route, manifest_state, bound_stdio):
    project = tmp_path if route == "terminal" else tmp_path / "worker"
    directory = project / "RHINO_MCP_MATERIAL_DIR"
    manifest = directory / "manifest.json"
    material = {"material_id": "review-brick", "name": "검수 벽돌", "category": "masonry",
                "base_color": [180, 90, 70], "metallic": 0, "roughness": 1,
                "opacity": 1, "ue_material_slot": "Brick"}
    registered = manifest_state == "registered"
    original = json.dumps({"materials": [material] if registered else []}, ensure_ascii=False)
    if manifest_state != "missing":
        directory.mkdir(parents=True)
        manifest.write_text(original, encoding="utf-8")

    async def check():
        async with bound_stdio() as (client, connection):
            response = await client.call_tool("model_04-list_materials", {
                **connection, "query": material["material_id"], "field_groups": ["paths"],
            })
            assert not response.is_error, response.content
            assert response.content == []
            body = response.structured_content
            assert body["library_dir"] == directory.name, body
            guide = body["next_step_guide"]
            assert str(manifest) in guide and "materials[]" in guide
            assert all(text in guide for text in ("connect_02-session tool", "almond", "정확히 일치"))
            expected = [{key: material[key] for key in ("material_id", "name", "category")}] if registered else []
            assert body["total"] == len(expected) and body["materials"] == expected
            if manifest_state == "missing":
                assert 'UTF-8' in guide and '{"materials": []}' in guide
                assert not manifest.exists()
            else:
                assert "UTF-8" not in guide
                assert manifest.read_text(encoding="utf-8") == original

    asyncio.run(check())
