"""Offline workflow tests for Milestone 1 RhinoBeyond tools."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from fastmcp import Client, FastMCP
from PIL import Image
import pytest

from rhinobeyond.capture import tools as capture_tools
from rhinobeyond.drawing import tools as drawing_tools
from rhinobeyond.retrieval_store import RhinoBeyondStore
from rhinobeyond.scene import tools as scene_tools


def _png_bytes(width: int = 32, height: int = 32) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buf, format="PNG")
    return buf.getvalue()


def test_drawing_07_export_layouts_pdf_validates_paths_and_returns_metadata(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    model = tmp_path / "Project.3dm"
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(model))
    sent_requests = []

    def bridge(raw):
        req = json.loads(raw)
        sent_requests.append(req)
        if req["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"layout_pdf_export": 1}})
        assert req["type"] == "export_layouts_pdf"
        out = Path(req["output_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        pdf_bytes = b"%PDF-1.4\n%fake\n"
        out.write_bytes(pdf_bytes)
        return json.dumps({
            "status": "success",
            "output_path": str(out),
            "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
            "byte_size": len(pdf_bytes),
            "page_count": 2,
            "pages": [
                {
                    "layout_id": str(UUID(int=10)),
                    "layout_name": "A101",
                    "width_mm": 420.0,
                    "height_mm": 297.0,
                    "orientation": "landscape",
                    "detail_count": 1,
                    "empty_detail_warnings": [],
                },
                {
                    "layout_id": str(UUID(int=11)),
                    "layout_name": "A102",
                    "width_mm": 297.0,
                    "height_mm": 420.0,
                    "orientation": "portrait",
                    "detail_count": 1,
                    "empty_detail_warnings": ["Layout 'A102': detail d1 has no visible model objects in view."],
                },
            ],
        })

    server = FastMCP("LayoutPDF")
    drawing_tools.register(server, SimpleNamespace(_send_and_receive=bridge))

    # Reject escaping path before contacting Bridge.
    bad_resp, bad_data = call_tool(server, "drawing_07-export_layouts_pdf", output_path="../escape.pdf")
    assert bad_resp.is_error and bad_data["error_code"] == "invalid_arguments"
    assert sent_requests == []

    outside = tmp_path.parent / "outside.pdf"
    abs_resp, abs_data = call_tool(server, "drawing_07-export_layouts_pdf", output_path=str(outside))
    assert abs_resp.is_error and abs_data["error_code"] == "invalid_arguments"

    ext_resp, ext_data = call_tool(server, "drawing_07-export_layouts_pdf", output_path="exports/sheets.dwg")
    assert ext_resp.is_error and ext_data["error_code"] == "invalid_arguments"

    both_resp, both_data = call_tool(
        server, "drawing_07-export_layouts_pdf",
        output_path="sheets.pdf", layout_names=["A101"], layout_ids=[str(UUID(int=10))],
    )
    assert both_resp.is_error and both_data["error_code"] == "invalid_arguments"

    ok_resp, ok_data = call_tool(
        server, "drawing_07-export_layouts_pdf",
        output_path="sheets.pdf", layout_names=["A101", "A102"],
    )
    assert not ok_resp.is_error
    assert ok_data["status"] == "executed"
    assert ok_data["output_path"] == ".rhinobeyond/tmp/exports/sheets.pdf"
    assert ok_data["page_count"] == 2
    assert len(ok_data["pages"]) == 2
    assert ok_data["pages"][1]["empty_detail_warnings"]
    assert (tmp_path / ".rhinobeyond/tmp/exports/sheets.pdf").is_file()


def test_drawing_07_export_layouts_pdf_managed_path_guard(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    model = tmp_path / "Project.3dm"
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(model))
    sent = []

    def bridge(raw):
        req = json.loads(raw)
        sent.append(req)
        if req["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"layout_pdf_export": 1}})
        out = Path(req["output_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"%PDF-1.4\n")
        return json.dumps({"status": "success", "output_path": str(out), "page_count": 1, "pages": []})

    server = FastMCP("LayoutPDFGuard")
    drawing_tools.register(server, SimpleNamespace(_send_and_receive=bridge))

    # Reject direct project root absolute path, .rhinobeyond non-managed subdir, and non-managed artifact dir.
    for bad_path in (str(tmp_path / "root.pdf"), ".rhinobeyond/other/bad.pdf"):
        resp, data = call_tool(server, "drawing_07-export_layouts_pdf", output_path=bad_path)
        assert resp.is_error and data["error_code"] == "invalid_arguments"
        assert "output_path must stay inside .rhinobeyond/produced/" in data["message"]

    monkeypatch.setenv("RHINOBEYOND_ARTIFACT_DIR", "artifacts")
    resp, data = call_tool(server, "drawing_07-export_layouts_pdf", output_path="bad.pdf")
    assert resp.is_error and data["error_code"] == "invalid_arguments"
    assert "output_path must stay inside .rhinobeyond/produced/" in data["message"]
    assert sent == []

    # Relative path resolves under RHINOBEYOND_ARTIFACT_DIR when inside .rhinobeyond/produced.
    monkeypatch.setenv("RHINOBEYOND_ARTIFACT_DIR", ".rhinobeyond/produced/plan_1/01")
    resp, data = call_tool(server, "drawing_07-export_layouts_pdf", output_path="sheets.pdf")
    assert not resp.is_error
    assert data["output_path"] == ".rhinobeyond/produced/plan_1/01/sheets.pdf"
    assert (tmp_path / ".rhinobeyond/produced/plan_1/01/sheets.pdf").is_file()

    # Without RHINOBEYOND_ARTIFACT_DIR, relative path resolves under RHINOBEYOND_CAPTURE_ROOT/../exports.
    monkeypatch.delenv("RHINOBEYOND_ARTIFACT_DIR")
    monkeypatch.setenv("RHINOBEYOND_CAPTURE_ROOT", str(tmp_path / ".rhinobeyond/tmp/python" / ("a" * 32) / "captures"))
    resp, data = call_tool(server, "drawing_07-export_layouts_pdf", output_path="preview.pdf")
    assert not resp.is_error
    assert data["output_path"] == f".rhinobeyond/tmp/python/{'a' * 32}/exports/preview.pdf"
    assert (tmp_path / f".rhinobeyond/tmp/python/{'a' * 32}/exports/preview.pdf").is_file()

    # Explicit .rhinobeyond/produced/ and .rhinobeyond\tmp\ paths are preserved.
    monkeypatch.delenv("RHINOBEYOND_CAPTURE_ROOT")
    for rel, expected in (
        (".rhinobeyond/produced/plan_2/01/final.pdf", ".rhinobeyond/produced/plan_2/01/final.pdf"),
        (r".rhinobeyond\tmp\draft.pdf", ".rhinobeyond/tmp/draft.pdf"),
    ):
        resp, data = call_tool(server, "drawing_07-export_layouts_pdf", output_path=rel)
        assert not resp.is_error
        assert data["output_path"] == expected
        assert (tmp_path / expected).is_file()


def test_drawing_08_resolve_plan_section_sources(tmp_path, monkeypatch, call_tool):
    model = str(tmp_path / "Project.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", model)
    drawing_id = str(UUID(int=101))
    wall_id = str(UUID(int=201))
    missing_id = str(UUID(int=999))
    seen = []

    def bridge(raw):
        req = json.loads(raw)
        seen.append(req)
        if req["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"plan_section_sources": 1}})
        assert req["type"] == "resolve_plan_section_sources"
        assert req["object_ids"] == [drawing_id]
        return json.dumps({
            "status": "success",
            "drawing_object_count": 1,
            "source_object_ids": [wall_id],
            "sources": [{
                "object_id": wall_id,
                "name": "Core Wall",
                "layer_path": "M::Wall",
                "source_paths": [wall_id],
            }],
            "missing_source_ids": [missing_id],
            "selected": req["select"],
        })

    server = FastMCP("PlanSources")
    drawing_tools.register(server, SimpleNamespace(_send_and_receive=bridge))

    bad_resp, bad_data = call_tool(server, "drawing_08-resolve_plan_section_sources", object_ids=[])
    assert bad_resp.is_error and bad_data["error_code"] == "invalid_arguments"

    resp, data = call_tool(server, "drawing_08-resolve_plan_section_sources", object_ids=[drawing_id], select=True)
    assert not resp.is_error
    assert data["status"] == "executed"
    assert data["source_object_ids"] == [wall_id]
    assert data["missing_source_ids"] == [missing_id]
    assert data["selected"] is True
    assert data["sources"][0]["layer_path"] == "M::Wall"


def test_capture_02_iso4_and_capture_03_scene_support(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_CAPTURE_ROOT", str(tmp_path / ".rhinobeyond/tmp/python" / ("a" * 32) / "captures"))
    model = str(tmp_path / "Hall.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", model)

    store = RhinoBeyondStore(tmp_path / "db.sqlite3")
    scene_id = store.create_scene("Atrium")["scene_id"]
    obj_a, obj_b, missing_id = (str(UUID(int=i)) for i in (11, 12, 13))
    group_id = str(UUID(int=21))
    holon_group = str(UUID(int=22))
    holon_obj = str(UUID(int=14))
    mode_id = str(UUID(int=55))

    def observe_live(_mp, ids):
        live = {}
        for guid in ids:
            if guid != missing_id:
                live[guid] = {"rhino_guid": guid, "name": "Elem", "object_type": "Brep", "model_path": model, "live_verified": True}
        return live, ({missing_id} if missing_id in ids else set())

    store.change_scene_objects(scene_id, model, [obj_a, obj_b], True, lambda _: None, observe_live)
    # Also register missing_id as direct member by temporarily observing it as live.
    store.change_scene_objects(
        scene_id, model, [missing_id], True, lambda _: None,
        lambda _mp, ids: ({g: {"rhino_guid": g, "name": "Tmp", "object_type": "Brep"} for g in ids}, set()),
    )
    store.upsert_component(
        model, name="Canopy", rhino_group_id=holon_group, object_ids=[holon_obj],
        native_apply=lambda req: {
            "status": "success",
            "component": {
                "component_id": req["component_id"], "rhino_group_id": holon_group,
                "name": "Canopy", "model_path": model, "complete": True,
                "scene_ids": [], "child_component_ids": [], "availability": "present",
                "objects": [{"rhino_guid": holon_obj, "component_id": req["component_id"],
                             "object_type": "Brep", "bounds_mm": [0, 0, 0, 100, 100, 100]}],
            },
        },
    )
    holon_id = store.list_components(model)[0]["component_id"]

    inspection_requests = []
    current_requests = []
    sheet_png = base64.b64encode(_png_bytes(256, 256)).decode("ascii")
    single_png = base64.b64encode(_png_bytes(128, 128)).decode("ascii")

    def bridge(raw):
        req = json.loads(raw)
        rtype = req.get("type")
        if rtype == "get_rhino_context":
            return json.dumps({
                "status": "success",
                "capabilities": {
                    "inspection_capture": 1, "inspection_shared_scope": 1,
                    "display_mode_menu": 1, "view_capture": 1,
                    "design_components": 1, "component_registry": 2,
                    "scene_groups": 1, "object_observation": 2,
                },
            })
        if rtype == "get_rhino_objects":
            if req.get("scope") == "groups":
                assert req["group_ids"] == [group_id]
                return json.dumps({"status": "success", "objects": [{"id": obj_b}], "next_offset": None})
            req_ids = req.get("object_ids", [])
            if missing_id in req_ids:
                return json.dumps({
                    "status": "error", "error_code": "invalid_arguments",
                    "message": f"IDs are not top-level model objects: {missing_id}",
                })
            return json.dumps({
                "status": "success", "model_path": model, "editing": {"stable": True}, "complete": True,
                "objects": [{"id": guid, "name": "Elem", "object_type": "Brep"} for guid in req_ids],
            })
        if rtype == "design_component":
            return json.dumps({
                "status": "success",
                "component": {
                    "component_id": holon_id, "rhino_group_id": holon_group,
                    "name": "Canopy", "model_path": model, "complete": True,
                    "scene_ids": [], "child_component_ids": [], "availability": "present",
                    "objects": [{"rhino_guid": holon_obj, "component_id": holon_id,
                                 "object_type": "Brep", "bounds_mm": [0, 0, 0, 100, 100, 100]}],
                },
            })
        if rtype == "capture_rhino_inspection":
            inspection_requests.append(req)
            tiles = []
            for idx, v in enumerate(req["views"]):
                tiles.append({
                    "index": idx, "status": "success", "direction": v["direction"],
                    "display_mode": {"id": mode_id, "name": "Shaded"},
                    "camera": {"display_mode_id": mode_id},
                    "scope": {"shared_scope_ref": "shared_scope.object_ids", "complete": True,
                              "eligible_count": len(req["object_ids"])},
                })
            return json.dumps({
                "status": "success", "complete": True, "tiles": tiles,
                "shared_scope": {"object_ids": req["object_ids"], "object_count": len(req["object_ids"])},
                "image": {"mime_type": "image/png", "data": sheet_png, "width": 256, "height": 256},
            })
        if rtype == "get_current_viewcapture":
            current_requests.append(req)
            return json.dumps({
                "status": "success", "mutation_applied": True, "view_change": {"zoom_selected": True},
                "image": {"mime_type": "image/png", "data": single_png, "width": 128, "height": 128,
                          "source_width": 128, "source_height": 128},
            })
        raise AssertionError(f"Unexpected request: {req}")

    server = FastMCP("Capture")
    capture_tools.register(server, SimpleNamespace(_send_and_receive=bridge, retrieval_store=store))

    # Mutual exclusivity check
    mut_resp, mut_err = call_tool(
        server, "capture_02-inspection",
        scene_id=scene_id, holon_ids=[holon_id], preset="iso_4", width=128, height=128,
    )
    assert mut_resp.is_error and mut_err["error_code"] == "invalid_arguments"

    # Scene + preset="iso_4" + display_mode
    scene_resp, scene_data = call_tool(
        server, "capture_02-inspection",
        scene_id=scene_id, preset="iso_4", display_mode=mode_id, width=128, height=128,
    )
    assert not scene_resp.is_error, scene_data
    assert scene_data["status"] == "executed"
    assert inspection_requests[-1]["columns"] == 2
    assert [t["direction"] for t in inspection_requests[-1]["views"]] == ["iso_ne", "iso_nw", "iso_se", "iso_sw"]
    assert all(t["display_mode"] == mode_id for t in inspection_requests[-1]["views"])
    assert inspection_requests[-1]["object_ids"] == [obj_a, obj_b]

    # Holon + preset="iso_4"
    holon_resp, holon_data = call_tool(
        server, "capture_02-inspection",
        holon_ids=[holon_id], preset="iso_4", display_mode=mode_id, width=128, height=128,
    )
    assert not holon_resp.is_error, holon_data
    assert inspection_requests[-1]["object_ids"] == [holon_obj]

    # Group + preset="iso_4"
    grp_resp, grp_data = call_tool(
        server, "capture_02-inspection",
        group_ids=[group_id], preset="iso_4", display_mode=mode_id, width=128, height=128,
    )
    assert not grp_resp.is_error, grp_data
    assert inspection_requests[-1]["object_ids"] == [obj_b]

    # capture_03-current_view with target_kind="scene"
    cur_resp, cur_data = call_tool(
        server, "capture_03-current_view",
        target_kind="scene", target_ids=[scene_id], isolate=True, scale_percent=100,
    )
    assert not cur_resp.is_error, cur_data
    assert cur_data["status"] == "executed"
    assert current_requests[-1]["target_kind"] == "object"
    assert current_requests[-1]["target_ids"] == [obj_a, obj_b]
    assert current_requests[-1]["isolate"] is True


def test_view_01_and_view_02_replace_capture_05(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(tmp_path / "Hall.3dm"))
    vp_id = str(UUID(int=300))
    nv_id = str(UUID(int=301))

    def bridge(raw):
        req = json.loads(raw)
        if req["type"] == "get_rhino_context":
            return json.dumps({
                "status": "success",
                "capabilities": {"view_manipulation": 1, "named_view_management": 1},
            })
        if req["type"] == "manipulate_view":
            return json.dumps({
                "status": "success",
                "viewport_id": vp_id,
                "camera_location": [10.0, 20.0, 30.0],
                "camera_target": [0.0, 0.0, 0.0],
                "mutation_applied": True,
                "requires_reconciliation": False,
            })
        if req["type"] == "save_named_view":
            if req["delete"]:
                return json.dumps({
                    "status": "success", "action": "deleted", "name": req["name"],
                    "named_view_id": nv_id, "overwritten": False, "deleted": True,
                    "mutation_applied": True, "requires_reconciliation": False,
                })
            return json.dumps({
                "status": "success", "action": "created", "name": req["name"],
                "named_view_id": nv_id, "viewport_id": vp_id,
                "overwritten": False, "deleted": False,
                "mutation_applied": True, "requires_reconciliation": False,
            })
        raise AssertionError(f"Unexpected request: {req}")

    server = FastMCP("ViewTools")
    capture_tools.register(server, SimpleNamespace(_send_and_receive=bridge, retrieval_store=None))

    # capture_05-manipulate_view must not exist
    async def list_names():
        async with Client(server) as client:
            return {tool.name for tool in await client.list_tools()}

    tool_names = asyncio.run(list_names())
    assert "capture_05-manipulate_view" not in tool_names
    assert {"view_01-manipulate", "view_02-save_named_view"}.issubset(tool_names)

    v1_resp, v1_data = call_tool(server, "view_01-manipulate", operation="zoom", factor=2.0)
    assert not v1_resp.is_error and v1_data["status"] == "executed"

    bad_nv, bad_nv_data = call_tool(
        server, "view_02-save_named_view", name="Entrance", delete=True, viewport_id=vp_id,
    )
    assert bad_nv.is_error and bad_nv_data["error_code"] == "invalid_arguments"

    v2_resp, v2_data = call_tool(server, "view_02-save_named_view", name="Entrance")
    assert not v2_resp.is_error
    assert v2_data["status"] == "executed"
    assert v2_data["action"] == "created"
    assert v2_data["named_view_id"] == nv_id

    del_resp, del_data = call_tool(server, "view_02-save_named_view", name="Entrance", delete=True)
    assert not del_resp.is_error
    assert del_data["status"] == "executed"
    assert del_data["action"] == "deleted" and del_data["deleted"] is True


def test_scene_06_soft_degradation_and_scene_11_prune(tmp_path, monkeypatch, call_tool):
    model = str(tmp_path / "Hall.3dm")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", model)
    store = RhinoBeyondStore(tmp_path / "db.sqlite3")
    scene_id = store.create_scene("Gallery")["scene_id"]
    live_id, missing_id = str(UUID(int=501)), str(UUID(int=502))

    store.change_scene_objects(
        scene_id, model, [live_id, missing_id], True, lambda _: None,
        lambda _mp, ids: ({g: {"rhino_guid": g, "name": "Obj", "object_type": "Brep"} for g in ids}, set()),
    )

    def bridge(raw):
        req = json.loads(raw)
        rtype = req.get("type")
        if rtype == "get_rhino_context":
            return json.dumps({
                "status": "success",
                "capabilities": {"design_components": 1, "component_registry": 2, "object_observation": 2},
            })
        if rtype == "get_rhino_objects":
            ids = req.get("object_ids", [])
            if missing_id in ids:
                return json.dumps({
                    "status": "error", "error_code": "invalid_arguments",
                    "message": f"IDs are not top-level model objects: {missing_id}",
                })
            return json.dumps({
                "status": "success", "model_path": model, "editing": {"stable": True}, "complete": True,
                "objects": [{"id": g, "name": "LiveWall", "object_type": "Brep"} for g in ids],
            })
        if rtype == "design_component" and req.get("action") == "inspect_many":
            return json.dumps({
                "status": "success", "model_path": model, "complete": True,
                "editing": {"stable": True}, "components": [], "problems": [],
            })
        raise AssertionError(f"Unexpected request: {req}")

    server = FastMCP("SceneSoft")
    scene_tools.register(server, SimpleNamespace(_send_and_receive=bridge, retrieval_store=store))

    # scene_06 should soft-degrade even with default include_ids=False
    s6_resp, s6_data = call_tool(server, "scene_06-get_objects", scene_id=scene_id, include_ids=False)
    assert not s6_resp.is_error, s6_data
    assert s6_data["total"] == 1
    assert s6_data["missing_object_ids"] == [missing_id]
    assert s6_data["stale_membership_count"] == 1

    # scene_11 with prune_missing_objects=False leaves stale membership intact
    s11_keep_resp, s11_keep = call_tool(server, "scene_11-sync_holon", scene_id=scene_id)
    assert not s11_keep_resp.is_error
    assert "pruned_object_ids" not in s11_keep

    # scene_11 rejects prune_missing_objects=True with holon_id
    s11_bad_resp, s11_bad = call_tool(
        server, "scene_11-sync_holon", holon_id="some-holon", prune_missing_objects=True,
    )
    assert s11_bad["status"] == "error"

    # scene_11 with prune_missing_objects=True removes missing direct membership
    s11_prune_resp, s11_prune = call_tool(
        server, "scene_11-sync_holon", scene_id=scene_id, prune_missing_objects=True,
    )
    assert not s11_prune_resp.is_error, s11_prune
    assert s11_prune["pruned_object_ids"] == [missing_id]
    assert s11_prune["scene_revisions"][scene_id] >= 2

    # Subsequent scene_06 has no missing_object_ids
    s6_after_resp, s6_after = call_tool(server, "scene_06-get_objects", scene_id=scene_id, include_ids=True)
    assert not s6_after_resp.is_error
    assert [obj["rhino_guid"] for obj in s6_after["objects"]] == [live_id]
    assert "missing_object_ids" not in s6_after
