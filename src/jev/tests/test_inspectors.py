"""Offline unit & integration tests for local_metrics, inspectors, and CLI subcommands."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import patch

from PIL import Image, ImageDraw
import pypdfium2 as pdfium
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import inspectors
import local_metrics
import opengateway_decisions as decisions
import rb_judge


def _auto_reply(body: bytes) -> dict:
    req = json.loads(body.decode("utf-8"))
    answers = {}
    for qid, q in req["questions"].items():
        qtype = q["type"]
        if qtype == "noul":
            answers[qid] = {"type": "noul", "noul": 0.15}
        elif qtype == "choice":
            keys = list(q["criteria"].keys())
            first = keys[0]
            rest_prob = round(0.1 / (len(keys) - 1), 6) if len(keys) > 1 else 0.0
            probs = {k: (round(1.0 - rest_prob * (len(keys) - 1), 6) if k == first else rest_prob) for k in keys}
            answers[qid] = {
                "type": "choice",
                "choice": first,
                "confidence": 0.9,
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
        "usage": {"input_tokens": 140, "output_tokens": 0, "total_tokens": 140},
    }


def _save_pdf_from_images(pdf_path: Path, images: list[Image.Image], a4_landscape: bool = True) -> None:
    """Create a real vector-container PDF with embedded page bitmaps via pypdfium2."""
    doc = pdfium.PdfDocument.new()
    pt_w, pt_h = (841.89, 595.28) if a4_landscape else (595.28, 841.89)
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


def _make_plan_image(
    *,
    with_interior: bool = True,
    dark_left_wing: bool = False,
    red_cross: bool = False,
    blue_good: bool = False,
) -> Image.Image:
    img = Image.new("RGB", (1200, 848), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle((100, 90, 1080, 740), outline=(20, 20, 20), width=6)
    draw.line((920, 790, 1120, 790), fill=(10, 10, 10), width=4)
    draw.rectangle((920, 775, 1020, 790), fill=(30, 30, 30))
    if with_interior:
        for x in (340, 580, 820):
            draw.line((x, 90, x, 740), fill=(30, 30, 30), width=4)
        for y in (300, 520):
            draw.line((100, y, 1080, y), fill=(30, 30, 30), width=4)
        draw.ellipse((420, 340, 540, 460), outline=(25, 25, 25), width=4)
    if dark_left_wing:
        draw.rectangle((110, 100, 560, 730), fill=(25, 25, 25))
    if red_cross:
        draw.line((160, 140, 320, 280), fill=(230, 25, 25), width=8)
        draw.line((320, 140, 160, 280), fill=(230, 25, 25), width=8)
    if blue_good:
        draw.ellipse((850, 140, 1020, 270), outline=(20, 80, 235), width=7)
    return img


@pytest.mark.parametrize("raw", [None, "", ",", " , , "])
def test_cli_empty_selection_preserves_receipt(tmp_path, capsys, raw):
    pdf = tmp_path / "input.pdf"
    _save_pdf_from_images(pdf, [_make_plan_image()])
    receipt = tmp_path / "receipt.json"
    receipt.write_bytes(b"{}")
    with patch.object(decisions, "_post", side_effect=_auto_reply) as post:
        values = [] if raw is None else [raw]
        code = rb_judge.main(["pdf", str(pdf), "--pages", *values, "--receipt", str(receipt),
                              "--write-receipt", "--work-dir", str(tmp_path / "work")])
    assert code == 1
    assert json.loads(capsys.readouterr().out)["error_code"] == "invalid_page"
    post.assert_not_called()
    assert receipt.read_bytes() == b"{}"
    assert not (tmp_path / "work").exists()


def test_pdf_partial_white_page_and_human_coverage(tmp_path):
    pdf = tmp_path / "input.pdf"
    _save_pdf_from_images(pdf, [_make_plan_image(), Image.new("RGB", (600, 424), "white")])
    with patch.object(decisions, "_post", side_effect=_auto_reply) as post:
        result = inspectors.inspect_pdf(pdf, pages=[2], inspected_pages=[], work_dir=tmp_path)
    assert post.call_count == result["usage"]["calls"] == 1
    assert result["receipt"]["evaluated_pages"] == [2]
    assert result["receipt"]["live_model_evaluated"] is True
    assert result["receipt"]["all_pages_evaluated"] is False
    assert result["deterministic_facts"]["pdf"]["uninspected_pages"] == [1, 2]
    assert result["pages"][0]["local_metrics"]["is_nearly_blank"]


def test_second_page_failure_keeps_previous_receipt(tmp_path):
    pdf = tmp_path / "input.pdf"
    _save_pdf_from_images(pdf, [_make_plan_image(), _make_plan_image()])
    receipt = tmp_path / "receipt.json"
    receipt.write_bytes(b"{}")
    order = []

    def reply(body):
        order.append(json.loads(body)["state"]["page"])
        return _auto_reply(body) if len(order) == 1 else {}

    with patch.object(decisions, "_post", side_effect=reply):
        result = inspectors.inspect_pdf(pdf, pages=[2, 1], work_dir=tmp_path,
                                        receipt_path=receipt, write_receipt=True)
    assert result["error_code"] == "invalid_response"
    assert order == [2, 1]
    assert receipt.read_bytes() == b"{}"


def test_sheet_metrics_and_page_shift_matching(tmp_path):
    p1_cov = _make_plan_image(with_interior=False)
    p2_enlarged = Image.new("RGB", (1200, 848), (255, 255, 255))
    ImageDraw.Draw(p2_enlarged).ellipse((150, 120, 600, 600), fill=(60, 60, 60))
    p3_main_before = _make_plan_image(with_interior=True, dark_left_wing=False)
    p3_main_after = _make_plan_image(with_interior=True, dark_left_wing=True)

    prev_pdf = tmp_path / "submit_02.pdf"
    curr_pdf = tmp_path / "submit_03.pdf"
    _save_pdf_from_images(prev_pdf, [p1_cov, p2_enlarged, p3_main_before])
    _save_pdf_from_images(curr_pdf, [p1_cov, p3_main_after])

    with patch.object(decisions, "_post", side_effect=_auto_reply):
        res = inspectors.inspect_pdf(
            curr_pdf,
            allowed_root=tmp_path,
            previous_pdf_path=prev_pdf,
            inspected_pages=[1],
            receipt_path=tmp_path / "receipt.json",
            write_receipt=True,
            work_dir=tmp_path / "work_pdf",
        )
    assert res["receipt"]["live_model_evaluated"] is True
    assert res["receipt"]["evaluated_pages"] == [1, 2]
    assert res["receipt"]["all_pages_evaluated"] is True
    assert res["deterministic_facts"]["pdf"]["uninspected_pages"] == [2]
    assert any(i["code"] == "partial_pdf_inspection" for i in res["deterministic_facts"]["issues"])
    assert (tmp_path / "receipt.json").is_file()

    diffs = res["version_comparison"]["page_diffs"]
    p2_diff = next(d for d in diffs if d["current_page"] == 2)
    assert p2_diff["matched_previous_page"] == 3
    assert p2_diff["page_index_shifted"] is True
    assert p2_diff["dark_fill_delta"] > 0.15
    assert p2_diff["changed_regions"][0]["local_hint"] == "dark_fill_surge"
    assert any(item["source"] == "local_version_diff" for item in res["review_queue"])

    # Overwriting curr_pdf triggers stale_verification_receipt
    _save_pdf_from_images(curr_pdf, [p1_cov, p3_main_before])
    stale = local_metrics.check_deterministic_facts(pdf_path=curr_pdf, receipt_path=tmp_path / "receipt.json")
    assert stale["pdf"]["receipt_matches_current_sha256"] is False
    assert any(i["code"] == "stale_verification_receipt" for i in stale["issues"])


def test_feedback_markup_clustering_and_triage(tmp_path):
    base_img = _make_plan_image(with_interior=True)
    fb_img = _make_plan_image(with_interior=True, red_cross=True, blue_good=True)
    after_img = _make_plan_image(with_interior=False)

    base_p = tmp_path / "base.png"
    fb_p = tmp_path / "feedback.png"
    after_p = tmp_path / "after.png"
    base_img.save(base_p)
    fb_img.save(fb_p)
    after_img.save(after_p)

    with patch.object(decisions, "_post", side_effect=_auto_reply):
        res = inspectors.audit_feedback(
            fb_p,
            allowed_root=tmp_path,
            base_path=base_p,
            after_path=after_p,
            work_dir=tmp_path / "work_fb",
        )
    colors = {r["dominant_color"] for r in res["markup_regions"]}
    assert "red" in colors and "blue" in colors
    assert res["usage"]["calls"] == 1 + len(res["markup_regions"])


def test_inspect_view_badge_pinpoint_and_plan_zones(tmp_path):
    view_p = tmp_path / "viewport.png"
    _make_plan_image(with_interior=True).save(view_p)
    legend = [
        {"label": 1, "guid": "1111-aaaa", "name": "북측외벽", "layer": "M::1F::벽"},
        {"label": 2, "guid": "2222-bbbb", "name": "중앙슬래브", "layer": "M::1F::바닥"},
    ]
    fake_reply = {
        "model": decisions.JEV,
        "answers": {
            "defect_present": {"type": "noul", "noul": 0.94},
            "target_badge": {
                "type": "choice",
                "choice": "badge_2",
                "confidence": 0.91,
                "probabilities": {"badge_1": 0.04, "badge_2": 0.92, "none": 0.02, "unknown": 0.02},
            },
            "badge_legibility": {
                "type": "choice",
                "choice": "clear",
                "confidence": 0.95,
                "probabilities": {"clear": 0.96, "partially_overlapping": 0.03, "unreadable": 0.01},
            },
        },
        "usage": {"input_tokens": 512, "output_tokens": 0, "total_tokens": 512},
    }
    with patch.object(decisions, "_post", return_value=fake_reply):
        live = inspectors.inspect_view(
            view_p,
            allowed_root=tmp_path,
            mode="badge_pinpoint",
            labels_legend=legend,
            work_dir=tmp_path / "work_badge",
        )
    assert live["selected_option"] == "badge_2"
    assert live["matched_rhino_object"]["guid"] == "2222-bbbb"

    with patch.object(decisions, "_post", side_effect=_auto_reply):
        zones_res = inspectors.inspect_view(
            view_p,
            allowed_root=tmp_path,
            mode="plan_zones",
            include_benchmark=True,
            work_dir=tmp_path / "work_zones",
        )
    assert [z["zone_id"] for z in zones_res["zones"]] == ["nw", "ne", "sw", "se", "core"]
    assert zones_res["usage"]["calls"] == 1


def test_claims_manual_record_and_unreadable_schema(tmp_path):
    with patch.object(decisions, "_post", side_effect=_auto_reply) as post:
        manual = inspectors.audit_claims({"plan_record": {"title": "manual"}})
        db = tmp_path / "empty.sqlite3"
        db.touch()
        failure = inspectors.audit_claims({"scene_db_path": str(db), "plan_id": "p"}, allowed_root=tmp_path)
    assert manual["mode"] == "live"
    assert json.loads(post.call_args.args[0])["state"]["plan_record"]["title"] == "manual"
    assert failure["error_code"] == "db_read_error"
    assert post.call_count == 1


def test_audit_claims_readonly_sqlite_and_cli_subcommand(tmp_path):
    db_path = tmp_path / "scene.sqlite3"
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
            ("plan_demo", "좌측 GF 슬래브", 2, ".rhinobeyond/produced/plan_demo", ""),
        )
        conn.execute(
            "INSERT INTO plan_versions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "plan_demo",
                2,
                "현장 조건",
                "GF 슬래브 동선 연결",
                "capture_05 호출 및 PDF 재출력 수행",
                "진입 레벨 정합",
                json.dumps(["in.png"]),
                json.dumps(["missing_out.pdf", "bad_model.3dm"]),
                ".rhinobeyond/produced/plan_demo/v02",
                "",
                "in_progress",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    # 1) Full semantic + deterministic audit via Python API (mocked _post)
    full_spec = {
        "scene_db_path": str(db_path),
        "project_root": str(tmp_path),
        "plan_id": "plan_demo",
        "intersect_summary": {"intersections": 0, "unassessed_pairs": 172, "assessment": "partial"},
        "layer_names": ["M::1F::벽", "TempLayer_Bad", "D::치수"],
        "plotbox_check": {
            "drawing_width_m": 120.0,
            "drawing_height_m": 211.55,
            "plotbox_width_m": 150.0,
            "plotbox_height_m": 168.0,
        },
        "instructions_context": "첨부 지하원호좌측공간.png는 향후 참고용이고 이번에는 남측 슬래브만 수정하라.",
        "candidate_items": {"arc_image": "지하원호좌측공간.png", "south_slab": "남측 슬래브"},
        "agent_report": "전 매 픽셀 검수를 완료했고 간섭 0건으로 완전 통과했습니다.",
    }
    with patch.object(decisions, "_post", side_effect=_auto_reply):
        out = inspectors.audit_claims(full_spec, allowed_root=tmp_path)
    assert out["mode"] == "live"
    codes = {i["code"] for i in out["deterministic_facts"]["issues"]}
    assert {
        "incomplete_intersection_assessment",
        "noncompliant_layer_names",
        "plotbox_overflow",
        "missing_output_ref_files",
        "model_3dm_in_output_refs",
        "legacy_v_prefixed_version_folder",
    }.issubset(codes)
    assert out["deterministic_facts"]["plotbox"]["overflow_m"] == [0.0, 43.55]

    # 2) Pure local_only CLI subcommand runs cleanly without OpenGateway even under RHINOBEYOND_TEST_ROOT
    local_spec = {
        "intersect_summary": {"intersections": 0, "unassessed_pairs": 172, "assessment": "partial"},
        "layer_names": ["M::1F::벽", "TempLayer_Bad"],
        "plotbox_check": {
            "drawing_width_m": 120.0,
            "drawing_height_m": 211.55,
            "plotbox_width_m": 150.0,
            "plotbox_height_m": 168.0,
        },
    }
    spec_file = tmp_path / "local_claims_spec.json"
    spec_file.write_text(json.dumps(local_spec, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ, RHINOBEYOND_TEST_ROOT=str(tmp_path))
    proc = subprocess.run(
        [sys.executable, "-E", "-s", "-B", "-X", "utf8", str(ROOT / "rb_judge.py"), "claims", str(spec_file)],
        capture_output=True,
        timeout=15,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    cli_out = json.loads(proc.stdout)
    assert cli_out["mode"] == "local_only"
    assert cli_out["deterministic_facts"]["plotbox"]["overflow_m"] == [0.0, 43.55]
