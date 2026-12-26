"""Save, update, or delete Rhino Named Views through a strict Bridge route."""
import json
import math
from uuid import UUID

from fastmcp.tools import ToolResult

from rhinobeyond.managed_paths import bound_model_path


def _reply(body, detail=""):
    if detail:
        body = {**body, "message": detail}
    return ToolResult(
        content=[],
        structured_content=body,
        is_error=body.get("status") == "error",
    )


def _error(code, detail, applied=False):
    return _reply(
        {
            "status": "error",
            "error_code": code,
            "mutation_applied": applied,
            "requires_reconciliation": applied is None,
        },
        detail,
    )


def execute(send, name, *, overwrite=True, delete=False, viewport_id="", aspect_ratio=None, expected_model_path=""):
    try:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name must be a non-empty Named View name.")
        clean_name = name.strip()
        if len(clean_name) > 120:
            raise ValueError("name must be at most 120 characters.")
        if type(overwrite) is not bool or type(delete) is not bool:
            raise ValueError("overwrite and delete must be booleans.")
        if not isinstance(viewport_id, str):
            raise ValueError("viewport_id must be a string.")
        clean_viewport = viewport_id.strip()
        if delete and clean_viewport:
            raise ValueError("viewport_id cannot be supplied when delete is true.")
        if aspect_ratio is not None:
            if delete:
                raise ValueError("aspect_ratio cannot be supplied when delete is true.")
            if type(aspect_ratio) not in (int, float) or not math.isfinite(aspect_ratio) or not (0.5 <= float(aspect_ratio) <= 2.5):
                raise ValueError("aspect_ratio must be a finite number between 0.5 and 2.5.")
        request = {
            "type": "save_named_view",
            "name": clean_name,
            "overwrite": overwrite,
            "delete": delete,
            "expected_model_path": bound_model_path(expected_model_path or ""),
        }
        if clean_viewport:
            parsed = UUID(clean_viewport)
            if parsed.int == 0:
                raise ValueError("viewport_id cannot be an empty GUID.")
            request["viewport_id"] = str(parsed)
        if aspect_ratio is not None:
            request["aspect_ratio"] = float(aspect_ratio)
        payload = json.dumps(request, allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, AttributeError) as exc:
        return _error("invalid_arguments", str(exc))

    try:
        observation = json.loads(send(b'{"type":"get_rhino_context","sections":[],"selection_limit":0}'))
        capability = observation.get("capabilities", {}).get("named_view_management")
        if observation.get("status") != "success" or type(capability) is not int or capability != 1:
            raise ValueError("Load the matching Bridge with named_view_management=1.")
    except Exception:
        return _error("unsupported_named_view_management", "Could not verify Bridge named_view_management=1.")

    try:
        response = json.loads(send(payload))
        status = response.get("status")
        applied = response.get("mutation_applied")
        if status not in ("success", "error") or (type(applied) is not bool and applied is not None):
            raise ValueError("Bridge did not report a Named View mutation outcome.")
        if type(response.get("requires_reconciliation")) is not bool or response["requires_reconciliation"] != (applied is None):
            raise ValueError("Bridge reconciliation status disagreed with the Named View outcome.")
        if status == "error" and (applied is True or not isinstance(response.get("error_code"), str) or not response["error_code"].strip()):
            raise ValueError("Bridge reported an inconsistent Named View failure.")
        detail = response.pop("message", "")
        return _reply(response, detail)
    except Exception:
        return _error(
            "named_view_bridge_error",
            "Verify the document's Named Views before retrying.",
            None,
        )
