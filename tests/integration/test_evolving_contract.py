"""Check the changed contracts through both real stdio entrypoints."""
import asyncio
import json
import subprocess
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
    grounding = "Entrance vestibule wall meets east corridor."
    goal = "Review the entrance"
    file_name = "disposable.3dm"
    await call("context_05-upsert_project_file", file_name=file_name)
    result = await call("plan_02-create", target="plan", title="Entrance",
                        grounding=grounding, goal=goal, file_name=[file_name])
    assert "plan" in result, result
    plan = {"plan_id": result["plan"]["plan_id"]}
    v1 = await call("plan_03-set_working", **plan)
    assert v1["working"] is True and v1["version_no"] == 1
    assert v1["artifact_dir"].endswith("/01") or v1["artifact_dir"].endswith("\\01")
    observed = await call("context_04-get_project_info", option=["current_working_plan"], include_ids=True)
    assert observed["current_working_plan"]["plan"]["id"] == plan["plan_id"]
    assert observed["current_working_plan"]["version_no"] == 1
    before = await call("plan_05-get", target="plan", **plan, include_details=True)
    assert before["plan"]["grounding"] == grounding and before["plan"]["goal"] == goal

    notes = {"takeaways": "  볼트 M16\n ", "design_rationale": "Existing wall.\n\tKeep."}
    updated = await call("plan_12-update", target="plan", **plan, **notes)
    assert updated["status"] == "updated"

    feedback = "Correct the entrance labels"
    v2 = await call("plan_03-set_working", **plan, mode="next_version", feedback=feedback)
    assert v2["version_no"] == 2 and v2["goal"] == goal and v2["feedback"] == ""
    old = await call("plan_05-get", target="plan", **plan, version_no=1, include_details=True)
    assert old["read_only"] is True
    assert old["plan"]["feedback"] == feedback
    assert all(old["plan"][key] == value for key, value in notes.items())

    # The client records an agreed change on the current version before opening v3.
    updated_goal = "Review accessible approaches to both entrances"
    changed = await call("plan_12-update", target="plan", **plan, goal=updated_goal)
    assert changed["status"] == "updated"
    v3 = await call("plan_03-set_working", **plan, mode="next_version", feedback="Include the east entrance")
    assert v3["goal"] == updated_goal and v3["version_no"] == 3
    assert v3["plan_artifact_dir"] == v2["plan_artifact_dir"]
    # Legacy {"request": {...}} wrapper remains accepted at the public boundary.
    saved = await call("plan_05-get", request={"target": "plan", **plan})
    assert saved["file_name"] == [file_name]
    versions = await call("plan_08-list", target="version", **plan)
    assert [item["version_no"] for item in versions["versions"]] == [1, 2, 3]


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
                assert "이 Plan에서 합의된 설계 방향·범위·고정 조건" in schema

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
                "floor": "L1", "structural_role": "preserve_existing", "construction_reference": "legacy",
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
            applied_defaults = await call("model_01-assign_material", material_id="wood-oak", guids=[ASSET_INSTANCE])
            assert applied_defaults["status"] == "executed" and applied_defaults["applied_guids"] == [ASSET_INSTANCE]
            for query, expected in [("wood-oak", ["wood-oak"]), ("not-in-fixture", [])]:
                result = await call("model_04-list_materials", query=query)
                assert "status" not in result
                assert [row["material_id"] for row in result["materials"]] == expected
                assert "next_step_guide" not in result
                assert "library_dir" not in result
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
            single_mode = await call(
                "inspect_02-get_objects",
                scope="document",
                include_ids=True,
                filters={"user_text": {"include": [{"key": "construction_detail", "value_state": "populated"}], "include_mode": "all"}},
            )
            assert single_mode["objects"] == [{"id": guid} for guid in METADATA_IDS[3:]]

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
            assert "next_step_guide" not in body
            expected = [{key: material[key] for key in ("material_id", "name", "category")}] if registered else []
            assert body["total"] == len(expected) and body["materials"] == expected
            if manifest_state == "missing":
                assert not manifest.exists()
            else:
                assert manifest.read_text(encoding="utf-8") == original

    asyncio.run(check())


def test_tracked_repo_has_no_typo_for_executed():
    tracked = subprocess.check_output(["git", "ls-files"], cwd=ROOT, text=True).splitlines()
    needle = b"exc" + b"uted"
    hits = [
        rel for rel in tracked
        if not rel.startswith("src/rhp/RhinoTerminal/data/sdk/")
        and (ROOT / rel).is_file()
        and needle in (ROOT / rel).read_bytes().lower()
    ]
    assert hits == []
