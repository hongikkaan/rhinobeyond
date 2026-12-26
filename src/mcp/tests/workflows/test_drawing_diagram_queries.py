"""Exercise field selection through public tools on a local server."""

from copy import deepcopy
import json

import pytest

from rhinobeyond import paths
from rhinobeyond.startup import create_server


@pytest.fixture
def query_app(tmp_path):
    roots = {variable: tmp_path / name for variable, name in paths.LIBRARY_DIRS.items()}
    recipe_dir = roots["RHINO_MCP_DRAWING_RECIPE_DIR"]
    recipe_dir.mkdir()
    recipe = {
        "recipe_id": "section", "name": "Section",
        "projection": {"type": "parallel"}, "recommended_scales": ["1:100"],
    }
    (recipe_dir / "section.json").write_text(json.dumps(recipe), encoding="utf-8")

    diagram_dir = roots["RHINO_MCP_DIAGRAM_ASSET_DIR"]
    diagram_dir.mkdir()
    (diagram_dir / "shape.svg").write_text("<svg/>", encoding="utf-8")

    def unexpected_bridge(*_args, **_kwargs):
        pytest.fail("Catalogue queries must not contact Rhino.")

    return create_server(state_db=tmp_path / "project.sqlite3", library_dirs=roots, send=unexpected_bridge)


def test_recipe_scales(query_app, call_tool):
    server = query_app.mcp
    _, summary = call_tool(server, "drawing_05-list_recipes")
    row, = summary["recipes"]
    assert row["recipe_id"] == "section" and row["projection"] == "parallel"
    assert "recommended_scales" not in row

    _, selected = call_tool(server, "drawing_05-list_recipes", field_groups=["scales"])
    assert selected["recipes"] == [{**row, "recommended_scales": ["1:100"]}]

    _, detail = call_tool(server, "drawing_02-get_recipe", recipe_id="section")
    assert detail["recipe"] == {"name": "Section", "projection": {"type": "parallel"}}

    _, missing = call_tool(server, "drawing_02-get_recipe", recipe_id="missing")
    assert missing["status"] == "error"
    assert missing["message"] == "Unknown drawing recipe_id: missing"


def test_diagram_keeps_source(query_app, monkeypatch, call_tool):
    dimensions = {"width": 120}
    page = {
        "total": 3, "next_offset": None, "assets": [
            {"asset_id": "ready", "file": "shape.svg", "dimensions_mm": dimensions},
            {"asset_id": "unverified", "file": "../outside.svg", "dimensions_mm": dimensions},
            {"asset_id": "partial", "file": "shape.svg", "dimensions_mm": dimensions, "complete": False},
        ],
    }
    before = deepcopy(page)
    monkeypatch.setattr(query_app.features.retrieval_store, "search_assets", lambda **_: page)

    _, summary = call_tool(query_app.mcp, "diagram_02-list")
    assert summary["assets"] == [
        {"asset_id": "ready", "file_available": True},
        {"asset_id": "unverified", "file_available": False},
        {"asset_id": "partial", "file_available": True, "dimensions_mm": dimensions},
    ]
    _, selected = call_tool(query_app.mcp, "diagram_02-list", field_groups=["dimensions"])
    assert selected["assets"] == [
        {"asset_id": "ready", "file_available": True, "dimensions_mm": dimensions},
        {"asset_id": "unverified", "file_available": False},
        {"asset_id": "partial", "file_available": True, "dimensions_mm": dimensions},
    ]
    assert page == before


@pytest.mark.parametrize(("tool", "groups"), [
    ("drawing_05-list_recipes", ["dimensions"]),
    ("diagram_02-list", ["scales"]),
])
def test_feature_field_groups(query_app, call_tool, tool, groups):
    response, error = call_tool(query_app.mcp, tool, field_groups=groups)
    assert response.is_error and error["error_code"] == "invalid_arguments"
