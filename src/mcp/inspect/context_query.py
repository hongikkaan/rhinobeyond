"""Public context/selection projections over the private native observation contract."""
import json
from collections import defaultdict

from rhinobeyond.managed_paths import relative_output
from rhinobeyond.query_output import project_query
from rhinobeyond.tool_response import error_payload, wrapped_json_result


VIEW_CATALOGUES = ("named_views", "layouts")
DISCOVERY_SECTIONS = ("document", *VIEW_CATALOGUES, "layer_tree")
DEFAULT_SECTIONS = (*DISCOVERY_SECTIONS, "display_modes")
SECTIONS = (*DEFAULT_SECTIONS, "layout_details", "viewport", "editor", "viewports", "clipping_planes")
ALWAYS_IDENTIFIED = (*VIEW_CATALOGUES, "layout_details", "display_modes", "clipping_planes")
VIEW_LIST_LIMIT = 128


def _error(message, code="invalid_arguments"):
    return wrapped_json_result(error_payload(message, error_code=code))


def display_mode_menu_error(capabilities):
    if capabilities.get("display_mode_menu") != 1:
        return error_payload("Load a matching Rhino Bridge with display_mode_menu=1 to list or select modes from the View Display Mode Menu.",
                             error_code="unsupported_display_mode_menu")
    return None


def observe(send, sections, **options):
    request = {"type": "get_rhino_context", "sections": sections, "public_context": True, **options}
    return json.loads(send(json.dumps(request).encode("utf-8")))


def document_metadata(document, *, angle_key):
    if not isinstance(document, dict):
        return document
    return {
        **{key: document.get(key) for key in ("units", "absolute_tolerance", "modified", "object_count", "layer_count")},
        angle_key: document.get("angle_tolerance_radians"),
    }


def _group_layers(layers):
    if not isinstance(layers, list):
        raise ValueError("Rhino returned an invalid layer list.")
    children = defaultdict(list)
    ids = set()
    for layer in layers:
        layer_id, parent_id, name = layer["id"], layer["parent_id"], layer["name"]
        if not isinstance(layer_id, str) or not layer_id or layer_id in ids or not isinstance(name, str):
            raise ValueError("Rhino returned an invalid or duplicate layer identity.")
        ids.add(layer_id)
        children[parent_id].append((layer_id, name))
    return children, len(ids)


def _format_layer_tree(layers):
    children, layer_count = _group_layers(layers)
    lines = []
    pending = [(layer_id, name, 0) for layer_id, name in reversed(children[None])]
    while pending:
        layer_id, name, depth = pending.pop()
        line_name = name.replace("\r", r"\r").replace("\n", r"\n")
        lines.append("  " * depth + line_name)
        pending.extend((child_id, child_name, depth + 1) for child_id, child_name in reversed(children[layer_id]))
    if len(lines) != layer_count:
        raise ValueError("Rhino returned an incomplete or cyclic layer hierarchy.")
    return "\n".join(lines)


def layer_tree_object(layers):
    children, layer_count = _group_layers(layers)
    tree = {}
    visited = 0
    pending = [(tree, children[None])]
    # Native IDs link parents to children. Only names become public keys.
    while pending:
        branch, siblings = pending.pop()
        for layer_id, name in siblings:
            if name in branch:
                raise ValueError("Rhino returned duplicate sibling layer names.")
            child = {}
            branch[name] = child
            visited += 1
            if children[layer_id]:
                pending.append((child, children[layer_id]))
    if visited != layer_count:
        raise ValueError("Rhino returned an incomplete or cyclic layer hierarchy.")
    return tree


def project_discovery_section(section, value, warnings, *, format_layers=_format_layer_tree):
    if value is None:
        if not any(str(warning).startswith(f"{section}:") for warning in warnings):
            warnings.append(f"{section}: Rhino did not return the requested observation.")
        return None
    if section == "layer_tree":
        try:
            return format_layers(value)
        except (TypeError, KeyError, ValueError) as exc:
            warnings.append(f"layer_tree: {exc}")
            return None
    if not isinstance(value, list):
        warnings.append(f"{section}: Rhino returned an invalid list.")
        return None
    if len(value) > VIEW_LIST_LIMIT:
        warnings.append(f"{section}: first {VIEW_LIST_LIMIT} of {len(value)} returned.")
    rows = value[:VIEW_LIST_LIMIT]
    if section == "display_modes":
        # Older menu-capable Bridges return identities only. Keep their modes selectable.
        fallback = "이 Bridge가 표시 설정을 반환하지 않아 대표 뷰에서 선과 면의 표현을 확인한다."
        return [{"description": fallback, **row} for row in rows]
    if section == "layouts":
        return [_compact_layout_summary(row) for row in rows]
    return rows


def _compact_layout_summary(row):
    """Keep Layout overview compact by replacing repetitive clipping_plane_ids arrays with counts."""
    if not isinstance(row, dict) or not isinstance(row.get("details"), list):
        return row
    compact_details = []
    for detail in row["details"]:
        if not isinstance(detail, dict):
            compact_details.append(detail)
            continue
        item = {k: v for k, v in detail.items() if k != "clipping_plane_ids"}
        if "clipping_plane_count" not in item:
            clips = detail.get("clipping_plane_ids")
            item["clipping_plane_count"] = len(clips) if isinstance(clips, list) else 0
        compact_details.append(item)
    return {**row, "details": compact_details}


def _observe(send, sections):
    response = observe(send, sections)
    if not isinstance(response, dict) or response.get("status") not in ("success", "error"):
        raise ValueError("The Bridge returned an invalid context response.")
    if response["status"] == "success" and response.get("capabilities", {}).get("context_sections", 0) < 2:
        return error_payload("Load the matching Bridge with context_sections>=2 for context and selection queries.",
                             error_code="unsupported_context")
    if response["status"] == "success" and "display_modes" in sections:
        if error := display_mode_menu_error(response.get("capabilities", {})):
            return error
    return response


def query(send, sections=None, include_ids=False, include_editor_details=False):
    if type(include_ids) is not bool or type(include_editor_details) is not bool:
        return _error("include_ids and include_editor_details must be booleans.")
    sections = list(DEFAULT_SECTIONS) if sections is None else sections
    if not isinstance(sections, list) or any(not isinstance(s, str) or s not in SECTIONS for s in sections):
        return _error("sections must contain " + ", ".join(SECTIONS) + ".")
    try:
        response = _observe(send, sections)
        if response["status"] == "error":
            return wrapped_json_result(response)
        missing = [s for s in sections if s not in response]
        if missing:
            raise ValueError("The Bridge omitted requested sections: " + ", ".join(missing))
        warnings = list(response.get("warnings", []))
        result = {"status": "success", "warnings": warnings}
        for section in dict.fromkeys(sections):
            value = response[section]
            if section == "document":
                value = document_metadata(value, angle_key="angle_tolerance")
            elif section in (*VIEW_CATALOGUES, "layout_details", "layer_tree", "display_modes"):
                value = project_discovery_section(section, value, warnings)
            elif section == "editor" and isinstance(value, dict) and not include_editor_details:
                value = {k: value.get(k) for k in ("mode", "target", "stable", "warnings")}
            elif section == "editor" and isinstance(value, dict) and not include_ids and isinstance(value.get("evidence"), dict):
                value = {**value, "evidence": {k: v for k, v in value["evidence"].items() if k != "document_serial_number"}}
            result[section] = value
        # Only these three catalogues always retain IDs; other identities keep the usual policy.
        catalogues = {key: result.pop(key) for key in ALWAYS_IDENTIFIED if key in result}
        result = project_query(result, include_ids=include_ids)
        result.update(catalogues)
        return wrapped_json_result(relative_output(result, verbatim_fields=("name", "layer_tree")))
    except Exception as exc:
        return _error(f"Could not read the live Rhino context: {exc}", "bridge_error")
