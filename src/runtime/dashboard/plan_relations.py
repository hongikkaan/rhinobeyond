"""Plan membership, hierarchy and directed edges without database access."""

import json

PLAN_FILES = "generation_plan_files"
PHASE_FILES = "generation_phase_files"


def text(value):
    if value is None:
        return ""
    if isinstance(value, dict):
        return str(value.get("value", ""))
    return str(value)


def label(record, *fields):
    return next((text(record.get(field)).strip() for field in fields if text(record.get(field)).strip()), "이름 미기록")


def json_list(value):
    try:
        result = json.loads(value) if isinstance(value, str) else value
    except (ValueError, TypeError):
        return []
    return result if isinstance(result, list) else []


def membership_source(columns):
    """Incomplete direct assignment blocks fallback. Legacy phases retain context fallback."""
    if PLAN_FILES in columns:
        return "assigned" if {"plan_id", "file_name"} <= set(columns[PLAN_FILES]) else "incomplete"
    if "phase_id" in columns.get("generation_plans", ()):
        if PHASE_FILES in columns:
            if {"phase_id", "file_name"} <= set(columns[PHASE_FILES]):
                return "legacy_phase"
        elif {"phase_id", "file_name"} <= set(columns.get("generation_phases", ())):
            return "legacy_phase"
    return "context"


def task_ref(row, file_relations):
    key = text(row["plan_id"])
    result = {"id": key, "name": label(row, "title", "name")}
    if key in file_relations:
        result["file_relation"] = file_relations[key]
    return result


def task_links(record):
    """Yield each stored link with its meaning when viewed from either end."""
    previous = record.get("previous_id")
    if isinstance(previous, str) and previous:
        yield "previous", "next", previous
    for forward, reverse, field in (
        ("depends_on", "dependent", "depends_on_json"),
        ("parent", "child", "parent_plan_json"),
        ("child", "parent", "child_plan_json"),
    ):
        for target in json_list(record.get(field)):
            if isinstance(target, str) and 0 < len(target) <= 200:
                yield forward, reverse, target


def incoming_task_relations(records, catalogue):
    incoming = {row["plan_id"]: [] for row in records}
    for row in catalogue:
        matches = {(reverse, target) for _, reverse, target in task_links(row) if target in incoming}
        for reverse, target in matches:
            incoming[target].append((reverse, row["plan_id"]))
    return incoming


def adjacent(record, incoming):
    links = {(forward, target) for forward, _, target in task_links(record)}
    return sorted(links.union(incoming))


def outline(matches, statuses, file_relations):
    if not matches:
        return {"items": [], "truncated": False}
    # Relationships do not confer file membership.
    catalogue = {row["plan_id"]: row for row in matches}
    parents = {key: set() for key in catalogue}
    children_map = {key: set() for key in catalogue}
    for key, row in catalogue.items():
        for value in json_list(row.get("parent_plan_json")):
            if isinstance(value, str) and 0 < len(value) <= 200:
                parents[key].add(value)
                if value in children_map and value != key:
                    children_map[value].add(key)
        for child in json_list(row.get("child_plan_json")):
            if isinstance(child, str) and child in parents and child != key:
                parents[child].add(key)
                children_map[key].add(child)

    items = []
    for key in sorted(catalogue, key=lambda key: (label(catalogue[key], "title", "name"), key)):
        row = catalogue[key]
        previous = row.get("previous_id")
        previous_ref = None
        if isinstance(previous, str) and 0 < len(previous) <= 200:
            previous_ref = {
                "id": previous,
                "name": label(catalogue[previous], "title", "name") if previous in catalogue else None,
            }
        item = {
            **task_ref(row, file_relations),
            "status": statuses.get(key, row.get("status")),
            "version_no": row.get("version_no"),
            "child_count": len(children_map[key]),
            "matches": True,
            "parents": sorted(parents[key]),
            "previous": previous_ref,
        }
        items.append(item)
    return {"items": items, "truncated": False}
