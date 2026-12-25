"""Display fields from semantic snapshots and explicitly mapped live storage."""
import json

from .display import PLAN_STORAGE

_HEADER_FIELDS = {"title", "name", "status", "loop_no", "revision"}
_RELATION_FIELDS = {"file_name", "phase", "phase_id", "scene_id", "scene_ids", "previous_id",
                    "depends_on", "parent_plan", "child_plan"}
_INTERNAL_FIELDS = {"steps", "read_only", "operation", "step_id"}
_RELATION_JSON = {name + "_json": name for name in ("depends_on", "parent_plan", "child_plan")}


def _decode_ref(value):
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
            if isinstance(decoded, list):
                return decoded
        except ValueError:
            pass  # Keep unreadable legacy references as saved.
    return value


def _semantic_fields(record, raw_columns=()):
    fields = {}
    public_keys = PLAN_STORAGE["plan"].keys() | PLAN_STORAGE["loop"].keys() | _RELATION_FIELDS
    aliases = _RELATION_JSON | {column: key for key, column in PLAN_STORAGE["plan"].items() if column.endswith("_json")}
    for key, value in record.items():
        if key in aliases:
            key = aliases[key]
            if key in record:
                continue
            value = _decode_ref(value)
        if key in _HEADER_FIELDS or key in _INTERNAL_FIELDS or key.startswith("_") or key.endswith("_json"):
            continue
        if key in raw_columns and key not in public_keys:
            continue
        fields[key] = value
    return fields


def historical_fields(snapshot, raw_columns):
    fields = _semantic_fields(snapshot, raw_columns)
    # Historical relations are separate from the card's current navigation.
    if fields.get("phase") is not None:
        fields.pop("phase_id", None)
    if "scene_ids" in fields:
        fields.pop("scene_id", None)
    return fields


def current_fields(plan, loop, snapshot, raw_columns):
    fields = _semantic_fields(snapshot, raw_columns)
    # The legacy projection contains only the verified path, not raw Plan/Loop values.
    if plan.get("revision") is None and "loop_artifact_dir" in snapshot:
        fields["loop_artifact_dir"] = snapshot["loop_artifact_dir"]
    for key in _RELATION_FIELDS:
        fields.pop(key, None)
    # The producer puts an empty default in pre-Loop snapshots without a Loop row.
    if plan.get("loop_no") == 0 and "feedback" not in loop:
        fields.pop("feedback", None)

    # Only known fields are promoted from raw columns. Additional display keys
    # come from the read record saved under this exact Plan/Loop/revision.
    live = _storage_fields("plan", plan)
    live.update(_storage_fields("loop", loop))
    return fields | live


def _storage_fields(owner, record):
    fields = {}
    for key, column in PLAN_STORAGE[owner].items():
        if owner == "plan" and key in record:
            fields[key] = record[key]
        elif column in record:
            fields[key] = _decode_ref(record[column]) if column.endswith("_json") else record[column]
    return fields


def saved_loop_fields(loop, snapshot):
    # A surviving Loop row does not supply the values of an existing revision.
    fields = _storage_fields("loop", loop)
    if snapshot:
        fields = {key: fields[key] for key in ("loop_created_at",) if key in fields}
    return fields | snapshot