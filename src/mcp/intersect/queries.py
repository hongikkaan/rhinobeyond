"""Returned occurrence handles connect inspection, preview and explicit subtraction."""
import json
import uuid

from rhinobeyond.managed_paths import bound_model_path
from rhinobeyond.inspect.object_queries import dispatch, object_ids
from rhinobeyond.tool_response import error_payload, wrapped_json_error, wrapped_json_result


def handle(value):
    if not isinstance(value, dict) or set(value) - {"object_id", "path"}:
        raise ValueError("Use the returned occurrence handle containing object_id and path.")
    identity = uuid.UUID(value.get("object_id", ""))
    path = value.get("path", [])
    if not identity.int or not isinstance(path, list) or len(path) > 32:
        raise ValueError("A handle needs a nonempty object GUID and at most 32 member GUIDs.")
    members = []
    for part in path:
        member = uuid.UUID(part)
        if not member.int:
            raise ValueError("Occurrence path GUIDs must be nonempty.")
        members.append(str(member))
    return {"object_id": str(identity), "path": members}


def request(send, *, operation, first=None, second=None, pair_state="", clear=False,
            expected_model_path=""):
    dispatched = False
    mutation = operation == "resolve"
    try:
        if operation not in {"preview", "resolve"} or type(clear) is not bool:
            raise ValueError("Invalid intersection operation.")
        if operation == "resolve" and clear:
            raise ValueError("clear applies only to the preview.")
        payload = {"type": "intersection_" + operation,
                   "expected_model_path": bound_model_path(expected_model_path)}
        if clear:
            payload["clear"] = True
        else:
            a, b = handle(first), handle(second)
            if a == b:
                raise ValueError("Choose two distinct occurrence handles.")
            if (not isinstance(pair_state, str) or len(pair_state) != 64
                    or any(c not in "0123456789abcdef" for c in pair_state)):
                raise ValueError("Pass pair_state from the current intersection result.")
            payload.update({"keep" if mutation else "a": a,
                            "trim" if mutation else "b": b, "pair_state": pair_state})
        context = json.loads(send(b'{"type":"get_rhino_context","sections":[],"selection_limit":0}'))
        if (not isinstance(context, dict) or context.get("status") != "success"
                or context.get("capabilities", {}).get("intersection_tools") != 1):
            return json.dumps(error_payload("Load a Bridge with intersection_tools=1 before previewing or resolving an overlap.",
                                            error_code="unsupported_intersection_tools"))
        encoded = json.dumps(payload, allow_nan=False).encode("utf-8")
        dispatched = True
        result = json.loads(send(encoded))
        if not isinstance(result, dict):
            raise ValueError("Invalid native intersection response.")
        if mutation and result.get("status") == "success":
            detail = result.get("result")
            if (result.get("result_error") or not isinstance(detail, dict) or detail.get("edited") is not True
                    or detail.get("keep_id") != a["object_id"] or detail.get("trim_id") != b["object_id"]
                    or type(detail.get("geometry_crc")) is not int
                    or detail.get("geometry_crc") == detail.get("previous_geometry_crc")):
                result.update(status="error", error_code="intersection_resolution_unconfirmed",
                              mutation_state="unknown", requires_reconciliation=True,
                              message="Subtraction ran but its result is unconfirmed. Inspect the target before any retry.")
        return json.dumps(result, ensure_ascii=False)
    except (TypeError, ValueError, AttributeError, KeyError) as exc:
        return json.dumps({**error_payload(str(exc), error_code="intersection_request_failed"),
                           "mutation_state": "unknown" if dispatched else "not_started",
                           "requires_reconciliation": dispatched})
    except Exception as exc:
        return json.dumps({**error_payload(str(exc), error_code="intersection_bridge_error"),
                           "mutation_state": "unknown" if dispatched else "not_started",
                           "requires_reconciliation": dispatched})


def incomplete_intersection(error, page=None):
    """Keep the original failure and use only evidence from the failing page."""
    source = page if isinstance(page, dict) else error
    tolerance = source.get("tolerance_model_units")
    units = source.get("document_units")
    return {"unsupported_objects": None, "failed_pairs": None, **error, "assessment": "incomplete",
            "tolerance_model_units": tolerance if type(tolerance) in (int, float) and 0 < tolerance < float("inf") else None,
            "document_units": units if isinstance(units, str) and units.strip() else None}


INTERSECTION_VERSION = 2
IDENTICAL_GEOMETRY = "identical_geometry"


def validate_intersection_page(page):
    if not isinstance(page, dict):
        raise ValueError("Native intersection query returned a non-object response.")
    if page.get("status") == "error":
        return incomplete_intersection(page)
    pairs = page.get("pairs")
    unsupported = page.get("unsupported_objects")
    if (page.get("status") != "success" or not isinstance(pairs, list) or not isinstance(unsupported, list)
            or any(not isinstance(pair, dict) or not isinstance(pair.get("overlap"), dict)
                   or pair["overlap"].get("status") not in ("positive_volume", "zero_volume", "unknown", IDENTICAL_GEOMETRY)
                   for pair in pairs)
            or any(not isinstance(item, dict) or not isinstance(item.get("reason"), str) for item in unsupported)):
        raise ValueError("Native intersection query returned missing or invalid pair or unsupported-object rows.")
    return None


def intersection_unsupported(page, include_block):
    return [item for item in page["unsupported_objects"] if include_block or item["reason"] != "block_excluded"]


def partial_intersection(result, page, unassessed, unsupported):
    if unassessed or unsupported:
        result = incomplete_intersection({**result, "unassessed_pairs": unassessed,
                                          "unsupported_objects": unsupported}, page)
        result.pop("failed_pairs", None)
    return result


def intersection_next_cursor(page, seen, offset, scope_state):
    state = page.get("scope_state")
    if not isinstance(state, str) or not state or (scope_state is not None and state != scope_state):
        raise ValueError("Native intersection pagination changed scope.")
    if (type(page.get("offset")) is not int or page["offset"] != offset
            or any(type(pair.get("pair_index")) is not int or pair["pair_index"] != index
                   for index, pair in enumerate(page["pairs"], offset))):
        raise ValueError("Native intersection pagination returned out-of-order pairs.")
    cursor = page.get("next_cursor")
    if page.get("pagination_complete") is True:
        if cursor not in (None, ""):
            raise ValueError("A completed intersection query returned a continuation cursor.")
        if "remaining_candidate_pairs" in page and page["remaining_candidate_pairs"] != 0:
            raise ValueError("A completed intersection query reported nonzero remaining_candidate_pairs.")
        if "truncated" in page and page["truncated"] is not False:
            raise ValueError("A completed intersection query did not confirm truncated=false.")
        return None
    if (page.get("pagination_complete") is not False or not page["pairs"]
            or not isinstance(cursor, str) or not cursor or cursor in seen):
        raise ValueError("Native intersection pagination did not advance.")
    return cursor


def intersections(send, *, ids, include_block=False):
    """Count the whole requested scope; native paging stays private and bounded."""
    try:
        ids = object_ids(ids, 512, required=True)
        if type(include_block) is not bool:
            raise ValueError("include_block must be boolean.")
        path = bound_model_path()
    except (TypeError, ValueError, AttributeError) as exc:
        return wrapped_json_error(json.dumps(error_payload(str(exc), error_code="invalid_arguments")))
    cursor, seen, count, duplicates, evaluated = "", set(), 0, 0, 0
    scope_state, unassessed, unsupported = None, 0, []
    try:
        while True:
            page = None  # This request can fail before returning any current-page evidence.
            payload = dict(type="get_object_intersections", object_ids=ids, max_pairs=64,
                           include_blocks=include_block, cursor=cursor)
            raw = dispatch(send, payload, path, required_version=INTERSECTION_VERSION,
                           capability_name="intersection_queries")
            page = json.loads(raw)
            error = validate_intersection_page(page)
            if error:
                return wrapped_json_result(error)
            next_cursor = intersection_next_cursor(page, seen, evaluated, scope_state)
            if scope_state is None:
                scope_state = page["scope_state"]
                unsupported = intersection_unsupported(page, include_block)
            pairs = page["pairs"]
            count += sum(pair["overlap"]["status"] == "positive_volume" for pair in pairs)
            duplicates += sum(pair["overlap"]["status"] == IDENTICAL_GEOMETRY for pair in pairs)
            unassessed += sum(pair["overlap"]["status"] == "unknown" for pair in pairs)
            evaluated += len(pairs)
            if evaluated > 20000:
                raise ValueError("Native intersection query exceeded its 20000-candidate bound.")
            if next_cursor is None:
                counts = {"intersections": {"number": count}, "duplicates": {"number": duplicates}}
                return wrapped_json_result(partial_intersection(counts, page, unassessed, unsupported))
            seen.add(next_cursor)
            cursor = next_cursor
    except (TypeError, ValueError, AttributeError, KeyError) as exc:
        error = error_payload(str(exc), error_code="invalid_intersection_response")
        return wrapped_json_result(incomplete_intersection(error, page))
