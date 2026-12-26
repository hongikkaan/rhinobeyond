"""Read bundled work policies and collect public tool names."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import threading
from typing import Literal
from fastmcp.tools import ToolResult

from rhinobeyond.output_contracts import packaged_declarations
from rhinobeyond.tool_declarations import declaration_sources, inspect_declarations, public_tool
from rhinobeyond.tool_response import error_payload

PACKAGE = Path(__file__).resolve().parents[1]
BASIC_REFERENCE = Path(__file__).resolve()
ABOUT_RHINO = PACKAGE / "context/about-rhino.md"
SCRIPT_PRESET_POLICY = PACKAGE / "script/presets/INDEX.md"
METADATA_LIBRARY = PACKAGE / "metadata_library.json"
RHINOCODE_POLICY = PACKAGE / "script/RHINOCODE-INSTRUCTIONS.md"
POLICIES = {
    "basic": ("공개 도구 목록과 참고 자료 종류", None),
    "metadata": ("Rhino 메타데이터 키·저장 위치·값 형식", None),
    "about-rhino": ("Rhino의 Group·Block·편집 맥락과 작업 활용", ABOUT_RHINO),
    "script_preset": ("작업 유형별 검증된 RhinoCode 스크립트 프리셋과 입력 규격", SCRIPT_PRESET_POLICY),
    "rhinocode": ("RhinoCode 코드·Rhino 커맨드 실행·RhinoCommon/rhinoscriptsyntax 참고", RHINOCODE_POLICY),
}
PolicyName = Literal[*POLICIES]

_SNAPSHOT_LOCK = threading.Lock()
_SNAPSHOT_CACHE: tuple[tuple, dict] | None = None


def _read_content(path: Path, *, captured_bytes: bytes | None = None) -> bytes:
    raw = path.read_bytes() if captured_bytes is None else captured_bytes
    return raw if path.suffix in {".png", ".svg"} else raw.decode("utf-8-sig").replace("\r\n", "\n").encode("utf-8")


def content_digest(path: Path, *, captured_bytes: bytes | None = None) -> str:
    return hashlib.sha256(_read_content(path, captured_bytes=captured_bytes)).hexdigest()


def _source_path(path: Path) -> str:
    if path.is_relative_to(PACKAGE):
        return "src/mcp/" + path.relative_to(PACKAGE).as_posix()
    return "src/" + path.relative_to(PACKAGE.parent).as_posix()


def _source_ref(path: Path, digest: str) -> dict:
    return {"path": _source_path(path), "sha256": digest}


def _tool_sources() -> tuple[Path, ...]:
    runtime = PACKAGE.parent / "runtime/mcp_server.py"
    # The standalone wheel excludes the checkout's execution runtime.
    return declaration_sources(PACKAGE, document_entry=runtime if (PACKAGE / "rhinobeyond.py").is_file() else None)


def _preset_files() -> list[Path]:
    presets_dir = PACKAGE / "script/presets"
    if not presets_dir.is_dir():
        return []
    return sorted(p for p in presets_dir.rglob("*") if p.is_file())


def _source_files(tool_sources: tuple[Path, ...]) -> list[Path]:
    # Tool sources provide names only. Descriptions are delivered by tools/list.
    policy_files = [path for _, path in POLICIES.values() if path is not None]
    tracked = {BASIC_REFERENCE, *policy_files, *tool_sources, *_preset_files()}
    if METADATA_LIBRARY.is_file():
        tracked.add(METADATA_LIBRARY)
    return sorted(tracked)


def source_files() -> list[Path]:
    return _source_files(_tool_sources())


def _stat_or_none(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _snapshot_signature(inventory: list[Path]) -> tuple:
    entries = [(str(METADATA_LIBRARY), _stat_or_none(METADATA_LIBRARY))]
    entries.extend((str(path), _stat_or_none(path)) for path in inventory)
    return tuple(entries)


def _snapshot() -> dict:
    global _SNAPSHOT_CACHE
    tool_sources = _tool_sources()
    inventory = _source_files(tool_sources)
    signature = _snapshot_signature(inventory)
    cached = _SNAPSHOT_CACHE
    if cached is not None and cached[0] == signature:
        return cached[1]
    with _SNAPSHOT_LOCK:
        tool_sources = _tool_sources()
        inventory = _source_files(tool_sources)
        signature = _snapshot_signature(inventory)
        cached = _SNAPSHOT_CACHE
        if cached is not None and cached[0] == signature:
            return cached[1]

        raw = {path: _read_content(path) for path in inventory}
        digests = {path: hashlib.sha256(content).hexdigest() for path, content in raw.items()}

        def reference(path: Path) -> dict:
            return _source_ref(path, digests[path])

        tools = inspect_declarations(tool_sources, captured_bytes=raw)
        payloads: dict[str, dict[str, object]] = {
            name: {"text": raw[path].decode("utf-8").strip(), "source_refs": [reference(path)]}
            for name, (_, path) in POLICIES.items()
            if path is not None and path.suffix == ".md"
        }
        preset_cs = sorted(p for p in _preset_files() if p.suffix == ".cs")
        if "script_preset" in payloads and preset_cs:
            payloads["script_preset"]["source_refs"] = [
                reference(SCRIPT_PRESET_POLICY),
                *(reference(p) for p in preset_cs),
            ]
        contracts = packaged_declarations().get("tools", {})
        tool_names = sorted(declaration.name for declaration in tools)
        tools_summary = {
            name: next((line.strip() for line in contracts.get(name, {}).get("description", "").splitlines() if line.strip()), "")
            for name in tool_names
        }
        payloads["basic"] = {
            "available_policies": {name: description for name, (description, _) in POLICIES.items()},
            "tools": tool_names,
            "tools_summary": tools_summary,
        }
        if METADATA_LIBRARY in raw:
            payloads["metadata"] = {
                "policy": json.loads(raw[METADATA_LIBRARY]),
                "source_refs": [reference(METADATA_LIBRARY)],
            }
        if inventory != source_files() or any(_read_content(path) != content for path, content in raw.items()):
            raise RuntimeError("Guide source changed while reading; start a new session.")
        identity = {
            "sources": {_source_path(path): digest for path, digest in digests.items()},
            "policies": {name: (description, _source_path(path) if path is not None else None)
                         for name, (description, path) in POLICIES.items()},
        }
        version = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        snapshot = {"guide_version": version, "payloads": payloads, "raw": raw, "digests": digests}
        _SNAPSHOT_CACHE = (signature, snapshot)
        return snapshot


def startup_instructions() -> str:
    snapshot = _snapshot()
    return (
        "RhinoBeyond inspects and edits Rhino architecture and drawings. "
        'Before your first design or modeling step, call context_01-get_policy tool with policy="basic" '
        "to review available tools and one-line summaries (even if your client lazy-loads tool schemas), "
        'and query policy="metadata", "about-rhino", "script_preset", or "rhinocode" (or batch policies=[...]) as needed. '
        "Use judge_02-inspect_pdf .. judge_05-audit_claims tools for server-side 300dpi pre-triage, version regression diffing, feedback ROI clustering, badge-to-GUID pinpointing, and pre-report SHA-256/DB/claim audits without treating model probabilities as automatic pass/fail; "
        "always open flagged review_queue crops and offloaded PNG/output_path images with your image-reading tool to verify actual pixels. "
        f'guide_version={snapshot["guide_version"]}'
    )


def _single_entry(snapshot: dict, policy: str) -> dict:
    if policy not in snapshot["payloads"]:
        if policy == "metadata":
            raw = _read_content(METADATA_LIBRARY)
            source = _source_ref(METADATA_LIBRARY, hashlib.sha256(raw).hexdigest())
            return {"selected_policy": policy, "policy": json.loads(raw), "source_refs": [source]}
        raise ValueError(f"policy must be one of {', '.join(POLICIES)}.")
    return {"selected_policy": policy, **deepcopy(snapshot["payloads"][policy])}


def read_policy(policy: str = "basic") -> dict:
    if not isinstance(policy, str) or policy not in POLICIES:
        raise ValueError(f"policy must be one of {', '.join(POLICIES)}.")
    snapshot = _snapshot()
    return {"guide_version": snapshot["guide_version"], **_single_entry(snapshot, policy)}


def read_policies(policies: list[str]) -> dict:
    if not isinstance(policies, list) or not policies or any(
        not isinstance(item, str) or item not in POLICIES for item in policies
    ):
        raise ValueError(f"policies must be a non-empty list of {', '.join(POLICIES)}.")
    selected = list(dict.fromkeys(policies))
    snapshot = _snapshot()
    return {
        "guide_version": snapshot["guide_version"],
        "selected_policies": selected,
        "policies": {item: _single_entry(snapshot, item) for item in selected},
    }


def policy_result(policy: str | None = None, policies: list[str] | None = None) -> ToolResult:
    if policy is not None and policies is not None:
        return ToolResult(
            content=[],
            structured_content=error_payload(
                "Choose either policy or policies, not both.",
                error_code="invalid_arguments",
            ),
            is_error=True,
        )
    if policies is not None:
        if not isinstance(policies, list) or not policies or any(
            not isinstance(item, str) or item not in POLICIES for item in policies
        ):
            return ToolResult(
                content=[],
                structured_content=error_payload(
                    f"policies must be a non-empty list of {', '.join(POLICIES)}.",
                    error_code="invalid_arguments",
                ),
                is_error=True,
            )
        return ToolResult(content=[], structured_content=read_policies(policies), is_error=False)
    selected = "basic" if policy is None else policy
    if not isinstance(selected, str) or selected not in POLICIES:
        return ToolResult(
            content=[],
            structured_content=error_payload(
                f"policy must be one of {', '.join(POLICIES)}.",
                error_code="invalid_arguments",
            ),
            is_error=True,
        )
    return ToolResult(content=[], structured_content=read_policy(selected), is_error=False)


def register(mcp, context):
    @public_tool(mcp, "context_01-get_policy", annotations={'readOnlyHint': True, 'destructiveHint': False, 'openWorldHint': False})
    def get_policy(policy: PolicyName | None = None, policies: list[PolicyName] | None = None) -> ToolResult:
        return policy_result(policy=policy, policies=policies)
