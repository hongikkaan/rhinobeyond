"""Project discovery for an explicitly selected Rhino connection."""
import ntpath
from pathlib import Path

from pydantic import StrictBool, StrictInt

from almond_mcp.inspect.context_query import (
    DISCOVERY_SECTIONS,
    VIEW_CATALOGUES,
    document_metadata,
    layer_tree_object,
    observe,
    project_discovery_section,
)
from almond_mcp.plan.output import PLAN_HANDOFF_FIELDS
from almond_mcp.managed_paths import relative_path
from almond_mcp.query_output import project_query
from almond_mcp.tool_declarations import public_tool
from almond_mcp.tool_response import error_payload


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
        attachments = live.get("worksession_files")
        worksession_files = None
        if isinstance(attachments, list) and all(
            isinstance(row, dict) and isinstance(row.get("file_path"), str) for row in attachments
        ):
            worksession_files = [{"file_path": relative_path(row["file_path"], project_root, preserve_cross_drive=True)}
                for row in attachments]
        elif not any(str(warning).startswith("worksession_files:") for warning in warnings):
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
