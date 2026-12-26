"""Drawing presentation tools without a Sheet database registry."""
from rhinobeyond.tool_response import error_payload
from rhinobeyond.standalone import needs_document
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.capture.capture_artifacts import capture_directory
from rhinobeyond.drawing.standard import STANDARD_D, STANDARD_D_ID, STANDARD_D_LAYERS, StandardDLayerPath
from rhinobeyond.drawing import plan_section as section_operations
from rhinobeyond.managed_paths import bound_model_path, project_path, relative_path
from pydantic import StrictBool, StrictFloat, StrictInt
from typing import Literal
from inspect import Parameter, signature
import json
import math
import os
import socket
import uuid
from pathlib import Path


_LINETYPE_MANIFEST = Path(__file__).resolve().parent / "linetype" / "manifest.json"
_PRINT_DISPLAY_REVIEW_MACRO = (
    "_PrintDisplay _Scope=_Document _Viewport=_Model _State=_On _Color=_Print "
    "_Viewport=_Layout _State=_On _Color=_Print _DetailBorder=_UsePrintWidth _Enter"
)


def _add_print_review_preparation(response: str) -> str:
    try:
        result = json.loads(response)
    except (TypeError, ValueError):
        return response
    if not isinstance(result, dict) or result.get("status") != "success":
        return response
    result["print_display_review"] = {"macro": _PRINT_DISPLAY_REVIEW_MACRO}
    return json.dumps(result)


def _ensure_managed_export_target(path: Path, managed_produced: Path, managed_tmp: Path) -> None:
    resolved = path.resolve()
    in_produced = resolved.is_relative_to(managed_produced) and resolved != managed_produced
    in_tmp = resolved.is_relative_to(managed_tmp) and resolved != managed_tmp
    if not (in_produced or in_tmp):
        raise ValueError(
            "output_path must stay inside .rhinobeyond/produced/ (active Plan folder) or .rhinobeyond/tmp/. "
            "Pass a filename only to save into the active Plan artifact folder."
        )


def _send_bridge(send, payload: bytes, *, timeout: float | None = None) -> str:
    if timeout is not None:
        params = signature(send).parameters.values()
        if any(p.kind == Parameter.VAR_KEYWORD or p.name == "timeout" for p in params):
            return send(payload, timeout=timeout)
    return send(payload)


def register(mcp, context):
    """Register drawing tools against the assembling server's live services."""
    @public_tool(mcp, "drawing_01-apply_style", standalone=needs_document)
    def apply_drawing_style(
        recipe_id: str = "standard_d",
        layer_path: StandardDLayerPath = None,
        overwrite: StrictBool | None = None,
    ) -> str:
        recipe_id = recipe_id or STANDARD_D_ID
        standard_d = recipe_id == STANDARD_D_ID
        if layer_path is not None and not standard_d:
            return json.dumps(error_payload("layer_path is only available for the standard_d recipe."))
        recipe = STANDARD_D if standard_d else context.drawing_recipe_indexer.get(recipe_id)
        if not recipe:
            return json.dumps(error_payload(f"Unknown drawing recipe_id: {recipe_id}"))
        layers = recipe.get("layers", [])
        if layer_path is not None:
            layer = STANDARD_D_LAYERS.get(layer_path)
            if layer is None:
                return json.dumps(error_payload(f"Unknown standard D layer_path: {layer_path}"))
            # A chosen sublayer must not create its standard parent with Rhino defaults.
            layers = [layer, *(
                row for path, row in STANDARD_D_LAYERS.items() if layer_path.startswith(path + "::")
            )]
        preparation = recipe.get("review_preparation")
        prepare_review = isinstance(preparation, dict) and preparation.get("print_display") is True
        includes_standard = recipe.get("_layer_template") == STANDARD_D_ID
        payload = json.dumps({
            "type": "apply_drawing_style",
            **({"include_standard_d": True} if includes_standard else {}),
            "recipe_id": recipe_id,
            "layers": layers,
            "overwrite": (not standard_d) if overwrite is None and not includes_standard else overwrite,
            "linetype_manifest_path": str(_LINETYPE_MANIFEST),
        }).encode("utf-8")
        try:
            if standard_d or includes_standard or overwrite is False:
                observed = json.loads(context._send_and_receive(
                    b'{"type":"get_rhino_context","sections":[],"selection_limit":0}', timeout=60.0))
                capability = observed.get("capabilities", {}).get("drawing_style_protection")
                if observed.get("status") != "success" or type(capability) is not int or capability != 1:
                    return json.dumps(error_payload("Load a Bridge with drawing_style_protection=1."))
            response = context._send_and_receive(payload, timeout=60.0)
            return _add_print_review_preparation(response) if prepare_review else response
        except socket.timeout:
            return json.dumps(error_payload("Applying drawing style timed out."))
        except ConnectionRefusedError:
            return json.dumps(error_payload('Rhino bridge is unavailable. Start RhinoBeyondBridge first.'))
        except Exception as exc:
            return json.dumps(error_payload(f"Drawing style application failed: {exc}"))


    @public_tool(mcp, "drawing_04-import_hatches", standalone=needs_document)
    def import_drawing_hatch_patterns(asset_id: str) -> str:
        asset = context.drawing_asset_indexer.get(asset_id)
        if not asset:
            return json.dumps(error_payload(f"Unknown drawing asset_id: {asset_id}"))
        if not asset.get("file_available"):
            return json.dumps(error_payload(f"Drawing asset file is missing for {asset_id}."))
        resolved = asset["_resolved_file"]
        if not resolved.lower().endswith(".pat"):
            return json.dumps(error_payload(f"Asset {asset_id} is not a .pat hatch definition file."))
        payload = json.dumps({
            "type": "import_hatch_patterns",
            "file_path": resolved,
        }).encode("utf-8")
        try:
            return context._send_and_receive(payload, timeout=60.0)
        except socket.timeout:
            return json.dumps(error_payload("Hatch pattern import timed out."))
        except ConnectionRefusedError:
            return json.dumps(error_payload('Rhino bridge is unavailable. Start RhinoBeyondBridge first.'))
        except Exception as exc:
            return json.dumps(error_payload(f"Hatch pattern import failed: {exc}"))


    @public_tool(mcp, "drawing_06-generate_plan_section", standalone=needs_document, errors=True)
    def plan_section(operation: Literal["Create", "Update", "Move"], clipping_ids: list[str],
                          points: dict[str, list[StrictFloat | StrictInt]] | None = None,
                          hatch: StrictBool = True,
                          near_width: StrictFloat | StrictInt = 0.09, far_width: StrictFloat | StrictInt = 0.04,
                          near_dark: StrictFloat | StrictInt = 80.0, far_dark: StrictFloat | StrictInt = 45.0,
                          include_attachments: StrictBool | None = None,
                          section_width_source: Literal["source", "output_layer"] = "source") -> str:
        """Create excludes attached geometry by default; Update keeps the saved scope unless overridden."""
        try:
            payload = section_operations.request(operation, clipping_ids, points, hatch,
                                                 near_width, far_width, near_dark, far_dark,
                                                 bound_model_path(), include_attachments=include_attachments,
                                                 section_width_source=section_width_source)
        except (ValueError, TypeError, AttributeError, OverflowError) as exc:
            error = {**error_payload(str(exc), error_code="invalid_arguments"),
                     "mutation_state": "not_started"}
            guide = getattr(exc, "next_step_guide", None)
            if guide:
                error["next_step_guide"] = guide
            return json.dumps(error, ensure_ascii=False)
        return json.dumps(section_operations.dispatch(payload, context._send_and_receive), ensure_ascii=False)

    @public_tool(mcp, "drawing_07-export_layouts_pdf", standalone=needs_document, errors=True)
    def export_layouts_pdf(
        output_path: str = "",
        layout_names: list[str] | None = None,
        layout_ids: list[str] | None = None,
        raster_mode: StrictBool = True,
        expected_model_path: str = "",
    ) -> str:
        """Export Layouts to one PDF; defaults to full-sheet raster output (raster_mode=True)."""
        try:
            model_path = bound_model_path(expected_model_path)
            if type(raster_mode) is not bool:
                raise ValueError("raster_mode must be a boolean.")
            if layout_names is not None and layout_ids is not None:
                raise ValueError("Specify either layout_names or layout_ids, not both.")
            normalized_names = None
            normalized_ids = None
            if layout_names is not None:
                if (not isinstance(layout_names, list) or not layout_names
                        or any(not isinstance(name, str) or not name.strip() for name in layout_names)):
                    raise ValueError("layout_names must be a non-empty array of Layout names.")
                normalized_names = [name.strip() for name in layout_names]
                if len({name.lower() for name in normalized_names}) != len(normalized_names):
                    raise ValueError("layout_names must not contain duplicate names.")
            if layout_ids is not None:
                if (not isinstance(layout_ids, list) or not layout_ids
                        or any(not isinstance(value, str) or not value.strip() for value in layout_ids)):
                    raise ValueError("layout_ids must be a non-empty array of Layout GUIDs.")
                normalized_ids = []
                for value in layout_ids:
                    parsed = uuid.UUID(value)
                    if parsed.int == 0:
                        raise ValueError("layout_ids must not contain empty GUIDs.")
                    normalized_ids.append(str(parsed))
                if len(set(normalized_ids)) != len(normalized_ids):
                    raise ValueError("layout_ids must not contain duplicates.")

            project_root_env = os.environ.get("RHINOBEYOND_PROJECT_ROOT", "")
            root = Path(project_root_env).resolve() if project_root_env else Path(model_path).resolve().parent
            managed_produced = (root / ".rhinobeyond" / "produced").resolve()
            managed_tmp = (root / ".rhinobeyond" / "tmp").resolve()
            if not isinstance(output_path, str):
                raise ValueError("output_path must be a string.")
            raw_output = output_path.strip()
            if not raw_output:
                if project_root_env and (os.environ.get("RHINOBEYOND_ARTIFACT_DIR") or os.environ.get("RHINOBEYOND_CAPTURE_ROOT")):
                    directory, _ = capture_directory()
                    rel_dir = directory.relative_to(root)
                    destination = project_path((rel_dir / f"layouts-{uuid.uuid4().hex[:8]}.pdf").as_posix(), base=root)
                else:
                    raise ValueError("output_path is required and must be a .pdf path inside the project folder.")
            else:
                if '"' in raw_output or "\x00" in raw_output:
                    raise ValueError("output_path contains unsupported characters.")
                if not raw_output.lower().endswith(".pdf"):
                    raise ValueError("output_path must end in .pdf.")
                candidate = Path(raw_output)
                if candidate.is_absolute() or candidate.drive:
                    resolved_candidate = candidate.resolve()
                    if not resolved_candidate.is_relative_to(root):
                        raise ValueError("output_path must remain inside the managed project folder.")
                    rel = resolved_candidate.relative_to(root).as_posix()
                    destination = project_path(rel, base=root)
                else:
                    if any(part == ".." for part in candidate.parts):
                        raise ValueError("Use a relative path inside the managed project/artifact folder.")
                    if candidate.parts[:1] == (".rhinobeyond",):
                        destination = project_path(raw_output, base=root)
                    else:
                        artifact_dir = os.environ.get("RHINOBEYOND_ARTIFACT_DIR", "").strip()
                        capture_root = os.environ.get("RHINOBEYOND_CAPTURE_ROOT", "").strip()
                        if artifact_dir:
                            artifact_base = Path(artifact_dir)
                            if artifact_base.is_absolute() or artifact_base.drive:
                                resolved_artifact = artifact_base.resolve()
                                if not resolved_artifact.is_relative_to(root):
                                    raise ValueError("output_path must remain inside the managed project folder.")
                                base_rel = resolved_artifact.relative_to(root)
                            else:
                                base_rel = artifact_base
                            destination = project_path((base_rel / raw_output).as_posix(), base=root)
                        elif capture_root:
                            capture_base = Path(capture_root)
                            if capture_base.is_absolute() or capture_base.drive:
                                resolved_capture = capture_base.resolve()
                                if not resolved_capture.is_relative_to(root):
                                    raise ValueError("output_path must remain inside the managed project folder.")
                                base_rel = resolved_capture.parent.relative_to(root) / "exports"
                            else:
                                base_rel = capture_base.parent / "exports"
                            destination = project_path((base_rel / raw_output).as_posix(), base=root)
                        else:
                            destination = project_path((Path(".rhinobeyond/tmp/exports") / raw_output).as_posix(), base=root)
            _ensure_managed_export_target(destination, managed_produced, managed_tmp)
            destination.parent.mkdir(parents=True, exist_ok=True)
            rel_destination = destination.relative_to(root).as_posix()
            destination = project_path(rel_destination, base=root)
            _ensure_managed_export_target(destination, managed_produced, managed_tmp)
        except (ValueError, TypeError, OSError) as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))

        try:
            observed = json.loads(_send_bridge(
                context._send_and_receive,
                b'{"type":"get_rhino_context","sections":[],"selection_limit":0}',
                timeout=60.0,
            ))
            if (not isinstance(observed, dict) or observed.get("status") != "success"
                    or observed.get("capabilities", {}).get("layout_pdf_export") != 1):
                return json.dumps(error_payload(
                    "Load a Bridge with layout_pdf_export=1 before exporting Layout PDFs.",
                    error_code="unsupported_layout_pdf_export",
                ))
            request = {
                "type": "export_layouts_pdf",
                "expected_model_path": model_path,
                "output_path": str(destination),
                "raster_mode": raster_mode,
            }
            if normalized_names is not None:
                request["layout_names"] = normalized_names
            if normalized_ids is not None:
                request["layout_ids"] = normalized_ids
            response = json.loads(_send_bridge(
                context._send_and_receive,
                json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8"),
                timeout=120.0,
            ))
            if isinstance(response, dict) and response.get("status") == "success" and "output_path" in response:
                response["output_path"] = relative_path(response["output_path"], str(root))
            return json.dumps(response, ensure_ascii=False)
        except socket.timeout:
            return json.dumps(error_payload("Layout PDF export timed out.", error_code="bridge_timeout"))
        except ConnectionRefusedError:
            return json.dumps(error_payload("Rhino bridge is unavailable. Start RhinoBeyondBridge first.", error_code="bridge_unavailable"))
        except Exception as exc:
            return json.dumps(error_payload(f"Layout PDF export failed: {exc}", error_code="layout_pdf_export_failed"))

    @public_tool(mcp, "drawing_08-resolve_plan_section_sources", standalone=needs_document, errors=True)
    def resolve_plan_section_sources(
        object_ids: list[str],
        select: StrictBool = False,
        expected_model_path: str = "",
    ) -> str:
        try:
            model_path = bound_model_path(expected_model_path)
            if type(select) is not bool:
                raise ValueError("select must be a boolean.")
            if (not isinstance(object_ids, list) or not 1 <= len(object_ids) <= 4096
                    or any(not isinstance(value, str) or not value.strip() for value in object_ids)):
                raise ValueError("object_ids must contain 1..4096 PlanSection drawing GUIDs.")
            normalized_ids = []
            for value in object_ids:
                parsed = uuid.UUID(value)
                if parsed.int == 0:
                    raise ValueError("object_ids must not contain empty GUIDs.")
                normalized_ids.append(str(parsed))
            if len(set(normalized_ids)) != len(normalized_ids):
                raise ValueError("object_ids must contain distinct GUIDs.")
        except (ValueError, TypeError) as exc:
            return json.dumps(error_payload(str(exc), error_code="invalid_arguments"))

        try:
            observed = json.loads(_send_bridge(
                context._send_and_receive,
                b'{"type":"get_rhino_context","sections":[],"selection_limit":0}',
                timeout=60.0,
            ))
            if (not isinstance(observed, dict) or observed.get("status") != "success"
                    or observed.get("capabilities", {}).get("plan_section_sources") != 1):
                return json.dumps(error_payload(
                    "Load a Bridge with plan_section_sources=1 before resolving PlanSection sources.",
                    error_code="unsupported_plan_section_sources",
                ))
            request = {
                "type": "resolve_plan_section_sources",
                "expected_model_path": model_path,
                "object_ids": normalized_ids,
                "select": select,
            }
            return _send_bridge(
                context._send_and_receive,
                json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8"),
                timeout=60.0,
            )
        except socket.timeout:
            return json.dumps(error_payload("Resolving PlanSection sources timed out.", error_code="bridge_timeout"))
        except ConnectionRefusedError:
            return json.dumps(error_payload("Rhino bridge is unavailable. Start RhinoBeyondBridge first.", error_code="bridge_unavailable"))
        except Exception as exc:
            return json.dumps(error_payload(f"Resolving PlanSection sources failed: {exc}", error_code="plan_section_sources_error"))

    def _check_layout_capability():
        snapshot = json.loads(context._send_and_receive(b'{"type":"get_rhino_context","sections":[],"selection_limit":0}'))
        if not isinstance(snapshot, dict) or snapshot.get("status") not in ("success", "error"):
            raise ValueError("Bridge returned an invalid context response.")
        if snapshot["status"] == "error":
            return snapshot
        if snapshot.get("capabilities", {}).get("layout_management") != 1:
            return {**error_payload(
                "Load a Bridge with layout_management=1 before managing layouts or details.",
                error_code="unsupported_layout_management"), "mutation_state": "not_started"}
        return None

    @public_tool(mcp, "drawing_09-manage_layout", standalone=needs_document, errors=True)
    def manage_layout(
        operation: Literal["create", "update", "delete"],
        layout_id: str = "",
        layout_name: str = "",
        new_name: str = "",
        paper_preset: Literal["A4", "A3", "A2", "A1", "A0"] | None = None,
        orientation: Literal["landscape", "portrait"] | None = None,
        width_mm: StrictFloat | StrictInt | None = None,
        height_mm: StrictFloat | StrictInt | None = None,
        expected_model_path: str = "",
    ) -> str:
        """Create, update, or delete a Rhino Layout page inside a Rhino Undo record."""
        try:
            model_path = bound_model_path(expected_model_path)
        except ValueError as exc:
            return json.dumps({**error_payload(str(exc), error_code="invalid_arguments"),
                               "mutation_state": "not_started"})

        if operation not in ("create", "update", "delete"):
            return json.dumps({**error_payload("operation must be create, update or delete.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        for field_name, field_value in (
            ("layout_id", layout_id),
            ("layout_name", layout_name),
            ("new_name", new_name),
        ):
            if not isinstance(field_value, str):
                return json.dumps({**error_payload(f"{field_name} must be a string.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
        if layout_id:
            try:
                identity = uuid.UUID(layout_id)
                if not identity.int:
                    raise ValueError("empty GUID")
                layout_id = str(identity)
            except (ValueError, TypeError, AttributeError):
                return json.dumps({**error_payload("layout_id must be a valid nonempty GUID.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
        if paper_preset is not None and paper_preset not in ("A4", "A3", "A2", "A1", "A0"):
            return json.dumps({**error_payload("paper_preset must be A4, A3, A2, A1 or A0.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        if orientation is not None and orientation not in ("landscape", "portrait"):
            return json.dumps({**error_payload("orientation must be landscape or portrait.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        if (width_mm is None) != (height_mm is None):
            return json.dumps({**error_payload("Specify both width_mm and height_mm together.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        if paper_preset is not None and width_mm is not None:
            return json.dumps({**error_payload("Specify either paper_preset or width_mm/height_mm, not both.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        for dim_name, dim_val in (("width_mm", width_mm), ("height_mm", height_mm)):
            if dim_val is not None and (type(dim_val) not in (int, float) or not math.isfinite(dim_val) or dim_val <= 0):
                return json.dumps({**error_payload(f"{dim_name} must be a positive finite number.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
        if width_mm is not None and orientation is not None:
            if orientation == "landscape" and height_mm > width_mm:
                return json.dumps({**error_payload("width_mm must be >= height_mm when orientation is landscape.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
            if orientation == "portrait" and width_mm > height_mm:
                return json.dumps({**error_payload("height_mm must be >= width_mm when orientation is portrait.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})

        if operation == "create":
            if layout_id:
                return json.dumps({**error_payload("Do not pass layout_id when creating a layout.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
            if not (new_name.strip() or layout_name.strip()):
                return json.dumps({**error_payload("layout_name is required when creating a layout.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
        elif operation == "update":
            if not layout_id and not layout_name.strip():
                return json.dumps({**error_payload("Specify layout_id or layout_name to update a layout.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
            if not new_name.strip() and paper_preset is None and orientation is None and width_mm is None:
                return json.dumps({**error_payload("Specify at least one property to update on the layout.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
        else:
            if not layout_id and not layout_name.strip():
                return json.dumps({**error_payload("Specify layout_id or layout_name to delete a layout.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})

        payload: dict[str, object] = {
            "type": "manage_layout",
            "operation": operation,
            "expected_model_path": model_path,
        }
        if layout_id:
            payload["layout_id"] = layout_id
        if layout_name:
            payload["layout_name"] = layout_name
        if new_name:
            payload["new_name"] = new_name
        if paper_preset is not None:
            payload["paper_preset"] = paper_preset
        if orientation is not None:
            payload["orientation"] = orientation
        if width_mm is not None:
            payload["width_mm"] = float(width_mm)
            payload["height_mm"] = float(height_mm)

        dispatched = False
        try:
            gate_error = _check_layout_capability()
            if gate_error is not None:
                return json.dumps(gate_error, ensure_ascii=False)
            dispatched = True
            response = json.loads(context._send_and_receive(json.dumps(payload).encode("utf-8")))
            if not isinstance(response, dict):
                raise ValueError("Bridge returned an invalid layout management response.")
        except Exception as exc:
            return json.dumps({**error_payload(
                f"Layout management failed: {exc}",
                error_code="layout_management_unconfirmed" if dispatched else "layout_management_not_started"),
                "mutation_state": "unknown" if dispatched else "not_started"}, ensure_ascii=False)

        if response.get("status") != "success":
            return json.dumps({
                **error_payload(
                    response.get("message") or "Layout management failed.",
                    error_code=response.get("error_code") or "layout_management_error",
                ),
                "mutation_state": response.get("mutation_state") or ("unknown" if dispatched else "not_started"),
            }, ensure_ascii=False)
        native = response.get("result")
        if response.get("result_error") or not isinstance(native, dict) or not native.get("layout_id"):
            return json.dumps({**error_payload(
                "Layout management ran but its result could not be confirmed. Inspect Rhino before retrying.",
                error_code="layout_management_result_unavailable"), "mutation_state": "unknown"}, ensure_ascii=False)

        return json.dumps({
            "status": "executed",
            "layout_id": native["layout_id"],
            "layout_name": native.get("layout_name", ""),
            "width_mm": native.get("width_mm"),
            "height_mm": native.get("height_mm"),
            "orientation": native.get("orientation"),
        }, ensure_ascii=False)

    @public_tool(mcp, "drawing_10-manage_detail", standalone=needs_document, errors=True)
    def manage_detail(
        operation: Literal["create", "update", "delete"],
        layout_target: str,
        detail_id: str = "",
        bounds_mm: list[StrictFloat | StrictInt] | None = None,
        scale: StrictFloat | StrictInt | None = None,
        named_view: str = "",
        display_mode: str = "",
        clipping_plane_ids: list[str] | None = None,
        locked: StrictBool | None = None,
        expected_model_path: str = "",
    ) -> str:
        """Create, update, or delete a Detail viewport on a Layout inside a Rhino Undo record.

        On create, when clipping_plane_ids is non-empty and display_mode is omitted,
        AGENT_Section is applied automatically for non-PlanSection clipping/3D views.
        """
        try:
            model_path = bound_model_path(expected_model_path)
        except ValueError as exc:
            return json.dumps({**error_payload(str(exc), error_code="invalid_arguments"),
                               "mutation_state": "not_started"})

        if operation not in ("create", "update", "delete"):
            return json.dumps({**error_payload("operation must be create, update or delete.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        if not isinstance(layout_target, str) or not layout_target.strip():
            return json.dumps({**error_payload("layout_target must be a nonempty layout ID or name.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        for field_name, field_value in (
            ("detail_id", detail_id),
            ("named_view", named_view),
            ("display_mode", display_mode),
        ):
            if not isinstance(field_value, str):
                return json.dumps({**error_payload(f"{field_name} must be a string.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
        if detail_id:
            try:
                identity = uuid.UUID(detail_id)
                if not identity.int:
                    raise ValueError("empty GUID")
                detail_id = str(identity)
            except (ValueError, TypeError, AttributeError):
                return json.dumps({**error_payload("detail_id must be a valid nonempty GUID.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})

        if bounds_mm is not None:
            if (not isinstance(bounds_mm, list) or len(bounds_mm) != 4
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in bounds_mm)
                    or bounds_mm[2] <= bounds_mm[0] or bounds_mm[3] <= bounds_mm[1]):
                return json.dumps({**error_payload(
                    "bounds_mm must be [x_min, y_min, x_max, y_max] with x_max > x_min and y_max > y_min.",
                    error_code="invalid_arguments"), "mutation_state": "not_started"})

        if scale is not None and (type(scale) not in (int, float) or not math.isfinite(scale) or scale <= 0):
            return json.dumps({**error_payload("scale must be a positive finite number.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})
        if locked is not None and type(locked) is not bool:
            return json.dumps({**error_payload("locked must be a boolean.",
                                               error_code="invalid_arguments"), "mutation_state": "not_started"})

        normalized_clips: list[str] | None = None
        if clipping_plane_ids is not None:
            if not isinstance(clipping_plane_ids, list):
                return json.dumps({**error_payload("clipping_plane_ids must be an array of GUIDs.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
            normalized_clips = []
            for value in clipping_plane_ids:
                try:
                    identity = uuid.UUID(str(value))
                    if not identity.int:
                        raise ValueError("empty GUID")
                    cid = str(identity)
                    if cid not in normalized_clips:
                        normalized_clips.append(cid)
                except (ValueError, TypeError, AttributeError):
                    return json.dumps({**error_payload(f"Invalid clipping plane GUID: {value}",
                                                       error_code="invalid_arguments"), "mutation_state": "not_started"})

        if operation == "create":
            if detail_id:
                return json.dumps({**error_payload("Do not pass detail_id when creating a detail.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
        else:
            if not detail_id:
                return json.dumps({**error_payload(f"detail_id is required when {operation}ing a detail.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})
        if operation == "update":
            if (bounds_mm is None and scale is None and not named_view.strip()
                    and not display_mode.strip() and normalized_clips is None and locked is None):
                return json.dumps({**error_payload("Specify at least one property to update on the detail.",
                                                   error_code="invalid_arguments"), "mutation_state": "not_started"})

        payload: dict[str, object] = {
            "type": "manage_detail",
            "operation": operation,
            "layout_target": layout_target,
            "expected_model_path": model_path,
        }
        if detail_id:
            payload["detail_id"] = detail_id
        if bounds_mm is not None:
            payload["bounds_mm"] = [float(v) for v in bounds_mm]
        if scale is not None:
            payload["scale"] = float(scale)
        if named_view:
            payload["named_view"] = named_view
        if display_mode:
            payload["display_mode"] = display_mode
        if normalized_clips is not None:
            payload["clipping_plane_ids"] = normalized_clips
        if locked is not None:
            payload["locked"] = locked

        dispatched = False
        try:
            gate_error = _check_layout_capability()
            if gate_error is not None:
                return json.dumps(gate_error, ensure_ascii=False)
            dispatched = True
            response = json.loads(context._send_and_receive(json.dumps(payload).encode("utf-8")))
            if not isinstance(response, dict):
                raise ValueError("Bridge returned an invalid detail management response.")
        except Exception as exc:
            return json.dumps({**error_payload(
                f"Detail management failed: {exc}",
                error_code="detail_management_unconfirmed" if dispatched else "detail_management_not_started"),
                "mutation_state": "unknown" if dispatched else "not_started"}, ensure_ascii=False)

        if response.get("status") != "success":
            return json.dumps({
                **error_payload(
                    response.get("message") or "Detail management failed.",
                    error_code=response.get("error_code") or "detail_management_error",
                ),
                "mutation_state": response.get("mutation_state") or ("unknown" if dispatched else "not_started"),
            }, ensure_ascii=False)
        native = response.get("result")
        if response.get("result_error") or not isinstance(native, dict) or not native.get("detail_id"):
            return json.dumps({**error_payload(
                "Detail management ran but its result could not be confirmed. Inspect Rhino before retrying.",
                error_code="detail_management_result_unavailable"), "mutation_state": "unknown"}, ensure_ascii=False)

        return json.dumps({"status": "executed", **native}, ensure_ascii=False)
