"""Validate public script inputs and prepare source without executing it."""
import json
import os
from pathlib import Path
import sys
import tempfile

from rhinobeyond.managed_paths import project_path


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
            if not os.environ.get("RHINOBEYOND_PROJECT_ROOT"):
                raise ValueError("Relative script_path requires RHINOBEYOND_PROJECT_ROOT.")
            resolved = project_path(raw_path)
        else:
            allowed_roots: list[Path] = []
            project_root = os.environ.get("RHINOBEYOND_PROJECT_ROOT")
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


def prepare_source(script, script_path, language, timeout_seconds, compact_output, preset_params) -> str:
    if not isinstance(script, str) or not isinstance(script_path, str):
        raise ValueError("script and script_path must be strings.")
    has_script = bool(script.strip())
    has_path = bool(script_path.strip())
    if has_script and has_path:
        raise ValueError("Provide either script or script_path, not both.")
    if not has_script and not has_path:
        raise ValueError("script or script_path must be nonempty.")
    if preset_params is not None and not isinstance(preset_params, dict):
        raise ValueError("preset_params must be a JSON object.")
    if preset_params is not None and not has_path:
        raise ValueError("preset_params requires script_path (e.g. preset:<category>/<file>).")
    if not isinstance(language, str) or language not in {"csharp", "python", "python2", "csharp-script", "command"}:
        raise ValueError("language must be csharp, python, python2, csharp-script or command.")
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 600:
        raise ValueError("timeout_seconds must be an integer from 1 to 600.")
    if type(compact_output) is not bool:
        raise ValueError("compact_output must be a boolean.")

    source = script
    if has_path:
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

    if language == "command":
        # A document-bound script cannot follow a change of active model.
        # Check direct macros only, after resolving script_path as well.
        words = source.lstrip("! \t\r\n").casefold().split(maxsplit=2)
        option = words[1].lstrip("_") if len(words) > 1 else ""
        if (words and words[0].lstrip("_-.") == "worksession"
                and option in {"", "current", "active", "open", "pause"}):
            raise ValueError(
                "Worksession 입력 대기 또는 활성 문서 전환 명령은 연결된 스크립트에서 실행할 수 없습니다. "
                "현재 문서와 참조는 context_04-get_project_info tool의 project 옵션으로 조회하세요. "
                "전환할 때는 작업을 저장하고 connect_04-disconnect tool로 연결을 해제하세요."
            )
    return source
