"""Attach current library categories as input examples without narrowing the schema."""

import json
from pathlib import Path

from fastmcp.server.middleware import Middleware

from rhinobeyond.asset.library_index import asset_categories


LIBRARIES = (
    ("RHINO_MCP_DRAWING_ASSET_DIR", "drawing_assets"),
    ("RHINO_MCP_GENERATED_ASSET_DIR", "generated_assets"),
)
TOOLS = {"asset_00-search_list", "asset_04-register"}


def category_examples(library_dirs, *, relative_base=None):
    records = []
    for variable, library_id in LIBRARIES:
        directory = Path(library_dirs[variable])
        if not directory.is_absolute():
            if relative_base is None:
                continue
            directory = relative_base / directory
        manifest = directory / "manifest.json"
        try:
            data = json.loads(manifest.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("library_id", library_id) == library_id:
            entries = data.get("assets")
            if isinstance(entries, list):
                records.extend(entry for entry in entries if isinstance(entry, dict))
    return asset_categories(records)


def category_input_schema(name, schema, categories=()):
    if name not in TOOLS:
        return schema
    properties = schema.get("properties", {})
    field = properties.get("category")
    if field is None or (not categories and "examples" not in field):
        return schema
    field = dict(field)
    if categories:
        field["examples"] = list(categories)
    else:
        field.pop("examples", None)
    return {**schema, "properties": {**properties, "category": field}}


class AssetCategoryMenu(Middleware):
    def __init__(self, library_dirs):
        self.library_dirs = library_dirs

    async def on_list_tools(self, context, call_next):
        tools = await call_next(context)
        categories = category_examples(self.library_dirs, relative_base=Path.cwd())
        return [
            tool.model_copy(update={"parameters": category_input_schema(tool.name, tool.parameters, categories)})
            if tool.name in TOOLS else tool
            for tool in tools
        ]
