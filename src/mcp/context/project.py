"""Project discovery for an explicitly selected Rhino connection."""
import json
import ntpath
import os
from pathlib import Path

from pydantic import StrictBool, StrictInt

from rhinobeyond.inspect.context_query import (
    DISCOVERY_SECTIONS,
    VIEW_CATALOGUES,
    document_metadata,
    layer_tree_object,
    observe,
    project_discovery_section,
)
from rhinobeyond.plan.output import PLAN_HANDOFF_FIELDS
from rhinobeyond.managed_paths import bound_model_path, project_path, relative_path
from rhinobeyond.query_output import project_query
from rhinobeyond.standalone import needs_document
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload


CURRENT_WORK = "current_working_plan"
DEFAULT_OPTIONS = ("project", *DISCOVERY_SECTIONS, CURRENT_WORK)
OPTIONS = (*DEFAULT_OPTIONS, "runtime")


def _current_work(store, work, database, include_ids):
    result = {
        "database": database,
        "plan": None,
        "produced_location": {key: work.get(key) or None for key in ("plan_artifact_dir", "artifact_dir")},
    }
    if not work.get("plan_id"):
        return result

    plan = store.get_plan(work["plan_id"], version_no=work.get("version_no"))
    if plan is None:
        raise ValueError("The selected Plan or version no longer exists; select current work again.")
    result.update(
        version_no=plan["version_no"],
        read_only=plan["read_only"],
        plan={
            "name": plan["title"],
            "id": plan["plan_id"],
            "grounding": plan["grounding"],
            "goal": plan["goal"],
            "takeaways": plan["takeaways"],
            "design_rationale": plan["design_rationale"],
            "feedback": plan["feedback"],
        },
    )
    return project_query(result, include_ids=include_ids, verbatim_fields=PLAN_HANDOFF_FIELDS)


def _normalize_worksession_files(attachments, project_root):
    if not (isinstance(attachments, list) and all(
        isinstance(row, dict) and isinstance(row.get("file_path"), str) for row in attachments
    )):
        return None
    return [
        {"file_path": relative_path(row["file_path"], project_root, preserve_cross_drive=True)}
        for row in attachments
    ]


def _is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _assert_no_link_between(target: Path, root: Path) -> Path:
    root_abs = root.absolute()
    target_abs = target.absolute()
    for part in (target_abs, *target_abs.parents):
        if _is_link(part):
            raise ValueError("Reference paths cannot traverse filesystem links.")
        if part == root_abs:
            break
    resolved = target_abs.resolve(strict=False)
    if not resolved.is_relative_to(root_abs.resolve(strict=False)):
        raise ValueError("Reference path escapes its managed folder.")
    return resolved


def _workspace_anchor_dir(active_dir: Path, *, max_levels: int = 5) -> Path | None:
    current = active_dir.resolve(strict=False)
    for depth in range(max_levels + 1):
        if _is_link(current):
            break
        has_context = (current / "PROJECT_CONTEXT").is_dir()
        has_data_and_kb = (current / "(data)").is_dir() and (current / "Knowledge-Base").is_dir()
        if has_context or has_data_and_kb:
            return current
        if depth >= max_levels or current.parent == current:
            break
        current = current.parent
    return None


def _resolve_reference_path(
    raw: str,
    *,
    active_dir: Path,
    proj_dir: Path,
    ws_dir: Path | None,
    allow_data_lookup: bool,
) -> str:
    if not isinstance(raw, str) or not raw.strip() or "\n" in raw or "\r" in raw or "\0" in raw:
        raise ValueError("Reference paths must be nonempty single-line strings.")
    cleaned = raw.strip()
    candidate = Path(cleaned)
    if candidate.is_absolute():
        for part in (candidate, *candidate.parents):
            if _is_link(part):
                raise ValueError("Reference paths cannot traverse filesystem links.")
        return str(candidate.resolve(strict=False))
    if candidate.drive or any(part == ".." for part in candidate.parts):
        raise ValueError("Use a relative path inside the project folder without '..' segments.")

    bases = [active_dir, proj_dir]
    if allow_data_lookup:
        bases.append(proj_dir / "(data)")
        if ws_dir is not None:
            bases.extend([ws_dir, ws_dir / "(data)"])

    seen_bases = []
    for base in bases:
        resolved_base = base.resolve(strict=False)
        if resolved_base not in seen_bases:
            seen_bases.append(resolved_base)
            target = resolved_base / candidate
            resolved_target = _assert_no_link_between(target, resolved_base)
            if resolved_target.is_file():
                return str(resolved_target)

    if allow_data_lookup and len(candidate.parts) == 1:
        target_name = candidate.name.casefold()
        matches = []
        for root_dir, dirnames, filenames in os.walk(proj_dir, followlinks=False):
            dirnames[:] = [
                name for name in dirnames
                if name.lower() not in {".rhinobeyond", ".almond"} and not _is_link(Path(root_dir) / name)
            ]
            for filename in filenames:
                if filename.casefold() == target_name:
                    candidate_file = Path(root_dir) / filename
                    if not _is_link(candidate_file):
                        matches.append(candidate_file.resolve())
        if len(matches) == 1:
            return str(matches[0])

    return str((proj_dir / candidate).resolve(strict=False))


def _missing_required_attachments(required, worksession_files):
    if worksession_files is None:
        return None
    if not required:
        return []
    attached_paths = set()
    attached_names = set()
    for row in worksession_files:
        norm = row["file_path"].replace("\\", "/").casefold()
        attached_paths.add(norm)
        attached_names.add(ntpath.basename(norm).casefold())
    missing = []
    for item in required:
        norm = item.replace("\\", "/").casefold()
        if "/" in norm:
            if norm not in attached_paths:
                missing.append(item)
        elif norm not in attached_names:
            missing.append(item)
    return missing


def _query_project_info(option, include_ids, files_limit, files_offset, *,
                        binding_check, project_root, model_path, state_db, send,
                        get_store, get_selection, runtime_info):
    document_summary = isinstance(option, list) and "document" in option
    options = list(DEFAULT_OPTIONS) if option is None else option
    if not isinstance(options, list) or any(value not in OPTIONS for value in options):
        raise ValueError("option must contain " + ", ".join(OPTIONS) + ".")
    if type(files_limit) is not int or not 1 <= files_limit <= 500 or type(files_offset) is not int or files_offset < 0:
        raise ValueError("files_limit must be 1–500 and files_offset must be nonnegative integers.")
    binding_check()
    result = {"status": "executed"}
    observation_sections = [section for section in DISCOVERY_SECTIONS
                            if document_summary or section in options
                            or (section == "document" and "project" in options)]
    if "project" in options:
        observation_sections.append("worksession_files")
    live = {}
    warnings = []
    if observation_sections:
        if send is None:
            raise RuntimeError("The live document observer is not connected.")
        live = observe(send, observation_sections, selection_limit=0)
        if not isinstance(live, dict):
            return {"status": "error", "message": "The live document observation is incomplete."}
        document = live.get("document")
        missing_identity = "document" in observation_sections and (
            not isinstance(document, dict) or not isinstance(document.get("path"), str))
        if live.get("status") != "success" or missing_identity:
            evidence = {key: live[key] for key in ("error_code", "warnings") if key in live}
            return {**evidence, "status": "error",
                "message": live.get("message") or "The live document observation is incomplete."}
        warnings.extend(live.get("warnings") or [])
    if "project" in options:
        store = get_store()
        if store is None:
            raise RuntimeError("The project workspace is not connected.")
        page = store.list_project_files(files_limit, files_offset)
        path = document["path"]
        is_bound_document = bool(path and Path(path).resolve() == Path(model_path).resolve())
        worksession_files = _normalize_worksession_files(live.get("worksession_files"), project_root)
        if worksession_files is None and not any(str(warning).startswith("worksession_files:") for warning in warnings):
            warnings.append("worksession_files: Rhino did not return the attachment list.")
        doc_name = document.get("name")
        current_record = store.get_project_file(doc_name) if isinstance(doc_name, str) and doc_name.strip() else None
        missing_required = _missing_required_attachments(
            current_record["required_attachments"] if current_record else [],
            worksession_files,
        )
        if missing_required:
            warnings.append(
                f"missing_required_attachments: required worksession file(s) not attached: {', '.join(missing_required)}"
            )
            result["next_step_guide"] = (
                "Call context_06-attach_references tool(attach_missing_required=true) "
                "to attach the missing required worksession reference file(s)."
            )
        result["project"] = {"project_root": project_root, "file_name": doc_name,
            "file_path": relative_path(path, project_root),
            "is_bound_document": is_bound_document,
            "files": page["files"],
            "worksession_files": worksession_files,
            "missing_required_attachments": missing_required,
            "files_page": {key: page[key] for key in ("total", "offset")}}
    if "document" in options:
        result["document"] = document_metadata(document, angle_key="angle_tolerance_radians")
        if include_ids and "runtime_serial_number" in document:
            result["document"]["runtime_serial_number"] = document["runtime_serial_number"]
    for section in observation_sections:
        if section in ("document", "worksession_files"):
            continue
        value = project_discovery_section(section, live.get(section), warnings, format_layers=layer_tree_object)
        if document_summary and section in VIEW_CATALOGUES:
            value = project_query(value)
        result[section] = value
    if warnings:
        result["warnings"] = warnings
    if CURRENT_WORK in options:
        store = get_store()
        work = get_selection() if store is not None else {}
        result[CURRENT_WORK] = _current_work(store, work, relative_path(state_db, project_root), include_ids)
    if "runtime" in options:
        diagnostics = runtime_info()
        if not include_ids:
            diagnostics = {**diagnostics, "rhinocode": {key: value for key, value in diagnostics["rhinocode"].items()
                                                        if key != "pipe_id"}}
        result["runtime"] = diagnostics
    return result


def _attach_references(
    file_paths,
    attach_missing_required,
    expected_model_path,
    *,
    binding_check,
    project_root,
    model_path,
    send,
    get_store,
):
    binding_check()
    if send is None:
        return error_payload("The live document observer is not connected.", error_code="document_connection_required")
    if type(attach_missing_required) is not bool:
        return error_payload("attach_missing_required must be a boolean.", error_code="invalid_arguments")
    if file_paths is not None and not isinstance(file_paths, list):
        return error_payload("file_paths must be an array of strings or null.", error_code="invalid_arguments")
    if not attach_missing_required and not file_paths:
        return error_payload("Provide file_paths or set attach_missing_required=True.", error_code="invalid_arguments")

    proj_dir = Path(project_root).resolve(strict=False)
    try:
        if expected_model_path:
            if not isinstance(expected_model_path, str) or "\n" in expected_model_path or "\r" in expected_model_path:
                raise ValueError("expected_model_path must be a single-line path string.")
            if not Path(expected_model_path).is_absolute():
                target_model = str(project_path(expected_model_path, base=proj_dir))
            else:
                target_model = bound_model_path(expected_model_path)
        else:
            target_model = bound_model_path("") if os.environ.get("RHINOBEYOND_MODEL_PATH") else model_path
            if not target_model:
                raise ValueError("No bound model path is available for this connection.")
    except ValueError as exc:
        return error_payload(str(exc), error_code="invalid_arguments")

    live = observe(send, ["document", "worksession_files"], selection_limit=0)
    if not isinstance(live, dict):
        return error_payload("The live document observation is incomplete.", error_code="bridge_error")
    doc = live.get("document")
    if live.get("status") != "success" or not isinstance(doc, dict) or not isinstance(doc.get("path"), str):
        return error_payload(
            live.get("message") or "The live document observation is incomplete.",
            error_code=live.get("error_code") or "bridge_error",
        )
    current_ws = _normalize_worksession_files(live.get("worksession_files"), project_root)

    store = get_store()
    doc_name = doc.get("name") or Path(target_model).name
    record = store.get_project_file(doc_name) if (store is not None and isinstance(doc_name, str) and doc_name.strip()) else None
    required = record["required_attachments"] if record else []
    missing_required = _missing_required_attachments(required, current_ws)

    if attach_missing_required:
        if store is None:
            raise RuntimeError("The project workspace is not connected.")
        if missing_required is None:
            return error_payload("Rhino did not return current worksession_files.", error_code="bridge_error")

    active_dir = Path(doc.get("path") or target_model).resolve(strict=False).parent
    ws_dir = _workspace_anchor_dir(active_dir)

    resolved_paths = []
    seen = set()

    def _add_path(raw: str, *, allow_data_lookup: bool):
        resolved = _resolve_reference_path(
            raw,
            active_dir=active_dir,
            proj_dir=proj_dir,
            ws_dir=ws_dir,
            allow_data_lookup=allow_data_lookup,
        )
        key = os.path.normcase(os.path.normpath(resolved))
        if key not in seen:
            seen.add(key)
            resolved_paths.append(resolved)

    try:
        if attach_missing_required and missing_required:
            for item in missing_required:
                _add_path(item, allow_data_lookup=True)
        if file_paths:
            for item in file_paths:
                _add_path(item, allow_data_lookup=False)
    except ValueError as exc:
        return error_payload(str(exc), error_code="invalid_arguments")

    if not resolved_paths:
        return {
            "status": "executed",
            "requested_paths": [],
            "attached": [],
            "already_attached": [],
            "missing_on_disk": [],
            "failed": [],
            "worksession_files": current_ws,
            "missing_required_attachments": missing_required,
        }

    raw_reply = send(json.dumps({
        "type": "attach_worksession_references",
        "file_paths": resolved_paths,
        "expected_model_path": target_model,
    }).encode("utf-8"))
    reply = json.loads(raw_reply)
    if not isinstance(reply, dict) or reply.get("status") not in ("success", "executed", "error"):
        return error_payload("The Bridge returned an invalid worksession attachment response.", error_code="bridge_error")
    if reply.get("status") == "error":
        return error_payload(
            reply.get("message") or "Could not attach worksession references.",
            error_code=reply.get("error_code") or "bridge_error",
        )

    def _rel_list(key):
        return [
            relative_path(str(item), project_root, preserve_cross_drive=True)
            for item in (reply.get(key) or [])
        ]

    def _norm_failed(items):
        formatted = []
        for item in items or []:
            if isinstance(item, dict):
                updated = dict(item)
                for field in ("file_path", "path"):
                    if isinstance(updated.get(field), str):
                        updated[field] = relative_path(updated[field], project_root, preserve_cross_drive=True)
                formatted.append(updated)
            else:
                formatted.append({
                    "file_path": relative_path(str(item), project_root, preserve_cross_drive=True),
                    "message": str(item),
                })
        return formatted

    post_ws = _normalize_worksession_files(reply.get("worksession_files"), project_root)
    if post_ws is None and "worksession_files" not in reply:
        refreshed = observe(send, ["worksession_files"], selection_limit=0)
        if isinstance(refreshed, dict) and refreshed.get("status") == "success":
            post_ws = _normalize_worksession_files(refreshed.get("worksession_files"), project_root)

    return {
        "status": "executed",
        "requested_paths": [relative_path(p, project_root, preserve_cross_drive=True) for p in resolved_paths],
        "attached": _rel_list("attached"),
        "already_attached": _rel_list("already_attached"),
        "missing_on_disk": _rel_list("missing_on_disk"),
        "failed": _norm_failed(reply.get("failed")),
        "worksession_files": post_ws,
        "missing_required_attachments": _missing_required_attachments(required, post_ws),
    }


def register(mcp, *, binding_check, project_root, model_path, state_db, send,
             get_store, get_selection, runtime_info):
    """Register project tools against the current document connection."""

    @public_tool(mcp, "context_04-get_project_info")
    def project_info(option: list[str] | None = None, include_ids: StrictBool = False,
                     files_limit: StrictInt = 50, files_offset: StrictInt = 0) -> dict:
        return _query_project_info(option, include_ids, files_limit, files_offset,
                                   binding_check=binding_check, project_root=project_root,
                                   model_path=model_path, state_db=state_db, send=send,
                                   get_store=get_store, get_selection=get_selection, runtime_info=runtime_info)

    @public_tool(mcp, "context_05-upsert_project_file", annotations={'readOnlyHint': False, 'destructiveHint': False})
    def upsert_project_file(
        file_name: str,
        description: str | None = None,
        required_attachments: list[str] | None = None,
        notes: str | None = None,
    ) -> dict:
        try:
            binding_check()
            store = get_store()
            if store is None:
                raise RuntimeError("The project workspace is not connected.")
            record = store.upsert_project_file(
                file_name,
                description,
                required_attachments=required_attachments,
                notes=notes,
            )
            return {"status": "success", **record}
        except (ValueError, RuntimeError) as exc:
            return error_payload(str(exc))

    @public_tool(
        mcp,
        "context_06-attach_references",
        standalone=needs_document,
        annotations={"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
        errors=True,
    )
    def attach_worksession_references(
        file_paths: list[str] | None = None,
        attach_missing_required: StrictBool = True,
        expected_model_path: str = "",
    ) -> dict:
        try:
            return _attach_references(
                file_paths,
                attach_missing_required,
                expected_model_path,
                binding_check=binding_check,
                project_root=project_root,
                model_path=model_path,
                send=send,
                get_store=get_store,
            )
        except (ValueError, RuntimeError) as exc:
            return error_payload(str(exc))
