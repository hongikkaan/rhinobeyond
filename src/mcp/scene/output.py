"""Expose Holon vocabulary without rewriting saved Rhino identities/history."""
from functools import wraps
import json
import re

from rhinobeyond.query_output import requires_full_evidence, select_fields, select_records


CORE = {"component_id", "name", "status", "registration_status", "availability", "object_count", "effective_object_count",
        "direct_object_count", "object_names", "object_types", "revision", "scene_revisions", "geometry_available"}
GROUPS = {
    "references": {"parent_component_id", "child_component_ids", "scene_ids", "rhino_group_id"},
    "geometry": {"object_ids", "direct_object_ids", "effective_object_ids", "objects", "effective_objects",
                 "pending_objects", "bounds_mm", "intersections", "pairs"},
    "scope": {"model_path", "expected_model_path", "file_name"},
    "audit": {"created_at", "updated_at", "observed_at"},
}

OBJECT_FIELDS = {"rhino_guid", "component_id", "name", "object_type", "bounds_mm"}


def project_holon(record, groups):
    if requires_full_evidence(record):
        return record
    selected = select_fields(record, groups, CORE, GROUPS)
    for key in ("objects", "effective_objects", "pending_objects"):
        if key in selected:
            selected[key] = select_records(selected[key], groups, OBJECT_FIELDS, GROUPS)
    return selected


def public_key(key):
    return re.sub(r'(^|_)component(s?)(?=_|$)', lambda m: m[1] + 'holon' + m[2], key)


def public_result(value, field=''):
    if isinstance(value, dict):
        return {public_key(key): public_result(item, key) for key, item in value.items()}
    if isinstance(value, list):
        return [public_result(item, field) for item in value]
    # Only generated diagnostics/options are rewritten. User names, goals,
    # reference text and stable ID values must remain byte-for-byte unchanged.
    if isinstance(value, str) and field in {'message', 'next_action', 'next_step', 'next_step_guide', 'available_details'}:
        return re.sub(r'\bcomponent(s)?\b', lambda m: 'holons' if m[1] else 'holon',
                      re.sub(r'\bComponents?\b', lambda m: 'Holons' if m[0].endswith('s') else 'Holon',
                             re.sub(r'\b(?:[a-z]+_)*component(?:s|_ids?|_count)?\b', lambda m: public_key(m[0]), value)))
    return value


def holon_output(function):
    @wraps(function)
    def invoke(*args, **kwargs):
        result = function(*args, **kwargs)
        if isinstance(result, str):
            return json.dumps(public_result(json.loads(result)), ensure_ascii=False)
        return public_result(result)
    return invoke
