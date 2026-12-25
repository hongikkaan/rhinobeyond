"""Register model edits and material lookups."""
import json
import uuid

from pydantic import StrictBool

from almond_mcp.managed_paths import bound_model_path
from almond_mcp.model import face_edit, modeling_policy, modeling_setup
from almond_mcp.query_output import query_output, select_fields, select_records, validate_field_groups
from almond_mcp.standalone import needs_document
from almond_mcp.tool_declarations import public_tool
from almond_mcp.tool_response import error_payload, script_result


GROUPS = {
    "display": {"base_color", "metallic", "roughness", "opacity", "emission", "ior", "ue_material_slot", "textures"},
    "physical": {"density", "density_kg_m3", "structural_material", "physical"},
    "metadata": {"description", "tags"},
    "source": {"source", "provenance", "license"},
    "paths": {"library_dir", "file"},
    "audit": {"created_at", "updated_at"},
}


def register(mcp, context):
    @public_tool(mcp, "model_03-edit_planar_faces", standalone=needs_document, errors=True)
    def edit_planar_faces(edits: list[dict], stop_on_prepare_error: StrictBool, expected_model_path: str = "") -> str:
        try:
            payload = face_edit.batch_request(edits, stop_on_prepare_error, bound_model_path(expected_model_path))
        except (ValueError, TypeError, OverflowError) as exc:
            return json.dumps(face_edit.invalid_arguments(edits, str(exc)), ensure_ascii=False)
        return json.dumps(face_edit.dispatch(payload, context._send_and_receive), ensure_ascii=False)

    @public_tool(mcp, "model_04-list_materials")
    @query_output
    def list_materials(category: str = "", query: str = "", field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, GROUPS)
        materials = context.material_library.list(category=category, query=query)
        payload = {
            "total": len(materials),
            "materials": select_records(materials, field_groups, {"material_id", "name", "category"}, GROUPS),
            "library_dir": str(context.material_library.directory),
        }
        return json.dumps(select_fields(payload, field_groups, {"total", "materials"}, GROUPS))

    @public_tool(mcp, "model_01-assign_material", standalone=needs_document)
    def assign_material(
        guids: list[str],
        material_id: str,
        floor: str,
        structural_role: str,
        construction_detail: str | None = None,
        construction_system: str = "",
        category: str | None = None,
    ) -> str:
        material = context.material_library.get(material_id)
        if not material:
            known = ", ".join(sorted(context.material_library.materials)) or "none loaded"
            return json.dumps(error_payload(f"Unknown material_id: {material_id}. Known: {known}"))
        guid_list = []
        for value in guids:
            try:
                guid = str(uuid.UUID(str(value)))
                if guid not in guid_list:
                    guid_list.append(guid)
            except ValueError:
                return json.dumps(error_payload(f"Invalid Rhino object GUID: {value}"))
        if not guid_list:
            return json.dumps(error_payload("guids must not be empty."))

        warnings = []
        if construction_system:
            system = context.construction_library.get(construction_system)
            if system is None:
                known = ", ".join(sorted(context.construction_library.systems)) or "none loaded"
                return json.dumps({**error_payload(f"Unknown construction_system: {construction_system}. Known: {known}",
                                                  error_code="invalid_arguments"), "mutation_state": "not_started"})
            typical = system.get("render_material_ids", [])
            if typical and material_id not in typical:
                warnings.append(
                    f"Material '{material_id}' is not a typical finish for "
                    f"{construction_system} (typical: {', '.join(typical)}).")

        extra_strings = {"Floor": floor, "structural_role": structural_role}
        if construction_detail is not None:
            extra_strings["construction_detail"] = construction_detail
        if construction_system:
            extra_strings["construction_system"] = construction_system
        if category is not None:
            extra_strings["category"] = category
        try:
            script = modeling_setup.material_script(material, guid_list, extra_strings)
        except ValueError as exc:
            return json.dumps(error_payload(str(exc)))
        response = modeling_setup.dispatch(script, context._send_and_receive)
        if response.get("status") != "success":
            return json.dumps(response)
        if response.get("result_error"):
            return json.dumps({**script_result(response), "material_id": material_id,
                               "message": 'Material assignment ran but its result could not be returned. Inspect Rhino before retrying.'})
        native = response.get("result")
        applied = native.get("applied_guids") if isinstance(native, dict) else None
        if (not isinstance(applied, list) or any(not isinstance(g, str) or g not in guid_list for g in applied)
                or len(applied) != len(set(applied)) or native.get("material_id") != material_id):
            return json.dumps({"status": "error", "error_code": "material_result_unavailable", "mutation_state": "unknown",
                               "message": 'Material assignment returned no valid applied-object result. Inspect Rhino before retrying.'})
        if native.get("metadata_attached") is not bool(applied):
            return json.dumps({"status": "error", "error_code": "material_metadata_unconfirmed", "mutation_state": "unknown",
                               "message": "Could not confirm assignment metadata. Inspect the target objects before retrying."})
        layer_path = native.get("layer_path")
        layer_action = native.get("layer_action")
        layer_changed = native.get("layer_changed_guids")
        expected_path = modeling_policy.material_layer(material)["path"]
        changed = native.get("changed_guids")
        actual = layer_path.casefold().split("::") if isinstance(layer_path, str) else []
        expected = expected_path.casefold().split("::")
        if (len(actual) != 3 or not actual[-1] or actual[:2] != expected[:2]
                or layer_action not in ("created", "reused")
                or (layer_action == "created" and actual != expected)
                or native.get("render_material_applied") is not True
                or not isinstance(layer_changed, list) or not isinstance(changed, list)
                or any(not isinstance(g, str) or g not in applied or g not in changed for g in layer_changed)
                or len(layer_changed) != len(set(layer_changed))):
            return json.dumps({"status": "error", "error_code": "material_layer_result_unavailable",
                               "mutation_state": "unknown",
                               "message": "Could not confirm material layer assignment. Inspect Rhino before retrying."})
        status = "success"
        if not applied:
            status = "executed"
        elif len(applied) < len(guid_list):
            status = "partial"
        result = {
            "status": status,
            "material_id": material_id,
            "rhino_material_name": material["name"],
            "ue_material_slot": material["ue_material_slot"],
            "applied_count": len(applied),
            "requested_count": len(guid_list),
            "applied_guids": applied,
            "metadata_attached": bool(applied),
            "material_metadata_attached": bool(applied),
            "render_material_applied": True,
            "layer_path": layer_path,
            "layer_action": layer_action,
            "layer_changed_guids": layer_changed,
        }
        changed = native.get("changed_guids")
        if (isinstance(changed, list) and all(isinstance(g, str) and g in applied for g in changed)
                and len(changed) == len(set(changed))):
            result["changed_guids"] = changed
            result["changed_count"] = len(changed)
        if applied:
            result.update(floor=floor, structural_role=structural_role)
            if "construction_detail" in extra_strings:
                result["construction_detail"] = construction_detail
            if construction_system:
                result["construction_system"] = construction_system
            if category is not None:
                result["category"] = category
        if warnings:
            result["warnings"] = warnings
        return json.dumps(result)
