"""Scene and Holon tools on the current project and document."""
import json
from typing import Literal

from pydantic import StrictBool, StrictInt

from rhinobeyond.managed_paths import bound_model_path
from rhinobeyond.query_output import compact_ack, query_output, select_fields, select_records, validate_field_groups
from rhinobeyond.scene.document import capabilities, observe_objects, observe_scene_groups, send_component_request
from rhinobeyond.scene.holons import MEANING_OMITTED, MEMBERSHIP_MISMATCH
from rhinobeyond.scene.output import GROUPS, holon_output, project_holon
from rhinobeyond.store_common import ComponentReconciliationError
from rhinobeyond.standalone import needs_document
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload


MAX_FOCUS_BYTES = 256 * 1024
ACK_FIELDS = {"scene_id", "revision", "scene_revisions"}
SCENE_GROUPS = {
    "scope": {"file_name", "units", "model_path"},
    "state": {"revision"},
    "geometry": {"bounds_mm", "component_id"},
    "audit": {"created_at", "updated_at", "observed_at"},
}


def component_error(exc: Exception) -> str:
    result = error_payload(str(exc))
    result.update(getattr(exc, "native_result", {}))
    if isinstance(exc, ComponentReconciliationError):
        result.update(error_code="component_reconciliation_required", requires_reconciliation=True,
                      component_id=exc.component_id, expected_model_path=exc.model_path)
    return json.dumps(result, ensure_ascii=False)


def _related_sync_hint(exc, holon_id):
    related = sorted(set(getattr(exc, 'related_component_ids', ())) - {holon_id})
    return ' Also synchronize the affected Holons: ' + ', '.join(related) + '.' if related else ''


def _live_needs_doc(arguments):
    return needs_document(arguments) if arguments.get("live") else None


def register(mcp, context):
    def observe(request):
        return send_component_request(context._send_and_receive, request)

    def _group_observation(model, ids, **recovery):
        return observe_scene_groups(observe, model, ids, **recovery)

    def _display_deferred():
        # A display-only ExecuteAction can hide the intended Undo or invalidate Redo.
        return dict(status='not_applied', message='Rhino Scene names were not written to preserve document Undo/Redo.')

    def _component_ack(component: dict) -> dict:
        return {key: component[key] for key in (
            "component_id", "rhino_group_id", "status", "availability", "object_count", "live_verified",
        ) if key in component}

    @public_tool(mcp, "scene_13-upsert_holon", standalone=needs_document)
    @holon_output
    def upsert_ontological_holon(
        name: str | None = None,
        object_ids: list[str] | None = None,
        expected_model_path: str = "",
        holon_id: str = "",
        rhino_group_id: str = "",
        child_holon_ids: list[str] | None = None,
        meaning: str | None = MEANING_OMITTED,
    ) -> str:
        try:
            model = bound_model_path(expected_model_path)
            component = context.retrieval_store.upsert_component(
                model_path=model, name=name, object_ids=object_ids,
                component_id=holon_id, rhino_group_id=rhino_group_id,
                native_apply=observe, child_component_ids=child_holon_ids, meaning=meaning,
            )
            return json.dumps({"status": "success", "component": _component_ack(component),
                               "display_sync": _display_deferred()}, ensure_ascii=False)
        except Exception as exc:
            result = json.loads(component_error(exc))
            if result.get('error_code') == MEMBERSHIP_MISMATCH:
                result['message'] += _related_sync_hint(exc, holon_id)
            return json.dumps(result, ensure_ascii=False)

    @public_tool(mcp, "scene_05-get_holon", standalone=_live_needs_doc, annotations={'readOnlyHint': True, 'destructiveHint': False}, errors=True)
    @query_output
    @holon_output
    def get_ontological_holon(holon_id: str, live: bool = False, include_ids: StrictBool = False,
                             recursive: StrictBool = False, field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, GROUPS)
        try:
            component = context.retrieval_store.get_component(
                holon_id, live=live, native_inspect=observe if live else None,
            )
            if component is None:
                raise KeyError(f"Unknown component_id: {holon_id}")
            if not recursive:
                component = {key: value for key, value in component.items()
                             if key not in {"effective_objects", "effective_object_ids"}}
            result = {"status": "success", "component": project_holon(component, field_groups)}
            result["component"]["meaning"] = component["meaning"]
            return json.dumps(result, ensure_ascii=False)
        except Exception as exc:
            return component_error(exc)

    @public_tool(mcp, "scene_08-list_holons", annotations={'readOnlyHint': True, 'destructiveHint': False})
    @query_output
    @holon_output
    def list_ontological_holons(expected_model_path: str = "", include_ids: StrictBool = False,
                               scene_id: str = "", recursive: StrictBool = False,
                               field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, GROUPS)
        try:
            components = context.retrieval_store.list_components(expected_model_path, scene_id=scene_id, recursive=recursive)
            return json.dumps({"status": "success", "components": [project_holon(item, field_groups) for item in components],
                               "total": len(components), "live_verified": False}, ensure_ascii=False)
        except Exception as exc:
            return component_error(exc)

    @public_tool(mcp, "scene_11-sync_holon", standalone=needs_document)
    @holon_output
    def sync_ontological_holon(holon_id: str = "", expected_model_path: str = "", rhino_group_id: str = "",
                              holon_ids: list[str] | None = None, scene_id: str = "",
                              prune_missing_objects: StrictBool = False) -> str:
        try:
            if type(prune_missing_objects) is not bool:
                raise ValueError("prune_missing_objects must be a boolean.")
            if holon_id and holon_ids is not None:
                raise ValueError("Use component_id or component_ids, not both.")
            if scene_id and (holon_id or holon_ids is not None):
                raise ValueError("Use a Component target or a Scene scope, not both.")
            if prune_missing_objects and (holon_id or holon_ids is not None):
                raise ValueError("prune_missing_objects requires scene_id or full-document sync.")
            if rhino_group_id:
                rhino_group_id = context.retrieval_store._component_guid(rhino_group_id)
                existing = context.retrieval_store.get_component(holon_id)
                if not holon_id or (existing and existing["rhino_group_id"] != rhino_group_id):
                    raise ValueError("The supplied group GUID does not match the existing Component binding.")
            model = bound_model_path(expected_model_path)
            result = context.retrieval_store.align_components(
                model_path=model,
                component_ids=[holon_id] if holon_id else holon_ids,
                scene_id=scene_id, native_inspect=observe,
                expected_groups={holon_id: rhino_group_id} if rhino_group_id else None, native_groups=_group_observation)
            if prune_missing_objects:
                pruned = context.retrieval_store.prune_missing_scene_objects(
                    model, scene_id=scene_id, native_objects=_observe,
                )
                result["pruned_object_ids"] = pruned["pruned_object_ids"]
                if pruned["scene_revisions"]:
                    result["scene_revisions"].update(pruned["scene_revisions"])
                    result["changed"] = result.get("changed", 0) + len(pruned["scene_revisions"])
            result['display_sync'] = _display_deferred()
            if holon_id:
                component = context.retrieval_store.get_component(holon_id)
                failed = any(isinstance(problem, dict) and problem.get("component_id") == holon_id
                             for problem in result["problems"])
                if component and not failed:
                    result["component"] = _component_ack(dict(component, live_verified=True))
            return json.dumps(result, ensure_ascii=False)
        except Exception as exc:
            return component_error(exc)

    @public_tool(mcp, "scene_09-remove_holon", standalone=needs_document, annotations={'destructiveHint': False})
    @holon_output
    def remove_ontological_holon(holon_id: str) -> str:
        try:
            component = context.retrieval_store.unregister_component(holon_id, native_apply=observe)
            return json.dumps({"status": "success", "component": _component_ack(component)}, ensure_ascii=False)
        except Exception as exc:
            return component_error(exc)

    @public_tool(mcp, "scene_14-change_holon_membership", standalone=needs_document)
    @holon_output
    def change_ontological_holon_membership(scene_id: str, holon_id: str,
                                            operation: Literal['add', 'remove'], expected_model_path: str = '') -> str:
        try:
            model = bound_model_path(expected_model_path)
            result = context.retrieval_store.change_component_membership(
                model, holon_id, scene_id, operation, native_apply=observe,
            )
        except Exception as exc:
            result = json.loads(component_error(exc))
            if isinstance(exc, ComponentReconciliationError):
                result['mutation_applied'] = None
            if result.get('requires_reconciliation') or result.get('error_code') == MEMBERSHIP_MISMATCH:
                result.update(component_id=holon_id, next_step_guide={
                    'tool': 'scene_11-sync_holon', 'arguments': {'holon_id': holon_id},
                    'reason': 'Check this document registration before editing Scene membership again.'
                              + _related_sync_hint(exc, holon_id),
                })
            return json.dumps(result, ensure_ascii=False)
        return json.dumps(dict(status='success', **result, display_sync=_display_deferred(), next_step_guide={
            'tool': 'scene_04-get', 'arguments': {'scene_id': result['scene_id']},
            'reason': 'Read the updated Scene and its direct Holon links.',
        }), ensure_ascii=False)

    @public_tool(mcp, "scene_03-focus_holons", standalone=needs_document, annotations={'destructiveHint': False})
    @holon_output
    def focus_holons(holon_ids: list[str]) -> str:
        try:
            model_path = context.retrieval_store._component_model_path(bound_model_path(""))
            if (not isinstance(holon_ids, list) or not 1 <= len(holon_ids) <= 32
                    or any(not isinstance(value, str) or not value.strip() for value in holon_ids)
                    or len(set(holon_ids)) != len(holon_ids)):
                raise ValueError("component_ids must contain 1 to 32 distinct Component handles.")
            request = {"type": "component_operation", "action": "focus",
                       "expected_model_path": model_path, "component_ids": holon_ids}
            payload = json.dumps(request, allow_nan=False).encode("utf-8")
            if len(payload) > MAX_FOCUS_BYTES:
                raise ValueError("Component operation request exceeds 256 KiB.")
        except (ValueError, TypeError, KeyError) as exc:
            return json.dumps({"status": "error", "error_code": "invalid_arguments",
                               "mutation_applied": False, "message": str(exc)})
        try:
            if capabilities(context._send_and_receive).get("component_operations") != 1:
                raise ValueError('Load a Bridge with component_operations=1 before using Holon helpers.')
        except Exception as exc:
            return json.dumps({"status": "error", "error_code": "unsupported_component_operations",
                               "mutation_applied": False, "message": str(exc)})
        # After this point a focus timeout cannot certify that Rhino was not changed.
        try:
            response = context._send_and_receive(payload)
            if len(response.encode("utf-8")) > MAX_FOCUS_BYTES:
                raise ValueError("Component operation response exceeds 256 KiB.")
            result = json.loads(response)
            if not isinstance(result, dict):
                raise ValueError("Native Component helper returned a non-object response.")
            return json.dumps(result, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"status": "error", "error_code": "component_operation_bridge_error",
                               "message": str(exc), "requires_reconciliation": True,
                               "mutation_applied": None})

    @public_tool(mcp, "scene_07-list", annotations={'readOnlyHint': True, 'destructiveHint': False})
    @query_output
    @holon_output
    def list_design_scenes(name: str = "", file_name: str = "", limit: StrictInt = 50,
                           offset: StrictInt = 0,
                           field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, SCENE_GROUPS)
        try:
            result = context.retrieval_store.list_scenes(name, file_name, limit, offset)
            result["scenes"] = select_records(result["scenes"], field_groups, {"scene_id", "name", "description"}, SCENE_GROUPS)
            return json.dumps({"status": "success", **result}, ensure_ascii=False)
        except ValueError as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))

    @public_tool(mcp, "scene_02-create")
    @holon_output
    def create_design_scene(name: str, units: str = "mm", file_name: str = "", description: str = "") -> str:
        try:
            return json.dumps({
                "status": "success",
                "scene": compact_ack(context.retrieval_store.create_scene(
                    name=name, units=units, file_name=file_name, description=description), ACK_FIELDS),
            })
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))

    @public_tool(mcp, "scene_04-get")
    @query_output
    @holon_output
    def get_design_scene(scene_id: str, field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, SCENE_GROUPS)
        scene = context.retrieval_store.get_scene(scene_id)
        if not scene:
            return json.dumps(error_payload(f"Unknown scene_id: {scene_id}"))
        return json.dumps({"status": "success", "scene": select_fields(scene, field_groups,
            {"name", "description", "units", "revision", "components", "objects", "direct_objects", "direct_holons", "direct_group_ids"},
            SCENE_GROUPS)})

    @public_tool(mcp, "scene_12-update")
    @holon_output
    def update_design_scene(scene_id: str, file_name: str | None = None,
                            name: str | None = None, description: str | None = None) -> str:
        try:
            scene = context.retrieval_store.update_scene(scene_id, file_name, name=name, description=description)
            result = {"status": "success", "scene": compact_ack(scene, ACK_FIELDS)}
            if name is not None:
                try:
                    bound_model_path('')
                    result['display_sync'] = _display_deferred()
                except ValueError:
                    result['display_sync'] = {'status': 'not_connected'}
            return json.dumps(result)
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))

    def _observe(model_path, ids):
        return observe_objects(context._send_and_receive, model_path, ids)

    def _change_scene_members(scene_id, object_ids, group_ids, expected_model_path, *, operation):
        try:
            if not object_ids and not group_ids:
                raise ValueError('Provide object_ids or group_ids.')
            model = bound_model_path(expected_model_path)
            result = context.retrieval_store.change_scene_objects(scene_id, model, object_ids or [],
                operation == 'add', observe, _observe, group_ids=group_ids, native_groups=_group_observation)
            return json.dumps({"status": "success", **result, "display_sync": _display_deferred()})
        except Exception as exc:
            return component_error(exc)

    @public_tool(mcp, "scene_01-add_objects", standalone=needs_document, errors=True)
    def add_scene_objects(scene_id: str, object_ids: list[str] | None = None, expected_model_path: str = "",
                          group_ids: list[str] | None = None) -> str:
        return _change_scene_members(scene_id, object_ids, group_ids, expected_model_path, operation='add')

    @public_tool(mcp, "scene_10-remove_objects", standalone=needs_document, errors=True)
    def remove_scene_objects(scene_id: str, object_ids: list[str] | None = None, expected_model_path: str = "",
                             group_ids: list[str] | None = None) -> str:
        return _change_scene_members(scene_id, object_ids, group_ids, expected_model_path, operation='remove')

    @public_tool(mcp, "scene_06-get_objects", standalone=needs_document, annotations={'readOnlyHint': True, 'destructiveHint': False}, errors=True)
    @query_output
    @holon_output
    def get_scene_objects(scene_id: str, include_ids: StrictBool = False,
                          field_groups: list[str] | None = None, limit: StrictInt = 50,
                          offset: StrictInt = 0, expected_model_path: str = "") -> str:
        validate_field_groups(field_groups, SCENE_GROUPS)
        try:
            if type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or offset < 0:
                return json.dumps(error_payload("limit must be 1–200 and offset non-negative.", error_code="invalid_arguments"))
            model_path = bound_model_path(expected_model_path)
            missing_ids: list[str] = []
            objects = context.retrieval_store.scene_objects(
                scene_id, model_path, observe, _observe,
                native_groups=_group_observation, missing_out=missing_ids,
            )
            selected = select_records(objects[offset:offset + limit], field_groups,
                                      {"rhino_guid", "name", "object_type"}, SCENE_GROUPS)
            payload = {
                "status": "success", "scene_id": scene_id, "objects": selected,
                "total": len(objects), "limit": limit, "offset": offset,
                "truncated": offset + len(selected) < len(objects), "live_verified": True, "model_path": model_path,
            }
            if missing_ids:
                payload["missing_object_ids"] = missing_ids
                payload["stale_membership_count"] = len(missing_ids)
            return json.dumps(payload, ensure_ascii=False)
        except Exception as exc:
            return component_error(exc)
