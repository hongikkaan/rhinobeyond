"""Page and display public execution results without changing their completion evidence."""
import json


RESULT_FIELD_LIMIT = 128
PAGE_INFO_BYTES = 8192
RESULT_PAGE_BYTES = 65536
_EXECUTION_DIAGNOSTICS = frozenset({
    "operation_id", "language", "exit_code", "native_status", "not_dispatched", "error",
    "execution_complete", "user_code_started", "user_code_completed", "undo", "runtime_completion",
    "native_pending", "native_uncertain", "external_pending", "external_uncertain",
    "target_identity", "rhino_process_alive",
})
LOG_STREAMS = ("stdout", "stderr", "cli_stdout", "cli_stderr")
_LOG_DIAGNOSTICS = frozenset({"log_capture"}).union(
    stream + suffix for stream in LOG_STREAMS for suffix in ("_capture", "_display_error"))


def _result_page(value, fields, offset, limit, *, initial=False):
    if fields is not None and (not isinstance(fields, list) or any(not isinstance(x, str) for x in fields)):
        raise ValueError("result_fields must be an array of top-level field names.")
    pages = {}

    def page(items, key):
        total = len(items)
        pages[key] = dict(total=total, offset=offset, returned=len(items[offset:offset + limit]),
                          next_offset=offset + limit if offset + limit < total else None)
        return items[offset:offset + limit]

    if isinstance(value, dict):
        keys = list(value) if fields is None else fields
        unknown = set(keys) - set(value)
        if unknown:
            raise ValueError("Unknown result_fields: " + ", ".join(sorted(unknown)))
        result = {key: page(value[key], key) if isinstance(value[key], list) else value[key] for key in keys}
        info = dict(type="object", available_fields=list(value)[:RESULT_FIELD_LIMIT],
                    field_count=len(value), fields_truncated=len(value) > RESULT_FIELD_LIMIT, pages=pages)
        if info["fields_truncated"]:
            info["metadata_truncated"] = True
    elif isinstance(value, list):
        result = page(value, "result")
        if fields is not None:
            if any(not isinstance(row, dict) for row in result):
                raise ValueError("result_fields needs object rows in an array result.")
            result = [{key: row[key] for key in fields if key in row} for row in result]
        info = dict(type="array", pages=pages)
    elif isinstance(value, str):
        if fields:
            raise ValueError("String results have no result_fields.")
        # The first response has a separate text budget. Twenty rows is useful
        # for arrays, but twenty characters hides even a small scalar result.
        # Explicit follow-up offset/limit values retain their character units.
        if initial:
            limit = 4096
        result, info = page(value, "result"), dict(type="string", unit="characters", pages=pages)
    else:
        if fields:
            raise ValueError("Scalar results have no result_fields.")
        result, info = value, dict(type="scalar")
    return result, info


def execution_summary(value):
    """Keep routine design answers small; detailed evidence remains retrievable."""
    if value.get("completed") is not True or value.get("status") != "executed":
        return value
    keys = {"status", "completed", "request_id", "mutation_state", "result",
            "result_error", "result_display_error", "diagnostics_truncated"}
    summary = {key: item for key, item in value.items() if key in keys}
    page = value.get("result_page", {})
    has_more = any(item.get("next_offset") is not None for item in page.get("pages", {}).values())
    show_page = has_more or page.get("metadata_truncated")
    if show_page:
        summary["result_page"] = page
    if show_page or "result_display_error" in value:
        for key in ("result_file", "result_bytes", "result_sha256"):
            if key in value:
                summary[key] = value[key]
    return summary


def _with_diagnostics(value):
    details = {key: item for key, item in value.items()
               if key in _EXECUTION_DIAGNOSTICS or (key in _LOG_DIAGNOSTICS and item)}
    return {**value, "diagnostics": details} if details else value


def execution_output(value, *, include_diagnostics=False):
    """Project a public result read without changing retained/lifecycle evidence."""
    if type(include_diagnostics) is not bool:
        raise ValueError("include_diagnostics must be a boolean.")
    if not isinstance(value, dict):
        return value
    if (include_diagnostics or value.get("completed") is not True or value.get("status") != "executed"
            or value.get("exit_code") not in (None, 0)
            or value.get("mutation_state") in {"partial", "unknown"}):
        return _with_diagnostics(value)
    flags = ("pending", "uncertain", "native_pending", "native_uncertain",
             "external_pending", "external_uncertain")
    runtime = value.get("runtime_completion", {})
    if (not isinstance(runtime, dict)
            or any(value.get(key) or runtime.get(key) for key in flags)
            or any(value.get(key) for key in ("error", "result_error", "result_display_error", "cleanup_errors", "diagnostics_truncated"))
            or value.get("result_page", {}).get("metadata_truncated")):
        return _with_diagnostics(value)
    keys = {"request_id", "completed", "status", "mutation_state", "result", "result_page",
            "message", "warnings", "connection_state", "requires_reconnect", "recovery_only",
            "native_completed", "target_identity", "rhino_process_alive", *_LOG_DIAGNOSTICS}
    # Carry requested log evidence and old binding identity through the public schema.
    for stream in LOG_STREAMS:
        keys.update((stream, stream + "_page"))
    if "result" not in value:
        keys.add("result_available")
    return _with_diagnostics({key: item for key, item in value.items() if key in keys})


def add_result_page(result, value, result_fields, offset, limit, *, initial, include_ids):
    selected, info = _result_page(value, result_fields, offset, limit, initial=initial)
    if not include_ids:
        from almond_mcp.query_output import project_query
        selected = project_query(selected, include_ids=False)
    if len(json.dumps(info, ensure_ascii=True).encode("ascii")) > PAGE_INFO_BYTES:
        info = dict(type=info["type"], metadata_truncated=True,
                    message="Result field/page metadata exceeds 8192 bytes; inspect result_file.")
    result["result_page"] = info
    if len(json.dumps(selected, ensure_ascii=True).encode("ascii")) <= RESULT_PAGE_BYTES:
        result["result"] = selected
    else:
        result["result_display_error"] = "This page exceeds 65536 bytes. Select result_fields or a smaller limit."
