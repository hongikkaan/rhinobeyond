"""Bounded, read-only contact-sheet capture through a fixed native route."""
import base64
import io
import json
import math
import ntpath
import uuid

from fastmcp.tools import ToolResult
from mcp.types import ImageContent, TextContent
from PIL import Image
from rhinobeyond.capture.capture_artifacts import save_png
from rhinobeyond.capture.scope_resolution import (
    resolve_group_object_ids,
    resolve_holon_object_ids,
    resolve_scene_object_ids,
)
from rhinobeyond.inspect.context_query import display_mode_menu_error
from rhinobeyond.tool_response import script_result


MAX_TILES = 16
MAX_PIXELS = 16 * 1024 * 1024
MAX_IMAGE_BYTES = 4 * 1024 * 1024
DIRECTIONS = frozenset((
    "current", "top", "bottom", "front", "back", "left", "right",
    "iso_ne", "iso_nw", "iso_se", "iso_sw",
    "below_ne", "below_nw", "below_se", "below_sw",
))


def _error(code, message, **extra):
    return {"status": "error", "error_code": code, "message": message, **extra}


def _result(metadata, image=None):
    content = [TextContent(type="text", text=json.dumps(metadata, ensure_ascii=False))]
    if image is not None:
        content.append(ImageContent(type="image", data=image, mimeType="image/png"))
    return ToolResult(content=content, structured_content=metadata,
                      is_error=metadata.get("status") != "success")


def _request(payload, path):
    if not isinstance(payload, dict) or set(payload) - {"views", "width", "height", "columns", "model_view_id", "object_ids"}:
        raise ValueError("Use views, width, height, optional columns, model_view_id and shared object_ids.")
    if not isinstance(path, str) or not path.strip() or not ntpath.isabs(path):
        raise ValueError("The bound document must have an absolute saved model path.")
    views = payload.get("views")
    if not isinstance(views, list) or not 1 <= len(views) <= MAX_TILES:
        raise ValueError("views must contain 1..16 explicitly chosen tiles.")
    shared_ids = None
    if "object_ids" in payload:
        supplied = payload["object_ids"]
        if not isinstance(supplied, list) or not 1 <= len(supplied) <= 4096 or any(not isinstance(value, str) for value in supplied):
            count = len(supplied) if isinstance(supplied, list) else "not an array"
            raise ValueError(f"Shared object_ids must contain 1..4096 GUIDs; received {count}. An empty set never means the whole document.")
        try:
            shared_ids = [str(uuid.UUID(value)) for value in supplied]
        except (ValueError, AttributeError):
            raise ValueError("Shared object_ids must contain valid object GUIDs.") from None
        if len(set(shared_ids)) != len(shared_ids) or str(uuid.UUID(int=0)) in shared_ids:
            raise ValueError("Shared object_ids must contain distinct, nonempty GUIDs.")
    normalized = []
    for view in views:
        if not isinstance(view, dict) or set(view) - {"object_ids", "direction", "display_mode", "label", "frame_objects"}:
            raise ValueError("Each tile accepts object_ids, direction, display_mode, label and frame_objects.")
        direction = view.get("direction", "current")
        if not isinstance(direction, str) or direction not in DIRECTIONS:
            raise ValueError("Use a supported direction; current copies the source orientation.")
        ids = view.get("object_ids", [])
        if not isinstance(ids, list) or len(ids) > 512 or any(not isinstance(value, str) for value in ids):
            raise ValueError("object_ids must contain at most 512 distinct top-level object GUIDs.")
        try:
            ids = [str(uuid.UUID(value)) for value in ids]
        except (ValueError, AttributeError):
            raise ValueError("object_ids must contain valid object GUIDs.") from None
        if len(set(ids)) != len(ids) or str(uuid.UUID(int=0)) in ids:
            raise ValueError("object_ids must contain distinct, nonempty GUIDs.")
        if shared_ids is not None and ids:
            raise ValueError("Use either shared object_ids or per-tile object_ids, not both.")
        frame_objects = view.get("frame_objects", False)
        if type(frame_objects) is not bool or (
                frame_objects and (direction != "current" or not (ids or shared_ids))):
            raise ValueError("frame_objects must be a boolean; true requires current direction and object_ids.")
        mode, label = view.get("display_mode", ""), view.get("label", "")
        if not isinstance(mode, str) or len(mode) > 512 or not isinstance(label, str) or len(label) > 120:
            raise ValueError("display_mode is a name/GUID up to 512 characters; label is at most 120 characters.")
        normalized.append({"object_ids": ids, "direction": direction,
                           "display_mode": mode, "label": label})
        if frame_objects:
            normalized[-1]["frame_objects"] = True
    width, height = payload.get("width", 640), payload.get("height", 480)
    columns = payload.get("columns", math.ceil(math.sqrt(len(views))))
    if (type(width) is not int or type(height) is not int or not 128 <= width <= 2048
            or not 128 <= height <= 2048 or type(columns) is not int or not 1 <= columns <= len(views)):
        raise ValueError("Tile width/height must be 128..2048 pixels; columns must be 1..tile count.")
    rows = math.ceil(len(views) / columns)
    if width * columns * height * rows > MAX_PIXELS:
        raise ValueError("The complete contact sheet must not exceed 16 megapixels.")
    request = {"type": "capture_rhino_inspection", "expected_model_path": path,
               "views": normalized, "width": width, "height": height, "columns": columns}
    if shared_ids is not None:
        request["object_ids"] = shared_ids
    if "model_view_id" in payload:
        value = payload["model_view_id"]
        if not isinstance(value, str):
            raise ValueError("model_view_id must be a nonempty model viewport GUID.")
        try:
            identifier = uuid.UUID(value)
        except (ValueError, AttributeError):
            raise ValueError("model_view_id must be a valid model viewport GUID.") from None
        if identifier.int == 0:
            raise ValueError("model_view_id must be a nonempty model viewport GUID.")
        request["model_view_id"] = str(identifier)
    if len(json.dumps(request, ensure_ascii=False).encode("utf-8")) > 262144:
        raise ValueError("Capture request exceeds 256 KiB; narrow the object sets.")
    return request


def _verify_display_mode(tile, selector):
    mode = tile.get("display_mode")
    camera = tile.get("camera")
    if (not isinstance(mode, dict) or not isinstance(mode.get("name"), str)
            or not mode["name"].strip() or not isinstance(camera, dict)):
        raise ValueError("A tile with an explicit display mode must report the applied mode and camera.")
    try:
        mode_id = uuid.UUID(mode["id"])
        camera_mode_id = uuid.UUID(camera["display_mode_id"])
    except (KeyError, ValueError, AttributeError, TypeError):
        raise ValueError("Applied display mode and camera must identify their mode by GUID.") from None
    if mode_id.int == 0 or mode_id != camera_mode_id:
        raise ValueError("The applied display mode differs from the camera's display mode.")
    try:
        requested_id = uuid.UUID(selector.strip().removeprefix("(").removesuffix(")"))
    except ValueError:
        return  # Rhino resolves English and local names to IDs.
    if requested_id != mode_id:
        raise ValueError("The applied display mode differs from the requested GUID.")


def _prepare_payload(payload, path):
    if not isinstance(payload, dict):
        raise ValueError("Inspection capture payload must be a JSON object.")
    allowed = {
        "views", "width", "height", "columns", "model_view_id", "object_ids",
        "scene_id", "holon_ids", "group_ids", "preset", "display_mode",
    }
    if set(payload) - allowed:
        raise ValueError(
            "Use views or preset='iso_4', width, height, optional columns, model_view_id, "
            "display_mode, and at most one of object_ids/scene_id/holon_ids/group_ids."
        )
    scopes = [
        key for key in ("object_ids", "scene_id", "holon_ids", "group_ids")
        if (payload.get(key) not in (None, "") if key == "scene_id" else key in payload and payload[key] is not None)
    ]
    if len(scopes) > 1:
        raise ValueError("Specify at most one of object_ids, scene_id, holon_ids, or group_ids.")

    display_mode = payload.get("display_mode", "")
    if not isinstance(display_mode, str) or len(display_mode) > 512:
        raise ValueError("display_mode is a name/GUID up to 512 characters.")

    preset = payload.get("preset")
    views = payload.get("views")
    columns = payload.get("columns")
    if preset is not None:
        if preset != "iso_4":
            raise ValueError("Unsupported capture preset; only 'iso_4' is supported.")
        if views is not None:
            raise ValueError("Omit views when using preset='iso_4'.")
        views = [
            {"direction": direction, **({"display_mode": display_mode} if display_mode else {})}
            for direction in ("iso_ne", "iso_nw", "iso_se", "iso_sw")
        ]
        if columns is None:
            columns = 2
    else:
        if not isinstance(views, list):
            raise ValueError("views must contain 1..16 explicitly chosen tiles unless preset='iso_4' is used.")
        if display_mode:
            views = [
                ({**view, "display_mode": display_mode} if isinstance(view, dict) and not view.get("display_mode") else view)
                for view in views
            ]

    resolved_scope = None
    for key in ("scene_id", "holon_ids", "group_ids"):
        if key in scopes:
            resolved_scope = (key, payload[key])

    base = {
        key: value for key, value in payload.items()
        if key in {"width", "height", "model_view_id", "object_ids"} and value is not None
    }
    base["views"] = views
    if columns is not None:
        base["columns"] = columns
    if resolved_scope is not None:
        # Validate per-tile/view syntax before touching the store or bridge.
        probe = _request({**base, "object_ids": [str(uuid.UUID(int=1))]}, path)
        del probe
        return base, resolved_scope
    return base, None


def execute(send, payload, path, *, retrieval_store=None):
    """Validate before dispatch, gate the native capability, and return metadata plus PNG."""
    try:
        base_payload, scope = _prepare_payload(payload, path)
        if scope is not None:
            kind, value = scope
            if kind == "scene_id":
                base_payload["object_ids"] = resolve_scene_object_ids(send, retrieval_store, path, value)
            elif kind == "holon_ids":
                base_payload["object_ids"] = resolve_holon_object_ids(send, retrieval_store, path, value)
            elif kind == "group_ids":
                base_payload["object_ids"] = resolve_group_object_ids(send, path, value)
        request = _request(base_payload, path)
    except (TypeError, ValueError, KeyError) as exc:
        return _result(_error("invalid_arguments", str(exc)))
    try:
        capabilities = json.loads(send(b'{"type":"get_rhino_context","sections":[],"selection_limit":0}'))
        if not isinstance(capabilities, dict) or capabilities.get("status") != "success":
            return _result(_error("unsupported_inspection_capture", "Could not verify the capture capability."))
        if capabilities.get("capabilities", {}).get("inspection_capture") != 1:
            return _result(_error("unsupported_inspection_capture", "Load a Bridge with inspection_capture=1."))
        if request.get("model_view_id") and capabilities.get("capabilities", {}).get("inspection_model_view") != 1:
            return _result(_error("unsupported_inspection_model_view", "Load a Bridge with inspection_model_view=1."))
        if "object_ids" in request and capabilities.get("capabilities", {}).get("inspection_shared_scope") != 1:
            return _result(_error("unsupported_inspection_shared_scope", "Load a Bridge with inspection_shared_scope=1."))
        if any(tile["display_mode"] for tile in request["views"]):
            if error := display_mode_menu_error(capabilities["capabilities"]):
                return _result(error)
        response = send(json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8"))
        if len(response.encode("utf-8")) > 6 * 1024 * 1024:
            raise ValueError("Inspection capture response exceeds its bounded image and metadata budget.")
        response = json.loads(response)
    except Exception as exc:
        return _result(_error("bridge_error", f"Could not capture the inspection sheet: {exc}"))
    if not isinstance(response, dict):
        return _result(_error("invalid_capture_response", "Expected an inspection response object."))
    if response.get("status") != "success":
        response.pop("image", None)
        if response.get("error_code") == "layout_not_supported":
            try:
                vp_reply = json.loads(send(b'{"type":"get_rhino_context","sections":["viewports"],"selection_limit":0}'))
                viewports = vp_reply.get("viewports") if isinstance(vp_reply, dict) else None
                if isinstance(viewports, list):
                    available = [
                        {"id": item["id"], "name": item["name"]}
                        for item in viewports
                        if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("name"), str)
                    ]
                    if available:
                        response["available_model_views"] = available
            except Exception:
                pass
        return _result(response)
    try:
        tiles = response.get("tiles")
        if not isinstance(tiles, list) or len(tiles) != len(request["views"]):
            raise ValueError("Native tile metadata does not match the requested tile count.")
        shared_ids = request.get("object_ids")
        if shared_ids is not None:
            shared = response.get("shared_scope")
            if (not isinstance(shared, dict) or shared.get("object_ids") != shared_ids
                    or type(shared.get("object_count")) is not int
                    or shared["object_count"] != len(shared_ids)):
                raise ValueError("Native shared scope differs from the complete requested object set.")
        columns = request["columns"]
        rows = math.ceil(len(tiles) / columns)
        expected = (request["width"] * columns, request["height"] * rows)
        for index, tile in enumerate(tiles):
            if (not isinstance(tile, dict) or tile.get("index") != index
                    or tile.get("status") not in ("success", "error")
                    or tile.get("direction") != request["views"][index]["direction"]):
                raise ValueError("Native tile identity/status/direction is invalid.")
            if tile.get("status") == "success" and not isinstance(tile.get("scope"), dict):
                raise ValueError("A captured tile must report its actual scope.")
            if tile["status"] == "success" and request["views"][index]["display_mode"]:
                _verify_display_mode(tile, request["views"][index]["display_mode"])
            if tile.get("status") == "success" and shared_ids is not None:
                scope = tile["scope"]
                if (scope.get("shared_scope_ref") != "shared_scope.object_ids"
                        or scope.get("complete") is not True
                        or type(scope.get("eligible_count")) is not int
                        or scope["eligible_count"] != len(shared_ids)):
                    raise ValueError("A captured tile does not confirm the complete shared scope.")
        successful = sum(tile["status"] == "success" for tile in tiles)
        if (successful == 0 or type(response.get("complete")) is not bool
                or response["complete"] != (successful == len(tiles))):
            raise ValueError("Native completion metadata disagrees with the captured and failed tiles.")
        captured = response["image"]
        encoded = captured["data"]
        if captured.get("mime_type") != "image/png" or not isinstance(encoded, str):
            raise ValueError("Expected a base64 PNG.")
        if len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
            raise ValueError("The PNG exceeds 4 MiB.")
        raw = base64.b64decode(encoded, validate=True)
        if not raw or len(raw) > MAX_IMAGE_BYTES:
            raise ValueError("The PNG is empty or exceeds 4 MiB.")
        dimensions = (captured.get("width"), captured.get("height"))
        if any(type(value) is not int for value in dimensions) or dimensions != expected:
            raise ValueError("PNG metadata dimensions differ from the requested sheet.")
        with Image.open(io.BytesIO(raw)) as picture:
            if picture.format != "PNG" or picture.size != dimensions:
                raise ValueError("PNG dimensions or format differ from its metadata.")
            picture.load()
        metadata = {key: value for key, value in response.items() if key != "image"}
        if len(json.dumps(metadata, ensure_ascii=False).encode("utf-8")) > 512 * 1024:
            raise ValueError("Tile metadata exceeds 512 KiB.")
    except Exception as exc:
        return _result(_error("invalid_capture_response", f"Invalid inspection sheet: {exc}"))
    metadata["image_file"] = save_png(raw, "inspection")
    metadata["tiles"] = [script_result(tile) for tile in tiles]
    return _result(metadata, encoded)
