"""Read drawing recipes from the server's recipe index."""

from functools import partial
import json

from rhinobeyond.drawing.standard import STANDARD_D, STANDARD_D_ID
from rhinobeyond.query_output import query_output, select_result_records, validate_field_groups
from rhinobeyond.tool_declarations import public_tool
from rhinobeyond.tool_response import error_payload


_RECIPE_FIELDS = {"recipe_id", "name", "description", "projection"}

_FIELD_GROUPS = {
    "scales": {"recommended_scales", "scales"},
    "parameters": {"projection", "layers", "linework", "hatches", "style", "parameters", "views",
                   "layout", "annotations", "output", "display", "units", "review_preparation"},
    "source": {"source", "references", "license"},
    "audit": {"created_at", "updated_at"},
}

_project = partial(select_result_records, record_keys=("recipe", "recipes"),
                   core_keys=_RECIPE_FIELDS, group_keys=_FIELD_GROUPS)


def register(mcp, context):
    """Register recipe lookup against the calling server's index."""

    @public_tool(mcp, "drawing_05-list_recipes")
    @query_output
    def list_drawing_recipes(field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, _FIELD_GROUPS)
        recipes = []
        for recipe_id, recipe in sorted(context.drawing_recipe_indexer.recipes.items()):
            recipes.append({
                **context.drawing_recipe_indexer.public_record(recipe),
                "recipe_id": recipe_id,
                "name": recipe.get("name"),
                "description": recipe.get("description"),
                "projection": recipe.get("projection", {}).get("type"),
                "recommended_scales": recipe.get("recommended_scales", []),
            })
        return json.dumps(_project({"total": len(recipes), "recipes": recipes}, field_groups))

    @public_tool(mcp, "drawing_02-get_recipe")
    @query_output
    def get_drawing_recipe(recipe_id: str, field_groups: list[str] | None = None) -> str:
        validate_field_groups(field_groups, _FIELD_GROUPS)
        recipe = STANDARD_D if recipe_id == STANDARD_D_ID else context.drawing_recipe_indexer.get(recipe_id)
        if not recipe:
            return json.dumps(error_payload(f"Unknown drawing recipe_id: {recipe_id}"))
        return json.dumps(_project({
            "status": "success",
            "recipe": context.drawing_recipe_indexer.public_record(recipe),
        }, field_groups))
