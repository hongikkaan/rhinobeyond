"""Fixed observations of nested blocks, model objects and document state."""
import json

from fastmcp.tools import ToolResult
from pydantic import StrictBool, StrictInt

from rhinobeyond.inspect import object_queries
from rhinobeyond.inspect.context_query import query as query_document
from rhinobeyond.inspect.object_inputs import ObjectFilters, ObjectResultMode, ObjectScope
from rhinobeyond.managed_paths import bound_model_path
from rhinobeyond.query_output import query_output
from rhinobeyond.standalone import needs_document
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload


def register(mcp, context):
    @public_tool(mcp, "inspect_01-analyze_nested_blocks", standalone=needs_document, annotations={'readOnlyHint': True, 'destructiveHint': False}, errors=True)
    @query_output
    def analyze_block_reculviely(mode: str, options: dict, expected_model_path: str = "", include_ids: StrictBool = False) -> str:
        try:
            expected_model_path = bound_model_path(expected_model_path)
        except ValueError as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))
        if (mode not in ("outline", "resolve-block")
                or not isinstance(options, dict) or not isinstance(expected_model_path, str)
                or not expected_model_path.strip()):
            return json.dumps(error_payload(
                "outline or resolve-block, an options object and expected_model_path are required.",
                error_code="invalid_arguments",
            ))
        fields = options.get("field_groups")
        if mode == "outline" and "field_groups" in options and (
                not isinstance(fields, list) or not fields or
                any(not isinstance(group, str) or group not in ("summary", "objects", "annotations", "transforms") for group in fields)):
            return json.dumps(error_payload(
                "outline field_groups must be a nonempty array of summary, objects, annotations or transforms.",
                error_code="invalid_arguments"))
        try:
            payload = json.dumps({"type": "analyze_block_reculviely", "mode": mode, "options": options,
                                  "expected_model_path": expected_model_path}, allow_nan=False).encode("utf-8")
            if len(payload) > 262144:
                raise ValueError("Block analysis request exceeds 256 KiB; narrow the request.")
        except (TypeError, ValueError) as exc:
            return json.dumps(error_payload(
                str(exc),
                error_code="invalid_arguments",
            ))
        try:
            # Older observation-capable Bridges route unknown request types into ScriptExecutor.
            context_response = context._send_and_receive(b'{"type":"get_rhino_context","selection_limit":0}')
            snapshot = json.loads(context_response)
            if not isinstance(snapshot, dict) or snapshot.get("status") not in ("success", "error"):
                raise ValueError("Bridge returned an invalid context response.")
            if snapshot["status"] == "error":
                return context_response
            if snapshot.get("capabilities", {}).get("block_analysis") != 1:
                return json.dumps(error_payload(
                    'Load a Bridge with block_analysis=1 before analyzing blocks.',
                    error_code="unsupported_block_analysis",
                ))
            return context._send_and_receive(payload)
        except Exception as exc:
            return json.dumps(error_payload(
                f"Could not analyze the live Rhino block: {exc}",
                error_code="bridge_error",
            ))

    @public_tool(mcp, "inspect_02-get_objects", standalone=needs_document, annotations={'readOnlyHint': True, 'destructiveHint': False})
    def get_objects(scope: ObjectScope = "current", object_ids: list[str] | None = None,
                          filters: ObjectFilters | None = None, include_geometry: StrictBool = False,
                          offset: StrictInt = 0, limit: StrictInt = 50,
                          expected_model_path: str = "", include_ids: StrictBool = False,
                          result_mode: ObjectResultMode = "objects", fields: list[str] | None = None,
                          face_offset: StrictInt = 0, face_limit: StrictInt = 128,
                          expected_geometry_crcs: dict[str, StrictInt] | None = None,
                          group_ids: list[str] | None = None, selected: StrictBool = False,
                          inside_window: StrictBool = False, recursive: StrictBool = False,
                          depth: StrictInt = 1, expected_snapshot: str = "") -> str | ToolResult:
        return object_queries.query(context._send_and_receive, scope=scope,
                                    ids=object_ids,
                                    filters={} if filters is None else filters,
                                    include_geometry=include_geometry, offset=offset, limit=limit,
                                    expected_model_path=expected_model_path, result_mode=result_mode,
                                    fields=fields, face_offset=face_offset, face_limit=face_limit,
                                    expected_geometry_crcs=expected_geometry_crcs, include_ids=include_ids,
                                    group_ids=group_ids, selected=selected, inside_window=inside_window,
                                    recursive=recursive, depth=depth, expected_snapshot=expected_snapshot)

    @public_tool(mcp, "inspect_03-get_document_context", standalone=needs_document, annotations={'readOnlyHint': True, 'destructiveHint': False})
    def get_rhino_context(sections: list[str] | None = None, include_ids: StrictBool = False,
                          include_editor_details: StrictBool = False) -> str | ToolResult:
        return query_document(context._send_and_receive, sections, include_ids, include_editor_details)
