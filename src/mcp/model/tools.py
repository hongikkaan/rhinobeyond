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
        library = context.material_library
        materials = library.list(category=category, query=query)
        manifest = library.directory.absolute() / "manifest.json"
        setup = ""
        try:
            # Check the path itself so an existing symlink is not treated as an absent file.
            manifest.lstat()
        except FileNotFoundError:
            setup = (f'활성 라이브러리 폴더가 없으면 먼저 만들고, "{manifest}"에 '
                     'UTF-8(BOM 없음) JSON 파일 {"materials": []}을 새로 만든다. ')
        except OSError:
            setup = f'활성 라이브러리의 "{manifest}" 경로와 접근 권한을 먼저 확인한다. '
        guide = (
            f'{setup}재질을 추가하려면 활성 라이브러리의 "{manifest}"에서 materials[]에 JSON 객체를 추가한다. '
            'material_id(전체 배열에서 중복 금지), name, category, ue_material_slot은 비어 있지 않은 문자열이다. '
            'material_id와 category는 각각 Rhino 레이어 이름 한 부분으로 쓸 수 있어야 한다. '
            'base_color는 RGB 정수 3개(0..255), metallic, roughness, opacity는 각각 숫자(0..1)다. '
            '저장 후 beyond는 connect_04-disconnect tool로 해제하고 connect_02-session tool로 같은 문서에 다시 연결한다. '
            'RhinoTerminal은 /exit 후 같은 문서에서 almond를 다시 시작한다. '
            'model_04-list_materials tool의 query에 새 material_id를 넣어 정확히 일치하는 ID가 있는지 확인한다.'
        )
        payload = {
            "total": len(materials),
            "materials": select_records(materials, field_groups, {"material_id", "name", "category"}, GROUPS),
            "library_dir": str(library.directory),
            "next_step_guide": guide,
        }
        return json.dumps(select_fields(payload, field_groups, {"total", "materials", "next_step_guide"}, GROUPS))

    @public_tool(mcp, "model_01-assign_material", standalone=needs_document)
    def assign_material(
        guids: list[str],
        material_id: str,
        floor: str | list[str],
        structural_role: str,
        construction_detail: str | None = None,
        construction_system: str = "",
        category: str | None = None,
    ) -> str:
        """Apply a material and pass the validated role to Rhino, including a blank role."""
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

        extra_strings = {"Floor": floor or "", "structural_role": structural_role}
        # Omit missing details; an explicit empty string clears the value.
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
