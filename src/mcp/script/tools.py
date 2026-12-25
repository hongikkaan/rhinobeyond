"""Run public RhinoCode and save the selected document through its Bridge."""
import json
import os
from pathlib import Path
import sys
import tempfile

from pydantic import StrictBool, StrictInt

from almond_mcp.managed_paths import bound_model_path, project_path
from almond_mcp.script.output import format_rhino_execution
from almond_mcp.standalone import needs_document
from almond_mcp.tool_declarations import public_tool
from almond_mcp.tool_response import error_payload


_SCRIPT_SOURCE_LIMIT = 262144


def _allowed_temp_roots() -> list[Path]:
    candidates: list[str] = [tempfile.gettempdir()]
    for key in ("TEMP", "TMP", "TMPDIR"):
        value = os.environ.get(key)
        if value:
            candidates.append(value)
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(str(Path(local_app_data) / "Temp"))
    roots: list[Path] = []
    for item in candidates:
        try:
            resolved = Path(item).resolve()
        except OSError:
            continue
        if resolved not in roots:
            roots.append(resolved)
    return roots


def _read_script_path(raw_path: str) -> str:
    if "\x00" in raw_path:
        raise ValueError("script_path contains a null byte.")
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        if not os.environ.get("ALMOND_PROJECT_ROOT"):
            raise ValueError("Relative script_path requires ALMOND_PROJECT_ROOT.")
        resolved = project_path(raw_path)
    else:
        allowed_roots: list[Path] = []
        project_root = os.environ.get("ALMOND_PROJECT_ROOT")
        if project_root:
            allowed_roots.append(Path(project_root).resolve())
        allowed_roots.extend(_allowed_temp_roots())
        resolved_candidate = candidate.resolve()
        owner_root = next((root for root in allowed_roots if resolved_candidate.is_relative_to(root)), None)
        if owner_root is None:
            raise ValueError("script_path must stay inside the managed project or temp directory.")
        for part in (candidate, *candidate.parents):
            if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
                raise ValueError("script_path cannot traverse filesystem links.")
            if part.resolve() == owner_root:
                break
        resolved = resolved_candidate
    if not resolved.is_file():
        raise ValueError(f"script_path does not exist or is not a file: {raw_path}")
    if resolved.stat().st_size > _SCRIPT_SOURCE_LIMIT:
        raise ValueError("script_path file exceeds 262144 bytes.")
    raw = resolved.read_bytes()
    encodings = ("utf-8-sig", "cp949", "mbcs") if sys.platform == "win32" else ("utf-8-sig", "cp949")
    source = None
    last_error = None
    for encoding in encodings:
        try:
            source = raw.decode(encoding)
            break
        except UnicodeDecodeError as exc:
            last_error = exc
    if source is None:
        assert last_error is not None
        raise last_error
    if not source.strip():
        raise ValueError("script_path file must not be empty.")
    return source


def register(mcp, context):
    @public_tool(mcp, "script_02-run_rhino", standalone=needs_document)
    def execute_rhino_script(
        script: str = "",
        script_path: str = "",
        language: str = "python",
        timeout_seconds: StrictInt = 60,
        compact_output: StrictBool = False,
    ) -> str:
        if not isinstance(script, str) or not isinstance(script_path, str):
            return json.dumps({**error_payload("script and script_path must be strings.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        has_script = bool(script.strip())
        has_path = bool(script_path.strip())
        if has_script and has_path:
            return json.dumps({**error_payload("Provide either script or script_path, not both.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        if not has_script and not has_path:
            return json.dumps({**error_payload("script or script_path must be nonempty.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        if not isinstance(language, str) or language not in {"csharp", "python", "python2", "csharp-script", "command"}:
            return json.dumps({**error_payload(
                "language must be csharp, python, python2, csharp-script or command.",
                error_code="invalid_arguments"), "mutation_state": "not_started"})
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 600:
            return json.dumps({**error_payload("timeout_seconds must be an integer from 1 to 600.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        if type(compact_output) is not bool:
            return json.dumps({**error_payload("compact_output must be a boolean.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})

        source = script
        if has_path:
            try:
                source = _read_script_path(script_path)
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                return json.dumps({**error_payload(str(exc), error_code="invalid_arguments"),
                                   "mutation_state": "not_started"})

        execute = getattr(context, "_execute_rhinocode", None)
        if execute is None:
            return json.dumps({**error_payload(
                "RhinoCode execution requires a bound Almond runtime and StartScriptServer in its Rhino.",
                error_code="rhinocode_unavailable"), "mutation_state": "not_started"})
        # All public source runs in ScriptEditor. Private native recipes use
        # their own sender and are not callers of this public tool.
        response = execute(source, "csharp-script" if language == "csharp" else language, timeout_seconds)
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
