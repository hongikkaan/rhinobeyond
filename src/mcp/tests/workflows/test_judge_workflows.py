"""Offline workflow tests for rhinobeyond.judge public tools (judge_01..judge_05)."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastmcp import FastMCP
from PIL import Image, ImageDraw
import pypdfium2 as pdfium
import pytest

from rhinobeyond.capture import tools as capture_tools
from rhinobeyond.judge import opengateway_decisions as decisions
from rhinobeyond.judge import tools as judge_tools
from rhinobeyond.public_names import PUBLIC_TOOL_NAMES


@pytest.fixture(autouse=True)
def no_gateway(monkeypatch, tmp_path):
    token = Mock(side_effect=AssertionError("unexpected token lookup"))
    https = Mock(side_effect=AssertionError("unexpected HTTPS connection"))
    monkeypatch.setattr(decisions, "_token", token)
    monkeypatch.setattr(decisions.http.client, "HTTPSConnection", https)
    monkeypatch.setenv("RHINOBEYOND_TEST_ROOT", str(tmp_path))
    monkeypatch.setenv("RHINOBEYOND_JUDGE_ALLOW_SEND", "0")
    yield
    token.assert_not_called()
    https.assert_not_called()


def _auto_reply_factory(overrides: dict | None = None):
    overrides = overrides or {}

    def _fake_post(body: bytes) -> dict:
        req = json.loads(body.decode("utf-8"))
        answers = {}
        for qid, q in req["questions"].items():
            if qid in overrides:
                answers[qid] = overrides[qid]
                continue
            qtype = q["type"]
            if qtype == "noul":
                answers[qid] = {"type": "noul", "noul": 0.1}
            elif qtype == "choice":
                keys = list(q["criteria"].keys())
                first = keys[0]
                rest_prob = round(0.12 / (len(keys) - 1), 6) if len(keys) > 1 else 0.0
                probs = {k: (round(1.0 - rest_prob * (len(keys) - 1), 6) if k == first else rest_prob) for k in keys}
                answers[qid] = {
                    "type": "choice",
                    "choice": first,
                    "confidence": 0.88,
                    "probabilities": probs,
                }
            else:
                crit = q["criteria"]
                levels = {str(i): label for i, label in enumerate(crit)}
                last = str(len(crit) - 1)
                probs = {str(i): (1.0 if str(i) == last else 0.0) for i in range(len(crit))}
                answers[qid] = {
                    "type": "score",
                    "score": float(len(crit) - 1),
                    "confidence": 0.9,
                    "legend": levels,
                    "probabilities": probs,
                }
        return {
            "model": req["model"],
            "answers": answers,
            "usage": {"input_tokens": 120, "output_tokens": 0, "total_tokens": 120},
        }

    return _fake_post


def _save_pdf(pdf_path: Path, images: list[Image.Image]) -> None:
    doc = pdfium.PdfDocument.new()
    pt_w, pt_h = 841.89, 595.28
    try:
        for img in images:
            page = doc.new_page(pt_w, pt_h)
            img_obj = pdfium.PdfImage.new(doc)
            img_obj.set_bitmap(pdfium.PdfBitmap.from_pil(img.convert("RGB")))
            img_obj.set_matrix(pdfium.PdfMatrix().scale(pt_w, pt_h))
            page.insert_obj(img_obj)
            page.gen_content()
        doc.save(str(pdf_path))
    finally:
        doc.close()


def _sheet(*, dark_left: bool = False, red_x: bool = False, blue_circle: bool = False) -> Image.Image:
    im = Image.new("RGB", (1200, 848), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((100, 90, 1080, 740), outline=(20, 20, 20), width=6)
    for x in (340, 580, 820):
        d.line((x, 90, x, 740), fill=(30, 30, 30), width=4)
    for y in (300, 520):
        d.line((100, y, 1080, y), fill=(30, 30, 30), width=4)
    d.rectangle((920, 775, 1040, 792), fill=(25, 25, 25))
    if dark_left:
        d.rectangle((110, 100, 560, 730), fill=(25, 25, 25))
    if red_x:
        d.line((160, 140, 320, 280), fill=(230, 25, 25), width=8)
        d.line((320, 140, 160, 280), fill=(230, 25, 25), width=8)
    if blue_circle:
        d.ellipse((850, 140, 1020, 270), outline=(20, 80, 235), width=7)
    return im


def test_public_tool_names_avoid_double_underscore_and_length_overflow():
    for public_name in PUBLIC_TOOL_NAMES.values():
        assert "__" not in public_name, public_name
        normalized = public_name.replace("-", "_")
        assert "__" not in normalized, public_name
        # Longest client namespace prefix is mcp__rhinobeyond__ (18 chars); OpenAI/MCP limit is 64.
        assert len(f"mcp__rhinobeyond__{normalized}") <= 64, public_name


def test_judge_01_review_path_containment_and_offline_guard(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    server = FastMCP("Judge review")
    judge_tools.register(server, SimpleNamespace(_send_and_receive=lambda _raw: "{}"))

    req = {
        "model": decisions.DECIDER,
        "state": {"note": "범위 점검"},
        "questions": {
            "apply": {"type": "noul", "instructions": "지금 수정 대상인가?"},
        },
    }

    # Rejects send parameter now removed from tool schema
    extra_reply, _ = call_tool(server, "judge_01-review", request=req, send=False)
    assert extra_reply.is_error

    bad_media_req = {**req, "model": decisions.JEV, "images": ["../escape.png"]}
    bad_reply, bad_meta = call_tool(server, "judge_01-review", request=bad_media_req)
    assert bad_reply.is_error and bad_meta["error_code"] == "invalid_media"

    # Offline test guard blocks live transmission when RHINOBEYOND_TEST_ROOT is active
    monkeypatch.setenv("RHINOBEYOND_TEST_ROOT", str(tmp_path))
    guarded_reply, guarded_meta = call_tool(server, "judge_01-review", request=req)
    assert guarded_reply.is_error and guarded_meta["error_code"] == "offline_test_guard"

    mock_live = {
        "model": decisions.DECIDER,
        "answers": {"apply": {"type": "noul", "noul": 0.12}},
        "usage": {"input_tokens": 94, "output_tokens": 0, "total_tokens": 94},
    }
    with patch.object(decisions, "_post", return_value=mock_live):
        live_reply, live_meta = call_tool(server, "judge_01-review", request=req)
    assert not live_reply.is_error, live_meta
    assert live_meta["answers"]["apply"]["noul"] == 0.12


def test_judge_02_inspect_pdf_and_zoom_image_interop(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    (tmp_path / "out").mkdir()
    p1 = _sheet()
    p2_removed = Image.new("RGB", (1200, 848), (255, 255, 255))
    ImageDraw.Draw(p2_removed).ellipse((200, 150, 620, 580), fill=(70, 70, 70))
    p3_before = _sheet(dark_left=False)
    p3_after = _sheet(dark_left=True)

    _save_pdf(tmp_path / "out/v02.pdf", [p1, p2_removed, p3_before])
    _save_pdf(tmp_path / "out/v03.pdf", [p1, p3_after])

    server = FastMCP("Judge PDF + Zoom")
    ctx = SimpleNamespace(_send_and_receive=lambda _raw: "{}")
    judge_tools.register(server, ctx)
    capture_tools.register(server, ctx)

    rejected, error = call_tool(server, "judge_02-inspect_pdf", pdf_path="out/v03.pdf", pages=[])
    assert rejected.is_error and error["error_code"] == "invalid_arguments"

    with patch.object(decisions, "_post", side_effect=_auto_reply_factory()):
        reply, meta = call_tool(
            server,
            "judge_02-inspect_pdf",
            pdf_path="out/v03.pdf",
            previous_pdf_path="out/v02.pdf",
            inspected_pages=[1],
            receipt_path="out/receipt.json",
            write_receipt=True,
        )
    assert not reply.is_error, meta
    assert meta["receipt"]["live_model_evaluated"] is True
    assert meta["usage"]["calls"] >= 2
    assert meta["deterministic_facts"]["pdf"]["uninspected_pages"] == [2]
    p2_diff = next(d for d in meta["version_comparison"]["page_diffs"] if d["current_page"] == 2)
    assert p2_diff["matched_previous_page"] == 3 and p2_diff["page_index_shifted"] is True

    # Returned crop path must be project-relative and directly readable by capture_05-zoom_image
    scale_crop_rel = meta["pages"][0]["crops"]["scale_300dpi"]
    assert not Path(scale_crop_rel).is_absolute()
    zoom_reply, zoom_meta = call_tool(server, "capture_05-zoom_image", image_path=scale_crop_rel)
    assert not zoom_reply.is_error, zoom_meta
    assert zoom_meta["status"] == "executed"

    escape_reply, escape_meta = call_tool(server, "judge_02-inspect_pdf", pdf_path="../outside.pdf")
    assert escape_reply.is_error and escape_meta["error_code"] == "invalid_arguments"


def test_judge_03_feedback_and_04_view_tools(tmp_path, monkeypatch, call_tool):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    _sheet().save(tmp_path / "base.png")
    _sheet(red_x=True, blue_circle=True).save(tmp_path / "fb.png")
    _sheet().save(tmp_path / "after.png")

    server = FastMCP("Judge Feedback & View")
    judge_tools.register(server, SimpleNamespace(_send_and_receive=lambda _raw: "{}"))

    with patch.object(decisions, "_post", side_effect=_auto_reply_factory()):
        fb_reply, fb_meta = call_tool(
            server,
            "judge_03-audit_feedback",
            feedback_path="fb.png",
            base_path="base.png",
            after_path="after.png",
        )
    assert not fb_reply.is_error, fb_meta
    colors = {r["dominant_color"] for r in fb_meta["markup_regions"]}
    assert "red" in colors and "blue" in colors
    assert fb_meta["usage"]["calls"] == 1 + len(fb_meta["markup_regions"])

    legend = [
        {"label": 1, "guid": "g-1", "name": "벽", "layer": "M::1F::벽"},
        {"label": 2, "guid": "g-2", "name": "중첩슬래브", "layer": "M::1F::슬래브"},
    ]
    fake_badge = {
        "model": decisions.JEV,
        "answers": {
            "defect_present": {"type": "noul", "noul": 0.93},
            "target_badge": {
                "type": "choice",
                "choice": "badge_2",
                "confidence": 0.9,
                "probabilities": {"badge_1": 0.04, "badge_2": 0.92, "none": 0.02, "unknown": 0.02},
            },
            "badge_legibility": {
                "type": "choice",
                "choice": "clear",
                "confidence": 0.95,
                "probabilities": {"clear": 0.96, "partially_overlapping": 0.03, "unreadable": 0.01},
            },
        },
        "usage": {"input_tokens": 410, "output_tokens": 0, "total_tokens": 410},
    }
    with patch.object(decisions, "_post", return_value=fake_badge) as post_mock:
        v_reply, v_meta = call_tool(
            server,
            "judge_04-inspect_view",
            image_path="base.png",
            mode="badge_pinpoint",
            labels_legend=legend,
        )
    assert not v_reply.is_error, v_meta
    assert v_meta["matched_rhino_object"]["guid"] == "g-2"
    assert v_meta["defect_present_probability"] == 0.93
    # Ensure object name '중첩슬래브' was NOT leaked into criteria sent to Jev-Omni
    sent_payload = json.loads(post_mock.call_args.args[0])
    assert "중첩슬래브" not in json.dumps(sent_payload["questions"], ensure_ascii=False)


@pytest.fixture
def claims_db(tmp_path, monkeypatch):
    monkeypatch.setenv("RHINOBEYOND_PROJECT_ROOT", str(tmp_path))
    rhinobeyond_dir = tmp_path / ".rhinobeyond"
    rhinobeyond_dir.mkdir()

    db_path = rhinobeyond_dir / "scene.sqlite3"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "CREATE TABLE generation_plans ("
            "plan_id TEXT PRIMARY KEY, title TEXT, version_no INTEGER, artifact_dir TEXT, completed_summary TEXT)"
        )
        conn.execute(
            "CREATE TABLE plan_versions ("
            "plan_id TEXT, version_no INTEGER, grounding TEXT, goal TEXT, takeaways TEXT, "
            "design_rationale TEXT, input_refs_json TEXT, output_refs_json TEXT, "
            "artifact_dir TEXT, feedback TEXT, status TEXT)"
        )
        conn.execute(
            "INSERT INTO generation_plans VALUES (?, ?, ?, ?, ?)",
            ("plan_p1", "1층 구축", 1, ".rhinobeyond/produced/plan_p1", ""),
        )
        conn.execute(
            "INSERT INTO plan_versions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "plan_p1",
                1,
                "현장",
                "동선 연결",
                "도구 호출 완료",
                "근거",
                "[]",
                json.dumps(["file: existing_submit.pdf"]),
                ".rhinobeyond/produced/plan_p1/01",
                "",
                "running",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return db_path


@pytest.mark.parametrize("active_missing", [False, True])
def test_missing_version_skips_only_plan_questions(claims_db, call_tool, active_missing):
    args = {"plan_id": "plan_p1"}
    if active_missing:
        conn = sqlite3.connect(claims_db)
        try:
            conn.execute("UPDATE generation_plans SET version_no=9")
            conn.commit()
        finally:
            conn.close()
    else:
        args["version_no"] = 9
    before = claims_db.read_bytes()
    server = FastMCP("Missing version")
    judge_tools.register(server, SimpleNamespace())
    with patch.object(decisions, "_post", side_effect=_auto_reply_factory()) as post:
        reply, meta = call_tool(server, "judge_05-audit_claims", **args)
        assert not reply.is_error and meta["mode"] == "local_only"
        post.assert_not_called()
        assert meta["plan_record"]["found"] is True
        assert "inspected_version_no" not in meta["plan_record"]
        for items in (meta["deterministic_facts"]["issues"], meta["review_queue"]):
            assert [(item["code"], item["version_no"]) for item in items] == [("plan_version_not_found", 9)]
        reply, meta = call_tool(server, "judge_05-audit_claims", **args,
                                agent_report="검토 중", candidate_items={"wall": "벽"})
        assert not reply.is_error and meta["mode"] == "live"
        post.assert_called_once()
        request = json.loads(post.call_args.args[0])
        assert "plan_record" not in request["state"]
        assert set(request["questions"]) == {
            "item_wall_scope", "claims_full_visual_inspection", "claims_zero_intersections",
            "report_contradicts_local_facts",
        }
    assert claims_db.read_bytes() == before


def test_absent_plan_and_present_empty_version(claims_db, call_tool):
    conn = sqlite3.connect(claims_db)
    try:
        conn.execute("UPDATE plan_versions SET goal='', takeaways=''")
        conn.commit()
    finally:
        conn.close()
    server = FastMCP("Empty fields")
    judge_tools.register(server, SimpleNamespace())
    with patch.object(decisions, "_post", side_effect=_auto_reply_factory()) as post:
        _, absent = call_tool(server, "judge_05-audit_claims", plan_id="absent")
        assert absent["plan_record"] == {"found": False, "plan_id": "absent"}
        assert absent["mode"] == "local_only" and not absent["review_queue"]
        post.assert_not_called()
        _, present = call_tool(server, "judge_05-audit_claims", plan_id="plan_p1", version_no=1)
        assert present["plan_record"]["inspected_version_no"] == 1
        assert set(present["model_answers"]) == {"takeaways_quality", "goal_contaminated"}
        post.assert_called_once()


def test_judge_05_audit_claims_auto_discovers_project_db(tmp_path, claims_db, call_tool):
    _save_pdf(tmp_path / "existing_submit.pdf", [_sheet()])
    server = FastMCP("Judge Claims")
    judge_tools.register(server, SimpleNamespace(_send_and_receive=lambda _raw: "{}"))

    # 1) Pure deterministic mode (no plan_id / candidate_items / agent_report) stays local_only without _post
    local_reply, local_meta = call_tool(
        server,
        "judge_05-audit_claims",
        pdf_path="existing_submit.pdf",
        inspected_pages=[],
        intersect_summary={"intersections": 0, "unassessed_pairs": 42, "assessment": "partial"},
    )
    assert not local_reply.is_error, local_meta
    assert local_meta["mode"] == "local_only"

    # 2) Semantic audit with Decider-4B flags false completion claims against local facts
    claim_overrides = {
        "claims_full_visual_inspection": {"type": "noul", "noul": 0.96},
        "claims_zero_intersections": {"type": "noul", "noul": 0.95},
        "takeaways_quality": {
            "type": "choice",
            "choice": "mechanical_worklog",
            "confidence": 0.9,
            "probabilities": {
                "architectural_outcome": 0.05,
                "mechanical_worklog": 0.9,
                "empty_or_placeholder": 0.05,
            },
        },
    }
    with patch.object(decisions, "_post", side_effect=_auto_reply_factory(claim_overrides)):
        reply, meta = call_tool(
            server,
            "judge_05-audit_claims",
            plan_id="plan_p1",
            pdf_path="existing_submit.pdf",
            inspected_pages=[],
            intersect_summary={"intersections": 0, "unassessed_pairs": 42, "assessment": "partial"},
            layer_names=["M::1F::벽", "BadTempLayer"],
            plotbox_check={
                "drawing_width_m": 100.0,
                "drawing_height_m": 211.55,
                "plotbox_width_m": 168.0,
                "plotbox_height_m": 168.0,
            },
            instructions_context="참고 이미지는 건드리지 말고 남측 슬래브만 수정하라.",
            candidate_items={"ref_img": "참고 이미지", "slab": "남측 슬래브"},
            agent_report="전 매 검수 완료 및 간섭 0건 통과.",
        )
    assert not reply.is_error, meta
    assert meta["mode"] == "live"
    assert meta["plan_record"]["missing_output_refs"] == []
    codes = {i["code"] for i in meta["deterministic_facts"]["issues"]}
    assert {"partial_pdf_inspection", "incomplete_intersection_assessment", "noncompliant_layer_names", "plotbox_overflow"}.issubset(codes)
    q_codes = {i.get("code") for i in meta["review_queue"]}
    assert {"unverified_pages_claimed_complete", "unassessed_intersections_claimed_zero", "takeaways_not_architectural_outcome"}.issubset(q_codes)
