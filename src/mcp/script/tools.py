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
_PRESETS_ROOT = Path(__file__).resolve().parent / "presets"
_CS_PRESET_MARKER = '/*__PRESET_PARAMS_JSON__*/"{}"'
_PY_PRESET_MARKER = '__PRESET_PARAMS_JSON__ = "{}"'


def _inject_preset_params(source: str, preset_params: dict[str, object]) -> str:
    compact = json.dumps(preset_params, ensure_ascii=False, allow_nan=False)
    # Encode as a valid JSON string literal so both C# and Python parse it identically.
    literal = json.dumps(compact, ensure_ascii=False)
    if _CS_PRESET_MARKER in source:
        return source.replace(_CS_PRESET_MARKER, literal, 1)
    if _PY_PRESET_MARKER in source:
        return source.replace(_PY_PRESET_MARKER, f"__PRESET_PARAMS_JSON__ = {literal}", 1)
    raise ValueError("Preset script does not expose a PRESET_PARAMS_JSON placeholder.")


def _resolve_preset_path(raw_path: str) -> Path:
    rel = raw_path[len("preset:"):].strip().replace("\\", "/")
    if not rel or rel.startswith("/") or ".." in rel.split("/"):
        raise ValueError("preset: path must be a clean relative path under script/presets (no '..').")
    presets_root = _PRESETS_ROOT.resolve()
    candidate = (presets_root / rel).resolve()
    if not candidate.is_relative_to(presets_root) or candidate == presets_root:
        raise ValueError("preset: path escapes the built-in presets directory.")
    for part in (presets_root / rel, *(presets_root / rel).parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise ValueError("preset: path cannot traverse filesystem links.")
        if part.resolve() == presets_root:
            break
    return candidate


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
    if raw_path.startswith("preset:"):
        resolved = _resolve_preset_path(raw_path)
    else:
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
            presets_root = _PRESETS_ROOT.resolve()
            if presets_root.is_dir():
                allowed_roots.append(presets_root)
            allowed_roots.extend(_allowed_temp_roots())
            resolved_candidate = candidate.resolve()
            owner_root = next((root for root in allowed_roots if resolved_candidate.is_relative_to(root)), None)
            if owner_root is None:
                raise ValueError("script_path must stay inside the managed project, built-in presets, or temp directory.")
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
        preset_params: dict[str, object] | None = None,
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
        if preset_params is not None and not isinstance(preset_params, dict):
            return json.dumps({**error_payload("preset_params must be a JSON object.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        if preset_params is not None and not has_path:
            return json.dumps({**error_payload("preset_params requires script_path (e.g. preset:<category>/<file>).",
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
                if preset_params is not None:
                    source = _inject_preset_params(source, preset_params)
                if '/*__DEFAULT_PAT_DIR_JSON__*/""' in source:
                    pat_dir = str(Path(__file__).resolve().parent.parent / "drawing" / "patterns")
                    source = source.replace(
                        '/*__DEFAULT_PAT_DIR_JSON__*/""',
                        json.dumps(pat_dir, ensure_ascii=False),
                        1,
                    )
            except (OSError, UnicodeDecodeError, ValueError, TypeError) as exc:
                return json.dumps({**error_payload(str(exc), error_code="invalid_arguments"),
                                   "mutation_state": "not_started"})

        if language == "command":
            # A document-bound script cannot follow a change of active model.
            # Check direct macros only, after resolving script_path as well.
            words = source.lstrip("! \t\r\n").casefold().split(maxsplit=2)
            option = words[1].lstrip("_") if len(words) > 1 else ""
            if (words and words[0].lstrip("_-.") == "worksession"
                    and option in {"", "current", "active", "open", "pause"}):
                return json.dumps({**error_payload(
                    "Worksession 입력 대기 또는 활성 문서 전환 명령은 연결된 스크립트에서 실행할 수 없습니다. "
                    "현재 문서와 참조는 context_04-get_project_info tool의 project 옵션으로 조회하세요. "
                    "전환할 때는 작업을 저장하고 connect_04-disconnect tool로 연결을 해제하세요.",
                    error_code="invalid_arguments"), "mutation_state": "not_started"}, ensure_ascii=False)

        execute = getattr(context, "_execute_rhinocode", None)
        if execute is None:
            return json.dumps({**error_payload(
                "RhinoCode execution requires a bound Almond runtime and StartScriptServer in its Rhino.",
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
