"""Unit tests for Dec 14 evolving + Phase 3 improvements:
zoom_image, layout_not_supported, 3-mode set_working, hierarchical plan_id/NN folders,
migrate_plan_folders, dashboard parent/child tree, and new policy guides.
"""
from __future__ import annotations

import base64
from contextlib import closing
import io
import json
import sqlite3
from types import SimpleNamespace

from fastmcp import FastMCP
from PIL import Image as PillowImage

from rhinobeyond.capture import tools as capture_tools
from rhinobeyond.context import policy as context_policy
from rhinobeyond.plan import workspace as plan_workspace
from rhinobeyond.plan.migrate_plan_folders import migrate_project_plans
from rhinobeyond.retrieval_store import RhinoBeyondStore
from dashboard.database import Database


def test_capture_05_zoom_image_crop_grid_and_guards(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    sample = tmp_path / "sheet.png"
    img = PillowImage.new("RGB", (400, 200), (240, 240, 240))
    for x in range(100):
        for y in range(100):
            img.putpixel((x, y), (200, 30, 30))
    img.save(sample, format="PNG")

    server = FastMCP("Zoom image")
    capture_tools.register(server, SimpleNamespace(_send_and_receive=lambda _raw: "{}"))

    # Default delivery returns path + native 100x100 crop without upscaling or base64 content.
    reply, meta = call_tool(server, "capture_05-zoom_image", image_path="sheet.png", crop_box=[0.0, 0.0, 0.25, 0.5], grid_overlay=True)
    assert not reply.is_error, meta
    assert meta["status"] == "executed"
    assert meta["source_size"] == [400, 200]
    assert meta["crop_pixels"] == [0, 0, 100, 100]
    assert meta["output_size"] == [100, 100]
    assert meta["grid_overlay"] is True
    assert reply.content == []
    saved = meta["image_file"]
    assert saved["status"] == "saved" and saved["lifetime"] == "temp"
    with PillowImage.open(tmp_path / saved["path"]) as disk_img:
        assert disk_img.size == (100, 100)

    # Multi-region contact sheet + include_image=True packs regions into one PNG without upscaling.
    sheet_reply, sheet_meta = call_tool(
        server,
        "capture_05-zoom_image",
        image_path="sheet.png",
        regions=[
            {"crop_box": [0.0, 0.0, 0.25, 0.5], "label": "joint A"},
            {"region": "bottom_right", "label": "corner"},
        ],
        include_image=True,
    )
    assert not sheet_reply.is_error, sheet_meta
    assert len(sheet_reply.content) == 1 and sheet_reply.content[0].type == "image"
    assert [t["label"] for t in sheet_meta["tiles"]] == ["#1 joint A", "#2 corner"]
    assert [t["tile_size"] for t in sheet_meta["tiles"]] == [[100, 100], [220, 110]]
    decoded = PillowImage.open(io.BytesIO(base64.b64decode(sheet_reply.content[0].data)))
    assert decoded.size == tuple(sheet_meta["output_size"])

    bad_both, err_both = call_tool(server, "capture_05-zoom_image", image_path="sheet.png", region="center", crop_box=[0.1, 0.1, 0.9, 0.9])
    assert bad_both.is_error and err_both["error_code"] == "invalid_arguments"

    bad_multi, err_multi = call_tool(server, "capture_05-zoom_image", image_path="sheet.png", region="center", regions=[{"region": "full"}])
    assert bad_multi.is_error and err_multi["error_code"] == "invalid_arguments"

    bad_escape, err_escape = call_tool(server, "capture_05-zoom_image", image_path="../outside.png")
    assert bad_escape.is_error and err_escape["error_code"] == "invalid_path"

    # LA grayscale+alpha PNG (as produced by pdf_to_png) must composite onto white, not black.
    la_img = PillowImage.new("LA", (120, 80), (0, 0))
    for x in range(20, 40):
        for y in range(20, 40):
            la_img.putpixel((x, y), (0, 255))
    la_img.save(tmp_path / "linework.png", format="PNG")
    la_reply, la_meta = call_tool(server, "capture_05-zoom_image", image_path="linework.png")
    assert not la_reply.is_error, la_meta
    with PillowImage.open(tmp_path / la_meta["image_file"]["path"]) as flat_img:
        assert flat_img.getpixel((5, 5)) == (255, 255, 255)
        assert flat_img.getpixel((25, 25)) == (0, 0, 0)

    bad_raster_pdf_opt, err_rpo = call_tool(server, "capture_05-zoom_image", image_path="sheet.png", page=1)
    assert bad_raster_pdf_opt.is_error and err_rpo["error_code"] == "invalid_arguments"

    # Direct PDF vector-clip inspection (overview + single crop + multi-region sheet).
    pdf_p1 = PillowImage.new("RGB", (400, 300), (255, 255, 255))
    pdf_p2 = PillowImage.new("RGB", (400, 300), (255, 255, 255))
    for x in range(100):
        for y in range(100):
            pdf_p2.putpixel((x, y), (200, 20, 20))
    pdf_p1.save(tmp_path / "sheets.pdf", format="PDF", resolution=72.0, save_all=True, append_images=[pdf_p2])

    pdf_reply, pdf_meta = call_tool(
        server, "capture_05-zoom_image", image_path="sheets.pdf", page=2, dpi=288,
        crop_box=[0.0, 0.0, 0.25, 0.34], grid_overlay=True,
    )
    assert not pdf_reply.is_error, pdf_meta
    assert pdf_meta["page"] == 2 and pdf_meta["page_count"] == 2
    assert pdf_meta["effective_dpi"] == 288.0
    assert pdf_meta["source_size"] == [1600, 1200]
    with PillowImage.open(tmp_path / pdf_meta["image_file"]["path"]) as pdf_crop_img:
        assert pdf_crop_img.size == tuple(pdf_meta["output_size"])
        r, g, b = pdf_crop_img.getpixel((60, 60))
        assert r > 150 and g < 60

    pdf_sheet_reply, pdf_sheet_meta = call_tool(
        server, "capture_05-zoom_image", image_path="sheets.pdf", page=2, dpi=300,
        regions=[{"crop_box": [0.0, 0.0, 0.25, 0.34], "label": "joint"}, {"region": "bottom_right", "label": "clear"}],
    )
    assert not pdf_sheet_reply.is_error, pdf_sheet_meta
    assert [t["label"] for t in pdf_sheet_meta["tiles"]] == ["#1 joint", "#2 clear"]
    assert all(t["effective_dpi"] > 0 for t in pdf_sheet_meta["tiles"])

    bad_page, err_page = call_tool(server, "capture_05-zoom_image", image_path="sheets.pdf", page=3)
    assert bad_page.is_error and err_page["error_code"] == "invalid_arguments"

    # Overview PDF defaults to 150 dpi, zoom defaults to 300 dpi, and multi-page thumbnail grid renders cleanly.
    pdf_overview, ov_meta = call_tool(server, "capture_05-zoom_image", image_path="sheets.pdf", page=1)
    assert not pdf_overview.is_error, ov_meta
    assert ov_meta["render_dpi"] == 150
    assert isinstance(ov_meta["elapsed_ms"], int) and ov_meta["elapsed_ms"] >= 0

    pdf_zoom_default, zd_meta = call_tool(server, "capture_05-zoom_image", image_path="sheets.pdf", page=2, region="top_left")
    assert not pdf_zoom_default.is_error, zd_meta
    assert zd_meta["render_dpi"] == 300

    pdf_pages, pages_meta = call_tool(server, "capture_05-zoom_image", image_path="sheets.pdf", pages=[1, 2])
    assert not pdf_pages.is_error, pages_meta
    assert pages_meta["pages"] == [1, 2] and pages_meta["page_count"] == 2
    assert pages_meta["render_dpi"] == 120
    assert [t["label"] for t in pages_meta["tiles"]] == ["P1", "P2"]

    bad_both_pages, err_bp = call_tool(server, "capture_05-zoom_image", image_path="sheets.pdf", page=1, pages=[1, 2])
    assert bad_both_pages.is_error and err_bp["error_code"] == "invalid_arguments"


def test_capture_02_layout_not_supported_includes_available_model_views(tmp_path, monkeypatch, call_tool):
    model = tmp_path / "model.3dm"
    model.write_bytes(b"")
    monkeypatch.setenv("RHINOBEYOND_MODEL_PATH", str(model))

    def bridge(raw):
        req = json.loads(raw)
        if req["type"] == "get_rhino_context":
            if req.get("sections") == ["viewports"]:
                return json.dumps({
                    "status": "success",
                    "viewports": [
                        {"id": "11111111-1111-1111-1111-111111111111", "name": "Perspective"},
                        {"id": "22222222-2222-2222-2222-222222222222", "name": "Top"},
                    ],
                })
            return json.dumps({"status": "success", "capabilities": {"inspection_capture": 1}})
        assert req["type"] == "capture_rhino_inspection"
        return json.dumps({
            "status": "error",
            "error_code": "layout_not_supported",
            "message": "Active viewport is a layout.",
        })

    server = FastMCP("Inspection error")
    capture_tools.register(server, SimpleNamespace(_send_and_receive=bridge))
    reply, meta = call_tool(server, "capture_02-inspection", preset="iso_4")
    assert reply.is_error
    assert meta["error_code"] == "layout_not_supported"
    assert meta["available_model_views"] == [
        {"id": "11111111-1111-1111-1111-111111111111", "name": "Perspective"},
        {"id": "22222222-2222-2222-2222-222222222222", "name": "Top"},
    ]


def test_plan_03_three_modes_hierarchical_folders_and_version_guard(tmp_path, call_tool):
    store = RhinoBeyondStore(tmp_path / "project.sqlite3")
    artifacts = plan_workspace.PlanArtifacts(
        store,
        tmp_path,
        tmp_path / "rename.json",
        lambda path: json.loads(path.read_text(encoding="utf-8")),
        lambda path, value: path.write_text(json.dumps(value), encoding="utf-8"),
    )
    runtime = SimpleNamespace(workspace=artifacts)
    server = FastMCP("Plan workspace")
    plan_workspace.register(server, runtime, None)

    parent = store.create_plan(title="Grand Stair", grounding="B1F-1F baseline", goal="Develop grand stair")
    child = store.create_plan(
        title="1F Entry",
        grounding="1F entry baseline",
        goal="Develop 1F vestibule",
        parent_plan=[parent["plan_id"]],
    )
    pid, cid = parent["plan_id"], child["plan_id"]

    # Reject manual version numbers in artifact_name.
    _, bad_name = call_tool(server, "plan_03-set_working", plan_id=pid, mode="start", artifact_name="v01")
    assert bad_name["status"] == "error"

    # Default hierarchical plan_id / 01 folders.
    _, p_started = call_tool(server, "plan_03-set_working", plan_id=pid, mode="start")
    assert p_started["status"] == "executed" and p_started["working"] is True
    assert p_started["plan_status"] == "running"
    assert p_started["plan_artifact_dir"] == f".rhinobeyond/produced/{pid}"
    assert p_started["artifact_dir"] == f".rhinobeyond/produced/{pid}/01"

    _, c_started = call_tool(server, "plan_03-set_working", plan_id=cid, mode="start")
    assert c_started["plan_artifact_dir"] == f".rhinobeyond/produced/{pid}/{cid}"
    assert c_started["artifact_dir"] == f".rhinobeyond/produced/{pid}/{cid}/01"

    # next_version seals Version 1 (including feedback) and opens Version 2 with clean feedback.
    _, v2 = call_tool(
        server,
        "plan_03-set_working",
        plan_id=cid,
        mode="next_version",
        takeaways="1F vestibule expanded with clear side bench.",
        design_rationale="Avoid blocking first stair tread.",
        output_refs=[f"file: .rhinobeyond/produced/{pid}/{cid}/01/review.pdf", "저층부.3dm"],
        feedback="Remove inner glass box and widen matte zone.",
        grounding="Version 1 built vestibule; user requested removing inner glass box.",
    )
    assert v2["status"] == "executed"
    assert v2["previous_version_no"] == 1
    assert v2["version_no"] == 2
    assert v2["feedback"] == ""
    assert v2["grounding"].startswith("Version 1 built vestibule")
    assert v2["artifact_dir"] == f".rhinobeyond/produced/{pid}/{cid}/02"
    assert v2["warnings"] and ".3dm" in v2["warnings"][0]

    v1_saved = store.get_plan(cid, version_no=1)
    assert v1_saved["takeaways"].startswith("1F vestibule")
    assert v1_saved["feedback"] == "Remove inner glass box and widen matte zone."

    # complete gates on missing completed_summary first, then completes cleanly when confirmed.
    _, pending = call_tool(
        server,
        "plan_03-set_working",
        plan_id=cid,
        mode="complete",
        output_refs=[f"file: .rhinobeyond/produced/{pid}/{cid}/02/final.pdf"],
    )
    assert pending["status"] == "cleanup_pending" and pending["working"] is True
    _, done = call_tool(
        server,
        "plan_03-set_working",
        plan_id=cid,
        mode="complete",
        completed_summary="1F 현관 확장 및 도면 PDF 확정",
        cleanup_confirmed=True,
        cleanup_note="임시 스터디 없음",
        output_refs=[f"file: .rhinobeyond/produced/{pid}/{cid}/02/final.pdf"],
    )
    assert done["status"] == "executed"
    assert done["plan_status"] == "completed"
    assert done["working"] is False
    assert "next_step_guide" in done


def test_migrate_plan_folders_moves_files_and_syncs_refs(tmp_path):
    db_path = tmp_path / ".rhinobeyond" / "scene.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    store = RhinoBeyondStore(db_path)
    p1 = store.create_plan(title="Root Plan", goal="Root")["plan_id"]
    p2 = store.create_plan(title="Second Parent", goal="Alt")["plan_id"]
    child = store.create_plan(title="Child Plan", goal="Child", parent_plan=[p1, p2])["plan_id"]

    # Simulate legacy dated flat folders + v01/v02 + legacy plan_revisions table.
    legacy_root_v1 = ".rhinobeyond/produced/261202_Root/v01"
    legacy_child_v1 = ".rhinobeyond/produced/261214_Child/v01"
    legacy_child_v2 = ".rhinobeyond/produced/261214_Child/v02"
    for rel, content in (
        (f"{legacy_root_v1}/root.pdf", b"root-v1"),
        (f"{legacy_child_v1}/c1.pdf", b"child-v1"),
        (f"{legacy_child_v2}/c2.pdf", b"child-v2"),
        (".rhinobeyond/produced/261202_Root/00_shared/note.txt", b"shared-note"),
    ):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    with closing(sqlite3.connect(db_path)) as con, con:
        con.execute("CREATE TABLE plan_revisions (plan_id TEXT, version_no INTEGER, revision INTEGER)")
        con.execute("UPDATE generation_plans SET artifact_dir=? WHERE plan_id=?", (".rhinobeyond/produced/261202_Root", p1))
        con.execute("UPDATE generation_plans SET artifact_dir=?, version_no=2 WHERE plan_id=?", (".rhinobeyond/produced/261214_Child", child))
        con.execute(
            "UPDATE plan_versions SET artifact_dir=?, output_refs_json=? WHERE plan_id=? AND version_no=1",
            (legacy_root_v1, json.dumps([f"file: {legacy_root_v1}/root.pdf", "layout: 1F_PLAN"]), p1),
        )
        con.execute(
            "UPDATE plan_versions SET artifact_dir=?, output_refs_json=?, artifact_refs_json=? WHERE plan_id=? AND version_no=1",
            (legacy_child_v1, json.dumps([f"file: {legacy_child_v1}/c1.pdf", "named view: Entry"]), json.dumps([f"{legacy_child_v1}/c1.pdf"]), child),
        )
        con.execute(
            "INSERT INTO plan_versions(plan_id, version_no, grounding, goal, artifact_dir, input_refs_json, output_refs_json, status, created_at, updated_at) "
            "VALUES (?, 2, '', 'Child', ?, ?, ?, 'running', '2026-12-14T00:00+00:00', '2026-12-14T00:00+00:00')",
            (child, legacy_child_v2, json.dumps([f"file: {legacy_root_v1}/root.pdf"]), json.dumps([f"file: {legacy_child_v2}/c2.pdf"])),
        )

    dry = migrate_project_plans(tmp_path, dry_run=True)
    assert dry["dry_run"] is True and len(dry["version_dir_changes"]) == 3
    assert (tmp_path / legacy_child_v2 / "c2.pdf").is_file()

    result = migrate_project_plans(tmp_path, drop_legacy_revisions=True)
    assert result["dropped_plan_revisions"] is True
    assert result["moved_version_folders"] == 3
    assert (tmp_path / f".rhinobeyond/produced/{p1}/01/root.pdf").read_bytes() == b"root-v1"
    assert (tmp_path / f".rhinobeyond/produced/{p1}/00_shared/note.txt").read_bytes() == b"shared-note"
    assert (tmp_path / f".rhinobeyond/produced/{p1}/{child}/01/c1.pdf").read_bytes() == b"child-v1"
    assert (tmp_path / f".rhinobeyond/produced/{p1}/{child}/02/c2.pdf").read_bytes() == b"child-v2"

    c1 = store.get_plan(child, version_no=1)
    c2 = store.get_plan(child, version_no=2)
    assert c1["artifact_dir"] == f".rhinobeyond/produced/{p1}/{child}/01"
    assert c1["output_refs"] == [f"file: .rhinobeyond/produced/{p1}/{child}/01/c1.pdf", "named view: Entry"]
    assert c1["artifact_refs"] == [f".rhinobeyond/produced/{p1}/{child}/01/c1.pdf"]
    assert c2["input_refs"] == [f"file: .rhinobeyond/produced/{p1}/01/root.pdf"]
    assert c2["output_refs"] == [f"file: .rhinobeyond/produced/{p1}/{child}/02/c2.pdf"]


def test_dashboard_plan_outline_includes_children_and_versions(tmp_path):
    db_path = tmp_path / "tree.sqlite3"
    store = RhinoBeyondStore(db_path)
    store.upsert_project_file("Lower.3dm")
    root_id = store.create_plan(title="Grand Stair", goal="Overall", file_name=["Lower.3dm"])["plan_id"]
    child_id = store.create_plan(title="1F Entry", goal="Entry", parent_plan=[root_id], file_name=["Lower.3dm"])["plan_id"]
    grandchild_id = store.create_plan(
        title="1F Vestibule", goal="Vestibule", parent_plan=[child_id], file_name=["Lower.3dm"]
    )["plan_id"]
    store.create_plan(title="Unassigned", goal="No file", parent_plan=[root_id])

    dashboard = Database(db_path)
    opts = dashboard.domain_options(file="Lower.3dm")
    outline = {item["id"]: item for item in opts["plan_outline"]["items"]}
    assert {root_id, child_id, grandchild_id} == set(outline)
    assert outline[root_id]["version_no"] == 1
    assert outline[root_id]["child_count"] == 1
    assert outline[child_id]["parents"] == [root_id]
    assert outline[grandchild_id]["parents"] == [child_id]


def test_new_guides_registered_in_policy(call_tool):
    server = FastMCP("Policy guides")
    context_policy.register(server, SimpleNamespace())
    expected = {"basic", "metadata", "about-rhino", "script_preset", "rhinocode"}
    reply, basic = call_tool(server, "context_01-get_policy")
    assert not reply.is_error, basic
    assert basic["selected_policy"] == "basic"
    assert set(basic["available_policies"]) == expected
    for name in ("about-rhino", "script_preset", "rhinocode"):
        reply, data = call_tool(server, "context_01-get_policy", policy=name)
        assert not reply.is_error, data
        assert data["selected_policy"] == name
        assert len(data["text"].strip()) > 50
    for retired in ({"framework": "glossary"}, {"workflow": "db_metadata_align"}, {"policy": "rhino_scripting"}):
        reply, err = call_tool(server, "context_01-get_policy", **retired)
        assert reply.is_error and err["error_code"] == "invalid_arguments"
