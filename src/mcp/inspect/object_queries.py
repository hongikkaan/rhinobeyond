"""Bounded, capability-gated fixed observations of ordinary Rhino objects."""
import json
import uuid

from rhinobeyond.managed_paths import bound_model_path
from rhinobeyond.tool_response import error_payload, wrapped_json_error, wrapped_json_result
from rhinobeyond.managed_paths import relative_output
from rhinobeyond.inspect.object_inputs import FILTERS


OBJECT_FIELDS = frozenset({
    "id", "name", "layer_path", "object_type", "geometry_kind", "geometry_crc",
    "visible", "selected", "hidden", "locked", "bounds", "groups", "user_dictionary", "user_text",
    "geometry_valid", "solid", "manifold", "volume", "faces", "face_count",
})
TEXT_VALUE_STATE_VERSION = 10
LEGACY_GROUP_HINT = (
    "Top-level model objects only. scope=groups uses the distinct model-space members of the requested groups; "
    "other group relations do not expand the set. Block contents require result_mode=hierarchy."
)
GROUP_HINT = (
    "Top-level model objects only. Use scope=document with group_ids to include hidden and locked group members. "
    "Other group relations do not expand the set. Block contents require result_mode=hierarchy."
)


def object_ids(value, maximum, *, required=False):
    if not isinstance(value, list) or len(value) > maximum or (required and not value):
        raise ValueError(f"object_ids must contain {'1' if required else '0'}..{maximum} GUIDs.")
    normalized = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError("object_ids must be GUID strings.")
        parsed = uuid.UUID(item)
        if not parsed.int:
            raise ValueError("object_ids must not contain the empty GUID.")
        normalized.append(str(parsed))
    if len(set(normalized)) != len(normalized):
        raise ValueError("object_ids must be distinct.")
    return normalized


SHORTHAND_FILTER_KEYS = ("layer", "name", "object_type", "block", "material")


def validate_filters(filters):
    if isinstance(filters, dict) and isinstance(filters.get("user_dictionary"), dict) and "key" in filters["user_dictionary"]:
        raise ValueError(
            "filters.user_dictionary accepts a JSON array of up to 16 condition objects or include/exclude arrays. "
            'Pass the filters argument as {"user_dictionary":[{"source":"attributes",'
            '"key":"brief_probe","any_of":["yes"]}]}'
        )
    if isinstance(filters, dict):
        filters = dict(filters)
        for key in SHORTHAND_FILTER_KEYS:
            if key not in filters:
                continue
            value = filters[key]
            if isinstance(value, str) and value:
                filters[key] = {"include": [value]}
            elif isinstance(value, list) and value:
                filters[key] = {"include": value}
    result = FILTERS.validate_python(filters)
    for key, value in result.items():
        if isinstance(value, dict) and not value:
            raise ValueError(f"filters.{key} requires include or exclude.")
    for key in ("group", "user_text", "user_dictionary"):
        sides = result.get(key)
        if not isinstance(sides, dict):
            continue
        for side in ("include", "exclude"):
            mode = side + "_mode"
            values = sides.get(side)
            if values is None:
                continue
            if len(values) > 1 and mode not in sides:
                raise ValueError(f"Multiple filters.{key}.{side} values require {mode}=any or all.")
            if mode in sides and sides[mode] not in ("any", "all"):
                raise ValueError(f"filters.{key}.{mode} must be 'any' or 'all'.")
    return result


def metadata_terms(conditions):
    if isinstance(conditions, list):
        yield from conditions
    elif isinstance(conditions, dict):
        yield from conditions.get("include", ())
        yield from conditions.get("exclude", ())


def query(send, *, scope, ids, filters, include_geometry, offset, limit, expected_model_path,
          result_mode="objects", fields=None, face_offset=0, face_limit=128,
          expected_geometry_crcs=None, include_ids=False, group_ids=None,
          selected=False, inside_window=False, recursive=False, depth=1, expected_snapshot=""):
    try:
        if any(type(v) is not bool for v in (selected, inside_window, recursive)):
            raise ValueError("selected, inside_window and recursive must be booleans.")
        if scope != "current" and (selected or inside_window):
            raise ValueError("selected and inside_window require scope=current.")
        viewport_scope = scope == "inside_viewport"
        if viewport_scope:
            scope, inside_window = "current", True
        if scope not in ("current", "document"):
            raise ValueError("scope must be current, document or inside_viewport.")
        if selected and inside_window:
            raise ValueError("Choose selected or inside_window, not both.")
        ids = [] if ids is None else object_ids(ids, 4096, required=True)
        if ids and scope != "document":
            raise ValueError("object_ids requires scope=document.")
        try:
            groups = [] if group_ids is None else object_ids(group_ids, 64, required=True)
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("group_ids: " + str(exc).replace("object_ids", "group_ids")) from exc
        if groups and ids:
            raise ValueError("Choose group_ids or object_ids; their identity namespaces differ.")
        if not isinstance(expected_snapshot, str) or (expected_snapshot and
                (len(expected_snapshot) != 64 or any(c not in "0123456789abcdef" for c in expected_snapshot))):
            raise ValueError("expected_snapshot must be the snapshot token from the first page.")
        if type(offset) is not int or not 0 <= offset <= 100000 or type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("offset must be 0..100000 and limit 1..200.")
        if type(include_geometry) is not bool:
            raise ValueError("include_geometry must be boolean.")
        if type(include_ids) is not bool:
            raise ValueError("include_ids must be boolean.")
        if result_mode not in ("objects", "hierarchy", "summary"):
            raise ValueError("result_mode must be objects, hierarchy or summary.")
        if type(depth) is not int or not 1 <= depth <= 8:
            raise ValueError("depth must be an integer in 1..8; root depth is 1.")
        if recursive:
            if result_mode == "summary":
                raise ValueError("recursive returns a hierarchy, not a summary.")
            result_mode = "hierarchy"
        elif depth != 1:
            raise ValueError("depth greater than 1 requires recursive=true.")
        if offset and not expected_snapshot:
            raise ValueError("Subsequent pages require expected_snapshot from the first page.")
        if fields is not None and (not isinstance(fields, list) or not fields
                or any(not isinstance(field, str) or field not in OBJECT_FIELDS for field in fields)
                or len(set(fields)) != len(fields)):
            raise ValueError("fields must be distinct supported object fields: " + ", ".join(sorted(OBJECT_FIELDS)))
        if type(face_offset) is not int or not 0 <= face_offset <= 100000 or type(face_limit) is not int or not 1 <= face_limit <= 128:
            raise ValueError("face_offset must be 0..100000 and face_limit 1..128.")
        crcs = {}
        if expected_geometry_crcs is not None:
            if not isinstance(expected_geometry_crcs, dict) or len(expected_geometry_crcs) > 4096:
                raise ValueError("expected_geometry_crcs must map at most 4096 object GUIDs to observed uint32 CRCs.")
            for key, crc in expected_geometry_crcs.items():
                identity = object_ids([key], 1, required=True)[0]
                if type(crc) is not int or not 0 <= crc <= 0xFFFFFFFF or identity in crcs:
                    raise ValueError("expected_geometry_crcs requires distinct object GUIDs and uint32 CRCs.")
                crcs[identity] = crc
        wants_faces = "faces" in fields if fields is not None else include_geometry
        if (face_offset or face_limit != 128) and not wants_faces:
            raise ValueError("Face pagination requires include_geometry=true or fields containing faces.")
        if crcs and (scope != "document" or set(crcs) - set(ids)):
            raise ValueError("expected_geometry_crcs keys must belong to the explicit document object_ids set.")
        if face_offset and (scope != "document" or not ids or set(crcs) != set(ids)):
            raise ValueError("A subsequent face page requires document object_ids and an observed CRC for every object.")
        if result_mode == "summary" and (fields is not None or include_geometry or crcs or face_offset or face_limit != 128):
            raise ValueError("Summary returns layer/type counts; object fields and face options require result_mode=objects.")
        if result_mode == "hierarchy" and (include_geometry or crcs or face_offset or face_limit != 128
                or set(fields or []) & {"geometry_valid", "solid", "manifold", "volume", "faces", "face_count"}):
            raise ValueError("Geometry detail and face editing references require result_mode=objects; hierarchy describes occurrences and metadata.")
        typed_keys = {"layer", "name", "object_type", "block"}
        filters = validate_filters(filters)
        payload = dict(type="get_rhino_objects", scope=scope, object_ids=ids, filters=filters,
                       include_geometry=include_geometry, offset=offset, limit=limit)
        extended = result_mode != "objects" or fields is not None or face_offset or face_limit != 128 or crcs
        if extended:
            payload.update(result_mode=result_mode, fields=fields, face_offset=face_offset,
                           face_limit=face_limit, expected_geometry_crcs=crcs)
        # Keep the private native route; older Bridges must not silently ignore group/expansion inputs.
        payload.update(group_ids=groups, selected=selected, inside_window=inside_window,
                       recursive=recursive, depth=depth, expected_snapshot=expected_snapshot)
        uses_user_text = "user_text" in filters or "user_text" in (fields or [])
        required_version = 6 if typed_keys.intersection(filters) else (5 if uses_user_text else 4)
        if {"group", "material"}.intersection(filters) or any(
                isinstance(filters.get(key), dict) for key in ("user_text", "user_dictionary")):
            required_version = 7
        if any(key in filters.get("group", {}) for key in ("include_mode", "exclude_mode")):
            required_version = 8
        shows_text = "user_text" in (fields or [])
        text_terms = list(metadata_terms(filters.get("user_text")))
        dictionary_terms = metadata_terms(filters.get("user_dictionary"))
        if (shows_text or any("any_of" not in term or "" in term["any_of"] for term in text_terms)
                or any("any_of" not in term for term in dictionary_terms)):
            required_version = 9
        if any("value_state" in term for term in text_terms):
            required_version = TEXT_VALUE_STATE_VERSION
        raw = dispatch(send, payload, expected_model_path, required_version=required_version)
        value = json.loads(raw)
        if isinstance(value, dict):
            if value.get("status") == "error":
                return wrapped_json_result(value)
            # Keep the public arguments visible when an older Bridge is still loaded.
            limitations = value.get("limitations")
            if isinstance(limitations, list) and LEGACY_GROUP_HINT in limitations:
                limitations[limitations.index(LEGACY_GROUP_HINT)] = GROUP_HINT
            if viewport_scope:
                value["scope"] = "inside_viewport"
            for key in ("schema", "model_path", "document_units", "tolerance_model_units"):
                value.pop(key, None)
        # Explicit requested identity fields take precedence over the general query default.
        show_ids = include_ids or bool({"id", "faces"} & set(fields or []))
        return wrapped_json_result(_object_output(value, show_ids))
    except (TypeError, ValueError, AttributeError) as exc:
        return wrapped_json_error(json.dumps(error_payload(str(exc), error_code="invalid_arguments")))


def _object_output(value, show_ids):
    """Apply the identity policy to observations and preserve user-defined metadata keys."""
    if isinstance(value, list):
        return [_object_output(item, show_ids) for item in value]
    if not isinstance(value, dict) or value.get("status") == "error":
        return relative_output(value)
    result = {}
    for key, item in value.items():
        if key in {"user_text", "user_dictionary"}:
            result[key] = item
        elif show_ids or (key not in {"id", "ids", "guid", "guids", "document_serial_number"}
                          and not key.endswith(("_id", "_ids", "_guid", "_guids"))):
            result[key] = _object_output(item, show_ids)
    return result


def dispatch(send, payload, expected_model_path, required_version=1, capability_name="object_observation"):
    try:
        payload["expected_model_path"] = bound_model_path(expected_model_path)
        encoded = json.dumps(payload, allow_nan=False).encode("utf-8")
        if len(encoded) > 262144:
            raise ValueError("Object observation request exceeds 256 KiB.")
    except (TypeError, ValueError) as exc:
        return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))
    try:
        raw = send(b'{"type":"get_rhino_context","selection_limit":0,"sections":[]}')
        snapshot = json.loads(raw)
        if not isinstance(snapshot, dict) or snapshot.get("status") not in ("success", "error"):
            raise ValueError("Bridge returned an invalid context response.")
        if snapshot["status"] == "error":
            return raw
        capability = snapshot.get("capabilities", {}).get(capability_name, 0)
        if type(capability) is not int or capability < required_version:
            return json.dumps(error_payload(f"Load a Bridge with {capability_name}>={required_version} before using this object query.",
                                           error_code="unsupported_object_observation"))
        return send(encoded)
    except Exception as exc:
        return json.dumps(error_payload(f"Could not observe Rhino objects: {exc}", error_code="bridge_error"))
