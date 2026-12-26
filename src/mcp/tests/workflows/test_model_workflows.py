import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastmcp import FastMCP
from PIL import Image

from rhinobeyond.scene import tools as scene_tools
from rhinobeyond.capture import tools as capture_tools
from rhinobeyond.inspect import tools as inspect_tools
from rhinobeyond.drawing import tools as drawing_tools
from rhinobeyond.intersect import tools as intersect_tools
from rhinobeyond.model import tools as material_tools
from rhinobeyond.model.library import MaterialLibrary
from rhinobeyond.retrieval_store import RhinoBeyondStore


FIRST, SECOND = (str(UUID(int=n)) for n in (1, 2))


def with_bridge(register, bridge):
    server = FastMCP("Bound model workflow")
    register(server, SimpleNamespace(_send_and_receive=bridge))
    return server


def test_stale_intersection_count(tmp_path, monkeypatch, call_tool):
    bound_model = str(tmp_path / "Atrium.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", bound_model)
    requested_cursors = []

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"intersection_queries": 2}})
        assert request["expected_model_path"] == bound_model
        requested_cursors.append(request["cursor"])
        if request["cursor"] == "page-2":
            return json.dumps({"status": "error", "error_code": "stale_scope", "message": "Geometry changed"})
        return json.dumps({"status": "success", "scope_state": "scope", "offset": 0,
                           "pairs": [{"pair_index": 0, "overlap": {"status": "positive_volume"}}],
                           "unsupported_objects": [], "pagination_complete": False, "next_cursor": "page-2"})

    server = with_bridge(intersect_tools.register, bridge)
    result, evidence = call_tool(server, "intersect_01-find", object_ids=[FIRST, SECOND])
    assert result.is_error and evidence["error_code"] == "stale_scope"
    assert evidence["assessment"] == "incomplete" and "intersections" not in evidence
    assert requested_cursors == ["", "page-2"]


@pytest.mark.parametrize("positive_first", [False, True])
def test_partial_intersection_count(tmp_path, monkeypatch, call_tool, positive_first):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Atrium.3dm"))
    statuses = ["unknown", "positive_volume"]
    if positive_first:
        statuses.reverse()
    requested = []

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"intersection_queries": 2}})
        position = len(requested)
        requested.append(request["cursor"])
        done = position == 1
        return json.dumps({"status": "success", "pairs": [{"pair_index": position,
                           "overlap": {"status": statuses[position]}}], "unsupported_objects": [],
                           "offset": position, "scope_state": "scope", "pagination_complete": done,
                           "next_cursor": None if done else "page-2"})

    server = with_bridge(intersect_tools.register, bridge)
    reply, evidence = call_tool(server, "intersect_01-find", object_ids=[FIRST, SECOND])
    assert not reply.is_error
    assert evidence["assessment"] == "incomplete"
    assert evidence["intersections"]["number"] == 1
    assert requested == ["", "page-2"]


@pytest.mark.parametrize("status", ["unknown", "unrecognized"])
def test_unassessed_and_invalid_are_distinct(tmp_path, monkeypatch, call_tool, status):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Atrium.3dm"))

    def bridge(raw):
        if json.loads(raw)["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"intersection_queries": 2}})
        return json.dumps({"status": "success", "offset": 0, "scope_state": "scope", "pagination_complete": True,
                           "pairs": [{"pair_index": 0, "overlap": {"status": status}}], "unsupported_objects": []})

    server = with_bridge(intersect_tools.register, bridge)
    reply, evidence = call_tool(server, "intersect_01-find", object_ids=[FIRST, SECOND])
    assert evidence["assessment"] == "incomplete"
    if status == "unknown":
        assert not reply.is_error and evidence["unassessed_pairs"] == 1
        assert evidence["intersections"] == {"number": 0}
    else:
        assert reply.is_error and evidence["error_code"] == "invalid_intersection_response"
        assert "intersections" not in evidence


def test_invalid_scope(call_tool):
    attempted = []
    server = with_bridge(inspect_tools.register, attempted.append)
    result, evidence = call_tool(server, "inspect_02-get_objects", scope="wall-selection")
    assert result.is_error and evidence["error_code"] == "invalid_arguments"
    assert attempted == []


def test_duplicate_and_overlap_counts(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Rails.3dm"))
    statuses = ["identical_geometry"] * 4 + ["unknown", "positive_volume", "zero_volume"]

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"intersection_queries": 2}})
        return json.dumps({"status": "success", "scope_state": "scope", "offset": 0, "pagination_complete": True,
                           "pairs": [{"pair_index": i, "overlap": {"status": status}}
                                     for i, status in enumerate(statuses)], "unsupported_objects": []})

    server = with_bridge(intersect_tools.register, bridge)
    reply, evidence = call_tool(server, "intersect_01-find", object_ids=[FIRST, SECOND])
    assert not reply.is_error
    assert evidence["assessment"] == "incomplete" and evidence["unassessed_pairs"] == 1
    assert evidence["intersections"] == {"number": 1}
    assert evidence["duplicates"] == {"number": 4}
    assert "pairs" not in evidence and "image" not in evidence


def test_object_geometry_and_dictionary(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Atrium.3dm"))
    fields = ["geometry_valid", "solid", "manifold", "volume", "user_dictionary"]
    attributes = {"values": {"source_id": "author metadata"}, "total_keys": 1, "truncated": False}
    observed = {"id": FIRST, "geometry_valid": True, "solid": True, "manifold": True, "volume": 4000,
                "user_dictionary": {"attributes": attributes}}

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"object_observation": 4}})
        assert request["fields"] == fields
        return json.dumps({"status": "success", "objects": [observed]})

    server = with_bridge(inspect_tools.register, bridge)
    reply, evidence = call_tool(server, "inspect_02-get_objects", fields=fields)
    assert not reply.is_error
    assert evidence["objects"] == [{key: observed[key] for key in fields}]


def test_filtered_hierarchy_membership(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Atrium.3dm"))
    group = {"id": FIRST, "number": 1, "depth": 1, "parent_number": None, "entity_kind": "group",
             "children_state": "expanded", "member_count": 3, "observed_member_count": 3,
             "matched_member_count": 1, "membership_complete": True, "all_members_in_scope": False}
    child = {"id": SECOND, "number": 2, "depth": 2, "parent_number": 1, "entity_kind": "object",
             "children_state": "leaf", "document_object": True, "geometry_crc": 0xFFFFFFFF}
    incomplete = {"number": 3, "depth": 1, "parent_number": None, "entity_kind": "group",
                  "children_state": "unavailable", "member_count": None, "observed_member_count": 0,
                  "matched_member_count": 0, "membership_complete": False, "all_members_in_scope": None}

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"object_observation": 4}})
        assert request["result_mode"] == "hierarchy" and request["selected"]
        return json.dumps({"status": "success", "nodes": [group, child, incomplete]})

    server = with_bridge(inspect_tools.register, bridge)
    reply, evidence = call_tool(server, "inspect_02-get_objects", result_mode="hierarchy",
                                recursive=True, depth=2, selected=True, fields=["id", "geometry_crc"])
    assert not reply.is_error
    assert evidence["nodes"] == [group, child, incomplete]


@pytest.mark.parametrize("operation", ["upsert", "unregister"])
def test_lost_holon_reply(tmp_path, monkeypatch, call_tool, operation):
    model = tmp_path / "Atrium.3dm"
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(model))
    store = RhinoBeyondStore(tmp_path / "project.sqlite3")
    server = FastMCP("Holon registration workflow")
    dispatched = []

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {
                "design_components": 1, "component_registry": 2, "component_scene_membership": 1,
            }})
        assert request["type"] == "design_component"
        dispatched.append(request)
        if request["action"] == operation:
            raise TimeoutError("Native registration reply lost")
        assert request["action"] == "upsert"
        return json.dumps({"status": "success", "component": {
            **request, "model_path": request["expected_model_path"], "rhino_group_id": SECOND,
            "scene_ids": [], "complete": True,
            "objects": [{"rhino_guid": FIRST, "component_id": request["component_id"],
                         "object_type": "Brep", "bounds_mm": [0, 0, 0, 10, 10, 10]}],
        }})

    scene_tools.register(server, SimpleNamespace(_send_and_receive=bridge, retrieval_store=store))
    _, created = call_tool(server, "scene_13-upsert_holon", name="Entrance canopy", object_ids=[FIRST])
    if operation == "unregister":
        assert created["status"] == "executed"
        _, evidence = call_tool(server, "scene_09-remove_holon", holon_id=created["holon"]["holon_id"])
    else:
        evidence = created

    attempt = dispatched[-1]
    assert attempt["action"] == operation
    assert evidence["status"] == "error" and evidence["error_code"] == "component_reconciliation_required"
    assert evidence["requires_reconciliation"] is True
    assert evidence["holon_id"] == attempt["component_id"]
    assert evidence["expected_model_path"] == attempt["expected_model_path"]


def test_holon_sync_requests_missing_parent(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Atrium.3dm"))
    store = RhinoBeyondStore(tmp_path / "project.sqlite3")
    scene_id = store.create_scene("Entrance")["scene_id"]
    parent_id, child_id = "component_canopy", "component_roof"

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"design_components": 1, "component_registry": 2}})
        assert request["action"] == "inspect_many" and request["discover_scene"]
        model_path = request["expected_model_path"]
        return json.dumps({"status": "success", "model_path": model_path, "complete": True,
                           "editing": {"stable": True}, "components": [{
                               "component_id": child_id, "parent_component_id": parent_id, "name": "Roof",
                               "rhino_group_id": SECOND, "model_path": model_path, "scene_ids": [scene_id],
                               "complete": True, "objects": [],
                           }]})

    server = FastMCP("Holon alignment workflow")
    scene_tools.register(server, SimpleNamespace(_send_and_receive=bridge, retrieval_store=store))
    _, evidence = call_tool(server, "scene_11-sync_holon", scene_id=scene_id)
    assert evidence["status"] == "error" and evidence["error_code"] == "component_scope_incomplete"
    assert evidence["mutation_applied"] is False
    assert evidence["missing_parent_holon_ids"] == [parent_id]
    assert "Align the missing Holon IDs explicitly first" in evidence["next_action"]


@pytest.mark.parametrize("operation", ["Create", "Update"])
def test_old_section_bridge_cannot_replace_drawing(tmp_path, monkeypatch, call_tool, operation):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Courtyard.3dm"))
    calls = []

    def bridge(raw, **_options):
        request = json.loads(raw)
        calls.append(request["type"])
        return json.dumps({"status": "success", "capabilities": {"plan_section": 4}})

    server = with_bridge(drawing_tools.register, bridge)
    reply, evidence = call_tool(server, "drawing_06-generate_plan_section",
                                operation=operation, clipping_ids=[FIRST])
    assert calls == ["get_rhino_context"]
    assert reply.is_error and evidence["error_code"] == "unsupported_plan_section"
    assert evidence["mutation_state"] == "not_started"


def test_lost_section_reply(tmp_path, monkeypatch, call_tool):
    model = str(tmp_path / "Courtyard.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", model)
    received = []

    def bridge(raw, **_options):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"plan_section": 5}})
        received.append(request)
        raise TimeoutError("Lost reply while drawing was in progress")

    server = with_bridge(drawing_tools.register, bridge)
    reply, evidence = call_tool(server, "drawing_06-generate_plan_section",
                               operation="Create", clipping_ids=[FIRST, SECOND])
    assert reply.is_error and evidence["requires_reconciliation"]
    assert evidence["mutation_state"] == "unknown"
    assert evidence["unconfirmed_clipping_ids"] == [FIRST, SECOND]
    attempt, = received
    assert attempt["type"] == "plan_section" and attempt["clipping_ids"] == [FIRST, SECOND]
    assert attempt["expected_model_path"] == model


@pytest.mark.parametrize(
    ("native_status", "cut_status", "expected_status"),
    [("success", "completed", "executed"), ("runtime_error", "unconfirmed", "error")],
)
def test_section_cut_evidence(tmp_path, monkeypatch, call_tool, native_status, cut_status, expected_status):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Courtyard.3dm"))
    cut = {"clipping_id": FIRST, "status": cut_status, "object_ids": [SECOND]}
    drawing = {"requested": 1, "results": [cut], "status": cut_status}
    if native_status == "success":
        drawing["completed"] = 1
        cut["draw_plane"] = {"origin": [0, 0, 0], "xaxis": [1, 0, 0], "yaxis": [0, 1, 0]}

    def bridge(raw, **_options):
        if json.loads(raw)["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"plan_section": 4}})
        return json.dumps({"status": native_status, "result": drawing})

    server = with_bridge(drawing_tools.register, bridge)
    _, evidence = call_tool(server, "drawing_06-generate_plan_section", operation="Move",
                            clipping_ids=[FIRST], points={FIRST: [0, 0]})
    assert evidence["status"] == expected_status
    assert evidence["requested"] == 1 and evidence["cuts"] == [cut]
    assert "result" not in evidence
    if native_status == "success":
        assert evidence["completed"] == 1
    else:
        assert evidence["requires_reconciliation"] and evidence["unconfirmed_clipping_ids"] == [FIRST]


@pytest.mark.parametrize("protection", [0, 1])
def test_standard_layer_requires_protection(call_tool, protection):
    requests = []

    def bridge(raw, **_options):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"drawing_style_protection": protection}})
        requests.append(request)
        return '{"status":"success"}'

    server = with_bridge(drawing_tools.register, bridge)
    reply, style = call_tool(server, "drawing_01-apply_style", layer_path="D::Line::Hidden")
    if not protection:
        assert style["status"] == "error" and not requests
        return

    request, = requests
    assert not reply.is_error and request["overwrite"] is False
    assert [layer["path"] for layer in request["layers"]] == ["D::Line::Hidden", "D::Line"]
    definitions = json.loads(Path(request["linetype_manifest_path"]).read_text(encoding="utf-8"))
    assert request["layers"][0]["linetype"] in definitions


def test_drawing_style_print_review(call_tool):
    recipe = {"layers": [], "review_preparation": {"print_display": True}}
    server = FastMCP("Bound drawing workflow")
    drawing_tools.register(server, SimpleNamespace(
        drawing_recipe_indexer=SimpleNamespace(get={"sample": recipe}.get),
        _send_and_receive=lambda _raw, **_options: '{"status":"success","layers":[]}',
    ))
    _, style = call_tool(server, "drawing_01-apply_style", recipe_id="sample")
    assert "_Scope=_Document _Viewport=_Model" in style["print_display_review"]["macro"]


def test_material_list_details(tmp_path, call_tool):
    server = FastMCP("Bound material library")
    material = {"material_id": "oak", "name": "Oak", "category": "Wood", "roughness": 0.5}
    material_tools.register(server, SimpleNamespace(material_library=SimpleNamespace(
        directory=tmp_path, list=lambda **_filters: [material],
    )))
    _, summary = call_tool(server, "model_04-list_materials")
    assert summary["materials"] == [{key: material[key] for key in ("material_id", "name", "category")}]
    _, detailed = call_tool(server, "model_04-list_materials", field_groups=["display"])
    assert detailed["materials"] == [material]


def test_material_registration_guide(tmp_path, monkeypatch, call_tool):
    project = tmp_path / "Project"
    project.mkdir()
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(project))
    library = tmp_path / "Custom materials"
    manifest = library / "manifest.json"
    oak = {
        "material_id": "oak",
        "name": "Oak",
        "category": "wood",
        "base_color": [180, 148, 105],
        "metallic": 0,
        "roughness": 0.5,
        "opacity": 1,
        "ue_material_slot": "M_Oak",
    }

    def open_server():
        server = FastMCP("Material library search")
        material_tools.register(server, SimpleNamespace(material_library=MaterialLibrary(str(library))))
        return server

    _, missing = call_tool(open_server(), "model_04-list_materials", query="oak")
    assert missing["total"] == 0 and not library.exists()
    assert "next_step_guide" not in missing
    assert "library_dir" not in missing

    # Create the first manifest, then reload the same library.
    library.mkdir()
    manifest.write_text(json.dumps({"materials": [oak]}), encoding="utf-8")
    server = open_server()
    for query, expected in [("oak", ["oak"]), ("walnut", [])]:
        _, reply = call_tool(server, "model_04-list_materials", query=query)
        assert reply["total"] == len(expected)
        assert [row["material_id"] for row in reply["materials"]] == expected
        assert "next_step_guide" not in reply
        assert "library_dir" not in reply

    _, with_paths = call_tool(server, "model_04-list_materials", query="oak", field_groups=["paths"])
    assert with_paths["library_dir"] == "../Custom materials"
    assert "next_step_guide" not in with_paths

    walnut = {**oak, "material_id": "walnut", "name": "Walnut", "ue_material_slot": "M_Walnut"}
    manifest.write_text(json.dumps({"materials": [oak, walnut]}), encoding="utf-8")
    _, before = call_tool(server, "model_04-list_materials", query="walnut")
    _, after = call_tool(open_server(), "model_04-list_materials", query="walnut")
    assert before["total"] == 0
    assert [record["material_id"] for record in after["materials"]] == ["walnut"]


def test_layout_capture_rejects_detail_labels(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Atrium.3dm"))
    attempted = []
    server = with_bridge(capture_tools.register, attempted.append)
    reply, evidence = call_tool(server, "capture_04-defined_view", target_kind="layout", target="A4", labels=True)
    assert reply.is_error and evidence["error_code"] == "invalid_arguments"
    assert attempted == []


@pytest.mark.parametrize("destination", ["available", "blocked"])
def test_capture_artifact_receipt(tmp_path, monkeypatch, call_tool, destination):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_ARTIFACT_DIR", "design")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Atrium.3dm"))
    artifacts = tmp_path / "design"
    artifacts.mkdir()
    capture_directory = artifacts / "captures"
    if destination == "blocked":
        capture_directory.write_bytes(b"Keep existing data")
    raster = io.BytesIO()
    Image.new("RGB", (30, 30), color="black").save(raster, format="PNG")
    png = raster.getvalue()

    def bridge(raw):
        request = json.loads(raw)
        if request["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"view_capture": 1}})
        assert request["type"] == "get_current_viewcapture"
        return json.dumps({"status": "success", "image": {
            "mime_type": "image/png", "data": base64.b64encode(png).decode(),
            "width": 30, "height": 30, "source_width": 40, "source_height": 40,
        }})

    server = with_bridge(capture_tools.register, bridge)
    if destination == "blocked":
        saved_plan, _ = call_tool(server, "capture_03-current_view", save_mode="save", file_name="check")
        assert saved_plan.structured_content["image_file"]["error_code"] == "capture_file_write_failed"
        assert "path" not in saved_plan.structured_content["image_file"]
        assert capture_directory.read_bytes() == b"Keep existing data"
        return

    # Default: saves to temp even when RHINOBEYOND_ARTIFACT_DIR is set, and omits ImageContent unless requested.
    result, _ = call_tool(server, "capture_03-current_view")
    assert not result.is_error
    assert result.content == []
    receipt = result.structured_content["image_file"]

    assert receipt["status"] == "saved" and receipt["lifetime"] == "temp"
    assert (tmp_path / receipt["path"]).read_bytes() == png

    # Explicit save_mode="save" + file_name persists under Plan captures/ and allows optional include_image=True.
    saved_res, _ = call_tool(server, "capture_03-current_view", save_mode="save", file_name="north_bay", include_image=True)
    assert not saved_res.is_error
    image, = [content for content in saved_res.content if content.type == "image"]
    assert base64.b64decode(image.data) == png
    plan_receipt = saved_res.structured_content["image_file"]
    assert plan_receipt["status"] == "saved" and plan_receipt["lifetime"] == "plan"
    assert plan_receipt["path"] == "design/captures/north_bay.png"
    assert (tmp_path / plan_receipt["path"]).read_bytes() == png

    bad_name, bad_meta = call_tool(server, "capture_03-current_view", file_name="../escape")
    assert bad_name.is_error and bad_meta["error_code"] == "invalid_arguments"
