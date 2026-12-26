"""Open a disposable bound worker with a simulated native transport."""
import base64
import asyncio
from contextlib import asynccontextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import time
from uuid import UUID, uuid4

from PIL import Image

from rhinobeyond.bridge_transport import BridgeTransport
from rhinobeyond.asset import drawing_assets
from rhinobeyond.asset.library_index import AssetLibraryIndexer
from mcp_server import main as run_worker
from project import STORAGE_PROTOCOL, connection_paths, process_start_ticks, write_json
from shared_store import ProjectRuntime
import workspace


DISPLAY_MODE_ID = "01020304-0000-0000-0000-000000000001"
NAMED_VIEW = {"id": "01020304-0000-0000-0000-000000000002", "name": "Entrance"}
LAYOUT = {"id": "01020304-0000-0000-0000-000000000003", "name": "Sheet 01"}
CAPTURE_SIZE = 128
ANALYSIS_BEAM = "01020304-0000-0000-0000-000000000004"
EGRESS_EXIT = "01020304-0000-0000-0000-000000000006"
ANALYSIS_COLUMN = "01020304-0000-0000-0000-000000000007"
ANALYSIS_SHELL = "01020304-0000-0000-0000-000000000008"
LOST_REPLY = "RHINOBEYOND_TEST_LOST_REPLY"
HOLON_GROUP_ID = "01020304-0000-0000-0000-000000000004"
SCENE_GROUP_ID = "01020304-0000-0000-0000-000000000005"
ASSET_INSTANCE = "01020304-0000-0000-0000-000000000002"
METADATA_IDS = [f"01020304-0000-0000-0000-00000000001{index}" for index in range(4)]


def extract_asset(operation):
    model = Path(operation["source_path"]).read_bytes()
    Path(operation["normalized_path"]).write_bytes(model)
    width = int(model)
    artifact = {
        "schema": "rhinobeyond-triangles/v1", "units": "mm", "up_axis": "z", "origin": "preserved",
        "input_sha256": hashlib.sha256(model).hexdigest(), "source_sha256": hashlib.sha256(model).hexdigest(),
        "bounds_mm": [0, 0, 0, width, 300, 450], "triangle_count": 2,
    }
    triangles = [[[0, 0, 0], [width, 0, 0], [width, 300, 450]],
                 [[0, 0, 0], [width, 300, 450], [0, 300, 0]]]
    mesh = json.dumps({**artifact, "triangles_mm": triangles}).encode("utf-8")
    Path(operation["output_path"]).write_bytes(mesh)
    return {**operation, **artifact, "status": "success", "complete": True,
            "triangles_sha256": hashlib.sha256(mesh).hexdigest()}


def _publish_native_receipt(session, receipt):
    """Mirror Engine SessionFiles.WriteJson without replaying the simulated request."""
    path = session / "native.json"
    stage = session / ("native.json.new-" + uuid4().hex)
    stream = stage.open("x", encoding="utf-8", newline="\n")
    try:
        with stream:
            json.dump(receipt, stream)
            stream.flush()
            os.fsync(stream.fileno())
        deadline = time.monotonic() + 0.2
        while True:
            try:
                os.replace(stage, path)
                return
            except OSError as exc:
                if getattr(exc, "winerror", None) not in (5, 32, 33) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
    finally:
        stage.unlink(missing_ok=True)


def native_transport(model, token, session):
    sequence = 0
    holons = {}
    removed_holon_links = {}
    placed_definitions = set()

    def respond(_transport, payload, **_options):
        nonlocal sequence
        request = json.loads(payload)
        operation = json.loads(request["payload"])
        match operation["type"]:
            case "run_definition":
                with (model.parent / "fixture-capsule-calls.jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps(operation) + "\n")
                length = operation["inputs"]["RHINOBEYOND_IN_LENGTH"]
                partial = length == 120
                value = {"status": "error" if partial else "ok",
                         "analysis_method": "template", "confidence": "medium",
                         "outputs": {} if partial else {"RHINOBEYOND_OUT_LENGTH": length},
                         "baked_guids": ["2faf94c7-35d0-42ec-a45a-946ab034e150"],
                         "mutation_state": "unknown" if partial else "completed",
                         "requires_reconciliation": partial,
                         "warnings": ["Undo did not restore the prior document."] if partial else []}
            case "structure_model":
                column = operation["guids"] == [ANALYSIS_COLUMN]
                invalid = [{"guid": guid, "reason": "unsupported_shell", "message": "Shell needs Karamba."}
                           if guid == ANALYSIS_SHELL else
                           {"guid": guid, "reason": "missing", "message": "Fixture object not found."}
                           for guid in operation["guids"] if guid != ANALYSIS_BEAM and not column]
                if invalid and operation.get("strict_native"):
                    value = {"status": "error", "error_code": "invalid_structure_inputs",
                             "message": "Invalid structure inputs.", "invalid_objects": invalid,
                             **({"can_fallback_to_karamba": True}
                                if all(item["reason"] == "unsupported_shell" for item in invalid) else {})}
                else:
                    guid, length, axis, width, height = ((ANALYSIS_COLUMN, 3, [0, 0, 3], 0.05, 0.05) if column
                                                        else (ANALYSIS_BEAM, 2, [2, 0, 0], 0.3, 0.5))
                    value = {"status": "ok", "strict_native": True, "shells": 0, "tolerance_m": 0.001,
                             "max_member_span_m": length, "max_span_m": length, "anchor_points": [[0, 0, 0]],
                             "input_object_count": 1, "member_count": 1,
                             "members": [{"source_guids": [guid], "points": [[0, 0, 0], axis],
                                          "section": {"shape": "solid_rectangle", "width": width, "height": height}}]}
            case "structure_draw":
                assert operation["review_status"] == "fail" and operation["buckling_alpha"] < 1
                value = {"status": "fail", "analysis_method": "native", "overlay_id": "fixture-buckling"}
            case "get_rhino_context":
                value = {"status": "success", "capabilities": {
                    "document_save": 1, "view_capture": 1, "display_mode_menu": 1, "context_sections": 2, "face_edit_batch": 2,
                    "drawing_asset_extract": 4, "drawing_asset_linked": 1, "drawing_asset_instance_floor": 1,
                    "component_operations": 1, "design_components": 1, "component_registry": 2, "component_scene_membership": 1,
                    "scene_groups": 1,
                    "object_observation": 10, "asset_placement_space": 1, "step_temp_cleanup": 1, "temp_cleanup": 1,
                    "inspection_capture": 1, "view_manipulation": 1, "block_analysis": 1,
                    "modeling_materials": 2, "material_assignment_metadata": 5, "material_layer_assignment": 2,
                }}
                sections = operation.get("sections", [])
                if "document" in sections:
                    value["document"] = {"name": model.name, "path": str(model), "runtime_serial_number": 1}
                if "worksession_files" in sections:
                    fixture = model.with_suffix(".worksession.json")
                    value["worksession_files"] = (json.loads(fixture.read_text(encoding="utf-8"))
                                                  if fixture.is_file() else [])
                if "layer_tree" in sections:
                    value["layer_tree"] = [
                        {"id": "c", "parent_id": "b", "name": "object_id"},
                        {"id": "a", "parent_id": None, "name": "건축"},
                        {"id": "b", "parent_id": "a", "name": "error"},
                        {"id": "d", "parent_id": None, "name": r"Z:\models\facade"},
                        {"id": "e", "parent_id": "d", "name": "__proto__"},
                    ]
                if "named_views" in sections:
                    value["named_views"] = [NAMED_VIEW]
                if "layouts" in sections:
                    value["layouts"] = [LAYOUT]
                if "display_modes" in sections:
                    value["display_modes"] = [{"id": DISPLAY_MODE_ID, "name": "Fixture mode"}]
            case "execute" if "wood-oak" in operation["script"] and ASSET_INSTANCE in operation["script"]:
                value = {"status": "success", "result": {
                    "material_id": "wood-oak", "applied_guids": [ASSET_INSTANCE], "metadata_attached": True,
                    "layer_path": "M::wood::wood-oak", "layer_action": "created", "render_material_applied": True,
                    "changed_guids": [ASSET_INSTANCE], "layer_changed_guids": [ASSET_INSTANCE],
                }}
            case "save_rhino_document" if Path(operation["expected_model_path"]) == model:
                if model.read_bytes() == b"saved once":
                    model.write_bytes(b"saved twice")
                    value = {"status": "success"}  # Write succeeded but its acknowledgement is incomplete.
                else:
                    model.write_bytes(b"saved once")
                    value = {"status": "success", "saved": True, "modified": False}

            case "drawing_asset_extract":
                value = extract_asset(operation)
            case "place_drawing_asset" | "place_diagram_asset":
                key = operation["type"], operation["asset_id"]
                layout = operation.get("layout_id")
                if key[0] == "place_diagram_asset":
                    with (model.parent / "fixture-diagram-calls.jsonl").open("a", encoding="utf-8") as log:
                        log.write(json.dumps(operation) + "\n")
                if operation["file_path"].endswith(".3dm"):
                    assert operation["floor"] == "2F" and operation["space"] == "ModelSpace"
                if layout is not None and layout != LAYOUT["id"]:
                    value = {"status": "error", "error_code": "invalid_placement_destination", "message": "Unknown Layout.",
                             "mutation_state": "not_started", "mutation_applied": False}
                elif key[0] == "place_diagram_asset" and operation["position"][0] < 0:
                    value = {"status": "error", "object_guid": ASSET_INSTANCE, "mutation_state": "unknown",
                             "message": "Rhino did not confirm the inserted object's space. Inspect Rhino before retrying."}
                    if operation["position"][0] == -2:
                        value["error_code"] = "fixture_native_reason"
                elif operation["position"][0] < 0:
                    value = {"status": "error", "object_guid": ASSET_INSTANCE, "mutation_state": "partial",
                             "message": "Fixture partial placement"}
                else:
                    guid = ASSET_INSTANCE if operation["file_path"].endswith(".3dm") else str(UUID(int=sequence + 1))
                    value = {"status": "success", "object_guid": guid, "space": operation["space"],
                             "definition_created": key not in placed_definitions}
                    placed_definitions.add(key)
                    if layout is not None:
                        value["layout_id"] = LAYOUT["id"]
            case "cleanup_temp" | "cleanup_step_temp":
                assert Path(operation["expected_model_path"]) == model
                with (model.parent / "fixture-temp-cleanup.txt").open("a", encoding="utf-8") as log:
                    log.write("cleanup\n")

                value = {"status": "success", "cleanup": {"deleted_layers": 0, "deleted_objects": 0}}
                if (model.parent / "fixture-temp-cleanup-unknown").is_file():
                    value = {"status": "error", "cleanup_state": "unknown", "message": "Fixture cleanup unconfirmed."}
            case "component_operation" if operation["action"] == "focus":
                assert Path(operation["expected_model_path"]) == model
                holon_id, = operation["component_ids"]
                assert holon_id in holons
                value = {"status": "error", "error_code": "component_focus_error", "failed_stage": "zoom_selected",
                         "requires_reconciliation": True, "mutation_applied": None,
                         "view_change": {"selection_changed": True, "isolated": True, "zoom_selected": None},
                         "focus_observation": {"target_count": 1}}
            case "design_component" if Path(operation["expected_model_path"]) == model and operation["action"] == "inspect_scene_groups":
                assert operation["member_offset"] == 0 and operation["member_limit"] > 0
                undone = (model.parent / "fixture-registration-undone").is_file()
                repair_undone = (model.parent / "fixture-repair-registration-undo").is_file()
                active_undo = model.parent / "fixture-active-upsert-undo"
                active_id, phase = active_undo.read_text(encoding="ascii").split() if active_undo.is_file() else (None, None)
                registered_groups = {row["rhino_group_id"] for key, row in holons.items()
                    if not (undone and "scene_transfer_tokens" in row or key == "repair" and repair_undone
                            or key == active_id and phase == "registration")}
                value = {"status": "success", "model_path": str(model), "document_serial": 1, "member_offset": 0,
                         "groups": {key: {"kind": "holon" if key in registered_groups else "ordinary",
                             "member_ids": [key], "member_count": 1,
                             "membership_digest": hashlib.sha256(key.encode('ascii')).hexdigest()}
                             for key in operation["group_ids"]}}
            case "design_component" if Path(operation["expected_model_path"]) == model and operation["action"] == "inspect_many":
                selected = operation["component_ids"]
                undone = (model.parent / "fixture-registration-undone").is_file()
                unlink_undone = (model.parent / "fixture-membership-removal-undone").is_file()
                preexisting = model.parent / "fixture-scene-repair"
                if preexisting.is_file() and "repair" not in holons:
                    group_id = preexisting.read_text(encoding="ascii")
                    holons["repair"] = dict(component_id="repair", model_path=str(model), rhino_group_id=group_id,
                        name="Existing group", scene_ids=[], child_component_ids=[], complete=True,
                        objects=[dict(rhino_guid=group_id, component_id="repair", object_type="Brep", bounds_mm=[0, 0, 0, 1, 1, 1])])
                snapshots = []
                active_undo = model.parent / "fixture-active-upsert-undo"
                active_id, phase = active_undo.read_text(encoding="ascii").split() if active_undo.is_file() else (None, None)
                for key, record in holons.items():
                    row = record.copy()
                    if key == active_id and phase == "registration":
                        row.update(scene_ids=[], availability="unregistered", ordinary_group=True, objects=[])
                        if "scene_transfer_tokens" in row:
                            row["undone_scene_transfers"] = row.pop("scene_transfer_tokens")
                    elif key == active_id and phase == "link":
                        row.update(scene_ids=[], reverted_scene_transfers=row.pop("scene_transfer_tokens"))
                    elif key == "repair" and (model.parent / "fixture-repair-registration-undo").is_file():
                        row.update(scene_ids=[], availability="unregistered", ordinary_group=True, objects=[],
                                   undone_scene_transfers=row.pop("scene_transfer_tokens"))
                    elif key == "repair" and (model.parent / "fixture-repair-link-undo").is_file():
                        row.update(scene_ids=[], reverted_scene_transfers=row.pop("scene_transfer_tokens"))
                    elif undone and "scene_transfer_tokens" in row:
                        row.update(availability="unregistered", ordinary_group=True, objects=[],
                                    undone_scene_transfers=row.pop("scene_transfer_tokens"))
                    elif unlink_undone and key in removed_holon_links:
                        row["scene_ids"] = sorted(set(row["scene_ids"]) | {removed_holon_links[key]})
                    if operation.get("observe_transfer"):
                        row["promotion_witness"] = "c" * 64
                    if (selected is None or key in selected or operation.get("discover_scene") and (
                        operation["scene_id"] in row["scene_ids"] and row.get("availability") != "unregistered"
                        or row["rhino_group_id"] in operation.get("discover_group_ids", []))):
                        snapshots.append(row)
                value = {"status": "success", "model_path": str(model), "complete": True, "editing": {"stable": True},
                         "components": snapshots, "document_serial": 1, "registry_digest": "a" * 64,
                         "sync_transfer_proof": 1}
            case "design_component" if Path(operation["expected_model_path"]) == model:
                holon_id = operation["component_id"]
                scene_ids = set(holons.get(holon_id, {}).get("scene_ids", []))
                assert set(operation["expected_scene_ids"]) == scene_ids
                if operation["action"] == "upsert":
                    assert "scene_ids" not in operation
                    group_id = operation["rhino_group_id"] or HOLON_GROUP_ID
                    ordinary = set(operation.get("ordinary_scene_links", {}).get(group_id, []))
                    prior_tokens = holons.get(holon_id, {}).get("scene_transfer_tokens", {}).copy()
                    transferred = ordinary - scene_ids
                    holon = {"component_id": holon_id, "model_path": str(model),
                             "rhino_group_id": group_id, "name": operation["name"],
                             "scene_ids": sorted(scene_ids.union(transferred)), "child_component_ids": [], "complete": True,
                             "objects": [{"rhino_guid": guid, "component_id": holon_id, "object_type": "Brep",
                                          "bounds_mm": [0, 0, 0, 10, 10, 10]} for guid in operation["object_ids"]]}
                    tokens = prior_tokens | dict.fromkeys(transferred, str(uuid4()))
                    if tokens:
                        holon["scene_transfer_tokens"] = tokens
                    holons[holon_id] = holon
                    value = {"status": "success", "component": holon}
                    if ordinary and not (model.parent / "fixture-upsert-missing-proof").is_file():
                        value["prior_scene_transfer_tokens"] = prior_tokens
                elif operation["action"] == "promote_scene_group":
                    holon = holons[holon_id]
                    assert set(operation["expected_scene_ids"]) == scene_ids
                    assert holon["rhino_group_id"] == operation["rhino_group_id"]
                    added = set(operation["add_scene_ids"]) - scene_ids
                    holon["scene_ids"] = sorted(scene_ids | added)
                    holon.setdefault("scene_transfer_tokens", {}).update(dict.fromkeys(added, str(uuid4())))
                    value = {"status": "success", "component": holon}
                else:
                    assert operation["action"] == "change_membership"
                    scene_id, change = operation["scene_id"], operation["operation"]
                    before = scene_ids.copy()
                    if change == "add":
                        scene_ids.add(scene_id)
                    else:
                        scene_ids.discard(scene_id)
                        if scene_id in holons[holon_id].get("scene_transfer_tokens", {}):
                            removed_holon_links[holon_id] = scene_id
                    holons[holon_id]["scene_ids"] = sorted(scene_ids)
                    with (model.parent / "fixture-membership-calls").open("ab") as log:
                        log.write(b"1" if scene_ids != before else b"0")
                    value = {"status": "success", "component_id": holon_id, "rhino_group_id": holons[holon_id]["rhino_group_id"],
                             "model_path": str(model), "scene_id": scene_id, "operation": change,
                             "scene_ids": sorted(scene_ids), "changed": scene_ids != before,
                             "mutation_applied": scene_ids != before}
            case "get_rhino_objects" if operation.get("filters", {}).get("user_text"):
                assert Path(operation["expected_model_path"]) == model and operation["scope"] == "document"
                user_text = operation["filters"]["user_text"]
                term, = user_text["include"] if isinstance(user_text, dict) else user_text
                assert term["key"] == "construction_detail"
                selected = {"missing": METADATA_IDS[:1], "blank": METADATA_IDS[1:3], "populated": METADATA_IDS[3:]}
                value = {"status": "success", "objects": [{"id": guid} for guid in selected[term["value_state"]]]}
            case "get_rhino_objects" if (Path(operation["expected_model_path"]) == model
                                          and operation["object_ids"] in ([], [SCENE_GROUP_ID])):
                value = {"status": "success", "model_path": str(model), "editing": {"stable": True}, "complete": True,
                         "objects": [{"id": guid, "object_type": "Brep"} for guid in operation["object_ids"]]}
            case "get_rhino_objects" if Path(operation["expected_model_path"]) == model:
                assert operation["object_ids"] == [EGRESS_EXIT] and operation["scope"] == "document"
                value = {"status": "success", "objects": [{"id": EGRESS_EXIT}]}
            case "edit_planar_faces" if Path(operation["expected_model_path"]) == model:
                edits = operation["edits"]
                stale = any(edit["expected_geometry_crc"] != 123 for edit in edits)
                items = []
                for edit in edits:
                    guid = edit["object_id"]
                    if edit["expected_geometry_crc"] != 123:
                        items.append({"object_id": guid, "status": "rejected",
                                      "reason": "이전 상태에서 조회한 면을 입력해 이 항목을 적용하지 않았습니다. 조작할 면을 다시 조회하세요."})
                    elif stale and operation["stop_on_prepare_error"]:
                        items.append({"object_id": guid, "status": "not_attempted",
                                      "reason": "다른 항목의 실패로 이 객체의 교체를 시도하지 않았습니다."})
                    else:
                        items.append({"object_id": guid, "status": "applied", "edited": True,
                                      "previous_geometry_crc": 123, "geometry_crc": 456})
                value = {"status": "error" if stale else "success", "result": {"items": items}}
                if stale:
                    value["error_code"] = "face_edit_batch_preparation_failed"
            case "analyze_block_reculviely" if Path(operation["expected_model_path"]) == model:
                assert operation["mode"] == "resolve-block" and operation["options"]["path"] == METADATA_IDS[:2]
                value = {"status": "success", "data": {"id": METADATA_IDS[1], "definition_impact": {
                    "complete": False, "occurrence_count": None, "observed_occurrence_count": 1,
                }}}
            case "capture_rhino_inspection" if Path(operation["expected_model_path"]) == model:
                current, top = operation["views"]
                assert current["object_ids"] == [] and top["object_ids"] == METADATA_IDS
                assert operation["columns"] == 2
                size = (2 * operation["width"], operation["height"])
                output = io.BytesIO()
                Image.new("RGB", size).save(output, format="PNG")
                value = {"status": "success", "complete": False, "tiles": [
                    {"index": 0, "status": "success", "direction": "current", "scope": {"complete": True}},
                    {"index": 1, "status": "error", "direction": "top", "error_code": "scope_filter_unverified"},
                ], "image": {"data": base64.b64encode(output.getvalue()).decode("ascii"),
                             "mime_type": "image/png", "width": size[0], "height": size[1]}}
            case "manipulate_view" if Path(operation["expected_model_path"]) == model:
                # The native receipt arrived without evidence of the relative camera move.
                assert operation["operation"] == "zoom" and operation["factor"] == 2
                value = {}
            case ("get_defined_viewcapture" | "get_current_viewcapture") if (
                    Path(operation["expected_model_path"]) == model and operation["display_mode"] == DISPLAY_MODE_ID):
                output = io.BytesIO()
                Image.new("RGB", (CAPTURE_SIZE, CAPTURE_SIZE), "#" + token[0] * 3).save(output, format="PNG")
                value = {"status": "success", "image": {
                    "mime_type": "image/png", "data": base64.b64encode(output.getvalue()).decode("ascii"),
                    "width": CAPTURE_SIZE, "height": CAPTURE_SIZE,
                    "source_width": CAPTURE_SIZE, "source_height": CAPTURE_SIZE,
                }}
                if operation["type"] == "get_current_viewcapture":
                    value = {**value, "warnings": ["Fixture: some labels were clipped."], "mutation_applied": True}
            case _:
                raise ValueError(f"Fixture cannot serve {operation['type']} for {model.name}")

        # The bound worker requires a receipt for the exact completed frame.
        sequence += 1
        identity = {key: request[key] for key in ("token", "operation_id", "request_id", "storage_protocol")}
        _publish_native_receipt(session, {**identity, "schema": "rhinobeyond-native", "pending": 0,
                                         "sequence": sequence, "completion_status": "completed"})
        marker = {"cleanup_temp": "fixture-drop-temp-reply",
                  "cleanup_step_temp": "fixture-drop-temp-reply",
                  "save_rhino_document": "fixture-drop-save-reply"}.get(operation["type"])
        if marker and (model.parent / marker).is_file():
            raise TimeoutError("Fixture lost the native reply after the effect.")
        return json.dumps({**identity, "schema": "rhinobeyond-native-response", "native_sequence": sequence,
                           "completion_status": "completed", "payload": json.dumps(value)})

    return respond


def main(model_name):
    root = Path(os.environ["RHINOBEYOND_TEST_ROOT"]).resolve(strict=True)
    model = (root / model_name).resolve(strict=True)
    if model.parent != root or not model.is_file():
        raise ValueError("Use a model fixture inside the scratch directory")
    token = os.environ.get("RHINOBEYOND_TEST_TOKEN", "a" * 32)
    slot = os.environ.get("RHINOBEYOND_TEST_SLOT", "A")
    port = 5501 + ord(slot) - ord("A")
    # Beyond's simulated Rhino already allocated this exact generation.
    attached = os.environ.get("RHINOBEYOND_TEST_ATTACHED") == "1"
    locations = connection_paths(model, slot, token, create=not attached)
    binding = {"schema": "rhinobeyond-project", "token": token, "label": slot, "port": port,
               "document_serial": 1, "storage_protocol": STORAGE_PROTOCOL, "valid": True,
               "pid": os.getpid(), "process_start_ticks": process_start_ticks(os.getpid()),
               **{key: locations[key] for key in ("model_path", "storage", "temp", "session_dir", "ready_path")}}
    write_json(locations["ready_path"], binding)
    BridgeTransport.__call__ = native_transport(model, token, Path(locations["session_dir"]))
    load_index = AssetLibraryIndexer._load
    publish_revision = drawing_assets.publish_revision
    validate_binding = ProjectRuntime.validate

    def validate_with_fixture_failure(runtime):
        if (root / "fixture-admission-failure").is_file():
            raise TimeoutError("Fixture: busy before native approval.")
        return validate_binding(runtime)

    def reload_with_fixture_failure(index):
        if index.library_id == "drawing_assets" and (root / "fixture-index-failure").is_file():
            raise OSError("Fixture: published asset index reload failed.")
        return load_index(index)

    def publish_with_fixture_failure(stage, final, *args, **kwargs):
        publish_revision(stage, final, *args, **kwargs)
        if (root / "fixture-publication-uncertain").is_file():
            raise drawing_assets.PublicationUnconfirmed(f"Fixture: reconcile the revision at {final}.")

    AssetLibraryIndexer._load = reload_with_fixture_failure
    drawing_assets.publish_revision = publish_with_fixture_failure
    ProjectRuntime.validate = validate_with_fixture_failure

    import shared_store

    serial_gate = shared_store.serial_gate

    @asynccontextmanager
    async def pause_admitted_call(lock, timeout):
        async with serial_gate(lock, timeout):
            pause = root / "fixture-pause-admission"
            if pause.is_file():
                pause.unlink()
                (root / "fixture-admission-paused").touch()
                async with asyncio.timeout(15):
                    while not (root / "fixture-release-admission").is_file():
                        await asyncio.sleep(0.02)
            yield

    shared_store.serial_gate = pause_admitted_call

    def write_workspace(path, value):
        if path.name == "work.json" and (root / "fixture-work-publication-failure").is_file():
            raise OSError("Fixture: work selection publication failed.")
        return write_json(path, value)

    workspace.write_json = write_workspace
    # Replace only the native execution endpoint; exercise real dispatch arguments.
    from rhinocode import RhinocodeExecution

    def simulated_script(self, *, script, artifact_dir, working_directory=None, **_options):
        data = json.loads(script)
        if isinstance(data, dict) and "fixture_output" in data:
            if artifact_dir:
                directory = model.parent / artifact_dir
                directory.mkdir(parents=True, exist_ok=True)
                (directory / data["fixture_output"]).write_text("fixture render, not a PDF", encoding="utf-8")
            data = {"artifact_dir": artifact_dir, "working_directory": working_directory}
        return {"status": "executed", "completed": True, "result": data}

    ProjectRuntime._require_rhinocode_fence = lambda _runtime: None
    RhinocodeExecution.execute = simulated_script
    args = ["--port", str(port), "--token", token, "--session", locations["ready_path"]]
    if response_mode := os.environ.get("RHINOBEYOND_TEST_RESPONSE_MODE"):
        args.extend(["--response-mode", response_mode])
    if attached and os.environ.get(LOST_REPLY):
        return run_worker(args, configure=expose_completion)
    return run_worker(args)


async def expose_completion(mcp, _args, binding, _locations, runtime):
    @mcp.tool(name="worker_state")
    def worker_state() -> dict[str, object]:
        return dict(runtime.completion(), pid=binding["pid"], process_start_ticks=binding["process_start_ticks"])


async def beyond_main(root):
    """Run the real Beyond stdio server over the disposable Terminal worker."""
    from functools import partial

    import beyond_host
    import offline_rhino
    from render_tool_declarations import open_stdio, stdio_parameters

    target = offline_rhino.OfflineRhino(root / "model", "disposable", pid=2999951)
    parameters = stdio_parameters("terminal", root / "worker")
    assert parameters.env is not None
    parameters.env["RHINOBEYOND_TEST_ROOT"] = str(target.model.parent)
    fault = os.environ.get(LOST_REPLY)
    if fault:
        parameters.env[LOST_REPLY] = fault

    catalog = await asyncio.to_thread(beyond_host.load_catalog)
    offline_rhino.CATALOG = catalog
    async with offline_rhino.broker_for(root / "host", [target]) as broker:
        make_worker = broker.worker_factory

        def worker_for(binding, *args):
            worker = make_worker(binding, *args)
            env = dict(parameters.env or {}, RHINOBEYOND_TEST_TOKEN=binding["token"], RHINOBEYOND_TEST_ATTACHED="1")
            params = parameters.model_copy(update={"env": env})
            started = asyncio.get_running_loop().create_future()
            stop = asyncio.Event()
            task = None

            async def run():
                try:
                    async with open_stdio(params) as (client, _):
                        worker.session = client
                        started.set_result(None)
                        await stop.wait()
                except Exception as exc:
                    if started.done():
                        raise
                    started.set_exception(exc)

            async def start():
                nonlocal task
                task = asyncio.create_task(run())
                await asyncio.shield(started)

            async def close():
                stop.set()
                if task is not None:
                    await task

            worker.start = start
            worker.close = close
            worker.call = partial(beyond_host.Worker.call, worker)
            if fault:
                attach_faults(worker, target.model.parent, fault, beyond_host.Worker)
            return worker

        broker.worker_factory = worker_for
        beyond_host.SessionAdapter = partial(beyond_host.SessionAdapter, broker_factory=lambda *_args, **_kwargs: broker)
        await beyond_host.serve(catalog, data=root / "host")


def attach_faults(worker, root, fault, worker_class):
    async def state():
        value = await worker_class.state(worker)
        if value.get("native_uncertain"):
            write_json(root / "fixture-worker-uncertainty.json", {
                key: value.get(key) for key in ("native_uncertain", "operation_active", "transport")
            })
        return value

    async def call(name, arguments, *, caller_request_id=None):
        transition = name == "plan_03-set_working" and bool(arguments.get("cleanup_temp"))
        result = await worker_class.call(worker, name, arguments, caller_request_id=(
            None if transition and fault == "no_correlation" else caller_request_id))
        if transition and fault == "lost_worker_reply":
            raise TimeoutError("Fixture lost the worker's tool reply.")
        return result

    worker.call = call
    worker.state = state


if __name__ == "__main__":
    if sys.argv[1] == "--beyond":
        asyncio.run(beyond_main(Path(os.environ["RHINOBEYOND_TEST_ROOT"])))
    else:
        raise SystemExit(main(sys.argv[1]))
