"""Regression tests for B1-3 UUID cleanup, B1-5 local hatches, B3 camera ops, and B4 presets."""
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from almond_mcp.capture import manipulation
from almond_mcp.drawing import plan_section
from almond_mcp.script import tools as script_tools


def test_plan_section_strips_stray_quotes_from_uuid_keys():
    cid = str(uuid4())
    quoted = f'"{cid}"'
    payload = plan_section.request(
        "Create",
        [quoted],
        {quoted: [100, 200, 0]},
        True,
        0.5,
        0.18,
        100,
        60,
        "C:/model.3dm",
    )
    assert payload["clipping_ids"] == [cid]
    assert list(payload["points"].keys()) == [cid]


def test_script_presets_resolve_and_inject_default_pat_dir(call_tool, tmp_path, monkeypatch):
    from fastmcp import FastMCP

    for rel in (
        "preset:drawing/set_layer_section_style.cs",
        "preset:drawing/add_page_annotations.cs",
        "preset:drawing/set_layer_state.cs",
        "preset:clipping/create_clipping_plane.cs",
        "preset:modeling/bake_elements.cs",
    ):
        source = script_tools._read_script_path(rel)
        assert script_tools._CS_PRESET_MARKER in source

    # A fresh checkout has no local hatch library. Built-in presets still work.
    monkeypatch.setattr(script_tools, "__file__", str(tmp_path / "script" / "tools.py"))
    patterns_dir = tmp_path.resolve() / "drawing" / "patterns"
    assert not patterns_dir.exists()

    executed = []
    params = {"layer_path": "M::concrete", "hatch_pattern": "Hatch1"}
    server = FastMCP("Script Preset Test")
    ctx = SimpleNamespace(
        _execute_rhinocode=lambda src, lang, timeout: executed.append((src, lang, timeout)) or {"status": "success", "request_id": "r1", "result": {}}
    )
    script_tools.register(server, ctx)
    _, res = call_tool(
        server,
        "script_02-run_rhino",
        script_path="preset:drawing/set_layer_section_style.cs",
        language="csharp",
        preset_params=params,
    )
    assert res["status"] == "executed"
    assert executed
    injected_src = executed[0][0]
    assert '/*__DEFAULT_PAT_DIR_JSON__*/""' not in injected_src
    assert json.dumps(str(patterns_dir), ensure_ascii=False) in injected_src
    assert json.dumps(json.dumps(params, ensure_ascii=False, allow_nan=False), ensure_ascii=False) in injected_src


def test_view_manipulation_new_operations_payload_and_validation(monkeypatch):
    vp_id = str(uuid4())
    sent = []

    def fake_send(payload):
        obj = json.loads(payload)
        sent.append(obj)
        if obj["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"view_manipulation": 1}})
        return json.dumps({
            "status": "success",
            "viewport_id": vp_id,
            "camera_location": [10.0, 20.0, 1.6],
            "camera_target": [0.0, 0.0, 1.6],
            "mutation_applied": True,
            "requires_reconciliation": False,
        })

    monkeypatch.setattr(manipulation, "bound_model_path", lambda p: "C:/model.3dm")

    res_cam = manipulation.execute(
        fake_send, "set_camera",
        camera_location=[10, 20, 1.6], camera_target=[0, 0, 1.6], lens_mm=35,
    )
    assert not res_cam.is_error
    assert sent[-1]["operation"] == "set_camera"
    assert sent[-1]["lens_mm"] == 35.0

    res_move = manipulation.execute(fake_send, "move", forward=5.0, right=-1.0, up=0.5)
    assert not res_move.is_error
    assert sent[-1]["operation"] == "move"
    assert sent[-1]["forward"] == 5.0

    res_nv = manipulation.execute(fake_send, "restore_named_view", named_view="Lobby_EyeLevel")
    assert not res_nv.is_error
    assert sent[-1]["operation"] == "restore_named_view"
    assert sent[-1]["named_view"] == "Lobby_EyeLevel"

    bad = manipulation.execute(fake_send, "move", forward=0, right=0, up=0)
    assert bad.is_error
    assert bad.structured_content["error_code"] == "invalid_arguments"

    bad_mix = manipulation.execute(fake_send, "restore_named_view", named_view="A", factor=2.0)
    assert bad_mix.is_error
    assert bad_mix.structured_content["error_code"] == "invalid_arguments"
