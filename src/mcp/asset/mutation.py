"""Preserve completion evidence for native asset mutations."""
import json
from typing import Literal
from uuid import UUID

from rhinobeyond.tool_response import document_required, error_payload


_PLACEMENT_TIMEOUT = 90.0
_SPACE_CAPABILITY = "asset_placement_space"
_PLACEMENT_UNCONFIRMED = "asset_placement_unconfirmed"
PlacementSpace = Literal["ModelSpace", "PageSpace"]


def placement_rejected(error_code: str, message: str, **fields) -> dict:
    return {**error_payload(message, error_code=error_code),
            "mutation_state": "not_started", "mutation_applied": False, **fields}


def _placement_ready(send, capabilities_required, observation_error):
    try:
        observed = json.loads(send(b'{"type":"get_rhino_context","sections":[],"selection_limit":0}'))
        if observed.get("status") != "success":
            raise ValueError("Document observation failed.")
        capabilities = observed.get("capabilities", {})
        for capability, code, message in capabilities_required:
            if capabilities.get(capability, 0) < 1:
                return placement_rejected(code, message)
        if capabilities.get(_SPACE_CAPABILITY) != 1:
            return placement_rejected("asset_space_unsupported", "Load a Bridge with explicit placement destinations and reconnect.")
    except Exception as exc:
        return placement_rejected(observation_error, f"Could not check Rhino placement capabilities: {exc}")


def _layout_guid(value):
    try:
        guid = UUID(value)
        return guid if guid.int and str(guid) == value.lower() else None
    except (AttributeError, ValueError, TypeError):
        return None


def _confirmed_space(reply, space, layout_id):
    guid = reply.get("object_guid")
    if not isinstance(guid, str) or not guid or reply.get("space") != space:
        return False
    if space == "ModelSpace":
        return "layout_id" not in reply
    actual = _layout_guid(reply.get("layout_id"))
    return actual is not None and actual == _layout_guid(layout_id)


def send_placement(
    send, *, asset_id: str, asset: dict, position: tuple[float, float, float],
    rotation_degrees: float, scale: float, library_id: str, request_type: str, action: str,
    space: PlacementSpace, layout_id: str | None,
    extra_metadata: dict | None = None, extra_request: dict | None = None,
    capabilities_required: tuple[tuple[str, str, str], ...] = (),
    observation_error: str = "asset_placement_not_started",
) -> dict:
    """Send block placement to the native handler for the selected library."""
    if space == "PageSpace" and _layout_guid(layout_id) is None:
        return placement_rejected("invalid_placement_destination", "Provide the Layout MainViewport ID as a nonempty GUID.")
    if send is None:
        return {**document_required(), "mutation_state": "not_started", "mutation_applied": False}
    if rejected := _placement_ready(send, capabilities_required, observation_error):
        return rejected

    request = {
        "type": request_type,
        "asset_id": asset_id,
        "file_path": asset["_resolved_file"],
        "name": f"{asset.get('product', '')} {asset.get('variant', '')}".strip(),
        "position": position,
        "rotation_degrees": rotation_degrees,
        "scale": scale,
        "space": space,
        **(extra_request or {}),
        "metadata": {
            "library_id": library_id,
            "product": asset.get("product"),
            "variant": asset.get("variant"),
            "category": asset.get("category"),
            "dimensions_mm": asset.get("dimensions_mm"),
            "drawing_roles": asset.get("drawing_roles", []),
            "lod": asset.get("lod"),
            **(extra_metadata or {}),
        },
    }
    if space == "PageSpace":
        request["layout_id"] = layout_id
    payload = json.dumps(request).encode("utf-8")
    reply = send_mutation(send, payload, timeout=_PLACEMENT_TIMEOUT, action=action)
    if reply["status"] == "success" and not _confirmed_space(reply, space, layout_id):
        reply = unresolved("Rhino did not confirm the instance GUID and destination. Inspect Rhino before retrying.", reply=reply)
    if reply["status"] != "success":
        if reply.get("requires_reconciliation") and not reply.get("error_code"):
            reply["error_code"] = _PLACEMENT_UNCONFIRMED
        reply.pop("space", None)
        reply.pop("layout_id", None)
    return reply


def unresolved(message: str, *, reply=None, imported_guids=None, partial=False) -> dict:
    result = {
        **(reply or {}),
        "status": "error",
        "message": message,
        "mutation_state": "partial" if partial else "unknown",
        "mutation_applied": None,
        "requires_reconciliation": True,
    }
    if imported_guids:
        result["imported_guids"] = imported_guids
    return result


def send_mutation(send, payload: bytes, *, timeout: float, action: str) -> dict:
    try:
        result = json.loads(send(payload, timeout=timeout))
        if not isinstance(result, dict) or result.get("status") not in {"success", "error"}:
            raise ValueError("Invalid native response")
    except ConnectionRefusedError:
        return {"status": "error", "message": "Rhino bridge is unavailable.",
                "mutation_state": "not_started", "mutation_applied": False}
    except Exception as exc:
        return unresolved(f"{action} completion is unconfirmed: {exc}. Inspect Rhino before retrying.")
    state = result.get("mutation_state")
    if (result.get("result_error") or state in ("partial", "unknown")
            or result["status"] == "error" and state != "not_started"):
        return unresolved(result.get("message") or f"{action} completion is unconfirmed. Inspect Rhino before retrying.",
                          reply=result, partial=state == "partial")
    return result
