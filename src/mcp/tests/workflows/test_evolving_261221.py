"""Targeted regression tests for Dec 21 co-evolution contracts."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from fastmcp import FastMCP
from jsonschema import Draft202012Validator
from PIL import Image as PillowImage

from rhinobeyond.analysis import reports as analysis_reports
from rhinobeyond.analysis import tools as analysis_tools
from rhinobeyond.analysis.egress import tools as egress_tools
from rhinobeyond.capture import tools as capture_tools
from rhinobeyond.context import policy as context_policy
from rhinobeyond.drawing import tools as drawing_tools
from rhinobeyond.output_contracts import public_tool_contract
from rhinobeyond.research.library import ConstructionLibrary
from rhinobeyond.retrieval_store import RhinoBeyondStore
from rhinobeyond.tool_declarations import public_result


BEAM_ID = str(UUID(int=1))
CONSTRUCTION_DIR = Path(__file__).resolve().parents[2] / "profiles" / "construction_system"


def test_policy_live_drift_auto_refreshes_on_mtime_change(tmp_path, monkeypatch):
    about_target = context_policy.ABOUT_RHINO
    meta_target = context_policy.METADATA_LIBRARY

    fake_about = tmp_path / "about-rhino.md"
    fake_about.write_text("# About Rhino v1\n", encoding="utf-8")
    fake_meta = tmp_path / "metadata_library.json"
    meta_payload = json.loads(meta_target.read_text(encoding="utf-8"))
    fake_meta.write_text(json.dumps(meta_payload), encoding="utf-8")

    orig_stat = Path.stat
    orig_read_bytes = Path.read_bytes

    def redirected(path: Path) -> Path:
        if path == about_target:
            return fake_about
        if path == meta_target:
            return fake_meta
        return path

    monkeypatch.setattr(Path, "stat", lambda self, *a, **kw: orig_stat(redirected(self), *a, **kw))
    monkeypatch.setattr(Path, "read_bytes", lambda self: orig_read_bytes(redirected(self)))

    first = context_policy.policy_result(policy="about-rhino").structured_content
    assert first["text"] == "# About Rhino v1"

    st = orig_stat(fake_about)
    fake_about.write_text("# About Rhino v2 updated\n", encoding="utf-8")
    os.utime(fake_about, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))

    second = context_policy.policy_result(policy="about-rhino").structured_content
    assert second["text"] == "# About Rhino v2 updated"
    assert second["guide_version"] != first["guide_version"]

    meta_first = context_policy.policy_result(policy="metadata").structured_content
    meta_st = orig_stat(fake_meta)
    meta_payload["drift_probe"] = "v2"
    fake_meta.write_text(json.dumps(meta_payload), encoding="utf-8")
    os.utime(fake_meta, ns=(meta_st.st_atime_ns, meta_st.st_mtime_ns + 10_000_000))

    meta_second = context_policy.policy_result(policy="metadata").structured_content
    assert meta_second["policy"]["drift_probe"] == "v2"
    assert meta_second["guide_version"] != meta_first["guide_version"]


def test_policy_batch_and_mutual_exclusion(call_tool):
    server = FastMCP("Policy batch")
    context_policy.register(server, SimpleNamespace())

    _, basic = call_tool(server, "context_01-get_policy")
    reply, batch = call_tool(
        server,
        "context_01-get_policy",
        policies=["about-rhino", "rhinocode", "about-rhino"],
    )
    assert not reply.is_error, batch
    assert batch["guide_version"] == basic["guide_version"]
    assert batch["selected_policies"] == ["about-rhino", "rhinocode"]
    assert set(batch["policies"]) == {"about-rhino", "rhinocode"}
    for key in ("about-rhino", "rhinocode"):
        entry = batch["policies"][key]
        assert "guide_version" not in entry
        assert len(entry["text"].strip()) > 50
        assert entry["source_refs"]

    direct = context_policy.policy_result(policy="basic", policies=["about-rhino"])
    assert direct.is_error and direct.structured_content["error_code"] == "invalid_arguments"

    err_reply, err_body = call_tool(server, "context_01-get_policy", policy="basic", policies=["about-rhino"])
    assert err_reply.is_error and err_body["error_code"] == "invalid_arguments"

    empty_reply, empty_body = call_tool(server, "context_01-get_policy", policies=[])
    assert empty_reply.is_error and empty_body["error_code"] == "invalid_arguments"


def test_metadata_policy_contains_layer_and_material_rules(call_tool):
    server = FastMCP("Metadata policy")
    context_policy.register(server, SimpleNamespace())

    reply, meta = call_tool(server, "context_01-get_policy", policy="metadata")
    assert not reply.is_error, meta
    rules_text = json.dumps(meta["policy"]["layer_and_material_rules"], ensure_ascii=False)
    assert "M::<category>::<material_id>" in rules_text
    assert "ASSETS::ASSETS" in rules_text
    assert "D::" in rules_text


def test_drawing_06_invalid_uuid_returns_next_step_guide(tmp_path, monkeypatch, call_tool):
    model = tmp_path / "Section.3dm"
    model.write_bytes(b"")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(model))

    def bridge(raw, **_options):
        req = json.loads(raw)
        if req["type"] == "get_rhino_context":
            return json.dumps({"status": "success", "capabilities": {"plan_section": 5}})
        raise AssertionError(f"Unexpected bridge call: {req}")

    server = FastMCP("Drawing 06")
    drawing_tools.register(
        server,
        SimpleNamespace(
            _send_and_receive=bridge,
            drawing_recipe_indexer=SimpleNamespace(get=lambda _id: None),
            drawing_asset_indexer=SimpleNamespace(get=lambda _id: None),
        ),
    )

    reply, body = call_tool(
        server,
        "drawing_06-generate_plan_section",
        operation="Create",
        clipping_ids=["CP_Main"],
    )
    assert reply.is_error
    assert body["error_code"] == "invalid_arguments"
    assert "next_step_guide" in body
    assert "inspect_03-get_document_context" in body["next_step_guide"]
    assert "inspect_02-get_objects" in body["next_step_guide"]
    assert public_result("drawing_06-generate_plan_section", body)["next_step_guide"] == body["next_step_guide"]


def test_capture_05_structured_regions_and_out_of_range_pages(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    p1 = PillowImage.new("RGB", (300, 200), (255, 255, 255))
    p2 = PillowImage.new("RGB", (300, 200), (240, 240, 240))
    p1.save(tmp_path / "sheet.png", format="PNG")
    p1.save(tmp_path / "sheets.pdf", format="PDF", resolution=72.0, save_all=True, append_images=[p2])

    server = FastMCP("Capture 05")
    capture_tools.register(server, SimpleNamespace(_send_and_receive=lambda _raw: "{}"))

    for invalid_regions in (
        [],
        [{"crop_box": [0.0, 0.0, 0.5, 0.5], "region": "center"}],
        [{}],
        [{"region": "middle"}],
        [{"region": "center", "label": "x" * 65}],
        [{"region": "center", "unexpected": 1}],
    ):
        reply, err = call_tool(
            server,
            "capture_05-zoom_image",
            image_path="sheet.png",
            regions=invalid_regions,
        )
        assert reply.is_error and err["error_code"] == "invalid_arguments", invalid_regions

    ok_reply, ok_body = call_tool(
        server,
        "capture_05-zoom_image",
        image_path="sheet.png",
        regions=[
            {"crop_box": [0.0, 0.0, 0.5, 0.5], "label": "detail"},
            {"region": "top_right", "label": "upper"},
        ],
    )
    assert not ok_reply.is_error, ok_body
    assert [tile["label"] for tile in ok_body["tiles"]] == ["#1 detail", "#2 upper"]

    for bad_args in ({"page": 5}, {"pages": [1, 5]}):
        reply, err = call_tool(server, "capture_05-zoom_image", image_path="sheets.pdf", **bad_args)
        assert reply.is_error and err["error_code"] == "invalid_arguments"
        assert "between 1 and 2" in err["message"]


def test_analysis_enums_custom_design_code_and_material_aliases(tmp_path, call_tool):
    database = tmp_path / "analysis.sqlite3"
    store = RhinoBeyondStore(database)
    model = {
        "status": "ok",
        "strict_native": True,
        "shells": 0,
        "tolerance_m": 0.001,
        "max_member_span_m": 2.0,
        "max_span_m": 2.0,
        "anchor_points": [[0, 0, 0]],
        "members": [
            {
                "source_guids": [BEAM_ID],
                "points": [[0, 0, 0], [2.0, 0, 0]],
                "section": {"shape": "solid_rectangle", "width": 0.2, "height": 0.3},
            }
        ],
    }

    bridge_calls = []

    def bridge(raw, **_options):
        req = json.loads(raw)
        bridge_calls.append(req)
        if req["type"] == "structure_model":
            return json.dumps(model)
        if req["type"] == "validate":
            return json.dumps({
                "status": "pass",
                "passed": True,
                "confidence": "high",
                "verdict": "OK",
                "results": {
                    "analysis_method": "karamba",
                    "max_deflection_mm": 1.0,
                    "deflection_limit_mm": 8.0,
                    "utilization_ratio": 0.25,
                },
            })
        raise AssertionError(f"Unexpected bridge request: {req}")

    deps = SimpleNamespace(
        retrieval_store=store,
        construction_library=ConstructionLibrary(CONSTRUCTION_DIR),
        _send_and_receive=bridge,
    )
    server = FastMCP("Analysis enums")
    analysis_reports.register(server, deps)
    analysis_tools.register(server, deps)
    egress_tools.register(server, deps)

    for tool_name, invalid_args in (
        ("analysis_02-validate_structure", {"guids": [BEAM_ID], "connections": "pinned"}),
        ("analysis_02-validate_structure", {"guids": [BEAM_ID], "fabrication": "cold-formed"}),
        ("analysis_02-validate_structure", {"guids": [BEAM_ID], "design_basis": "aisc"}),
        ("analysis_02-validate_structure", {"guids": [BEAM_ID], "stability": "on"}),
        ("analysis_02-validate_structure", {"guids": [BEAM_ID], "engine": "magic"}),
        ("analysis_02-validate_structure", {"guids": [BEAM_ID], "structure_type": "dome"}),
        ("analysis_02-validate_structure", {"guids": [BEAM_ID], "material": "Titanium"}),
        ("analysis_02-validate_structure", {"guids": [BEAM_ID], "uls_combination": "6.10c"}),
        ("analysis_03-visualize_structure", {"guids": [BEAM_ID], "color_by": "stress"}),
        ("analysis_03-visualize_structure", {"guids": [BEAM_ID], "view": "stress"}),
        (
            "analysis_05-check_egress",
            {"plate_bounds_mm": [0, 0, 10000, 10000], "exits": [{"x_mm": 0, "y_mm": 0, "width_mm": 900}], "occupancy": "hospital"},
        ),
    ):
        reply, err = call_tool(server, tool_name, **invalid_args)
        assert reply.is_error and err["error_code"] == "invalid_arguments", (tool_name, invalid_args)
    assert bridge_calls == []

    # Custom design_code remains extensible at schema level (rejected only at profile lookup, not schema validation).
    assert Draft202012Validator(public_tool_contract("analysis_02-validate_structure")["input_schema"]).is_valid(
        {"connection_id": "a" * 32, "guids": [BEAM_ID], "design_code": "custom_eurocode_kr"}
    )
    custom_reply, custom_err = call_tool(
        server,
        "analysis_02-validate_structure",
        guids=[BEAM_ID],
        engine="native",
        design_code="custom_eurocode_kr",
    )
    assert custom_reply.is_error
    assert "$.design_code" not in custom_err["message"]
    assert "Unknown design code" in custom_err["message"]

    for material in ("Timber", "AlMgSi"):
        for engine in ("native", "karamba"):
            reply, body = call_tool(
                server,
                "analysis_02-validate_structure",
                guids=[BEAM_ID],
                engine=engine,
                material=material,
                self_weight=False,
                stability="off",
            )
            assert not reply.is_error, (material, engine, body)
            assert body["run_id"]
            if engine == "native":
                assert body["execution_status"] == "completed"
            else:
                assert body["status"] == "pass"
                assert bridge_calls[-1]["material"] == material
