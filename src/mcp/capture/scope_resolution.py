"""Resolve Scene, Holon, and Rhino group handles into live model object GUIDs."""
from __future__ import annotations

import json
import uuid

from rhinobeyond.scene.document import observe_objects, observe_scene_groups, send_component_request

MAX_CAPTURED_OBJECTS = 4096
MAX_GROUP_BATCH = 64


def _scene_callbacks(send):
    def observe(request):
        return send_component_request(send, request)

    def observe_direct(model_path, ids):
        return observe_objects(send, model_path, ids)

    def observe_groups(model_path, ids, **recovery):
        return observe_scene_groups(observe, model_path, ids, **recovery)

    return observe, observe_direct, observe_groups


def resolve_scene_object_ids(send, retrieval_store, model_path: str, scene_ids: str | list[str]) -> list[str]:
    if retrieval_store is None:
        raise ValueError("Scene resolution requires a connected retrieval_store.")
    targets = [scene_ids] if isinstance(scene_ids, str) else list(scene_ids)
    if not targets or any(not isinstance(value, str) or not value.strip() for value in targets):
        raise ValueError("scene_id must be a non-empty Scene handle.")
    targets = list(dict.fromkeys(value.strip() for value in targets))

    observe, observe_direct, observe_groups = _scene_callbacks(send)
    collected: list[str] = []
    seen: set[str] = set()
    for sid in targets:
        rows = retrieval_store.scene_objects(
            sid, model_path, observe, observe_direct, native_groups=observe_groups,
        )
        for row in rows:
            guid = str(uuid.UUID(row["rhino_guid"]))
            if guid not in seen:
                seen.add(guid)
                collected.append(guid)
                if len(collected) > MAX_CAPTURED_OBJECTS:
                    raise ValueError(f"Resolved Scene objects exceed the {MAX_CAPTURED_OBJECTS}-object capture limit.")
    if not collected:
        joined = ", ".join(targets)
        raise ValueError(f"Scene {joined} resolved to no live model objects.")
    return collected


def resolve_holon_object_ids(send, retrieval_store, model_path: str, holon_ids: list[str]) -> list[str]:
    if retrieval_store is None:
        raise ValueError("Holon resolution requires a connected retrieval_store.")
    if (not isinstance(holon_ids, list) or not 1 <= len(holon_ids) <= MAX_GROUP_BATCH
            or any(not isinstance(value, str) or not value.strip() for value in holon_ids)):
        raise ValueError(f"holon_ids must contain 1..{MAX_GROUP_BATCH} non-empty Holon handles.")
    cleaned = [value.strip() for value in holon_ids]
    if len(set(cleaned)) != len(cleaned):
        raise ValueError("holon_ids must contain distinct Holon handles.")

    expected_model = retrieval_store._component_model_path(model_path)
    observe = lambda req: send_component_request(send, req)
    collected: list[str] = []
    seen: set[str] = set()
    for hid in cleaned:
        component = retrieval_store.get_component(hid, live=True, native_inspect=observe)
        if component is None or component.get("model_path") != expected_model:
            raise ValueError(f"Unknown holon_id in bound model: {hid}")
        if component.get("availability") != "present":
            raise ValueError(f"Holon {hid} is not present in the bound document.")
        for raw_guid in component.get("effective_object_ids") or ():
            guid = str(uuid.UUID(raw_guid))
            if guid not in seen:
                seen.add(guid)
                collected.append(guid)
                if len(collected) > MAX_CAPTURED_OBJECTS:
                    raise ValueError(f"Resolved Holon objects exceed the {MAX_CAPTURED_OBJECTS}-object capture limit.")
    if not collected:
        raise ValueError("Requested holon_ids resolved to no live model objects.")
    return collected


def resolve_group_object_ids(send, model_path: str, group_ids: list[str]) -> list[str]:
    if (not isinstance(group_ids, list) or not 1 <= len(group_ids) <= MAX_GROUP_BATCH
            or any(not isinstance(value, str) or not value.strip() for value in group_ids)):
        raise ValueError(f"group_ids must contain 1..{MAX_GROUP_BATCH} Rhino group GUIDs.")
    parsed: list[str] = []
    for raw in group_ids:
        try:
            guid = uuid.UUID(raw)
        except (ValueError, AttributeError) as exc:
            raise ValueError("group_ids must contain valid GUIDs.") from exc
        if guid.int == 0:
            raise ValueError("group_ids must not contain empty GUIDs.")
        parsed.append(str(guid))
    if len(set(parsed)) != len(parsed):
        raise ValueError("group_ids must contain distinct GUIDs.")

    collected: list[str] = []
    seen: set[str] = set()
    offset = 0
    while True:
        request = {
            "type": "get_rhino_objects",
            "scope": "groups",
            "group_ids": parsed,
            "expected_model_path": model_path,
            "filters": {},
            "fields": ["id"],
            "include_geometry": False,
            "offset": offset,
            "limit": 200,
        }
        reply = json.loads(send(json.dumps(request, allow_nan=False).encode("utf-8")))
        if not isinstance(reply, dict) or reply.get("status") != "success":
            message = reply.get("message") if isinstance(reply, dict) else None
            raise ValueError(message or "Could not resolve Rhino group members.")
        for item in reply.get("objects") or ():
            guid = str(uuid.UUID(item["id"]))
            if guid not in seen:
                seen.add(guid)
                collected.append(guid)
                if len(collected) > MAX_CAPTURED_OBJECTS:
                    raise ValueError(f"Resolved group objects exceed the {MAX_CAPTURED_OBJECTS}-object capture limit.")
        next_offset = reply.get("next_offset")
        if next_offset is None:
            break
        if type(next_offset) is not int or next_offset <= offset:
            raise ValueError("Invalid pagination while observing Rhino group members.")
        offset = next_offset
    if not collected:
        raise ValueError("Requested group_ids resolved to no live model objects.")
    return collected
