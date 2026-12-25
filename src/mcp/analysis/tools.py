"""MCP tools and bridge helpers for structural validation and overlays."""
import json
import math
import os
import re
import socket

from almond_mcp.standalone import needs_document
from almond_mcp.tool_declarations import public_tool
from almond_mcp.tool_response import error_payload

from .output import validation_display, validation_result
from . import asset_loads, native_structure, replay, structure_study

KARAMBA_ONLY_TYPES = ("shell", "gridshell", "membrane")
STRUCTURE_TYPES = ("beam", "frame", "truss", "shell", "canopy", "gridshell", "membrane", "highrise")
ENGINES = ("auto", "native", "karamba")
MATERIALS = ("Steel", "S235", "S355", "Concrete", "C30/37", "Wood", "Timber", "C24", "Aluminium", "Aluminum", "AlMgSi")
COLOR_BY_OPTIONS = ("displacement", "utilization")
VIEW_OPTIONS = ("deflection", "buckling")
DRAWN_STATES = {"pass", "fail", "indicative"}
OMITTED_SCALE = object()
_SHELL_REJECTION = "unsupported_shell"  # StructureModelExport's internal reason.
_DASHED_GUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_GUID = re.compile(rf"(?:{_DASHED_GUID}|[0-9a-f]{{32}}|\{{{_DASHED_GUID}\}}|\({_DASHED_GUID}\))", re.I)
_HEX_GUID = re.compile(r"\{0x[0-9a-f]{1,8},0x[0-9a-f]{1,4},0x[0-9a-f]{1,4},"
                       r"\{0x[0-9a-f]{1,2}(?:,0x[0-9a-f]{1,2}){7}\}\}", re.I)


def _is_object_guid(value):
    # ModelConditioner uses Guid.TryParse and rejects Guid.Empty in strict mode.
    text = value.strip()
    return (any(c in "123456789abcdefABCDEF" for c in text)
            and bool(_GUID.fullmatch(text) or _HEX_GUID.fullmatch("".join(text.split()))))


def _is_shell_rejection(issues, guids):
    # The bridge echoes the original request spelling for each rejected object.
    requested = set(guids)
    if not all(_is_object_guid(guid) for guid in requested):
        return False

    rejected = set()
    for issue in issues:
        if not isinstance(issue, dict) or issue.get("reason") != _SHELL_REJECTION:
            return False
        guid, message = issue.get("guid"), issue.get("message")
        if not isinstance(guid, str) or guid not in requested or guid in rejected:
            return False
        if not isinstance(message, str) or not message.strip():
            return False
        rejected.add(guid)
    return True


def _review_profile(design_basis, design_code, uls_combination, connections, stability, fabrication="cold_formed"):
    """Resolve the design inputs shared by a new validation and a new overlay."""
    code = native_structure.design_profile(design_basis, design_code, uls=uls_combination)
    if connections not in native_structure.CONNECTIONS:
        raise ValueError("connections must be 'rigid' or 'simple'.")
    if stability not in ("auto", "off"):
        raise ValueError("stability must be 'auto' or 'off'.")
    native_structure._fabrication(fabrication)
    return code


def register(mcp, context):
    """Register structural tools with overlay state for one application."""
    overlay = {}

    @public_tool(mcp, "analysis_02-validate_structure", standalone=needs_document, errors=True)
    def validate_structure(
        guids: list[str],
        structure_type: str = "beam",
        load_kn: float = 10.0,
        material: str = "Steel",
        engine: str = "auto",
        fixed_supports: bool = True,
        self_weight: bool = True,
        span_m: float | None = None,
        asset_loads: bool = False,
        floor_load_kn_m2: float = 0.0,
        floor_dead_kn_m2: float = 0.0,
        design_basis: str = "en1990",
        uls_combination: str | None = None,
        connections: str = "rigid",
        stability: str = "auto",
        design_code: str = "eurocode",
        detail: bool = False,
        fabrication: str = "cold_formed",
    ) -> str:
        if engine not in ENGINES:
            return json.dumps(error_payload("engine must be 'auto', 'native' or 'karamba'.",
                                            error_code="invalid_arguments"))

        def present(result):
            return json.dumps(validation_display(result, engine))

        if structure_type not in STRUCTURE_TYPES:
            return present(error_payload(
                f"structure_type must be one of: {', '.join(STRUCTURE_TYPES)}.",
                error_code="invalid_arguments"))
        if material not in MATERIALS:
            return present(error_payload(
                f"material must be one of: {', '.join(MATERIALS)}.",
                error_code="invalid_arguments"))

        request = {
            "type": "validate",
            "guids": guids,
            "structure_type": structure_type,
            "load_kn": load_kn,
            "material": material,
        }
        if not fixed_supports:
            request["fixed_rotations"] = False
        if not self_weight:
            request["self_weight"] = False

        requested = dict(guids=list(guids), structure_type=structure_type, load_kn=load_kn,
            material=material, engine=engine, fixed_supports=fixed_supports, self_weight=self_weight,
            span_m=span_m, asset_loads=asset_loads, floor_load_kn_m2=floor_load_kn_m2,
            floor_dead_kn_m2=floor_dead_kn_m2, design_basis=design_basis, uls_combination=uls_combination,
            connections=connections, stability=stability, design_code=design_code, detail=detail,
            fabrication=fabrication)

        result, note = None, None
        native_inputs = {}
        spec = None
        floor, err = _floor_spec(floor_load_kn_m2, floor_dead_kn_m2, engine)
        if err:
            return present(error_payload(err))
        try:
            code = _review_profile(design_basis, design_code, uls_combination, connections, stability,
                                   fabrication=fabrication)
        except ValueError as e:
            return present(error_payload(str(e), error_code="invalid_arguments"))
        if asset_loads:
            if engine == "karamba":
                return present(error_payload("asset_loads needs the native engine (engine='auto' or 'native')."))
            spec, err = _asset_load_spec()
            if err:
                return present(error_payload(err))
        if engine == "native" or (engine == "auto" and structure_type.lower() not in KARAMBA_ONLY_TYPES):
            result, note = _native_validation(guids, structure_type, load_kn, material, fixed_supports,
                                              self_weight, span_m, engine=engine, asset_spec=spec,
                                              floor_spec=floor, design=(design_basis, uls_combination, code),
                                              connections=connections, stability=stability, detail=detail,
                                              fabrication=fabrication, history=native_inputs)
            if isinstance(result, str):          # Native input/analysis error; do not switch engines.
                return present(json.loads(result))
        if result is None:
            try:
                response = context._send_and_receive(json.dumps(request).encode('utf-8'), timeout=60.0)
            except socket.timeout:
                return present(error_payload("Structural validation timed out (>60s)."))
            except ConnectionRefusedError:
                return present(error_payload("Connection refused. Is the RhinoAlmondBridge plugin loaded in Rhino?"))
            except Exception as e:
                return present(error_payload(f"Bridge error: {e}"))
            try:
                result = json.loads(response)
            except Exception:
                return present(error_payload("The bridge returned an invalid structural result."))
            if note and isinstance(result, dict):
                result.setdefault("warnings", []).append(note)
            if (spec or floor) and isinstance(result, dict):
                result.setdefault("warnings", []).append(
                    "Asset and floor loads were not applied: the Karamba route does not take them.")
            if note and isinstance(result, dict) and (design_basis or "").lower() == "en1990":   # fell back from native
                result.setdefault("warnings", []).append(
                    "The Karamba route checks unfactored loads; EN 1990 combinations apply to the native engine only.")

        # Only the project store can issue a reportable run ID.
        if isinstance(result, dict):
            result.pop("run_id", None)

        # Attach the constructibility cross-check (curated construction-system
        # span/depth guidance), then persist the run in the state DB so
        # export_structural_report can render an auditable history. Neither step
        # may ever break validation itself.
        try:
            if isinstance(result, dict) and result.get("status") in ("pass", "fail", "indicative"):
                span = None
                results_block = result.get("results")
                if isinstance(results_block, dict):
                    span = results_block.get("span_m")
                try:
                    check = context.construction_library.assess_span(structure_type, material, span)
                    result["construction_check"] = check
                    if check.get("warnings"):
                        result.setdefault("warnings", [])
                        result["warnings"].extend(check["warnings"])
                except Exception:
                    pass
                from almond_mcp import __version__
                method = (results_block or {}).get("analysis_method", "unknown")
                archived_overlay = native_inputs.pop("overlay", None)
                if method == "native":
                    inputs = dict(requested, validation_stations=native_structure.VALIDATION_STATIONS,
                        uls_combination=native_inputs["uls_expression"],
                        design_code=native_inputs["design_profile"],
                        deflection_limit_ratio=native_inputs["design_profile"]["values"]["deflection_limit_ratio"],
                        fabrication=native_structure._fabrication(fabrication),
                        connections=(connections or "rigid").lower(), stability=(stability or "auto").lower(),
                        asset_load_report=result.get("asset_loads"), floor_load_report=result.get("floor_loads"),
                        **native_inputs)
                else:
                    # Only the bridge request was applied. Native-only requested options
                    # must not be recorded as if Karamba/template/rule-based used them.
                    inputs = dict(request, fixed_rotations=fixed_supports, self_weight=self_weight)
                analysis = dict(engine=method, version=__version__, inputs=inputs)
                if method == "native" and os.environ.get("ALMOND_MODEL_PATH"):
                    analysis["model_path"] = os.environ["ALMOND_MODEL_PATH"]
                if archived_overlay:
                    analysis["overlay"] = archived_overlay
                result["run_id"] = context.retrieval_store.record_validation_run(
                    requested, result, guids, analysis=analysis,
                )
        except Exception:
            pass
        return present(result)


    def _asset_load_spec():
        """Placements + load table + catalogue facts for asset loads: (spec, None) or (None, error)."""
        try:
            table = asset_loads.LoadTable.from_library(context.GENERATED_LIBRARY_DIR)
        except Exception as e:
            return None, f"The asset load table is unavailable ({e})."
        try:
            reply = json.loads(context._send_and_receive(json.dumps({"type": "asset_placements"}).encode('utf-8'), timeout=60.0))
        except ConnectionRefusedError:
            return None, "Connection refused. Is the RhinoAlmondBridge plugin loaded in Rhino?"
        except Exception as e:
            return None, f"Could not read asset placements from Rhino ({e})."
        if not isinstance(reply, dict) or reply.get("status") != "ok":
            return None, "This bridge version cannot export asset placements (update almondbridge)."
        placements = reply.get("placements") or []
        catalogue = structure_study.asset_catalogue(placements, context.generated_asset_indexer.get)
        return {"placements": placements, "table": table, "catalogue": catalogue}, None


    def _floor_spec(imposed, dead, engine):
        """(spec | None, error | None) for floor area loads."""
        imposed, dead = float(imposed or 0.0), float(dead or 0.0)
        if imposed < 0 or dead < 0 or not (math.isfinite(imposed) and math.isfinite(dead)):
            return None, "Floor loads must be finite and non-negative (kN/m2)."
        if not imposed and not dead:
            return None, None
        if engine == "karamba":
            return None, "Floor loads need the native engine (engine='auto' or 'native')."
        return {"imposed": imposed, "dead": dead}, None


    def _export_error(message):
        return json.dumps({**error_payload(message), "execution_status": "failed"}), None

    def _read_structure_model(guids, engine):
        """Export the line model or return the native route's error or fallback note."""
        try:
            model = json.loads(context._send_and_receive(
                json.dumps({"type": "structure_model", "guids": guids, "strict_native": True}).encode('utf-8'), timeout=60.0))
        except ConnectionRefusedError:
            return _export_error("Connection refused. Is the RhinoAlmondBridge plugin loaded in Rhino?")
        except socket.timeout:
            return _export_error("Exporting the structural model timed out.")
        except Exception as e:
            return _export_error(f"The bridge could not export a structural model ({e}).")
        if not isinstance(model, dict):
            return _export_error("The bridge returned an invalid structural model.")
        if model.get("status") == "error" and model.get("error_code") == "invalid_structure_inputs":
            message, issues = model.get("message"), model.get("invalid_objects")
            if not isinstance(message, str) or not message.strip() or not isinstance(issues, list) or not issues:
                return _export_error("The bridge returned an invalid structural input rejection.")
            # Only a strict input rejection that confirms shell support permits a new analysis.
            if model.pop("can_fallback_to_karamba", False) is True:
                if not _is_shell_rejection(issues, guids):
                    return _export_error("The bridge returned an invalid shell-only rejection.")
                if engine == "auto":
                    return None, message + " Fell back to the Karamba route."
            # Preserve the public reason, including for mixed shell/non-shell rejections.
            for issue in issues:
                if isinstance(issue, dict) and issue.get("reason") == _SHELL_REJECTION:
                    issue["reason"] = "unsupported"
            return json.dumps({**model, "execution_status": "failed"}), None
        if model.get("status") != "ok" or model.get("strict_native") is not True:
            message = model.get("message") if model.get("status") == "error" else None
            if not isinstance(message, str) or not message:
                message = "The bridge cannot verify all requested structural inputs (update almondbridge)."
            return _export_error(message)
        if model.get("shells"):
            return _export_error("The bridge export contains shells without a confirmed shell-only rejection.")
        members = model.get("members")
        if not isinstance(members, list) or any(not isinstance(item, dict) for item in members):
            return _export_error("The bridge returned invalid structural members.")
        if not members:
            return _export_error("No line members found for the given GUIDs.")
        return model, None


    def _native_validation(guids, structure_type, load_kn, material, fixed_supports, self_weight, span_m, engine, *,
                           design, asset_spec=None, floor_spec=None, connections="rigid",
                           stability="auto", detail=False, fabrication="cold_formed", history=None):
        """Native frame check on the bridge's exported line model.

        Returns (result_dict, None) when it ran, (None, note) to fall back to the Karamba
        route after a confirmed shell-only rejection, or (json_error_string, None) when it must stop."""
        reply, note = _read_structure_model(guids, engine)
        if not isinstance(reply, dict):
            return reply, note
        if history is not None:
            history.update(model=reply, floor_load_spec=floor_spec, asset_load_spec=None)
            if asset_spec is not None:
                catalogue = asset_spec.get("catalogue") or {}
                table = asset_spec["table"]
                history["asset_load_spec"] = dict(placements=asset_spec["placements"], catalogue=catalogue,
                    basis=table.basis, loads={p["asset_id"]: table.lookup(p["asset_id"],
                        (catalogue.get(p["asset_id"]) or {}).get("category", "")) for p in asset_spec["placements"]})
        try:
            design_basis, uls, code = design
            if history is not None:
                history.update(design_profile=code.summary(),
                               uls_expression=code.uls(uls or None)[0] if code.factored else "unfactored")
            inputs = dict(fixed_supports=fixed_supports, self_weight=self_weight, asset_loads=asset_spec,
                          floor_loads=floor_spec, design_basis=design_basis, uls=uls, connections=connections,
                          stability=stability, design_code=code, fabrication=fabrication)
            analysis = native_structure.DesignAnalysis(reply, load_kn, material, **inputs)
            result = native_structure.validate(reply, structure_type.lower(), load_kn, material, span_m=span_m,
                                               detail=detail, _analysis=analysis, **inputs)
        except ValueError as e:
            return json.dumps(error_payload(str(e))), None
        if history is not None and result.get("execution_status") == "completed":
            # Same solved state and stations. Saving samples must not trigger a second solve.
            try:
                drawing, span = native_structure.view_result(reply, load_kn, material,
                    span_m=result["results"]["span_m"], stations=native_structure.VALIDATION_STATIONS,
                    _analysis=analysis, **inputs)
                history["overlay"] = {"result": drawing, "span_m": span}
            except ValueError:
                pass
        return result, None


    @public_tool(mcp, "analysis_03-visualize_structure", standalone=needs_document, errors=True)
    def visualize_structure(
        guids: list[str] | None = None,
        load_kn: float = 10.0,
        material: str = "Steel",
        beam_diameter_mm: float | None = None,
        beam_wall_mm: float | None = None,
        self_weight: bool = True,
        fixed_supports: bool = True,
        deflection_limit_ratio: float | None = None,
        span_m: float | None = None,
        color_by: str | None = None,
        scale: float | None = OMITTED_SCALE,
        reveal: float | None = None,
        reanalyze: bool = True,
        physics: bool | None = None,
        display_guids: list[str] | None = None,
        title: str = "",
        clear: bool = False,
        engine: str = "auto",
        asset_loads: bool = False,
        floor_load_kn_m2: float = 0.0,
        floor_dead_kn_m2: float = 0.0,
        design_basis: str = "en1990",
        uls_combination: str | None = None,
        connections: str = "rigid",
        stability: str = "auto",
        design_code: str = "eurocode",
        fabrication: str = "cold_formed",
        view: str = "deflection",
        run_id: int | None = None,
    ) -> str:
        nonlocal overlay
        if view not in VIEW_OPTIONS:
            return json.dumps(error_payload("view must be 'deflection' or 'buckling'.",
                                            error_code="invalid_arguments"))
        if run_id is not None and (run_id < 1 or guids is not None or clear or not reanalyze):
            return json.dumps(error_payload("Provide a positive run_id alone to replay, without guids, clear or reanalyze:false."))
        if not clear and reanalyze and run_id is None and not guids:
            return json.dumps(error_payload("Provide the curve (and support point) GUIDs to analyse."))
        if color_by is not None and color_by not in COLOR_BY_OPTIONS:
            return json.dumps(error_payload("color_by must be 'displacement' or 'utilization'.",
                                            error_code="invalid_arguments"))
        display = {"color_by": color_by, "reveal": None if reveal is None else max(0.0, min(1.0, reveal)),
                   "physics": physics, "title": title or None, "display_guids": display_guids}
        display = {key: value for key, value in display.items() if value is not None}
        if scale is not OMITTED_SCALE:
            display["scale"] = scale
        if not clear and not reanalyze:
            if not overlay.get("overlay_id"):
                return json.dumps(error_payload("Nothing to display in this session: show a result first.",
                                                error_code="overlay_changed"))
            draw = dict(display, type="structure_draw", expected_overlay_id=overlay["overlay_id"])
            return _present_overlay(draw, 30.0, overlay.get("report"))
        if run_id is not None:
            return _show_saved_run(run_id, view, display)
        if engine not in ENGINES:
            return json.dumps(error_payload("engine must be 'auto', 'native' or 'karamba'.",
                                            error_code="invalid_arguments"))
        if not clear and material not in MATERIALS:
            return json.dumps(error_payload(
                f"material must be one of: {', '.join(MATERIALS)}.",
                error_code="invalid_arguments"))
        code = design_code
        if not clear and reanalyze:
            try:
                code = _review_profile(design_basis, code, uls_combination, connections, stability,
                                       fabrication=fabrication)
                if view == "buckling" and engine == "karamba":
                    raise ValueError("view='buckling' needs the native engine.")
            except ValueError as e:
                return json.dumps(error_payload(str(e), error_code="invalid_arguments"))
        if deflection_limit_ratio is None:
            try:
                if not isinstance(code, native_structure.dc.Profile):
                    code = native_structure.design_profile(design_basis, code)
                deflection_limit_ratio = code.deflection_limit_ratio
            except ValueError as e:
                return json.dumps(error_payload(str(e), error_code="invalid_arguments"))
        request = {
            "type": "structure_view",
            "guids": guids or [],
            "load_kn": load_kn,
            "material": material,
            "self_weight": self_weight,
            "fixed_rotations": fixed_supports,
            "deflection_limit_ratio": deflection_limit_ratio,
            "reanalyze": reanalyze,
            "clear": clear,
            **display,
        }
        if beam_diameter_mm is not None:
            request["beam_diameter_mm"] = beam_diameter_mm
            request["beam_wall_mm"] = beam_wall_mm if beam_wall_mm is not None else beam_diameter_mm / 20.0
        if span_m is not None:
            request["span_m"] = span_m
        note = None
        spec = None
        floor = None
        if not clear and reanalyze:
            floor, err = _floor_spec(floor_load_kn_m2, floor_dead_kn_m2, engine)
            if err:
                return json.dumps(error_payload(err))
        if asset_loads and not clear and reanalyze:
            if engine == "karamba":
                return json.dumps(error_payload("asset_loads needs the native engine (engine='auto' or 'native')."))
            spec, err = _asset_load_spec()
            if err:
                return json.dumps(error_payload(err))
        if not clear and engine != "karamba":
            draw_engine = "native" if (view or "").lower() == "buckling" else engine
            reply, note = _native_view(request, guids, engine=draw_engine, asset_spec=spec, floor_spec=floor,
                                       design=(design_basis, uls_combination, code), connections=connections,
                                       stability=stability, view=view, fabrication=fabrication)
            if reply is not None:
                return reply
            # A confirmed shell fallback must not draw a result that omits requested loads.
            if floor is not None or spec is not None:
                return json.dumps(error_payload(
                    "The model contains shells. The Karamba fallback cannot apply floor or asset loads.",
                    error_code="unsupported_shell_loads"))
        report = {"warnings": [note]} if note else None
        return _present_overlay(request, 90.0, report)


    def _bridge_call(message: dict, timeout: float) -> str:
        try:
            return context._send_and_receive(json.dumps(message).encode('utf-8'), timeout=timeout)
        except socket.timeout:
            return json.dumps(error_payload(f"Structure view timed out (>{timeout:.0f}s)."))
        except ConnectionRefusedError:
            return json.dumps(error_payload("Connection refused. Is the RhinoAlmondBridge plugin loaded in Rhino?"))
        except Exception as e:
            return json.dumps(error_payload(f"Bridge error: {e}"))


    def _native_view(request: dict, guids, engine: str, asset_spec=None, floor_spec=None, design=("en1990", None, "eurocode"),
                     connections="rigid", stability="auto", view="deflection", fabrication="cold_formed"):
        """Solve natively and draw through the bridge's structure_draw overlay.

        Returns (reply_json, None) when it ran or must stop, (None, note) to fall back to Karamba."""

        model, note = _read_structure_model(guids, engine)
        if not isinstance(model, dict):
            return model, note

        load, material = request["load_kn"], request["material"]
        inputs = dict(fixed_supports=request["fixed_rotations"], self_weight=request["self_weight"],
                      diameter_mm=request.get("beam_diameter_mm"), wall_mm=request.get("beam_wall_mm"),
                      asset_loads=asset_spec, floor_loads=floor_spec, design_basis=design[0], uls=design[1],
                      connections=connections, stability=stability, design_code=design[2], fabrication=fabrication)
        analysis = native_structure.DesignAnalysis(model, load, material, **inputs)
        validation = validation_result(native_structure.validate(
            model, "beam", load, material, span_m=request.get("span_m"), limit_ratio=request["deflection_limit_ratio"],
            _analysis=analysis, **inputs))
        validation["analysis_method"] = "native"
        metrics = validation.get("results") or {}
        if validation["status"] == "error" or (validation.get("execution_status") == "failed" and view != "buckling"):
            if metrics.get("stability"):
                validation.update(stability=metrics["stability"], hint="view='buckling' draws the buckling mode.")
            if "mechanism_nodes_m" in metrics:
                validation["mechanism_nodes"] = len(metrics["mechanism_nodes_m"])
            return json.dumps(validation), None
        span = metrics.get("span_m") or request.get("span_m")
        try:
            result, span = native_structure.view_result(
                model, load, material, span_m=span, view=view, _analysis=analysis, **inputs)
        except native_structure.InstabilityError as e:
            return json.dumps({**validation, "message": str(e), "stability": e.report,
                               "hint": "view='buckling' draws the buckling mode."}), None
        except native_structure.fs.MechanismError as e:
            return json.dumps({**validation, "message": str(e), "mechanism_nodes": len(e.nodes)}), None
        except ValueError as e:
            return json.dumps(error_payload(str(e))), None
        return _present_native(request, result, span, validation), None


    def _present_native(request, result, span, validation, *, run_id=None):
        draw, reports = structure_study.draw_message(request, result, span, validation)
        view_review = reports["view_review"]
        report = {key: reports[key] for key in ("asset_loads", "floor_loads", "combinations", "connections",
                                               "stability", "buckling", "design_code") if reports[key] is not None}
        report.update({key: view_review[key] for key in ("status", "passed", "execution_status", "review_status",
                                                         "checks", "counts") if key in view_review})
        report["warnings"] = validation.get("warnings", result.get("warnings", []))
        for key in ("max_displacement_mm", "deflection_limit_mm"):
            if key in draw["result"]:
                report[key] = draw["result"][key]
        if run_id is not None:
            report["run_id"] = run_id
        return _present_overlay(draw, 60.0, report)


    def _show_saved_run(run_id, view, display):
        runs = context.retrieval_store.list_validation_runs(run_id=run_id)
        if not runs:
            return json.dumps(error_payload(f"No structural validation run with ID {run_id} in this project.",
                                            error_code="run_not_found"))
        try:
            request, drawing, span, saved = replay.saved_view(runs[0], view, os.environ.get("ALMOND_MODEL_PATH"))
        except replay.Unavailable as exc:
            return json.dumps(error_payload(f"Run {run_id}: {exc}", error_code="run_not_replayable"))
        return _present_native({**request, **display}, drawing, span, saved, run_id=run_id)


    def _present_overlay(draw, timeout, report):
        nonlocal overlay
        try:
            parsed = json.loads(_bridge_call(draw, timeout))
        except (ValueError, TypeError):
            parsed = None
        if not isinstance(parsed, dict):
            return json.dumps(error_payload("The bridge returned an invalid overlay response."))
        status = parsed.get("status")
        if not isinstance(status, str) or not (status in DRAWN_STATES or status == "error"
                                                or (status == "cleared" and draw.get("clear"))):
            return json.dumps(error_payload("The bridge returned an invalid overlay response."))
        if status in DRAWN_STATES:
            overlay_id = parsed.pop("overlay_id", None)
            if draw.get("expected_overlay_id") and draw["expected_overlay_id"] != overlay_id:
                overlay = {}
                return json.dumps(error_payload("The active overlay was replaced; show a result first.",
                                                error_code="overlay_changed"))
            parsed.setdefault("passed", None if status == "indicative" else status == "pass")
            if report:
                warnings = list(dict.fromkeys([*parsed.get("warnings", []), *report.get("warnings", [])]))
                parsed.update(report, warnings=warnings)
            if parsed.get("buckling"):
                # A mode shape has arbitrary amplitude, independent of the run's verdict.
                parsed.pop("max_displacement_mm", None)
                for element in parsed.get("elements", []):
                    element.pop("max_displacement_mm", None)
            overlay = {"overlay_id": overlay_id, "report": report} if overlay_id else {}
        elif status == "cleared" or parsed.get("error_code") == "overlay_changed":
            overlay = {}
        return json.dumps(parsed)
