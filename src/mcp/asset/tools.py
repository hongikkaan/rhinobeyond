"""Register asset tools and resources against the calling server's live context."""
from rhinobeyond.tool_response import document_required, error_payload
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.public_names import public_tool_name

import json
import math
from pathlib import Path
from typing import Literal

from fastmcp.resources import ResourceContent, ResourceResult

from rhinobeyond.analysis import asset_loads
from rhinobeyond import managed_paths
from rhinobeyond.asset import asset_passport
from rhinobeyond.asset import model_index
from rhinobeyond.asset.model_index import display_category, display_name
from rhinobeyond.asset import drawing_assets, drafting
from rhinobeyond.asset.library_index import asset_categories
from rhinobeyond.asset.mutation import PlacementSpace, placement_rejected as _placement_rejected, send_placement
from rhinobeyond.asset import exchange
from rhinobeyond.asset.exchange_runtime import Exchange


RECONNECT_INDEX = "Reconnect to load the published asset before making another change."
RECONCILE_PUBLICATION = "Compare the revision paths in the message with the registered 3DM and library manifest before retrying."
MISSING_DRAWING = 'No stored drawing for this asset'
MIN_DRAWING_ASSET_EXTRACT = 4
_LINKED_PLACEMENT_CAPABILITIES = (
    ("drawing_asset_linked", "linked_asset_unsupported", "Load a Bridge with linked 3DM asset support."),
    ("drawing_asset_instance_floor", "asset_floor_unsupported", "Load a Bridge with 3D asset instance Floor support."),
)


_DETAIL_FIELDS = (
    "asset_id", "product", "variant", "asset_dimension", "match_status", "source_only",
    "model_status", "verification_issue", "conversion_target", "drawing_roles", "description",
)


def _finite_number(value) -> bool:
    return type(value) is int or type(value) is float and math.isfinite(value)


def _search_record(asset: dict) -> dict:
    volume = asset.get("volume_m3")
    return {"name": display_name(asset), "category": display_category(asset),
            "volume_m3": volume if _finite_number(volume) else None}


def _name_candidate(asset: dict) -> dict:
    return {"asset_id": asset["asset_id"], "name": display_name(asset), "category": display_category(asset)}


def _detail_record(asset: dict, *, drawing_present: bool, model_present: bool) -> dict:
    record = {key: asset[key] for key in _DETAIL_FIELDS if key in asset}
    record.update(_search_record(asset))
    record["2d_ready"] = drawing_present
    record["3d_ready"] = model_present
    dimensions = asset.get("dimensions_mm")
    if isinstance(dimensions, dict):
        measured = {key: value for key, value in dimensions.items() if _finite_number(value)}
        if measured:
            record["dimensions_mm"] = measured
    tags = asset.get("tags")
    if isinstance(tags, list):
        record["tag"] = [tag for tag in tags if isinstance(tag, str)]
    return record


def _is_hatch(asset: dict) -> bool:
    return Path(asset.get("file") or "").suffix.lower() == ".pat"


def _hatch_guide(asset_id: str) -> str:
    return f"Call {public_tool_name('import_drawing_hatch_patterns')} tool with asset_id={asset_id!r}."


def _conversion_guide(asset_id: str, *, replace_existing: bool) -> str:
    replacement = ", and replace_existing=true" if replace_existing else ""
    return (f"Convert the source to 3DM, then call {public_tool_name('register_drawing_asset')} tool "
            f"with asset_id={asset_id!r}, source_3dm, name, category{replacement} before placement.")


def _refresh_guide(asset_id: str) -> str:
    return f"Call {public_tool_name('refresh_asset')} tool with asset_id={asset_id!r} before placement."


def _asset_guide(asset: dict, *, registered: bool) -> str | None:
    asset_id = asset["asset_id"]
    if _is_hatch(asset):
        return _hatch_guide(asset_id)
    if asset.get("source_only"):
        return _conversion_guide(asset_id, replace_existing=registered)
    if not asset.get("file_available"):
        return None
    place = f"Call {public_tool_name('place_drawing_asset')} tool with asset_id={asset_id!r}"
    if asset["asset_dimension"] == "3d":
        if asset["model_status"] == "needs_refresh" or not asset.get("sha256"):
            return _refresh_guide(asset_id)
        if asset["model_status"] != "ready":
            return None
        return f'{place}, space="ModelSpace", and floor. Use floor="" if the floor is unset.'
    return (f'{place} and the intended space: space="ModelSpace" or space="PageSpace". '
            'For PageSpace only, also pass the Layout MainViewport ID as layout_id.')


def _placement_result(asset_id: str, reply: dict) -> dict:
    guid = reply.get("object_guid")
    known_guid = isinstance(guid, str) and bool(guid)

    result = {key: reply[key] for key in (
        "definition_refreshed", "affected_existing_instances", "mutation_state", "mutation_applied",
        "requires_reconciliation", "imported_guids",
    ) if key in reply}
    if known_guid:
        result["rhino_guid"] = guid
    if reply["status"] == "success":
        destination = {key: reply[key] for key in ("space", "layout_id") if key in reply}
        return {**result, **destination, "status": "executed"}

    state = reply.get("mutation_state")
    error_code = reply.get("error_code")
    message = reply.get("message") or "Rhino could not confirm asset placement."
    if state == "not_started":
        result["mutation_applied"] = False
        error_code = error_code or "asset_placement_not_started"
        if error_code == "asset_needs_refresh":
            result["next_step_guide"] = _refresh_guide(asset_id)
            # Older Bridges used the private handler name in this message.
            message = message.replace("refresh_asset(asset_id)", public_tool_name("refresh_asset") + " tool")
    else:
        error_code = error_code or "asset_placement_unconfirmed"
        inspection = (f"In Rhino, locate object {guid} and check its actual space, including ModelSpace and Layouts."
                      if known_guid else "Inspect the Rhino document for any inserted instance or updated block definition.")
        result["next_step_guide"] = f"{inspection} Verify the placement before retrying."
    return {**result, **error_payload(message, error_code=error_code)}


def _registration_needs_doc(_arguments):
    error = document_required()
    return {**error, "registration_applied": False, "next_step_guide": error["message"]}


def register(mcp, context):
    """Register the existing asset API without freezing mutable server services."""

    @public_tool(mcp, "asset_00-search_list", annotations={'readOnlyHint': True, 'openWorldHint': False})
    def search_drawing_assets(
        query: str = "",
        category: str = "",
        asset_dimension: Literal["2d", "3d", "all"] = "all",
        max_width_mm: float = 0,
        max_depth_mm: float = 0,
        max_height_mm: float = 0,
        limit: int = 10,
        offset: int = 0,
        asset_id: str | None = None,
    ) -> dict:
        if asset_id is not None:
            return _drawing_details(asset_id)

        try:
            page = model_index.for_context(context).search_page(
                query=query,
                category=category,
                asset_dimension=asset_dimension,
                max_width_mm=max_width_mm,
                max_depth_mm=max_depth_mm,
                max_height_mm=max_height_mm,
                limit=limit,
                offset=offset,
            )
        except ValueError as exc:
            return error_payload(str(exc), error_code="invalid_arguments")
        page["assets"] = [_search_record(asset) for asset in page["assets"]]
        page["next_step_guide"] = (
            f"Pass the full name to {public_tool_name('get_drawing_asset')} tool. "
            f"Use its asset_id with {public_tool_name('place_drawing_asset')} tool when the detail permits placement."
        )
        return page


    @public_tool(mcp, "asset_01-get", annotations={'readOnlyHint': True, 'openWorldHint': False})
    def get_drawing_asset(asset_id: str | None = None, name: str | None = None) -> dict:
        if (asset_id is None) == (name is None) or not (asset_id or name or "").strip():
            return error_payload("Provide either an asset ID or the full asset name.", error_code="invalid_arguments")
        index = model_index.for_context(context)
        if name is not None:
            matches = index.matching_names(name)
            if not matches:
                return error_payload(f"Unknown asset name: {name}", error_code="asset_not_found")
            if len(matches) > 1:
                return {**error_payload("Several assets match this name. Choose an asset ID.",
                                        error_code="asset_name_ambiguous"),
                        "matches": [_name_candidate(match) for match in matches]}
            asset_id = matches[0]["asset_id"]
        asset = index.get(asset_id)
        if not asset:
            return error_payload(f"Unknown asset ID: {asset_id}", error_code="asset_not_found")
        model_present = Path(asset.get("file") or "").suffix.lower() == ".3dm" and asset["file_available"]
        result = {"asset": _detail_record(asset, drawing_present=_drawing_present(asset_id, asset),
                                        model_present=model_present)}
        guide = _asset_guide(asset, registered=asset_id in context.drawing_asset_indexer.assets)
        if guide:
            result["next_step_guide"] = guide
        return result


    def _extract_drawing_asset(source_path: str, normalized_path: str, output_path: str) -> dict:
        rhino_context = json.loads(context._send_and_receive(b'{"type":"get_rhino_context","selection_limit":0}'))
        version = rhino_context.get("capabilities", {}).get("drawing_asset_extract", 0)
        if rhino_context.get("status") != "success" or version < MIN_DRAWING_ASSET_EXTRACT:
            raise ValueError(
                f"Load a Bridge with drawing_asset_extract >= {MIN_DRAWING_ASSET_EXTRACT} "
                "to preserve visibility before registering or refreshing a 3DM asset"
            )
        response = context._send_and_receive(json.dumps({"type": "drawing_asset_extract",
            "source_path": source_path, "normalized_path": normalized_path,
            "output_path": output_path}).encode("utf-8"), timeout=90.0)
        if len(response.encode("utf-8")) > 262144:
            raise ValueError("Native extraction acknowledgement exceeds 256 KiB")
        return json.loads(response)


    def _publish_asset(publish, failure_code):
        try:
            result = publish()
        except drawing_assets.AssetIdAlreadyExists as exc:
            return {**error_payload(str(exc), error_code="asset_id_already_exists"),
                    "registration_applied": False}
        except drawing_assets.PublicationUnconfirmed as exc:
            return {**error_payload(str(exc), error_code="asset_publication_unconfirmed"),
                    "registration_applied": None, "requires_reconciliation": True,
                    "next_step_guide": RECONCILE_PUBLICATION}
        except Exception as exc:
            return {**error_payload(str(exc), error_code=failure_code), "registration_applied": False}
        try:
            context.drawing_asset_indexer._load()
        except Exception as exc:
            return {**error_payload(f"Asset files and manifest were published: {exc}",
                                    error_code="asset_index_refresh_failed"),
                    "registration_applied": True, "live_index_refreshed": False,
                    "next_step_guide": RECONNECT_INDEX}
        return result


    @public_tool(mcp, "asset_04-register", standalone=_registration_needs_doc, annotations={'destructiveHint': True, 'openWorldHint': False})
    def register_drawing_asset(source_3dm: str, asset_id: str, name: str,
                               category: str, tags: list[str] | None = None,
                               description: str = "", source_url: str = "",
                               replace_existing: bool = False, preparation_job: str = "") -> dict:
        if not category.strip():
            return {**error_payload("category must contain 1 to 100 characters", error_code="invalid_arguments"),
                    "registration_applied": False}

        def publish():
            if asset_id in context.diagram_asset_indexer.assets:
                raise ValueError('This asset ID belongs to the separate Diagram collection')
            generated = context.generated_asset_indexer
            legacy = generated.get(asset_id)
            previous = context.drawing_asset_indexer.get(asset_id)
            if previous and model_index.is_model_source(previous) and Path(previous.get("file", "")).suffix.lower() != ".3dm":
                legacy = previous
            return drawing_assets.register_prepared_3dm(Path(context.DRAWING_LIBRARY_DIR),
                source_3dm=source_3dm, asset_id=asset_id, name=name, category=category,
                tags=tags, description=description, source_url=source_url,
                replace_existing=replace_existing, preparation_job=preparation_job,
                extract=_extract_drawing_asset, legacy_source=legacy,
                fallback_categories=asset_categories(generated.assets.values()))

        return _publish_asset(publish, "asset_registration_failed")


    @public_tool(mcp, "asset_03-refresh", standalone=_registration_needs_doc, annotations={'destructiveHint': True, 'openWorldHint': False})
    def refresh_asset(asset_id: str) -> dict:
        return _publish_asset(lambda: drawing_assets.refresh_registered_asset(
            Path(context.DRAWING_LIBRARY_DIR), asset_id, extract=_extract_drawing_asset), "asset_refresh_failed")


    def list_assets(
        category: str = "",
        limit: int = 20,
        offset: int = 0,
    ) -> str:
        """
    Lists the redistributable generated asset library: 3D entourage (people,
    trees, vehicles), site furniture, columns, balustrades,
    sanitary/kitchen fixtures, and unbranded
    furniture placeholders. Every asset is a GLB normalised to real-world
    millimetres with a measured spatial contract and a RhinoBeyond material_id,
    so placement, collision checks and material restore work without any
    third-party download. Place with place_asset.
    """
        page = context.retrieval_store.search_assets(
            library_id="generated_assets",
            category=category,
            limit=limit,
            offset=offset,
        )
        return json.dumps({
            "library_id": "generated_assets",
            "purpose": "redistributable generated entourage, components and fixtures",
            "license": "CC-BY-4.0",
            **page,
        })


    def search_assets(
        query: str = "",
        category: str = "",
        max_width_mm: float = 0,
        max_depth_mm: float = 0,
        max_height_mm: float = 0,
        limit: int = 10,
        offset: int = 0,
    ) -> str:
        """Searches only the generated asset library (FTS over product, variant,
    category and tags; dimension filters use the measured GLB bounds)."""
        return json.dumps(context.retrieval_store.search_assets(
            query=query,
            library_id="generated_assets",
            category=category,
            max_width_mm=max_width_mm,
            max_depth_mm=max_depth_mm,
            max_height_mm=max_height_mm,
            limit=limit,
            offset=offset,
        ))


    def recommend_assets(
        query: str = "", category: str = "", room_type: str = "",
        width_mm: float = 0, depth_mm: float = 0, height_mm: float = 0,
        max_triangles: int = 0, include_clearances: bool = True, limit: int = 5,
    ) -> dict:
        """Shortlist available models with explicit reasons, quality notes and fit
    options. Query matches product/variant/tags; room_type is an inferred usage
    filter (e.g. living_room, dining_room, office, bathroom, landscape).
    Supply width AND depth for rectangular fit at 0/90 degrees; height 0 is
    unbounded. Authored clearances count by default. No Rhino connection needed.
    """
        try:
            return asset_passport.recommend(
                list(context.generated_asset_indexer.assets.values()), query, category, room_type,
                width_mm, depth_mm, height_mm, max_triangles, include_clearances, limit)
        except ValueError as exc:
            return error_payload(str(exc))


    def get_asset_passport(asset_id: str) -> dict:
        """Read portable asset metadata: measured vs nominal dimensions, provenance,
    materials, spatial contract, usage suggestions, quality limits and rights."""
        asset = context.generated_asset_indexer.get(asset_id)
        if not asset:
            return error_payload(f"Unknown generated asset_id: {asset_id}")
        if not asset.get("passport"):
            return error_payload('Library has no passport; upgrade the asset pack.')
        out = {"status": "success", "passport": asset["passport"],
               "file_available": asset.get("file_available", False),
               "preview_uri": f"rhinobeyond://assets/{asset_id}/preview"}
        try:
            table = asset_loads.LoadTable.from_library(context.GENERATED_LIBRARY_DIR)
            entry = table.lookup(asset_id, asset.get("category", ""))
            if entry:
                out["structural_loads"] = {**entry, "basis": table.basis}
        except Exception:
            pass
        return out


    def evaluate_asset_fit(
        asset_id: str, width_mm: float, depth_mm: float, height_mm: float = 0,
        rotation_degrees: float = 0, include_clearances: bool = True,
    ) -> dict:
        """Check one model's rotated clearance envelope against a rectangle in mm.
    This is a preflight size check, not obstacle detection or code certification.
    Mounting heights and actual scene positions are not evaluated."""
        asset = context.generated_asset_indexer.get(asset_id)
        if not asset:
            return error_payload(f"Unknown generated asset_id: {asset_id}")
        try:
            return {"status": "success", **asset_passport.evaluate_fit(
                asset, width_mm, depth_mm, height_mm, rotation_degrees, include_clearances)}
        except ValueError as exc:
            return error_payload(str(exc))


    def get_asset_sources(asset_id: str) -> dict:
        """Get original recorded provider/task IDs, prompt, transformations and evidence gaps.
    Includes Higgsfield image job IDs where recorded before the Meshy stage.
    This is local evidence, not an independent provider/account verification."""
        path = Path(context.GENERATED_LIBRARY_DIR)/"source-register.json"
        if not path.exists():
            return error_payload('Source register missing; update the asset pack')
        data = json.loads(path.read_text(encoding="utf-8"))
        record = next((a for a in data["assets"] if a["asset_id"] == asset_id), None)
        if not record:
            return error_payload("Unknown generated asset ID")
        asset = context.generated_asset_indexer.get(asset_id)
        if not asset or record["model_sha256"] != asset["sha256"]:
            return error_payload("Source register is stale for this asset")
        return {"status": "success", "record": record}


    def registered_source(asset, root):
        if not asset:
            return None
        root = Path(root).resolve()
        source = (root / asset["file"]).resolve()
        source.relative_to(root)
        return source


    def registered_drawing(asset_id, asset=None):
        if asset is None:
            asset = model_index.for_context(context).assets.get(asset_id)
        if asset and asset.get("drawing_package"):
            root = Path(asset["_library_root"])
            package = drafting.package_file(root, asset["drawing_package"])
            return package, registered_source(asset, root), True
        root = Path(context.DRAFTING_LIBRARY_DIR).resolve()
        try:
            data = json.loads((root/"manifest.json").read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return None
        record = next((a for a in data["assets"] if a["asset_id"] == asset_id), None)
        if not record:
            return None
        # Drafting packages were projected from the generated source, even
        # when the preferred model is now a separately registered 3DM.
        source = registered_source(context.generated_asset_indexer.get(asset_id), context.GENERATED_LIBRARY_DIR)
        return drafting.package_file(root, record["package"]), source, False


    def _drawing_package(asset_id: str, asset=None):
        drawing = registered_drawing(asset_id, asset)
        if not drawing:
            return None
        package, _, embedded = drawing
        manifest = drafting.read_package_manifest(package)
        if manifest["source"]["asset_id"] != asset_id:
            raise ValueError("Drawing manifest identifies a different asset")
        return package, manifest, embedded

    def _drawing_present(asset_id: str, asset: dict) -> bool:
        try:
            drawing = _drawing_package(asset_id, asset)
            if drawing is None:
                return False
            package, manifest, _ = drawing
            _, views = drafting.package_inventory(manifest)
            return any(all(drafting.package_file(package, view[fmt]).is_file() for fmt in ("svg", "dxf"))
                       for view in views.values())
        except (OSError, KeyError, TypeError, ValueError):
            return False

    def _drawing_details(asset_id: str) -> dict:
        try:
            drawing = _drawing_package(asset_id)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            return error_payload(f"Cannot read the stored drawing: {exc}", error_code="invalid_drawing_package")
        if drawing is None:
            return error_payload(MISSING_DRAWING, error_code="asset_drawing_not_found")
        package, manifest, embedded = drawing
        resource = "drawing" if embedded else "assets"
        return {"package_dir": managed_paths.relative_path(str(package), preserve_cross_drive=True),
                "manifest": manifest, "plan_svg_uri": f"rhinobeyond://{resource}/{asset_id}/drawing/plan/{drafting.PLAN_SCALE}"}


    @mcp.resource("rhinobeyond://assets/{asset_id}/sources", mime_type="application/json")
    def generation_sources_resource(asset_id: str) -> ResourceResult:
        return ResourceResult([ResourceContent(get_asset_sources(asset_id), mime_type="application/json")])


    @mcp.resource("rhinobeyond://assets/{asset_id}/drawing/{view}/{scale}", mime_type="image/svg+xml")
    def asset_drawing_resource(asset_id: str, view: str, scale: str) -> ResourceResult:
        if view not in {"plan", "front", "right"} or scale not in {"50", "100"}:
            raise ValueError("Unknown bundled view or scale")
        drawing = registered_drawing(asset_id)
        if not drawing:
            raise ValueError(MISSING_DRAWING)
        package, source, _ = drawing
        content = drafting.read_verified_svg(package, asset_id, view, int(scale), source)
        return ResourceResult([ResourceContent(content.decode("utf-8"), mime_type="image/svg+xml")])


    @mcp.resource("rhinobeyond://drawing/{asset_id}/drawing/{view}/{scale}", mime_type="image/svg+xml")
    def drawing_asset_view_resource(asset_id: str, view: str, scale: str) -> ResourceResult:
        return asset_drawing_resource(asset_id, view, scale)


    @mcp.resource("rhinobeyond://assets/catalogue", mime_type="application/json")
    def asset_catalogue_resource() -> ResourceResult:
        """Compact catalogue; retrieve individual passports/previews on demand."""
        return ResourceResult([ResourceContent({"library_id": "model_assets", "assets": [
            {"asset_id": a["asset_id"], "product": a.get("product", a["asset_id"]), "category": a.get("category", "other"),
             "dimensions_mm": a.get("dimensions_mm"), "file_available": a.get("file_available"),
             "model_status": a["model_status"], "source_only": a.get("source_only", False),
             "record_uri": f"rhinobeyond://repository/{a['asset_id']}"}
            for a in model_index.for_context(context).assets.values()]}, mime_type="application/json")])


    @mcp.resource("rhinobeyond://assets/{asset_id}/passport", mime_type="application/json")
    def asset_passport_resource(asset_id: str) -> ResourceResult:
        return ResourceResult([ResourceContent(get_asset_passport(asset_id), mime_type="application/json")])


    @mcp.resource("rhinobeyond://assets/{asset_id}/preview", mime_type="image/png")
    def asset_preview_resource(asset_id: str) -> ResourceResult:
        """Existing Blender preview for a known catalogue id."""
        if asset_id not in context.generated_asset_indexer.assets:
            raise ValueError("Unknown generated asset id")
        root = Path(context.GENERATED_LIBRARY_DIR).resolve()
        preview = (root / "previews" / f"{asset_id}.png").resolve()
        preview.relative_to(root)
        return ResourceResult([ResourceContent(preview.read_bytes(), mime_type="image/png")])


    def get_asset(asset_id: str) -> str:
        """Returns one generated asset's measured dimensions, spatial contract,
    material, generation provenance (Meshy task ids, prompt) and availability."""
        asset = context.retrieval_store.get_asset(asset_id, library_id="generated_assets")
        if not asset:
            return json.dumps(error_payload(f"Unknown generated asset_id: {asset_id}"))
        return json.dumps({"status": "success", "asset": asset})


    @public_tool(mcp, "asset_02-place")
    def place_drawing_asset(
        asset_id: str,
        space: PlacementSpace,
        layout_id: str | None = None,
        x: float = 0,
        y: float = 0,
        z: float = 0,
        rotation_degrees: float = 0,
        scale: float = 1,
        floor: str | None = None,
    ) -> dict:
        asset = model_index.for_context(context).get(asset_id)
        if not asset:
            return _placement_rejected("asset_not_found", f"Unknown asset ID: {asset_id}")
        if _is_hatch(asset):
            return _placement_rejected("asset_requires_hatch_import", "Import this PAT as a hatch pattern.",
                                       next_step_guide=_hatch_guide(asset_id))
        if asset.get("source_only"):
            guide = _conversion_guide(asset_id, replace_existing=asset_id in context.drawing_asset_indexer.assets)
            return _placement_rejected("asset_needs_conversion", guide,
                conversion_target=asset["conversion_target"], next_step_guide=guide)
        if not asset.get("file_available"):
            return _placement_rejected("asset_file_missing", f"Drawing asset file is missing for {asset_id}.")
        is_model = asset["asset_dimension"] == "3d"
        if is_model and space != "ModelSpace":
            return _placement_rejected("invalid_placement_destination", "Place 3D model assets in ModelSpace only.")
        if is_model and floor is None:
            return _placement_rejected("asset_floor_required", 'Provide floor for a 3D model asset. Use "" for an empty floor.')
        if not is_model and floor is not None:
            return _placement_rejected("asset_floor_not_applicable", "Omit floor when placing a 2D asset.")

        if not all(_finite_number(value) for value in (x, y, z, rotation_degrees, scale)):
            return _placement_rejected("invalid_arguments", "Placement values must be finite numbers.")
        if scale <= 0 or scale > 100:
            return _placement_rejected("invalid_arguments", "scale must be greater than 0 and no more than 100.")
        model_request = {}
        if is_model:
            model_request = {
                "extra_request": {"floor": floor},
                "capabilities_required": _LINKED_PLACEMENT_CAPABILITIES,
                "observation_error": "linked_asset_not_started",
            }
        result = send_placement(
            context._send_and_receive, asset_id=asset_id, asset=asset, position=(x, y, z),
            rotation_degrees=rotation_degrees, scale=scale, library_id="model_assets",
            request_type="place_drawing_asset", action="Drawing asset placement",
            space=space, layout_id=layout_id, **model_request,
            extra_metadata={
                "warehouse_url": asset.get("warehouse_url"),
                "match_status": asset.get("match_status"),
                "sha256": asset.get("sha256"),
            },
        )
        return _placement_result(asset_id, result)


    def place_asset(
        asset_id: str,
        x_mm: float = 0,
        y_mm: float = 0,
        z_mm: float = 0,
        rotation_degrees: float = 0,
        layer: str = "RHINOBEYOND-GEN",
    ) -> str:
        """
    Imports a generated-library asset into the open Rhino document and places
    it at a point (contract anchor = bottom centre, mm), restoring its RhinoBeyond
    material and object metadata and verifying the landed size against the
    contract. Use search_assets to choose an asset_id; afterwards inspect
    the resulting geometry and relevant Rhino views.

    Args:
        asset_id: e.g. "gen-park-bench-1".
        x_mm, y_mm, z_mm: placement point in millimetres.
        rotation_degrees: rotation about world Z.
        layer: destination layer, created if absent.
    """
        asset = context.generated_asset_indexer.get(asset_id)
        if not asset:
            return json.dumps(error_payload(f"Unknown generated asset_id: {asset_id}"))
        if not asset.get("file_available"):
            return json.dumps(error_payload('Model file missing for {0}; run rhinobeyond fetch-assets to restore it from the bundle.'.format(asset_id)))
        values = [x_mm, y_mm, z_mm, rotation_degrees]
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
            return json.dumps(error_payload("Placement values must be finite numbers."))
        contract_rel = str(asset.get("contract_file") or "").strip()
        if not contract_rel:
            return json.dumps(error_payload(f"{asset_id} has no contract_file."))
        library_root = Path(context.GENERATED_LIBRARY_DIR).resolve()
        contract_path = (library_root / contract_rel).resolve()
        try:
            contract_path.relative_to(library_root)
            contract = exchange.load_contract(contract_path)
        except Exception as exc:
            return json.dumps(error_payload(str(exc)))
        importer = Exchange(context._send_and_receive, context.material_library, context.exchange_reports)
        result = importer.receive_contract(contract, x_mm, y_mm, z_mm, rotation_degrees, layer)
        if result.get("status") == "success":
            result.update({
                "library_id": "generated_assets",
                "product": asset.get("product"),
                "dimensions_mm": asset.get("dimensions_mm"),
                "clearance_mm": (asset.get("spatial") or {}).get("clearance_mm"),
                "render_material_id": asset.get("render_material_id"),
                "next_step_guide": 'Inspect the placed geometry and relevant Rhino views before concluding the placement is correct.',
            })
        return json.dumps(result)


    def asset_repository():
        from rhinobeyond.asset.asset_repository import AssetRepository

        return AssetRepository({
            "drawing": Path(context.DRAWING_LIBRARY_DIR),
            "drafting": Path(context.DRAFTING_LIBRARY_DIR),
            "generated": Path(context.GENERATED_LIBRARY_DIR),
        }, model_index=model_index.for_context(context))

    @mcp.resource("rhinobeyond://repository/{asset_id}")
    def repository_asset_resource(asset_id: str) -> str:
        """Unified object metadata, source evidence, representations and local files."""
        repository = asset_repository()
        record = repository.records.get(asset_id)
        if not record:
            raise ValueError("Unknown repository asset ID")
        record = repository.verify_record(record)
        # HTTP URLs are relative to `rhinobeyond library`; provide resolved locations
        # for MCP clients that do not have a browser server running.
        urls = {record["model"], record["preview"], record["contract"], record.get("generation_image"), record.get("source_file")}
        if record["drawing"]:
            urls.add(record["drawing"]["record"])
            for view in record["drawing"]["views"]:
                urls.update([view["svg"], view["dxf"]])
            urls.update(sheet["svg"] for sheet in record["drawing"]["sheets"])
        record["local_files"] = {url: str(repository.files[url][1]) for url in urls if url in repository.files}
        return json.dumps(record)


    # Python callers can also access the legacy generated-library operations.
    return {
        "search_drawing_assets": search_drawing_assets,
        "get_drawing_asset": get_drawing_asset,
        "_extract_drawing_asset": _extract_drawing_asset,
        "register_drawing_asset": register_drawing_asset,
        "refresh_asset": refresh_asset,
        "list_assets": list_assets,
        "search_assets": search_assets,
        "recommend_assets": recommend_assets,
        "get_asset_passport": get_asset_passport,
        "evaluate_asset_fit": evaluate_asset_fit,
        "get_asset_sources": get_asset_sources,
        "generation_sources_resource": generation_sources_resource,
        "asset_drawing_resource": asset_drawing_resource,
        "drawing_asset_view_resource": drawing_asset_view_resource,
        "asset_catalogue_resource": asset_catalogue_resource,
        "asset_passport_resource": asset_passport_resource,
        "asset_preview_resource": asset_preview_resource,
        "get_asset": get_asset,
        "place_drawing_asset": place_drawing_asset,
        "place_asset": place_asset,
        "repository_asset_resource": repository_asset_resource,
    }
