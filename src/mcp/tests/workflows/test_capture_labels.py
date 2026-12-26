import asyncio
import base64
import io
import json
from types import SimpleNamespace

from fastmcp import Client, FastMCP
from PIL import Image

from rhinobeyond.capture import tools as capture_tools


def _with_bridge(register, bridge):
    server = FastMCP("Capture labels")
    register(server, SimpleNamespace(_send_and_receive=bridge))
    return server


def _png_bytes(width=64, height=48):
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color="white").save(buf, format="PNG")
    return buf.getvalue()


def test_capture_labels_legend_passthrough_and_validation(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Model.3dm"))
    png = _png_bytes(64, 48)
    requests = []

    sample_legend = {
        "max_labels": 25,
        "total": 2,
        "shown": 2,
        "truncated": False,
        "entries": [
            {"tag": "#1", "id": "11111111-1111-1111-1111-111111111111", "name": "Beam-1", "layer": "STR::Beam", "kind": "Extrusion"},
            {"tag": "#2", "id": "22222222-2222-2222-2222-222222222222", "name": "Group-A", "layer": None, "kind": "Group"},
        ],
    }

    def bridge(raw):
        req = json.loads(raw)
        if req["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"view_capture": 1, "display_mode_menu": 1}})
        requests.append(req)
        legend = dict(sample_legend)
        if "max_labels" not in req:
            legend["max_labels"] = 50
        return json.dumps({
            "status": "success",
            "image": {
                "mime_type": "image/png",
                "data": base64.b64encode(png).decode("ascii"),
                "width": 64,
                "height": 48,
                "source_width": 64,
                "source_height": 48,
            },
            "labels_legend": legend if req.get("labels") else None,
            "warnings": [],
        })

    server = _with_bridge(capture_tools.register, bridge)

    # 1. capture_03-current_view with labels=True and max_labels=25
    cur_res, cur_data = call_tool(server, "capture_03-current_view", scale_percent=100, labels=True, max_labels=25)
    assert not cur_res.is_error, cur_data
    assert requests[-1]["labels"] is True
    assert requests[-1]["max_labels"] == 25
    assert cur_data["labels_legend"] == sample_legend

    # 2. capture_04-defined_view named_view with labels=True and default max_labels (omitted on wire)
    def_res, def_data = call_tool(
        server, "capture_04-defined_view", target_kind="named_view", target="Iso", scale_percent=100, labels=True,
    )
    assert not def_res.is_error, def_data
    assert "max_labels" not in requests[-1]
    assert def_data["labels_legend"]["max_labels"] == 50
    assert len(def_data["labels_legend"]["entries"]) == 2
    assert def_data["labels_legend"]["entries"][1]["layer"] is None

    # 3. labels=False omits labels_legend
    nolabel_res, nolabel_data = call_tool(server, "capture_03-current_view", scale_percent=100, labels=False)
    assert not nolabel_res.is_error
    assert "labels_legend" not in nolabel_data

    # 4. Layout rejects labels=True and max_labels
    for bad_args in ({"labels": True}, {"max_labels": 10}):
        bad_res, bad_data = call_tool(
            server, "capture_04-defined_view", target_kind="layout", target="A1", **bad_args,
        )
        assert bad_res.is_error and bad_data["error_code"] == "invalid_arguments"

    # 5. Invalid max_labels bounds/types rejected
    for bad_max in (0, 201, True):
        bad_res, bad_data = call_tool(server, "capture_03-current_view", labels=True, max_labels=bad_max)
        assert bad_res.is_error and bad_data["error_code"] == "invalid_arguments"

    # 6. capture_02-inspection must remain untouched (no labels / max_labels args)
    async def list_schemas():
        async with Client(server) as client:
            return {t.name: t.input_schema for t in await client.list_tools()}

    schemas = asyncio.run(list_schemas())
    assert "labels" not in schemas["capture_02-inspection"]["properties"]
    assert "max_labels" not in schemas["capture_02-inspection"]["properties"]
    insp_bad, insp_err = call_tool(server, "capture_02-inspection", preset="iso_4", labels=True)
    assert insp_bad.is_error and insp_err["error_code"] == "invalid_arguments"


def test_capture_03_and_04_forbid_explicit_dimensions_and_preserve_aspect(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Model.3dm"))
    dispatched = []

    def bridge(raw):
        req = json.loads(raw)
        if req["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"view_capture": 1, "display_mode_menu": 1}})
        dispatched.append(req)
        # Return distorted dimensions (100x100 instead of 75% of 200x100 = 150x75)
        bad_png = _png_bytes(100, 100)
        return json.dumps({
            "status": "success",
            "image": {
                "mime_type": "image/png",
                "data": base64.b64encode(bad_png).decode("ascii"),
                "width": 100,
                "height": 100,
                "source_width": 200,
                "source_height": 100,
            },
            "warnings": [],
        })

    server = _with_bridge(capture_tools.register, bridge)

    async def list_schemas():
        async with Client(server) as client:
            return {t.name: t.input_schema for t in await client.list_tools()}

    schemas = asyncio.run(list_schemas())
    for tool_name in ("capture_03-current_view", "capture_04-defined_view"):
        props = schemas[tool_name]["properties"]
        assert "width" not in props and "height" not in props

    # Explicit width/height must be rejected before reaching Rhino.
    for tool_name, kwargs in (
        ("capture_03-current_view", {"scale_percent": 100, "width": 1024, "height": 728}),
        ("capture_04-defined_view", {"target_kind": "named_view", "target": "Top", "scale_percent": 100, "width": 1024, "height": 728}),
        ("capture_04-defined_view", {"target_kind": "layout", "target": "A1", "scale_percent": 100, "width": 1024, "height": 728}),
    ):
        res, data = call_tool(server, tool_name, **kwargs)
        assert res.is_error and data["error_code"] == "invalid_arguments"
    assert dispatched == []

    # Direct view_capture.execute must also reject explicit width/height.
    from rhinobeyond.capture import view_capture
    direct_err = view_capture.execute(bridge, "get_current_viewcapture", target_kind="object", target_ids=None, isolate=False, width=640, height=480)
    assert direct_err["status"] == "error" and direct_err["error_code"] == "invalid_arguments"
    assert dispatched == []

    # Non-proportional output dimensions from bridge are rejected.
    distorted_res, distorted_data = call_tool(server, "capture_03-current_view", scale_percent=75)
    assert distorted_res.is_error and distorted_data["error_code"] == "invalid_capture_response"
