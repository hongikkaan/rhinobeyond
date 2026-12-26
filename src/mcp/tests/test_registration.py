"""The inert and executable catalogs share source metadata, not mutable schemas."""
import pytest

from rhinobeyond.output_contracts import public_tool_contract
from rhinobeyond.registration import inspect_declarations


def test_captured_source_is_authoritative(tmp_path):
    path = tmp_path / "feature.py"
    path.write_text("not valid python!", encoding="utf-8")
    source = b"""
raise RuntimeError("Do not execute registration sources")
def register(server):
    @public_tool(server, "scene_04-get", annotations={"readOnlyHint": True})
    def read_scene():
        pass
"""
    captured = {path: source}
    declaration, = inspect_declarations((path,), captured_bytes=captured)
    assert (declaration.name, declaration.operation) == ("scene_04-get", "read_scene")
    assert declaration.annotations == {"readOnlyHint": True}
    with pytest.raises(ValueError, match="Duplicate public tool"):
        inspect_declarations((path, path), captured_bytes=captured)
    for invalid in (b"scene__04", b"x" * 46):
        with pytest.raises(ValueError, match="Invalid public tool"):
            inspect_declarations((path,), captured_bytes={path: source.replace(b"scene_04-get", invalid)})


def test_route_schemas_are_independent():
    name = "scene_04-get"
    bound = public_tool_contract(name, document=True)
    assert "connection_id" not in bound["input_schema"]["properties"]
    assert "connection_id" not in bound["input_schema"].get("required", [])
    bound["input_schema"]["properties"].clear()
    bound["output_schema"].clear()
    external = public_tool_contract(name)
    assert {"connection_id", "scene_id"} <= external["input_schema"]["properties"].keys()
    assert "connection_id" in external["input_schema"]["required"]
    assert external["output_schema"]
