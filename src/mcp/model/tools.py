"""Register model edits and material lookups."""
import json
import uuid

from pydantic import StrictBool

from rhinobeyond.managed_paths import bound_model_path
from rhinobeyond.model import face_edit, modeling_policy, modeling_setup
from rhinobeyond.query_output import query_output, select_fields, select_records, validate_field_groups
from rhinobeyond.standalone import needs_document
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload, script_result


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
        library = context.material_library
        materials = library.list(category=category, query=query)
        payload = {
            "total": len(materials),
            "materials": select_records(materials, field_groups, {"material_id", "name", "category"}, GROUPS),
            "library_dir": str(library.directory),
        }
        return json.dumps(select_fields(payload, field_groups, {"total", "materials"}, GROUPS))

    @public_tool(mcp, "model_01-assign_material", standalone=needs_document)
    def assign_material(
        guids: list[str],
        material_id: str,
        floor: str | list[str] = [],
        structural_role: str = "preserve_existing",
        construction_detail: str | None = None,
        construction_system: str | None = None,
        category: str | None = None,
    ) -> str:
        """Assign a material, preserving or replacing the role of each object."""
        if isinstance(floor, list):
            if any(not isinstance(item, str) for item in floor):
                return json.dumps({**error_payload(
                    "floor must be a string or an array of strings.",
                    error_code="invalid_arguments"), "mutation_state": "not_started"})
            floor_value: str | list[str] = list(floor)
        elif isinstance(floor, str):
            floor_value = floor
        else:
            return json.dumps({**error_payload(
                "floor must be a string or an array of strings.",
                error_code="invalid_arguments"), "mutation_state": "not_started"})

        if not isinstance(structural_role, str) or not structural_role.strip():
            return json.dumps({**error_payload(
                "structural_role must be a valid StructuralRole or 'preserve_existing'.",
                error_code="invalid_arguments"), "mutation_state": "not_started"})
        systems = getattr(getattr(context, "construction_library", None), "systems", None)
        if isinstance(systems, dict):
            allowed_roles = {"preserve_existing", "column", "beam", "frame", "support"} | {
                sys_row["category"] for sys_row in systems.values()
                if isinstance(sys_row, dict) and isinstance(sys_row.get("category"), str)
            }
            if structural_role not in allowed_roles:
                return json.dumps({**error_payload(
                    f"Unknown structural_role: {structural_role}. Allowed: {', '.join(sorted(allowed_roles))}",
                    error_code="invalid_arguments"), "mutation_state": "not_started"})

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

        # The native assignment contract preserves each existing role on blank input.
        role = "" if structural_role == "preserve_existing" else structural_role
        extra_strings = {"Floor": floor_value or "", "structural_role": role}
        # Omit missing details; an explicit empty string clears the value.
        if construction_detail is not None:
            extra_strings["construction_detail"] = construction_detail
        if construction_system is not None:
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
            result.update(floor=floor_value, structural_role=structural_role)
            if "construction_detail" in extra_strings:
                result["construction_detail"] = construction_detail
            if "construction_system" in extra_strings:
                result["construction_system"] = construction_system
            if category is not None:
                result["category"] = category
        if warnings:
            result["warnings"] = warnings
        return json.dumps(result)

    @public_tool(mcp, "model_02-update_metadata", standalone=needs_document, errors=True)
    def update_metadata(
        guids: list[str],
        name: str | None = None,
        floor: str | list[str] | None = None,
        structural_role: str | None = None,
        category: str | None = None,
        construction_system: str | None = None,
        construction_detail: str | None = None,
        clear_keys: list[str] | None = None,
        expected_model_path: str = "",
    ) -> str:
        """Update or strip object metadata without modifying render material or layer."""
        try:
            model_path = bound_model_path(expected_model_path)
        except ValueError as exc:
            return json.dumps({**error_payload(str(exc), error_code="invalid_arguments"),
                               "mutation_state": "not_started"})

        if not isinstance(guids, list) or not 1 <= len(guids) <= 4096:
            return json.dumps({**error_payload("guids must contain 1..4096 Rhino object GUIDs.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        guid_list = []
        for value in guids:
            try:
                identity = uuid.UUID(str(value))
                if not identity.int:
                    raise ValueError("empty GUID")
                guid = str(identity)
                if guid not in guid_list:
                    guid_list.append(guid)
            except (ValueError, TypeError, AttributeError):
                return json.dumps({**error_payload(f"Invalid Rhino object GUID: {value}",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})

        for field_name, field_value in (
            ("name", name),
            ("structural_role", structural_role),
            ("category", category),
            ("construction_system", construction_system),
            ("construction_detail", construction_detail),
        ):
            if field_value is not None and not isinstance(field_value, str):
                return json.dumps({**error_payload(f"{field_name} must be a string.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})

        if floor is not None:
            if not isinstance(floor, str) and (
                not isinstance(floor, list) or any(not isinstance(item, str) for item in floor)
            ):
                return json.dumps({**error_payload("floor must be a string or an array of strings.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})

        normalized_clear: list[str] = []
        if clear_keys is not None:
            if not isinstance(clear_keys, list) or any(not isinstance(k, str) or not k.strip() for k in clear_keys):
                return json.dumps({**error_payload("clear_keys must be an array of nonempty strings.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
            for key in clear_keys:
                if key not in normalized_clear:
                    normalized_clear.append(key)

        has_updates = any(v is not None for v in (
            name, floor, structural_role, category, construction_system, construction_detail
        ))
        if not has_updates and not normalized_clear:
            return json.dumps({**error_payload("Provide at least one metadata field to update or clear_keys.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})

        if floor is not None and "Floor" in normalized_clear:
            return json.dumps({**error_payload("Cannot both set floor and include Floor in clear_keys.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        lowered_clear = {key.lower() for key in normalized_clear}
        for key, value in (
            ("structural_role", structural_role),
            ("category", category),
            ("construction_system", construction_system),
            ("construction_detail", construction_detail),
        ):
            if value is not None and key in lowered_clear:
                return json.dumps({**error_payload(f"Cannot both set {key} and include it in clear_keys.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})

        if construction_system:
            system = context.construction_library.get(construction_system)
            if system is None:
                known = ", ".join(sorted(context.construction_library.systems)) or "none loaded"
                return json.dumps({**error_payload(f"Unknown construction_system: {construction_system}. Known: {known}",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})

        request_payload: dict[str, object] = {
            "type": "update_object_metadata",
            "expected_model_path": model_path,
            "guids": guid_list,
        }
        if name is not None:
            request_payload["name"] = name
        if floor is not None:
            request_payload["floor"] = floor
        if structural_role is not None:
            request_payload["structural_role"] = structural_role
        if category is not None:
            request_payload["category"] = category
        if construction_system is not None:
            request_payload["construction_system"] = construction_system
        if construction_detail is not None:
            request_payload["construction_detail"] = construction_detail
        if normalized_clear:
            request_payload["clear_keys"] = normalized_clear

        dispatched = False
        try:
            snapshot = json.loads(context._send_and_receive(b'{"type":"get_rhino_context","selection_limit":0}'))
            if not isinstance(snapshot, dict) or snapshot.get("status") not in ("success", "error"):
                raise ValueError("Bridge returned an invalid context response.")
            if snapshot["status"] == "error":
                return json.dumps(snapshot)
            if snapshot.get("capabilities", {}).get("object_metadata_edit") != 1:
                return json.dumps({**error_payload(
                    "Load a Bridge with object_metadata_edit=1 before updating object metadata.",
                    error_code="unsupported_object_metadata_edit"), "mutation_state": "not_started"})
            dispatched = True
            response = json.loads(context._send_and_receive(json.dumps(request_payload).encode("utf-8")))
            if not isinstance(response, dict):
                raise ValueError("Bridge returned an invalid metadata update response.")
        except Exception as exc:
            return json.dumps({**error_payload(
                f"Could not confirm metadata update: {exc}. Inspect Rhino before retrying.",
                error_code="object_metadata_edit_unconfirmed" if dispatched else "object_metadata_edit_not_started"),
                "mutation_state": "unknown" if dispatched else "not_started"})

        if response.get("status") != "success":
            return json.dumps(response, ensure_ascii=False)
        if response.get("result_error"):
            return json.dumps({**script_result(response),
                               "message": "Metadata update ran but its result could not be returned. Inspect Rhino before retrying."},
                              ensure_ascii=False)
        native = response.get("result")
        applied = native.get("applied_guids") if isinstance(native, dict) else None
        changed = native.get("changed_guids") if isinstance(native, dict) else None
        cleared = native.get("cleared_keys") if isinstance(native, dict) else None
        missing = native.get("missing_guids") if isinstance(native, dict) else None
        if (not isinstance(applied, list) or not isinstance(changed, list)
                or not isinstance(cleared, list) or not isinstance(missing, list)):
            return json.dumps({**error_payload(
                "Metadata update returned an incomplete result. Inspect Rhino before retrying.",
                error_code="object_metadata_edit_result_unavailable"), "mutation_state": "unknown"})

        status = "partial" if (applied and missing) else "executed"
        return json.dumps({
            "status": status,
            "applied_guids": applied,
            "changed_guids": changed,
            "cleared_keys": cleared,
            "missing_guids": missing,
        }, ensure_ascii=False)
