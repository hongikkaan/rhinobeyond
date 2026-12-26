import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastmcp import FastMCP

from rhinobeyond.output_contracts import public_tool_contract
from rhinobeyond.model import tools as modeling_tools
from rhinobeyond.research import tools as guidance_tools
from rhinobeyond.research.library import ConstructionLibrary


GUID = str(UUID(int=1))
MATERIAL = {
    "material_id": "oak", "name": "RhinoBeyond Oak", "category": "wood",
    "ue_material_slot": "Oak", "base_color": [120, 90, 60],
    "metallic": 0, "roughness": 0.6, "opacity": 1,
}
LAYER_PATH = "M::wood::oak"
SYSTEM_ID = "wood-joist-floor"
CONSTRUCTION_MANIFEST = Path(__file__).parents[2] / "profiles" / "construction_system" / "manifest.json"


def assignment_server(capabilities=None):
    calls = []

    def bridge(raw, **_options):
        request = json.loads(raw)
        calls.append(request)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": capabilities or {
                "modeling_materials": 2, "material_assignment_metadata": 5, "material_layer_assignment": 2,
            }})
        return json.dumps({"status": "success", "result": {
            "material_id": "oak", "applied_guids": [GUID], "changed_guids": [GUID],
            "metadata_attached": True, "render_material_applied": True,
            "layer_path": LAYER_PATH, "layer_action": "created", "layer_changed_guids": [GUID],
        }})

    server = FastMCP("Material assignment workflow")
    context = SimpleNamespace(
        _send_and_receive=bridge,
        material_library=SimpleNamespace(get=lambda material_id: MATERIAL if material_id == "oak" else None),
        construction_library=ConstructionLibrary(str(CONSTRUCTION_MANIFEST.parent)),
    )
    modeling_tools.register(server, context)
    guidance_tools.register(server, context)
    return server, calls


@pytest.mark.parametrize("fields", [
    {}, {"construction_detail": ""}, {"construction_system": ""},
])
def test_by_layer_with_optional_empty(call_tool, fields):
    server, calls = assignment_server()
    reply, evidence = call_tool(server, "model_01-assign_material", guids=[GUID],
                               material_id="oak", floor="", structural_role="preserve_existing", **fields)

    assert not reply.is_error and evidence["status"] == "executed", evidence
    assert evidence["applied_guids"] == [GUID]
    assert evidence["material_metadata_attached"] is True
    assert evidence["layer_path"] == LAYER_PATH
    assert evidence["layer_action"] == "created"
    assert evidence["layer_changed_guids"] == [GUID]
    observation, call = calls
    assert observation["type"] == "get_rhino_context" and call["type"] == "execute"
    assert '{ "structural_role", "" }' in call["script"]
    assert ('{ "construction_detail", "" }' in call["script"]) == ("construction_detail" in fields)
    assert ('{ "construction_system", "" }' in call["script"]) == ("construction_system" in fields)
    if "construction_system" in fields:
        assert evidence["construction_system"] == ""
    else:
        assert "construction_system" not in evidence


@pytest.mark.parametrize("kwargs", [
    {},
    {"floor": ""},
    {"structural_role": "preserve_existing"},
])
def test_assignment_defaults_floor_and_role_when_omitted(kwargs, call_tool):
    server, calls = assignment_server()
    reply, evidence = call_tool(server, "model_01-assign_material", guids=[GUID],
                               material_id="oak", **kwargs)
    assert not reply.is_error and evidence["status"] == "executed", evidence
    _, call = calls
    assert '{ "structural_role", "" }' in call["script"]
    assert '{ "Floor", "" }' in call["script"]

@pytest.mark.parametrize(("floor", "native_floors"), [
    (["2F", "지상 3층"], r'new string[] { "2F", "\uc9c0\uc0c1 3\uce35" }'),
    ([], '{ "Floor", "" }'),
])
def test_assignment_accepts_floor_array(call_tool, floor, native_floors):
    server, calls = assignment_server()
    reply, evidence = call_tool(server, "model_01-assign_material", guids=[GUID],
                               material_id="oak", floor=floor, structural_role="column")

    assert not reply.is_error and evidence["status"] == "executed", evidence
    _, call = calls
    assert native_floors in call["script"]


def test_assignment_rejects_non_string_floor_members(call_tool):
    server, calls = assignment_server()
    reply, evidence = call_tool(server, "model_01-assign_material", guids=[GUID],
                               material_id="oak", floor=["2F", 3], structural_role="beam")

    assert reply.is_error and evidence["error_code"] == "invalid_arguments"
    assert calls == []


def test_system_id_connects_research_and_assignment(call_tool):
    server, calls = assignment_server()
    reply, guidance = call_tool(server, "research_01-get_construction_guidance",
                                query="joist", field_groups=["rules"])
    assert not reply.is_error, guidance
    original = next(system for system in guidance["systems"] if system["system_id"] == SYSTEM_ID)
    assert "joist" in {element["role"] for element in original["elements"]}

    reply, evidence = call_tool(server, "model_01-assign_material", guids=[GUID], material_id="oak",
                               floor="2F", structural_role="beam", construction_detail=" ",
                               construction_system=original["system_id"])
    assert not reply.is_error and evidence["status"] == "executed", evidence
    assert evidence["construction_system"] == original["system_id"]
    assert any("not a typical finish" in warning for warning in evidence["warnings"])
    _, call = calls
    assert '{ "construction_detail", " " }' in call["script"]
    assert '{ "construction_system", "wood-joist-floor" }' in call["script"]


def test_unknown_system_is_rejected_before_mutation(call_tool):
    server, calls = assignment_server()
    _, evidence = call_tool(server, "model_01-assign_material", guids=[GUID], material_id="oak",
                            floor="", structural_role="preserve_existing", construction_system=SYSTEM_ID.upper())
    assert evidence["error_code"] == "invalid_arguments"
    assert evidence["mutation_state"] == "not_started"
    assert calls == []


def test_material_only_preserves_each_objects_role_and_floor(call_tool):
    server, calls = assignment_server()
    reply, evidence = call_tool(server, "model_01-assign_material", guids=[GUID],
                                material_id="oak", floor=[], structural_role="preserve_existing")
    assert not reply.is_error and evidence["status"] == "executed", evidence
    _, call = calls
    assert '{ "structural_role", "" }' in call["script"]
    assert '{ "Floor", "" }' in call["script"]
    assert "preserve_existing" not in call["script"]


def test_category_enum_matches_library():
    schema = public_tool_contract("model_01-assign_material")["input_schema"]
    manifest = json.loads(CONSTRUCTION_MANIFEST.read_text(encoding="utf-8"))
    assert set(schema["properties"]["category"]["enum"]) == {system["category"] for system in manifest["systems"]}


@pytest.mark.parametrize("role", ["column", "beam", "frame", "support", "foundation", "roof", "wall", "floor"])
def test_category_and_role_are_separate_assignments(call_tool, role):
    server, calls = assignment_server()
    reply, evidence = call_tool(server, "model_01-assign_material", guids=[GUID], material_id="oak",
                                floor="2F", structural_role=role, category="floor", construction_system=SYSTEM_ID)
    assert not reply.is_error and evidence["status"] == "executed", evidence
    assert evidence["category"] == "floor"
    _, call = calls
    assert '{ "category", "floor" }' in call["script"]
    assert f'{{ "structural_role", "{role}" }}' in call["script"]


@pytest.mark.parametrize("role", ["", None, "joist", "bespoke-member"])
def test_invalid_role_is_rejected_before_mutation(call_tool, role):
    server, calls = assignment_server()
    reply, evidence = call_tool(server, "model_01-assign_material", guids=[GUID],
                               material_id="oak", floor="2F", structural_role=role)
    assert reply.is_error and evidence["error_code"] == "invalid_arguments"
    assert calls == []


@pytest.mark.parametrize("category", ["", "joist"])
def test_invalid_category_is_rejected_before_mutation(call_tool, category):
    server, calls = assignment_server()
    reply, evidence = call_tool(server, "model_01-assign_material", guids=[GUID], material_id="oak",
                                floor="", structural_role="preserve_existing", category=category)
    assert reply.is_error and evidence["error_code"] == "invalid_arguments"
    assert calls == []


@pytest.mark.parametrize("removed", ["apply_render_material", "attach_metadata", "construction_reference"])
def test_removed_flag_is_rejected(call_tool, removed):
    server, calls = assignment_server()
    reply, evidence = call_tool(server, "model_01-assign_material", guids=[GUID], material_id="oak",
                               floor="", structural_role="preserve_existing", **{removed: False})
    assert reply.is_error and evidence["error_code"] == "invalid_arguments"
    assert calls == []


@pytest.mark.parametrize("version", [2, 3, 4])
def test_old_bridge_cannot_accept_assignment(call_tool, version):
    server, calls = assignment_server({
        "modeling_materials": 2, "material_assignment_metadata": version, "material_layer_assignment": 1,
    })
    _, evidence = call_tool(server, "model_01-assign_material", guids=[GUID], material_id="oak",
                           floor="", structural_role="preserve_existing", construction_system=SYSTEM_ID, category="floor")
    assert evidence["error_code"] == "unsupported_material_assignment_metadata"
    assert evidence["mutation_state"] == "not_started"
    assert calls == [{"type": "get_rhino_context", "selection_limit": 0}]


def test_old_bridge_cannot_skip_display_color(call_tool):
    server, calls = assignment_server({
        "modeling_materials": 2, "material_assignment_metadata": 5, "material_layer_assignment": 1,
    })
    _, evidence = call_tool(server, "model_01-assign_material", guids=[GUID], material_id="oak",
                            floor="", structural_role="preserve_existing")

    assert evidence.get("error_code") == "unsupported_material_layer_assignment"
    assert evidence["mutation_state"] == "not_started"
    assert calls == [{"type": "get_rhino_context", "selection_limit": 0}]
