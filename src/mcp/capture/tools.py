"""Capture inspection tiles and viewports or manipulate the current camera."""
import base64
import io
import json
import math
from typing import Literal

from fastmcp.tools import ToolResult
from mcp.types import ImageContent, TextContent
from PIL import Image as PillowImage
from pydantic import StrictBool, StrictFloat, StrictInt

from almond_mcp.capture import inspection_capture, manipulation, view_capture
from almond_mcp.capture.capture_artifacts import save_png
from almond_mcp.managed_paths import bound_model_path
from almond_mcp.standalone import needs_document
from almond_mcp.tool_declarations import public_tool
from almond_mcp.tool_response import error_payload


def _viewport_result(metadata: dict) -> ToolResult:
    content = [TextContent(type="text", text=json.dumps(metadata, ensure_ascii=False))]
    return ToolResult(content=content, structured_content=metadata,
                      is_error=metadata.get("status") != "success")


def _capture_result(response: dict, scale_percent: int, include_usage: bool,
                    *, kind: str = "viewport", requested_size: tuple[int, int] | None = None) -> ToolResult:
    if response.get("status") != "success":
        response.pop("image", None)
        return _viewport_result(response)
    try:
        scale_percent = response.get("scale_percent", scale_percent)
        if type(scale_percent) is not int or not 1 <= scale_percent <= 100:
            raise ValueError("Invalid actual capture scale.")
        captured = response["image"]
        encoded = captured["data"]
        byte_limit = 4 * 1024 * 1024
        if captured["mime_type"] != "image/png" or not isinstance(encoded, str):
            raise ValueError("Expected base64 PNG image data. Load the matching Bridge runtime if it still returns JPEG.")
        if len(encoded) > 4 * ((byte_limit + 2) // 3):
            raise ValueError("The captured PNG exceeds 4 MiB; use a lower scale_percent.")
        raw = base64.b64decode(encoded, validate=True)
        if not raw or len(raw) > byte_limit:
            raise ValueError("The captured PNG is empty or exceeds 4 MiB.")
        dimensions = (captured["width"], captured["height"])
        source = (captured["source_width"], captured["source_height"])
        if requested_size is not None and (dimensions != requested_size or source != requested_size):
            raise ValueError("Captured dimensions do not match the explicit requested pixels.")
        if (any(type(value) is not int or value < 1 for value in (*dimensions, *source)) or
                dimensions[0] * dimensions[1] > 16 * 1024 * 1024 or
                dimensions != tuple(max(1, value * scale_percent // 100) for value in source)):
            raise ValueError("Captured dimensions do not match the requested percentage or exceed 16 megapixels.")
        with PillowImage.open(io.BytesIO(raw)) as picture:
            if picture.format != "PNG" or picture.size != dimensions:
                raise ValueError("PNG dimensions or format do not match the capture metadata.")
            picture.load()
    except Exception as exc:
        error = error_payload(f"Invalid viewport image: {exc}", error_code="invalid_capture_response")
        error.update({key: response[key] for key in ("view_change", "mutation_applied", "requires_reconciliation", "warnings") if key in response})
        return _viewport_result(error)
    image_file = save_png(raw, kind)
    metadata = {"status": "success", "image_file": image_file}
    metadata.update({key: response[key] for key in ("view_change", "mutation_applied", "requires_reconciliation") if key in response})
    content = [ImageContent(type="image", data=encoded, mimeType="image/png"),
               TextContent(type="text", text=json.dumps(metadata, ensure_ascii=False))]
    if response.get("warnings"):
        content.append(TextContent(type="text", text=json.dumps({"warnings": response["warnings"]}, ensure_ascii=False)))
    if include_usage:
        # Pixel patches, not compressed PNG bytes, drive this example estimate.
        # The client model/detail is not supplied by MCP; never call it actual usage.
        patches = ((dimensions[0] + 31) // 32) * ((dimensions[1] + 31) // 32)
        usage = {"width": dimensions[0], "height": dimensions[1], "scale_percent": scale_percent,
                 "patches_32px": patches, "estimated_image_tokens": math.ceil(patches * 1.2),
                 "assumption": "32px patches x 1.2, no provider resizing; actual model/detail may differ"}
        content.append(TextContent(type="text", text=json.dumps(usage)))
    return ToolResult(content=content, structured_content=metadata)


def register(mcp, context):
    @public_tool(mcp, "capture_02-inspection", standalone=needs_document, annotations={'readOnlyHint': False, 'destructiveHint': False})
    def capture_rhino_inspection(views: list[dict], width: StrictInt = 640, height: StrictInt = 480,
                                 columns: StrictInt | None = None, expected_model_path: str = "",
                                 model_view_id: str = "", object_ids: list[str] | None = None) -> ToolResult:
        try:
            path = bound_model_path(expected_model_path)
        except ValueError as exc:
            return _viewport_result(error_payload(str(exc), error_code="invalid_arguments"))
        payload = {"views": views, "width": width, "height": height}
        if columns is not None:
            payload["columns"] = columns
        if model_view_id != "":
            payload["model_view_id"] = model_view_id
        if object_ids is not None:
            payload["object_ids"] = object_ids
        return inspection_capture.execute(context._send_and_receive, payload, path)

    @public_tool(mcp, "capture_03-current_view", standalone=needs_document, annotations={'readOnlyHint': False, 'destructiveHint': False})
    def get_current_viewcapture(target_ids: list[str] | None = None, target_kind: str = "object",
                                isolate: StrictBool = False, scale_percent: StrictInt = 75,
                                include_usage: StrictBool = False, display_mode: str = "",
                                labels: StrictBool = False, depth: StrictInt = 1,
                                width: StrictInt | None = None, height: StrictInt | None = None,
                                expected_model_path: str = "") -> ToolResult:
        result = view_capture.execute(context._send_and_receive, "get_current_viewcapture", target_kind=target_kind, target_ids=target_ids,
                         isolate=isolate, scale_percent=scale_percent, include_usage=include_usage, display_mode=display_mode,
                         labels=labels, depth=depth, width=width, height=height, expected_model_path=expected_model_path)
        return _capture_result(result, scale_percent, include_usage,
                               requested_size=(width, height) if width is not None and height is not None else None)

    @public_tool(mcp, "capture_04-defined_view", standalone=needs_document, annotations={'readOnlyHint': False, 'destructiveHint': False})
    def get_defined_viewcapture(target_kind: str, target: str, scale_percent: StrictInt = 75,
                                include_usage: StrictBool = False, display_mode: str = "",
                                labels: StrictBool = False, depth: StrictInt = 1,
                                width: StrictInt | None = None, height: StrictInt | None = None,
                                expected_model_path: str = "") -> ToolResult:
        result = view_capture.execute(context._send_and_receive, "get_defined_viewcapture", target_kind=target_kind, target=target,
                         scale_percent=scale_percent, include_usage=include_usage, display_mode=display_mode,
                         labels=labels, depth=depth, width=width, height=height, expected_model_path=expected_model_path)
        return _capture_result(result, scale_percent, include_usage,
                               requested_size=(width, height) if width is not None and height is not None else None)

    @public_tool(mcp, "capture_05-manipulate_view", standalone=needs_document, annotations={"readOnlyHint": False, "destructiveHint": False,
                                                  "idempotentHint": False})
    def manipulate_view(
        operation: Literal["rotate", "zoom"],
        mode: Literal["look", "orbit"] = None,
        yaw_deg: StrictFloat = None,
        pitch_deg: StrictFloat = None,
        factor: StrictFloat = None,
        expected_viewport_id: str = None,
        expected_model_path: str = None,
    ) -> ToolResult:
        return manipulation.execute(
            context._send_and_receive, operation, mode=mode, yaw_deg=yaw_deg,
            pitch_deg=pitch_deg, factor=factor, expected_viewport_id=expected_viewport_id,
            expected_model_path=expected_model_path,
        )
