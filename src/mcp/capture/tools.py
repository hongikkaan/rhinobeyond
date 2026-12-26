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

from rhinobeyond.capture import inspection_capture, manipulation, named_view, view_capture, zoom_image
from rhinobeyond.capture.capture_artifacts import capture_directory, sanitize_capture_file_name, save_png
from rhinobeyond.managed_paths import bound_model_path
from rhinobeyond.standalone import needs_document
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload


def _viewport_result(metadata: dict) -> ToolResult:
    content = [TextContent(type="text", text=json.dumps(metadata, ensure_ascii=False))]
    return ToolResult(content=content, structured_content=metadata,
                      is_error=metadata.get("status") != "success")


def _validate_delivery_options(save_mode: str, file_name: str, include_image: bool) -> ToolResult | None:
    if save_mode not in ("temp", "save"):
        return _viewport_result(error_payload("save_mode must be 'temp' or 'save'.", error_code="invalid_arguments"))
    if type(include_image) is not bool:
        return _viewport_result(error_payload("include_image must be a boolean.", error_code="invalid_arguments"))
    try:
        sanitize_capture_file_name(file_name)
        if save_mode == "save":
            capture_directory("save")
    except (ValueError, KeyError) as exc:
        return _viewport_result(error_payload(str(exc), error_code="invalid_arguments"))
    return None


def _capture_result(response: dict, scale_percent: int, include_usage: bool,
                    *, kind: str = "viewport",
                    save_mode: str = "temp", file_name: str = "", include_image: bool = False) -> ToolResult:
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
    image_file = save_png(raw, kind, save_mode=save_mode, file_name=file_name)
    metadata = {"status": "success", "image_file": image_file}
    metadata.update({key: response[key] for key in ("view_change", "mutation_applied", "requires_reconciliation") if key in response})
    if response.get("labels_legend") is not None:
        metadata["labels_legend"] = response["labels_legend"]
    content = [ImageContent(type="image", data=encoded, mimeType="image/png")] if include_image else []
    if response.get("warnings"):
        metadata["warnings"] = response["warnings"]
    if include_usage:
        # Pixel patches, not compressed PNG bytes, drive this example estimate.
        # The client model/detail is not supplied by MCP; never call it actual usage.
        patches = ((dimensions[0] + 31) // 32) * ((dimensions[1] + 31) // 32)
        metadata["usage"] = {
            "width": dimensions[0], "height": dimensions[1], "scale_percent": scale_percent,
            "patches_32px": patches, "estimated_image_tokens": math.ceil(patches * 1.2),
            "assumption": "32px patches x 1.2, no provider resizing; actual model/detail may differ",
        }
    return ToolResult(content=content, structured_content=metadata)


def register(mcp, context):
    @public_tool(mcp, "capture_02-inspection", standalone=needs_document, annotations={'readOnlyHint': False, 'destructiveHint': False})
    def capture_rhino_inspection(
        views: list[dict] | None = None,
        width: StrictInt = 640,
        height: StrictInt = 480,
        columns: StrictInt | None = None,
        expected_model_path: str = "",
        model_view_id: str = "",
        object_ids: list[str] | None = None,
        scene_id: str = "",
        holon_ids: list[str] | None = None,
        group_ids: list[str] | None = None,
        preset: Literal["iso_4"] | None = None,
        display_mode: str = "",
    ) -> ToolResult:
        try:
            path = bound_model_path(expected_model_path)
        except ValueError as exc:
            return _viewport_result(error_payload(str(exc), error_code="invalid_arguments"))
        payload = {"width": width, "height": height}
        if views is not None:
            payload["views"] = views
        if columns is not None:
            payload["columns"] = columns
        if model_view_id != "":
            payload["model_view_id"] = model_view_id
        if object_ids is not None:
            payload["object_ids"] = object_ids
        if scene_id != "":
            payload["scene_id"] = scene_id
        if holon_ids is not None:
            payload["holon_ids"] = holon_ids
        if group_ids is not None:
            payload["group_ids"] = group_ids
        if preset is not None:
            payload["preset"] = preset
        if display_mode != "":
            payload["display_mode"] = display_mode
        return inspection_capture.execute(
            context._send_and_receive, payload, path,
            retrieval_store=getattr(context, "retrieval_store", None),
        )

    @public_tool(mcp, "capture_03-current_view", standalone=needs_document, annotations={'readOnlyHint': False, 'destructiveHint': False})
    def get_current_viewcapture(target_ids: list[str] | None = None, target_kind: str = "object",
                                isolate: StrictBool = False, scale_percent: StrictInt = 75,
                                include_usage: StrictBool = False, display_mode: str = "",
                                labels: StrictBool = False, depth: StrictInt = 1,
                                max_labels: StrictInt | None = None,
                                expected_model_path: str = "",
                                save_mode: Literal["temp", "save"] = "temp",
                                file_name: str = "",
                                include_image: StrictBool = False) -> ToolResult:
        if (invalid := _validate_delivery_options(save_mode, file_name, include_image)) is not None:
            return invalid
        result = view_capture.execute(
            context._send_and_receive, "get_current_viewcapture", target_kind=target_kind, target_ids=target_ids,
            isolate=isolate, scale_percent=scale_percent, include_usage=include_usage, display_mode=display_mode,
            labels=labels, depth=depth, max_labels=max_labels,
            expected_model_path=expected_model_path,
            retrieval_store=getattr(context, "retrieval_store", None),
        )
        return _capture_result(result, scale_percent, include_usage,
                               save_mode=save_mode, file_name=file_name, include_image=include_image)

    @public_tool(mcp, "capture_04-defined_view", standalone=needs_document, annotations={'readOnlyHint': False, 'destructiveHint': False})
    def get_defined_viewcapture(target_kind: str, target: str, scale_percent: StrictInt = 75,
                                include_usage: StrictBool = False, display_mode: str = "",
                                labels: StrictBool = False, depth: StrictInt = 1,
                                max_labels: StrictInt | None = None,
                                expected_model_path: str = "",
                                save_mode: Literal["temp", "save"] = "temp",
                                file_name: str = "",
                                include_image: StrictBool = False) -> ToolResult:
        if (invalid := _validate_delivery_options(save_mode, file_name, include_image)) is not None:
            return invalid
        result = view_capture.execute(context._send_and_receive, "get_defined_viewcapture", target_kind=target_kind, target=target,
                         scale_percent=scale_percent, include_usage=include_usage, display_mode=display_mode,
                         labels=labels, depth=depth, max_labels=max_labels,
                         expected_model_path=expected_model_path)
        return _capture_result(result, scale_percent, include_usage,
                               save_mode=save_mode, file_name=file_name, include_image=include_image)

    @public_tool(mcp, "capture_05-zoom_image", annotations={'readOnlyHint': True, 'destructiveHint': False, 'openWorldHint': False})
    def zoom_captured_image(
        image_path: str,
        crop_box: list[float] | None = None,
        region: Literal["full", "top_left", "top_right", "bottom_left", "bottom_right", "center"] | None = None,
        regions: list[dict] | None = None,
        grid_overlay: StrictBool = False,
        max_dimension: StrictInt = 1280,
        page: StrictInt | None = None,
        pages: list[StrictInt] | None = None,
        dpi: StrictInt | None = None,
        save_mode: Literal["temp", "save"] = "temp",
        file_name: str = "",
        include_image: StrictBool = False,
    ) -> ToolResult:
        return zoom_image.execute(
            image_path,
            crop_box=crop_box,
            region=region,
            regions=regions,
            grid_overlay=grid_overlay,
            max_dimension=max_dimension,
            page=page,
            pages=pages,
            dpi=dpi,
            save_mode=save_mode,
            file_name=file_name,
            include_image=include_image,
        )

    @public_tool(mcp, "view_01-manipulate", standalone=needs_document, annotations={"readOnlyHint": False, "destructiveHint": False,
                                                  "idempotentHint": False})
    def manipulate_view(
        operation: Literal["rotate", "zoom", "set_camera", "move", "restore_named_view"],
        mode: Literal["look", "orbit"] = None,
        yaw_deg: StrictFloat = None,
        pitch_deg: StrictFloat = None,
        factor: StrictFloat = None,
        camera_location: list[StrictFloat | StrictInt] | None = None,
        camera_target: list[StrictFloat | StrictInt] | None = None,
        camera_up: list[StrictFloat | StrictInt] | None = None,
        lens_mm: StrictFloat | StrictInt | None = None,
        forward: StrictFloat | StrictInt | None = None,
        right: StrictFloat | StrictInt | None = None,
        up: StrictFloat | StrictInt | None = None,
        named_view: str | None = None,
        expected_viewport_id: str = None,
        expected_model_path: str = None,
    ) -> ToolResult:
        return manipulation.execute(
            context._send_and_receive, operation, mode=mode, yaw_deg=yaw_deg,
            pitch_deg=pitch_deg, factor=factor,
            camera_location=camera_location, camera_target=camera_target,
            camera_up=camera_up, lens_mm=lens_mm,
            forward=forward, right=right, up=up, named_view=named_view,
            expected_viewport_id=expected_viewport_id,
            expected_model_path=expected_model_path,
        )

    @public_tool(mcp, "view_02-save_named_view", standalone=needs_document, annotations={"readOnlyHint": False, "destructiveHint": False})
    def save_named_view(
        name: str,
        overwrite: StrictBool = True,
        delete: StrictBool = False,
        viewport_id: str = "",
        aspect_ratio: StrictFloat | StrictInt | None = None,
        expected_model_path: str = "",
    ) -> ToolResult:
        return named_view.execute(
            context._send_and_receive,
            name,
            overwrite=overwrite,
            delete=delete,
            viewport_id=viewport_id,
            aspect_ratio=aspect_ratio,
            expected_model_path=expected_model_path,
        )
