"""Read diagram assets from the catalogue and validate their local source paths."""

from functools import partial
import json

from pydantic import StrictBool

from rhinobeyond.asset.mutation import PlacementSpace, placement_rejected, send_placement
from rhinobeyond.asset.store import AssetResult
from rhinobeyond.query_output import query_output, select_result_records, validate_field_groups
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload, wrapped_json_error, wrapped_json_result


_LIBRARY_ID = "diagram_assets"
_DIAGRAM_FIELDS = {"asset_id", "name", "product", "variant", "category", "kind", "file_available"}

_FIELD_GROUPS = {
    "dimensions": {"dimensions_mm", "bounds_mm"},
    "drawing": {"drawing_roles", "lod", "projection"},
    "metadata": {"description", "series", "tags"},
    "source": {"source", "source_url", "warehouse_url", "license", "sha256"},
    "paths": {"file", "model_path", "preview", "preview_uri"},
    "audit": {"created_at", "updated_at"},
}

_project = partial(select_result_records, record_keys=("asset", "assets"),
                   core_keys=_DIAGRAM_FIELDS, group_keys=_FIELD_GROUPS)


def register(mcp, context):
    """Register catalogue queries and placement against the calling server's library."""

    def current_card(asset):
        # Resolve under the library root and recheck the file after the index was loaded.
        index = context.diagram_asset_indexer
        resolved = index.resolve_record(asset)
        if resolved is None:
            return {"asset_id": asset["asset_id"], "file_available": False}
        card = index.public_record(resolved)
        if not isinstance(card.get("source"), dict):
            source = {key: card[key] for key in ("geometry_source", "warehouse_title", "warehouse_url", "warehouse_publisher", "license")
                      if card.get(key)}
            if source:
                card["source"] = source
        return card

    def search_catalogue(field_groups, **filters):
        page = context.retrieval_store.search_assets(library_id=_LIBRARY_ID, record_format=AssetResult.MANIFEST, **filters)
        cards = [current_card(asset) for asset in page["assets"]]
        return json.dumps(_project({**page, "assets": cards}, field_groups))

    @public_tool(mcp, "diagram_02-list")
    @query_output
    def list_diagram_assets(category: str = "", limit: int = 20, offset: int = 0, field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, _FIELD_GROUPS)
        return search_catalogue(field_groups, category=category, limit=limit, offset=offset)

    @public_tool(mcp, "diagram_04-search")
    @query_output
    def search_diagram_assets(
        query: str = "",
        category: str = "",
        max_width_mm: float = 0,
        max_depth_mm: float = 0,
        max_height_mm: float = 0,
        limit: int = 10,
        offset: int = 0, field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, _FIELD_GROUPS)
        return search_catalogue(
            field_groups,
            query=query,
            category=category,
            max_width_mm=max_width_mm,
            max_depth_mm=max_depth_mm,
            max_height_mm=max_height_mm,
            limit=limit,
            offset=offset,
        )

    @public_tool(mcp, "diagram_01-get")
    @query_output
    def get_diagram_asset(asset_id: str, include_ids: StrictBool = False, field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, _FIELD_GROUPS)
        asset = context.retrieval_store.get_asset(asset_id, library_id=_LIBRARY_ID)
        if not asset:
            return json.dumps(error_payload(f"Unknown diagram asset_id: {asset_id}"))
        return json.dumps(_project({"status": "success", "asset": current_card(asset)}, field_groups))

    @public_tool(mcp, "diagram_03-place")
    def place_diagram_asset(
        asset_id: str,
        space: PlacementSpace,
        layout_id: str | None = None,
        x: float = 0,
        y: float = 0,
        z: float = 0,
        rotation_degrees: float = 0,
        scale: float = 1,
    ) -> str:
        asset = context.retrieval_store.get_asset(asset_id, library_id=_LIBRARY_ID)
        if not asset:
            return wrapped_json_result(placement_rejected("asset_not_found", f"Unknown diagram asset_id: {asset_id}"))
        asset = context.diagram_asset_indexer.resolve_record(asset)
        if not asset or not asset.get("file_available"):
            return wrapped_json_result(placement_rejected("asset_file_missing", f"Diagram asset file is missing for {asset_id}."))

        placed = send_placement(
            context._send_and_receive, asset_id=asset_id, asset=asset, position=(x, y, z),
            rotation_degrees=rotation_degrees, scale=scale, library_id=_LIBRARY_ID,
            request_type="place_diagram_asset", action="Diagram asset placement", space=space, layout_id=layout_id,
        )
        encoded = json.dumps(placed)
        if context._send_and_receive is None:
            return wrapped_json_error(encoded)
        return encoded
