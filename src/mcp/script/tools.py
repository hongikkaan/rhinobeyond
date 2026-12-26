"""Run public RhinoCode and save the selected document through its Bridge."""
import json

from pydantic import StrictBool, StrictInt

from rhinobeyond.managed_paths import bound_model_path
from rhinobeyond.script.output import format_rhino_execution
from rhinobeyond.script.source import prepare_source
from rhinobeyond.standalone import needs_document
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload


def register(mcp, context):
    @public_tool(mcp, "script_02-run_rhino", standalone=needs_document)
    def execute_rhino_script(
        script: str = "",
        script_path: str = "",
        language: str = "python",
        timeout_seconds: StrictInt = 60,
        compact_output: StrictBool = False,
        preset_params: dict[str, object] | None = None,
    ) -> str:
        try:
            source = prepare_source(script, script_path, language, timeout_seconds, compact_output, preset_params)
        except (OSError, ValueError, TypeError) as exc:
            return json.dumps({**error_payload(str(exc), error_code="invalid_arguments"),
                               "mutation_state": "not_started"}, ensure_ascii=False)

        execute = getattr(context, "_execute_rhinocode", None)
        if execute is None:
            return json.dumps({**error_payload(
                "RhinoCode execution requires a bound RhinoBeyond runtime and StartScriptServer in its Rhino.",
                error_code="rhinocode_unavailable"), "mutation_state": "not_started"})
        # All public source runs in ScriptEditor. Private native recipes use
        # their own sender and are not callers of this public tool.
        try:
            response = execute(source, "csharp-script" if language == "csharp" else language, timeout_seconds)
        except json.JSONDecodeError as exc:
            return json.dumps({
                **error_payload(
                    f"Rhino script execution returned an empty or invalid JSON response: {exc}",
                    error_code="empty_script_response",
                ),
                "mutation_state": "unknown",
                "requires_reconciliation": True,
            }, ensure_ascii=False)
        if response is None or response == "":
            return json.dumps({
                **error_payload(
                    "Rhino script execution returned an empty response.",
                    error_code="empty_script_response",
                ),
                "mutation_state": "unknown",
                "requires_reconciliation": True,
            }, ensure_ascii=False)
        return json.dumps(format_rhino_execution(response, compact_output=compact_output), ensure_ascii=False)

    @public_tool(mcp, "script_04-save_document", standalone=needs_document, annotations={'destructiveHint': False})
    def save_rhino_document() -> str:
        try:
            model_path = bound_model_path()
            snapshot = json.loads(context._send_and_receive(json.dumps({
                "type": "get_rhino_context", "sections": [], "selection_limit": 0,
            }).encode("utf-8")))
            if not isinstance(snapshot, dict) or snapshot.get("status") != "success":
                raise ValueError("Could not verify the document-save capability.")
            if snapshot.get("capabilities", {}).get("document_save") != 1:
                return json.dumps({**error_payload(
                    "This Bridge does not support noninteractive document saving.",
                    error_code="unsupported_document_save"), "saved": False})
        except Exception as exc:
            return json.dumps({**error_payload(str(exc), error_code="save_not_started"), "saved": False})
        try:
            result = json.loads(context._send_and_receive(json.dumps({
                "type": "save_rhino_document", "expected_model_path": model_path,
            }).encode("utf-8")))
            if isinstance(result, dict) and result.get("status") == "error":
                return json.dumps(result, ensure_ascii=False)
            if (not isinstance(result, dict) or result.get("status") != "success"
                    or result.get("saved") is not True or type(result.get("modified")) is not bool):
                raise ValueError("The Bridge did not return a confirmed save result.")
            return json.dumps(result, ensure_ascii=False)
        except Exception as exc:
            return json.dumps({**error_payload(str(exc), error_code="save_result_unconfirmed"),
                               "saved": None, "requires_reconciliation": True})
