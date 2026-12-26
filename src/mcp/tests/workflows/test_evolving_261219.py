import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastmcp import FastMCP

from rhinobeyond.capture import tools as capture_tools
from rhinobeyond.context import policy as context_policy
from rhinobeyond.drawing import tools as drawing_tools
from rhinobeyond.plan import workspace as plan_workspace
from rhinobeyond.script import tools as script_tools


REPO_ROOT = Path(__file__).resolve().parents[4]


def _make_drawing_server(tmp_path, monkeypatch, *, captured=None):
    project_root = tmp_path / "proj"
    project_root.mkdir(exist_ok=True)
    model_path = project_root / "Main.3dm"
    model_path.touch()
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(project_root))
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(model_path))
    monkeypatch.delenv("RHINOBEYOND_ARTIFACT_DIR", raising=False)
    monkeypatch.delenv("RHINOBEYOND_CAPTURE_ROOT", raising=False)

    def send(raw, timeout=None):
        req = json.loads(raw)
        if captured is not None:
            captured.append(req)
        rtype = req.get("type")
        if rtype == "get_rhino_context":
            return json.dumps({
                "status": "success",
                "capabilities": {
                    "layout_pdf_export": 1,
                    "layout_management": 1,
                    "named_view_management": 1,
                },
            })
        if rtype == "export_layouts_pdf":
            return json.dumps({
                "status": "success",
                "output_path": req["output_path"],
                "raster_mode": req.get("raster_mode"),
                "exported_count": 1,
                "warnings": [],
            })
        if rtype == "manage_layout":
            return json.dumps({
                "status": "success",
                "result": {
                    "layout_id": "11111111-1111-1111-1111-111111111111",
                    "layout_name": req.get("layout_name") or "Layout 1",
                    "width_mm": req.get("width_mm") or 297.0,
                    "height_mm": req.get("height_mm") or 210.0,
                    "orientation": req.get("orientation") or "landscape",
                },
            })
        if rtype == "manage_detail":
            return json.dumps({
                "status": "success",
                "result": {
                    "detail_id": "22222222-2222-2222-2222-222222222222",
                    "display_mode": req.get("display_mode") or "AGENT_Section",
                },
            })
        if rtype == "save_named_view":
            return json.dumps({
                "status": "success",
                "mutation_applied": True,
                "requires_reconciliation": False,
                "name": req["name"],
                "aspect_ratio": req.get("aspect_ratio"),
            })
        raise AssertionError(f"Unexpected request type: {rtype}")

    ctx = SimpleNamespace(
        _send_and_receive=send,
        drawing_recipe_indexer=SimpleNamespace(get=lambda _id: None),
        drawing_asset_indexer=SimpleNamespace(get=lambda _id: None),
    )
    server = FastMCP("Evolving 261219")
    drawing_tools.register(server, ctx)
    capture_tools.register(server, ctx)
    return server, ctx


def test_b1_export_layouts_pdf_defaults_to_raster_and_validates_flag(tmp_path, monkeypatch, call_tool):
    captured = []
    server, _ = _make_drawing_server(tmp_path, monkeypatch, captured=captured)

    _, res_default = call_tool(server, "drawing_07-export_layouts_pdf", output_path="sheet_default.pdf")
    assert res_default["status"] == "executed"
    assert res_default["raster_mode"] is True
    export_req = next(r for r in captured if r["type"] == "export_layouts_pdf")
    assert export_req["raster_mode"] is True

    captured.clear()
    _, res_vector = call_tool(
        server, "drawing_07-export_layouts_pdf", output_path="sheet_vector.pdf", raster_mode=False
    )
    assert res_vector["status"] == "executed"
    assert res_vector["raster_mode"] is False
    export_req = next(r for r in captured if r["type"] == "export_layouts_pdf")
    assert export_req["raster_mode"] is False

    _, res_invalid = call_tool(
        server, "drawing_07-export_layouts_pdf", output_path="sheet_bad.pdf", raster_mode="yes"
    )
    assert res_invalid["error_code"] == "invalid_arguments"


def test_b2_layout_management_uses_a4_default_and_removes_interactive_fallback():
    cs_path = REPO_ROOT / "src" / "mcp" / "drawing" / "native" / "LayoutManagement.cs"
    text = cs_path.read_text(encoding="utf-8")
    assert 'PaperPresets["A4"]' in text
    non_comment = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
    assert "_-Layout" not in non_comment
    assert "TryImportCleanSeedLayout" in text
    assert "MigratePageElementsToNewLayout" in text
    # Verify TryImportCleanSeedLayout is called outside BeginUndoRecord inside ManageLayout.
    assert "TryImportCleanSeedLayout(" in text
    exec_idx = text.index("var page = TryCreateLayoutDirectOrDuplicate(")
    import_idx = text.index("var imported = TryImportCleanSeedLayout(")
    assert exec_idx < import_idx


def test_b4_save_named_view_aspect_ratio_validation_and_forwarding(tmp_path, monkeypatch, call_tool):
    captured = []
    server, _ = _make_drawing_server(tmp_path, monkeypatch, captured=captured)

    _, res_ok = call_tool(server, "view_02-save_named_view", name="NV_A4", aspect_ratio=1.414)
    assert res_ok["status"] == "executed"
    nv_req = next(r for r in captured if r["type"] == "save_named_view")
    assert nv_req["aspect_ratio"] == pytest.approx(1.414)

    for bad_ratio in (0.1, 3.0, -1.0):
        _, res_bad = call_tool(server, "view_02-save_named_view", name="NV_BAD", aspect_ratio=bad_ratio)
        assert res_bad["error_code"] == "invalid_arguments"

    _, res_del = call_tool(server, "view_02-save_named_view", name="NV_DEL", delete=True, aspect_ratio=1.5)
    assert res_del["error_code"] == "invalid_arguments"


def test_b5_asset_default_layer_unified_to_assets_assets():
    manifest = json.loads(
        (REPO_ROOT / "asset" / "drawing" / "DrawingAssetfiles" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["placement_policy"]["default_rhino_layer"] == "ASSETS::ASSETS"

    cs_text = (REPO_ROOT / "src" / "mcp" / "asset" / "native" / "FurnitureAssetManager.cs").read_text(encoding="utf-8")
    assert "ALMOND-DRAW::ASSETS" not in cs_text
    assert "ALMOND-ASSETS" not in cs_text
    assert cs_text.count('"ASSETS::ASSETS"') >= 2


def test_b6_cleanup_audit_reports_clipping_plane_reference_graph():
    def fake_send(raw):
        req = json.loads(raw)
        assert req["type"] == "get_rhino_context"
        assert "clipping_planes" in req["sections"]
        assert "layout_details" in req["sections"]
        return json.dumps({
            "status": "success",
            "layouts": [{"name": "A1_Plan"}, {"name": "A2_Section"}],
            "named_views": [{"name": "NV_Temp"}],
            "layout_details": [
                {
                    "name": "A1_Plan",
                    "details": [{"display_mode": "AGENT_Plan", "clipping_plane_ids": ["cp-used"]}],
                },
                {
                    "name": "A2_Section",
                    "details": [{"display_mode": "AGENT_Section", "clipping_plane_ids": ["cp-used"]}],
                },
            ],
            "clipping_planes": [
                {"id": "cp-used", "name": "CP_Main"},
                {"id": "cp-orphan", "name": "CP_Temp"},
            ],
        })

    audit = plan_workspace._complete_cleanup_audit(fake_send)
    assert audit["local_clipping_plane_count"] == 2
    assert audit["unreferenced_local_clipping_planes"] == [{"id": "cp-orphan", "name": "CP_Temp"}]
    used_entry = next(x for x in audit["local_clipping_planes"] if x["id"] == "cp-used")
    assert used_entry["used_by_layouts"] == ["A1_Plan", "A2_Section"]

    cs_text = (REPO_ROOT / "src" / "mcp" / "drawing" / "native" / "LayoutManagement.cs").read_text(encoding="utf-8")
    assert '"AGENT_Section"' in cs_text
    assert "default_display_mode_applied" in cs_text


def test_b7_script_preset_policy_and_safe_param_injection(call_tool):
    policy_server = FastMCP("Policy B7")
    context_policy.register(policy_server, SimpleNamespace())
    _, basic_res = call_tool(policy_server, "context_01-get_policy", policy="basic")
    assert set(basic_res["available_policies"]) == {"basic", "metadata", "about-rhino", "script_preset", "rhinocode"}
    _, policy_res = call_tool(policy_server, "context_01-get_policy", policy="script_preset")
    assert policy_res["selected_policy"] == "script_preset"
    assert "rhino_scripting" not in policy_res["text"].lower()
    assert "preset:drawing/set_layer_section_style.cs" in policy_res["text"]
    assert "preset:clipping/create_clipping_plane.cs" in policy_res["text"]

    executed = []

    def fake_execute(source, language, timeout_seconds):
        executed.append((source, language, timeout_seconds))
        return {"status": "success", "request_id": "req-1", "result": {"ok": True}}

    script_server = FastMCP("Script B7")
    script_tools.register(script_server, SimpleNamespace(_execute_rhinocode=fake_execute))

    params = {"layer_path": 'M::stone "quoted"\\path', "hatch_pattern": "Solid", "hatch_scale": 2.5}
    _, ok_res = call_tool(
        script_server,
        "script_02-run_rhino",
        script_path="preset:drawing/set_layer_section_style.cs",
        language="csharp",
        preset_params=params,
    )
    assert ok_res["status"] == "executed"
    assert len(executed) == 1
    injected_src, injected_lang, _ = executed[0]
    assert injected_lang == "csharp-script"
    assert "/*__PRESET_PARAMS_JSON__*/" not in injected_src
    assert json.dumps(json.dumps(params, ensure_ascii=False, allow_nan=False), ensure_ascii=False) in injected_src

    executed.clear()
    _, ok_cp = call_tool(
        script_server,
        "script_02-run_rhino",
        script_path="preset:clipping/create_clipping_plane.cs",
        language="csharp",
        preset_params={
            "name": "CP_Test",
            "origin": [0, 0, 1200],
            "xaxis": [1, 0, 0],
            "yaxis": [0, 1, 0],
        },
    )
    assert ok_cp["status"] == "executed"
    assert len(executed) == 1

    _, bad_traversal = call_tool(
        script_server,
        "script_02-run_rhino",
        script_path="preset:../tools.py",
        language="python",
    )
    assert bad_traversal["error_code"] == "invalid_arguments"
    assert bad_traversal["mutation_state"] == "not_started"

    _, bad_no_path = call_tool(
        script_server,
        "script_02-run_rhino",
        script="result_json = '{}';",
        language="csharp",
        preset_params={"a": 1},
    )
    assert bad_no_path["error_code"] == "invalid_arguments"
    assert bad_no_path["mutation_state"] == "not_started"
