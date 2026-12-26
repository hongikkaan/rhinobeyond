"""High-level RhinoBeyond pre-inspection workflows combining local metrics with OpenGateway Decisions."""
from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import tempfile
from typing import Any, Literal

from PIL import Image
import pypdfium2 as pdfium

from rhinobeyond.judge.evidence import PlanObservation, pdf_coverage
from rhinobeyond.judge.local_metrics import (
    analyze_sheet_image,
    check_deterministic_facts,
    crop_normalized,
    extract_diff_boxes,
    extract_markup_boxes,
    file_sha256,
    flatten_rgb,
    match_pages_across_versions,
    read_plan_record_readonly,
    render_pdf_region,
)
from rhinobeyond.judge.opengateway_decisions import DECIDER, JEV, JudgeError, judge
from rhinobeyond.judge.question_bank import (
    badge_pinpoint_questions,
    diff_pair_questions,
    feedback_resolution_questions,
    feedback_triage_questions,
    plan_zone_questions,
    scope_and_claim_questions,
    sheet_page_questions,
)

CHECKOUT_ROOT = Path(__file__).resolve().parents[3]
BENCHMARK_SHEET = CHECKOUT_ROOT / ".agents/skills/rhinobeyond/assets/sheet-layout-maximize.png"
BENCHMARK_DENSITY = CHECKOUT_ROOT / ".agents/skills/rhinobeyond/assets/plan-density-benchmark.png"
SCALE_BOX = (0.60, 0.80, 0.995, 0.995)
PLAN_ZONES: list[tuple[str, tuple[float, float, float, float]]] = [
    ("nw", (0.0, 0.0, 0.56, 0.56)),
    ("ne", (0.44, 0.0, 1.0, 0.56)),
    ("sw", (0.0, 0.44, 0.56, 1.0)),
    ("se", (0.44, 0.44, 1.0, 1.0)),
    ("core", (0.22, 0.22, 0.78, 0.78)),
]


def _check_no_links(base: Path, target: Path) -> None:
    for part in (target, *target.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise JudgeError("outside_allowed_root", "심볼릭 링크 또는 정션 경로는 허용되지 않습니다.")
        if part == base:
            break


def _resolve_within(root: Path | None, target: str | Path, *, must_exist: bool = True) -> Path:
    p = Path(target)
    if root is not None:
        base = root.resolve(strict=True)
        cand_raw = p if p.is_absolute() else (base / p)
        _check_no_links(base, cand_raw)
        cand = cand_raw.resolve(strict=must_exist)
        if not cand.is_relative_to(base):
            raise JudgeError("outside_allowed_root", f"허용된 기준 폴더 밖의 경로입니다: {target}")
        return cand
    return p.resolve(strict=must_exist)


def _prepare_work_dir(work_dir: Path | None, default_subdir: str) -> Path:
    if work_dir is not None:
        work_dir.mkdir(parents=True, exist_ok=True)
        return work_dir.resolve()
    fallback_base = (
        (CHECKOUT_ROOT / "data/jev-work")
        if (CHECKOUT_ROOT / "src/mcp/rhinobeyond.py").is_file()
        else (Path(tempfile.gettempdir()) / "rhinobeyond-judge")
    )
    target = fallback_base / default_subdir
    target.mkdir(parents=True, exist_ok=True)
    return target.resolve()


def _sum_usage(usages: list[dict[str, int]]) -> dict[str, int]:
    total_in = sum(int(u.get("input_tokens", 0)) for u in usages)
    return {"calls": len(usages), "input_tokens": total_in, "output_tokens": 0, "total_tokens": total_in}


def _load_image_or_pdf_page(path: Path, page: int = 1, dpi: int = 200) -> Image.Image:
    if path.suffix.lower() == ".pdf":
        doc = pdfium.PdfDocument(str(path))
        try:
            if not 1 <= page <= len(doc):
                raise JudgeError("invalid_page", f"PDF 페이지 번호 범위 오류: {page} (총 {len(doc)}쪽)")
            img, _ = render_pdf_region(doc, page, (0.0, 0.0, 1.0, 1.0), dpi=dpi, max_px=2000)
            return img
        finally:
            doc.close()
    with Image.open(path) as im:
        return flatten_rgb(im.copy())


def inspect_pdf(
    pdf_path: str | Path,
    *,
    allowed_root: Path | None = None,
    previous_pdf_path: str | Path | None = None,
    pages: list[int] | None = None,
    inspected_pages: list[int] | None = None,
    receipt_path: str | Path | None = None,
    write_receipt: bool = False,
    include_benchmark: bool = False,
    work_dir: Path | None = None,
) -> dict[str, Any]:
    """Inspect a RhinoBeyond submission PDF locally and with targeted Jev-Omni 300dpi crops."""
    if pages is not None and not pages:
        return {"error_code": "invalid_page", "message": "검사할 페이지를 하나 이상 지정하세요."}
    try:
        curr_file = _resolve_within(allowed_root, pdf_path, must_exist=True)
        prev_file = _resolve_within(allowed_root, previous_pdf_path, must_exist=True) if previous_pdf_path else None
        rcp_file = _resolve_within(allowed_root, receipt_path, must_exist=False) if receipt_path else None
    except (OSError, JudgeError) as exc:
        code = exc.code if isinstance(exc, JudgeError) else "file_not_found"
        return {"error_code": code, "message": str(exc)}

    stage = _prepare_work_dir(work_dir, f"pdf_{file_sha256(curr_file)[:10]}")
    has_bench = False
    if include_benchmark and BENCHMARK_SHEET.is_file():
        shutil.copyfile(BENCHMARK_SHEET, stage / "ref_sheet_benchmark.png")
        has_bench = True

    hard_facts = check_deterministic_facts(
        pdf_path=curr_file,
        inspected_pages=inspected_pages,
        receipt_path=rcp_file if rcp_file and rcp_file.is_file() else None,
    )

    with ExitStack() as documents:
        doc = documents.enter_context(pdfium.PdfDocument(str(curr_file)))
        prev_doc = documents.enter_context(pdfium.PdfDocument(str(prev_file))) if prev_file else None
        total_pages = len(doc)
        target_pages = pages if pages is not None else list(range(1, total_pages + 1))
        if not target_pages:
            return {"error_code": "invalid_page", "message": "검사할 PDF 페이지가 없습니다."}
        for p in target_pages:
            if not 1 <= p <= total_pages:
                return {"error_code": "invalid_page", "message": f"유효하지 않은 페이지 번호: {p} (1..{total_pages})"}

        curr_overviews: dict[int, Image.Image] = {}
        page_reports: list[dict[str, Any]] = []
        usages: list[dict[str, int]] = []
        review_queue: list[dict[str, Any]] = []

        prev_overviews: dict[int, Image.Image] = {}
        if prev_doc is not None:
            for pp in range(1, len(prev_doc) + 1):
                p_img, _ = render_pdf_region(prev_doc, pp, dpi=96, max_px=900)
                prev_overviews[pp] = p_img

        for p in target_pages:
            ov_img, render_meta = render_pdf_region(doc, p, (0.0, 0.0, 1.0, 1.0), dpi=144, max_px=1440)
            curr_overviews[p] = ov_img
            metrics = analyze_sheet_image(ov_img)

            ov_name = f"p{p:02d}_overview.png"
            sc_name = f"p{p:02d}_scale_300dpi.png"
            dt_name = f"p{p:02d}_detail_300dpi.png"
            ov_img.save(stage / ov_name)

            sc_img, _ = render_pdf_region(doc, p, SCALE_BOX, dpi=300, max_px=960)
            sc_img.save(stage / sc_name)

            dt_box = tuple(metrics["dense_detail_box"])
            dt_img, _ = render_pdf_region(doc, p, dt_box, dpi=300, max_px=1024)
            dt_img.save(stage / dt_name)

            imgs = (["ref_sheet_benchmark.png"] if has_bench else []) + [ov_name, sc_name, dt_name]
            offset = 2 if has_bench else 1
            q_map = sheet_page_questions(
                has_benchmark=has_bench,
                sheet_idx=offset,
                scale_idx=offset + 1,
                detail_idx=offset + 2,
            )
            req = {
                "model": JEV,
                "state": {
                    "page": p,
                    "orientation": render_meta["orientation"],
                    "is_a4": render_meta["is_a4"],
                    "content_bbox_area_ratio": metrics["content_bbox_area_ratio"],
                    "dark_fill_body_ratio": metrics["dark_fill_body_ratio"],
                },
                "images": imgs,
                "questions": q_map,
            }
            res = judge(req, media_root=stage)
            if "error_code" in res:
                return res

            usages.append(res["usage"])
            ans = res["answers"]
            entry: dict[str, Any] = {
                "page": p,
                "geometry": render_meta,
                "local_metrics": metrics,
                "crops": {
                    "overview": str(stage / ov_name),
                    "scale_300dpi": str(stage / sc_name),
                    "detail_300dpi": str(stage / dt_name),
                    "detail_box_norm": list(dt_box),
                },
                "model_answers": ans,
            }

            if not render_meta["is_a4"]:
                review_queue.append({
                    "page": p,
                    "source": "local_geometry",
                    "reason": f"용지 규격 비A4 ({render_meta['page_size_mm']} mm)",
                    "crop": str(stage / ov_name),
                })
            if metrics["is_nearly_blank"]:
                review_queue.append({
                    "page": p,
                    "source": "local_pixel",
                    "reason": f"백지 또는 극저밀도 시트 의심 (ink_ratio={metrics['ink_ratio']})",
                    "crop": str(stage / ov_name),
                })
            elif metrics["content_bbox_area_ratio"] < 0.45:
                review_queue.append({
                    "page": p,
                    "source": "local_pixel",
                    "reason": f"도면 바운딩 박스 면적 점유율 낮음 ({metrics['content_bbox_area_ratio']:.1%})",
                    "crop": str(stage / ov_name),
                })

            chrome = ans["chrome_layout"]
            if chrome["choice"] not in ("clean_sheet", "unknown"):
                review_queue.append({
                    "page": p,
                    "source": "jev_omni",
                    "question": "chrome_layout",
                    "choice": chrome["choice"],
                    "probability": chrome["probabilities"][chrome["choice"]],
                    "crop": str(stage / ov_name),
                })
            mult = ans["drawing_multiplicity"]
            if mult["choice"] == "multiple_split_drawings":
                review_queue.append({
                    "page": p,
                    "source": "jev_omni",
                    "question": "drawing_multiplicity",
                    "choice": mult["choice"],
                    "probability": mult["probabilities"][mult["choice"]],
                    "crop": str(stage / ov_name),
                })
            sc_ans = ans["scale_notation"]
            if sc_ans["choice"] in ("overlapping_or_cut", "missing"):
                review_queue.append({
                    "page": p,
                    "source": "jev_omni",
                    "question": "scale_notation",
                    "choice": sc_ans["choice"],
                    "probability": sc_ans["probabilities"][sc_ans["choice"]],
                    "crop": str(stage / sc_name),
                })
            ann_ans = ans["annotation_collision"]
            if ann_ans["choice"] in ("colliding_or_obscured", "too_small_or_blurred"):
                review_queue.append({
                    "page": p,
                    "source": "jev_omni",
                    "question": "annotation_collision",
                    "choice": ann_ans["choice"],
                    "probability": ann_ans["probabilities"][ann_ans["choice"]],
                    "crop": str(stage / dt_name),
                })

            page_reports.append(entry)

        if len(page_reports) >= 2:
            styles = {
                r["page"]: r["model_answers"]["visual_representation"]["choice"]
                for r in page_reports
                if "model_answers" in r
            }
            has_2d = [pg for pg, st in styles.items() if st == "line_2d"]
            has_3d = [pg for pg, st in styles.items() if st == "shaded_3d"]
            if has_2d and has_3d:
                hard_facts["representation_mix_notice"] = {
                    "line_2d_pages": has_2d,
                    "shaded_3d_pages": has_3d,
                    "note": "2D 도면 시트와 3D 음영/AGENT_Section 시트가 함께 포함되어 있습니다. 의도된 교차 구성인지 표현 혼용인지 확인하세요.",
                }

        version_comparison: dict[str, Any] | None = None
        if prev_doc is not None:
            curr_match_thumbs: dict[int, Image.Image] = {}
            for cp_all in range(1, total_pages + 1):
                if cp_all in curr_overviews:
                    curr_match_thumbs[cp_all] = curr_overviews[cp_all]
                else:
                    c_thumb, _ = render_pdf_region(doc, cp_all, dpi=96, max_px=900)
                    curr_match_thumbs[cp_all] = c_thumb
            matches = match_pages_across_versions(prev_overviews, curr_match_thumbs)
            page_diffs: list[dict[str, Any]] = []
            for p_entry in page_reports:
                cp = p_entry["page"]
                match_info = matches[cp]
                pp = match_info["matched_previous_page"]
                if pp is None or match_info["coarse_l1_distance"] is None:
                    page_diffs.append({"current_page": cp, "matched_previous_page": None})
                    continue
                prev_full, _ = render_pdf_region(prev_doc, pp, dpi=144, max_px=1440)
                prev_metrics = analyze_sheet_image(prev_full)
                dark_delta = round(
                    p_entry["local_metrics"]["dark_fill_body_ratio"] - prev_metrics["dark_fill_body_ratio"],
                    4,
                )
                diff_boxes = extract_diff_boxes(prev_full, curr_overviews[cp], max_boxes=3)
                pair_imgs: list[str] = []
                region_tags: list[tuple[str, int, int]] = []
                region_records: list[dict[str, Any]] = []

                for r_idx, box_info in enumerate(diff_boxes, start=1):
                    b_tuple = tuple(box_info["normalized_box"])
                    prev_crop, _ = render_pdf_region(prev_doc, pp, b_tuple, dpi=300, max_px=1024)
                    curr_crop, _ = render_pdf_region(doc, cp, b_tuple, dpi=300, max_px=1024)
                    p_crop_name = f"diff_p{cp:02d}_from_prev{pp:02d}_r{r_idx}_prev.png"
                    c_crop_name = f"diff_p{cp:02d}_from_prev{pp:02d}_r{r_idx}_curr.png"
                    prev_crop.save(stage / p_crop_name)
                    curr_crop.save(stage / c_crop_name)
                    pair_imgs.extend([p_crop_name, c_crop_name])
                    tag = f"r{r_idx}"
                    region_tags.append((tag, len(pair_imgs) - 1, len(pair_imgs)))
                    region_records.append({
                        "region_id": tag,
                        **box_info,
                        "prev_crop": str(stage / p_crop_name),
                        "curr_crop": str(stage / c_crop_name),
                    })

                diff_item: dict[str, Any] = {
                    "current_page": cp,
                    **match_info,
                    "previous_dark_fill_body_ratio": prev_metrics["dark_fill_body_ratio"],
                    "current_dark_fill_body_ratio": p_entry["local_metrics"]["dark_fill_body_ratio"],
                    "dark_fill_delta": dark_delta,
                    "changed_regions": region_records,
                }
                if abs(dark_delta) >= 0.05:
                    review_queue.append({
                        "page": cp,
                        "source": "local_version_diff",
                        "reason": (
                            f"이전 판({pp}쪽) 대비 본문 암부 비율 급변 "
                            f"({prev_metrics['dark_fill_body_ratio']:.2%} → {p_entry['local_metrics']['dark_fill_body_ratio']:.2%})"
                        ),
                        "crop": region_records[0]["curr_crop"] if region_records else p_entry["crops"]["overview"],
                    })

                if region_tags:
                    diff_req = {
                        "model": JEV,
                        "state": {
                            "current_page": cp,
                            "matched_previous_page": pp,
                            "dark_fill_delta": dark_delta,
                        },
                        "images": pair_imgs,
                        "questions": diff_pair_questions(region_tags),
                    }
                    diff_res = judge(diff_req, media_root=stage)
                    if "error_code" in diff_res:
                        return diff_res
                    usages.append(diff_res["usage"])
                    diff_item["model_answers"] = diff_res["answers"]
                    for rec in region_records:
                        ans_r = diff_res["answers"][f"{rec['region_id']}_change_kind"]
                        rec["model_judgment"] = ans_r
                        if ans_r["choice"] in ("structure_or_lines_lost", "dark_fill_obscured", "duplicate_shifted_overlay"):
                            review_queue.append({
                                "page": cp,
                                "source": "jev_omni_diff",
                                "region_id": rec["region_id"],
                                "normalized_box": rec["normalized_box"],
                                "choice": ans_r["choice"],
                                "probability": ans_r["probabilities"][ans_r["choice"]],
                                "prev_crop": rec["prev_crop"],
                                "curr_crop": rec["curr_crop"],
                            })

                page_diffs.append(diff_item)
            version_comparison = {
                "previous_pdf": prev_file.name if prev_file else None,
                "previous_sha256": file_sha256(prev_file) if prev_file else None,
                "previous_page_count": len(prev_doc),
                "page_diffs": page_diffs,
            }

        receipt_data = {
            "pdf_name": curr_file.name,
            "pdf_sha256": hard_facts["pdf"]["sha256"],
            "page_count": total_pages,
            **pdf_coverage(total_pages, page_reports),
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        }
        if write_receipt and rcp_file is not None:
            rcp_file.parent.mkdir(parents=True, exist_ok=True)
            if allowed_root is not None:
                _check_no_links(allowed_root.resolve(strict=True), rcp_file)
            rcp_file.write_text(json.dumps(receipt_data, ensure_ascii=False, indent=2), encoding="utf-8")

        out: dict[str, Any] = {
            "work_dir": str(stage),
            "deterministic_facts": hard_facts,
            "pages": page_reports,
            "review_queue": review_queue,
            "receipt": receipt_data,
            "usage": _sum_usage(usages),
        }
        if version_comparison is not None:
            out["version_comparison"] = version_comparison
        return out


def audit_feedback(
    feedback_path: str | Path,
    *,
    allowed_root: Path | None = None,
    base_path: str | Path | None = None,
    after_path: str | Path | None = None,
    feedback_page: int = 1,
    base_page: int = 1,
    after_page: int = 1,
    custom_boxes: list[list[float]] | None = None,
    work_dir: Path | None = None,
) -> dict[str, Any]:
    """Extract markup regions from a Feedback image/PDF, triage legibility, and optionally compare After resolution."""
    try:
        fb_file = _resolve_within(allowed_root, feedback_path)
        base_file = _resolve_within(allowed_root, base_path) if base_path else None
        after_file = _resolve_within(allowed_root, after_path) if after_path else None
        fb_img = _load_image_or_pdf_page(fb_file, page=feedback_page, dpi=220)
        base_img = _load_image_or_pdf_page(base_file, page=base_page, dpi=220) if base_file else None
        after_img = _load_image_or_pdf_page(after_file, page=after_page, dpi=220) if after_file else None
    except (OSError, JudgeError) as exc:
        code = exc.code if isinstance(exc, JudgeError) else "file_not_found"
        return {"error_code": code, "message": str(exc)}

    stage = _prepare_work_dir(work_dir, f"feedback_{file_sha256(fb_file)[:10]}")
    fb_full_name = "feedback_overview.png"
    fb_img.save(stage / fb_full_name)

    if custom_boxes is not None:
        rois = [
            {"normalized_box": [round(float(v), 4) for v in b], "markup_density": 1.0, "dominant_color": "custom"}
            for b in custom_boxes[:6]
        ]
    else:
        rois = extract_markup_boxes(fb_img, base_img, max_boxes=6)
        if not rois:
            rois = [{"normalized_box": [0.0, 0.0, 1.0, 1.0], "markup_density": 0.0, "dominant_color": "full_fallback"}]

    usages: list[dict[str, int]] = []
    triage_imgs = [fb_full_name]
    roi_slots: list[tuple[str, int]] = []
    roi_records: list[dict[str, Any]] = []

    for idx, roi in enumerate(rois, start=1):
        rid = f"m{idx}"
        crop_name = f"{rid}_markup.png"
        crop_normalized(fb_img, roi["normalized_box"]).save(stage / crop_name)
        triage_imgs.append(crop_name)
        roi_slots.append((rid, len(triage_imgs)))
        roi_records.append({
            "roi_id": rid,
            **roi,
            "markup_crop": str(stage / crop_name),
        })

    triage_req = {
        "model": JEV,
        "state": {
            "task": "피드백 마크업 기호 분류 및 판독 가능성 점검",
            "roi_count": len(roi_records),
        },
        "images": triage_imgs,
        "questions": feedback_triage_questions(roi_slots),
    }
    triage_res = judge(triage_req, media_root=stage)
    if "error_code" in triage_res:
        return triage_res

    usages.append(triage_res["usage"])
    t_ans = triage_res["answers"]
    review_queue: list[dict[str, Any]] = []
    for rec in roi_records:
        rid = rec["roi_id"]
        mk = t_ans[f"{rid}_mark_kind"]
        cl = t_ans[f"{rid}_clarity"]
        rec["mark_kind"] = mk
        rec["clarity"] = cl
        if cl["choice"] == "ambiguous_handwriting_or_target":
            review_queue.append({
                "roi_id": rid,
                "reason": "손글씨 또는 지시 대상 모호함 — 크롭 직접 확인 후 2회 판독 불가 시 추측 없이 재요청",
                "probability": cl["probabilities"][cl["choice"]],
                "crop": rec["markup_crop"],
            })

    if after_img is not None:
        for rec in roi_records:
            rid = rec["roi_id"]
            box = rec["normalized_box"]
            after_name = f"{rid}_after.png"
            crop_normalized(after_img, box).save(stage / after_name)
            rec["after_crop"] = str(stage / after_name)
            imgs = []
            base_idx = None
            if base_img is not None:
                base_name = f"{rid}_base.png"
                crop_normalized(base_img, box).save(stage / base_name)
                rec["base_crop"] = str(stage / base_name)
                imgs.append(base_name)
                base_idx = 1
            imgs.append(f"{rid}_markup.png")
            markup_idx = len(imgs)
            imgs.append(after_name)
            after_idx = len(imgs)

            res_req = {
                "model": JEV,
                "state": {"roi_id": rid, "normalized_box": box},
                "images": imgs,
                "questions": feedback_resolution_questions(
                    roi_id=rid,
                    markup_idx=markup_idx,
                    after_idx=after_idx,
                    base_idx=base_idx,
                ),
            }
            res_reply = judge(res_req, media_root=stage)
            if "error_code" in res_reply:
                return res_reply
            usages.append(res_reply["usage"])
            ans_r = res_reply["answers"][f"{rid}_resolution"]
            rec["resolution"] = ans_r
            mk_choice = rec.get("mark_kind", {}).get("choice")
            if mk_choice in ("delete_cross_out", "modify_instruction") and ans_r["choice"] in (
                "target_unchanged",
                "annotation_overlap_issue",
            ):
                review_queue.append({
                    "roi_id": rid,
                    "reason": f"피드백({mk_choice}) 미반영 또는 주석 겹침 의심: {ans_r['choice']}",
                    "probability": ans_r["probabilities"][ans_r["choice"]],
                    "markup_crop": rec["markup_crop"],
                    "after_crop": rec["after_crop"],
                })

    return {
        "work_dir": str(stage),
        "markup_regions": roi_records,
        "review_queue": review_queue,
        "usage": _sum_usage(usages),
    }


def inspect_view(
    image_path: str | Path,
    *,
    allowed_root: Path | None = None,
    mode: Literal["badge_pinpoint", "plan_zones"] = "plan_zones",
    page: int = 1,
    labels_legend: list[dict[str, Any]] | None = None,
    phenomenon: str = "부재의 이중 겹침 얼룩(Z-fighting), 어긋난 돌출, 또는 개구부 가림",
    include_benchmark: bool = False,
    work_dir: Path | None = None,
) -> dict[str, Any]:
    """Pinpoint defective Rhino objects via numbered badges (labels=true) or critique localized floor-plan zones."""
    try:
        src_file = _resolve_within(allowed_root, image_path)
        img = _load_image_or_pdf_page(src_file, page=page, dpi=220)
    except (OSError, JudgeError) as exc:
        code = exc.code if isinstance(exc, JudgeError) else "file_not_found"
        return {"error_code": code, "message": str(exc)}

    stage = _prepare_work_dir(work_dir, f"view_{mode}_{file_sha256(src_file)[:10]}")

    if mode == "badge_pinpoint":
        if not labels_legend:
            return {"error_code": "missing_legend", "message": "badge_pinpoint 모드에는 labels_legend 목록이 필요합니다."}
        view_name = "labeled_viewport.png"
        img.save(stage / view_name)
        badge_map: dict[str, dict[str, Any]] = {}
        badge_options: dict[str, str] = {}
        for item in labels_legend[:40]:
            num = str(item.get("label") or item.get("number") or item.get("badge") or "").strip()
            if not num:
                continue
            key = f"badge_{num}"
            badge_map[key] = item
            badge_options[key] = f"노란색 원형 번호 배지 {num}"
        if not badge_options:
            return {"error_code": "invalid_legend", "message": "유효한 배지 번호(label)를 찾지 못했습니다."}

        req = {
            "model": JEV,
            "state": {
                "phenomenon": phenomenon,
                "badge_count": len(badge_options),
            },
            "images": [view_name],
            "questions": badge_pinpoint_questions(badge_options, phenomenon=phenomenon, image_idx=1),
        }
        res = judge(req, media_root=stage)
        if "error_code" in res:
            return res

        defect_prob = res["answers"]["defect_present"]["noul"]
        target_ans = res["answers"]["target_badge"]
        ranked = sorted(
            (
                {
                    "option": opt,
                    "probability": prob,
                    "object": badge_map.get(opt),
                }
                for opt, prob in target_ans["probabilities"].items()
            ),
            key=lambda x: x["probability"],
            reverse=True,
        )
        selected_key = target_ans["choice"]
        return {
            "work_dir": str(stage),
            "phenomenon": phenomenon,
            "defect_present_probability": defect_prob,
            "selected_option": selected_key,
            "selected_probability": target_ans["probabilities"][selected_key],
            "matched_rhino_object": badge_map.get(selected_key),
            "badge_legibility": res["answers"]["badge_legibility"],
            "ranked_candidates": ranked[:6],
            "usage": _sum_usage([res["usage"]]),
        }

    sheet_metrics = analyze_sheet_image(img)
    cb = sheet_metrics["content_bbox_norm"]
    active_img = crop_normalized(img, cb, min_px=600) if sheet_metrics["content_bbox_area_ratio"] > 0.05 else img

    has_bench = False
    imgs: list[str] = []
    if include_benchmark and BENCHMARK_DENSITY.is_file():
        shutil.copyfile(BENCHMARK_DENSITY, stage / "ref_density_benchmark.png")
        imgs.append("ref_density_benchmark.png")
        has_bench = True

    ov_name = "plan_active_overview.png"
    active_img.save(stage / ov_name)
    imgs.append(ov_name)

    zone_slots: list[tuple[str, int]] = []
    zone_records: list[dict[str, Any]] = []
    for zid, zbox in PLAN_ZONES:
        z_crop = crop_normalized(active_img, zbox, min_px=480)
        z_metrics = analyze_sheet_image(z_crop)
        z_name = f"zone_{zid}.png"
        z_crop.save(stage / z_name)
        imgs.append(z_name)
        zone_slots.append((zid, len(imgs)))
        zone_records.append({
            "zone_id": zid,
            "zone_box_within_active": list(zbox),
            "ink_ratio": z_metrics["ink_ratio"],
            "crop": str(stage / z_name),
        })

    req = {
        "model": JEV,
        "state": {
            "active_content_bbox": cb,
            "zones": [z["zone_id"] for z in zone_records],
        },
        "images": imgs,
        "questions": plan_zone_questions(zone_slots, has_benchmark=has_bench),
    }
    res = judge(req, media_root=stage)
    if "error_code" in res:
        return res

    ans = res["answers"]
    review_queue: list[dict[str, Any]] = []
    for zrec in zone_records:
        zid = zrec["zone_id"]
        org = ans[f"{zid}_organization"]
        opn = ans[f"{zid}_threshold_and_doors"]
        zrec["organization"] = org
        zrec["threshold_and_doors"] = opn
        if org["choice"] in ("large_unpartitioned_void", "furniture_stamps_without_tectonics"):
            review_queue.append({
                "zone_id": zid,
                "question": "organization",
                "choice": org["choice"],
                "probability": org["probabilities"][org["choice"]],
                "crop": zrec["crop"],
            })
        if opn["choice"] in ("closed_boxes_missing_doors", "swing_collision"):
            review_queue.append({
                "zone_id": zid,
                "question": "threshold_and_doors",
                "choice": opn["choice"],
                "probability": opn["probabilities"][opn["choice"]],
                "crop": zrec["crop"],
            })

    return {
        "work_dir": str(stage),
        "benchmark_included": has_bench,
        "sheet_metrics": sheet_metrics,
        "zones": zone_records,
        "review_queue": review_queue,
        "usage": _sum_usage([res["usage"]]),
    }


def audit_claims(
    spec: dict[str, Any],
    *,
    allowed_root: Path | None = None,
) -> dict[str, Any]:
    """Run deterministic hygiene checks (DB/PDF/intersect/layers/plotbox) + Decider-4B semantic scope & claim audit."""
    try:
        pdf_file = _resolve_within(allowed_root, spec["pdf_path"]) if spec.get("pdf_path") else None
        rcp_cand = _resolve_within(allowed_root, spec["receipt_path"], must_exist=False) if spec.get("receipt_path") else None
        rcp_file = rcp_cand if rcp_cand and rcp_cand.is_file() else None
        db_file = _resolve_within(allowed_root, spec["scene_db_path"]) if spec.get("scene_db_path") else None
        proj_root = _resolve_within(allowed_root, spec["project_root"]) if spec.get("project_root") else allowed_root
    except (OSError, JudgeError) as exc:
        code = exc.code if isinstance(exc, JudgeError) else "file_not_found"
        return {"error_code": code, "message": str(exc)}

    if db_file is not None and spec.get("plan_id"):
        try:
            plan_record = read_plan_record_readonly(
                db_file,
                plan_id=str(spec["plan_id"]),
                version_no=spec.get("version_no"),
                project_root=proj_root,
            )
        except Exception as exc:
            return {"error_code": "db_read_error", "message": f"읽기 전용 DB 조회 실패: {exc}"}
        observation = PlanObservation.from_lookup(plan_record, spec.get("version_no"))
    else:
        observation = PlanObservation(spec.get("plan_record"))

    plan_record = observation.record
    local_facts = check_deterministic_facts(
        pdf_path=pdf_file,
        inspected_pages=spec.get("inspected_pages"),
        receipt_path=rcp_file,
        intersect_summary=spec.get("intersect_summary"),
        layer_names=spec.get("layer_names"),
        plotbox_check=spec.get("plotbox_check"),
        plan_record=plan_record,
    )
    missing_issue = observation.missing_version_issue()
    if missing_issue:
        local_facts["issues"].append(missing_issue)

    candidate_items: dict[str, Any] = spec.get("candidate_items") or {}
    instructions_context = spec.get("instructions_context") or ""
    agent_report = spec.get("agent_report") or ""

    q_map = scope_and_claim_questions(
        item_keys=list(candidate_items.keys()),
        has_report=bool(agent_report),
        has_plan=observation.has_plan_questions,
    )
    review_queue: list[dict[str, Any]] = [
        {"source": "local_fact", **issue} for issue in local_facts.get("issues", [])
    ]
    if not q_map:
        return {
            "mode": "local_only",
            "deterministic_facts": local_facts,
            "plan_record": plan_record,
            "review_queue": review_queue,
        }

    state_payload: dict[str, Any] = {
        "instructions_context": instructions_context,
        "candidate_items": candidate_items,
        "agent_report": agent_report,
        "local_facts": local_facts,
    }
    if plan_record and observation.missing_version_no is None:
        state_payload["plan_record"] = {
            "title": plan_record.get("title", ""),
            "goal": plan_record.get("goal", ""),
            "takeaways": plan_record.get("takeaways", ""),
            "design_rationale": plan_record.get("design_rationale", ""),
            "status": plan_record.get("status", ""),
        }

    req = {"model": DECIDER, "state": state_payload, "questions": q_map}
    res = judge(req)
    if "error_code" in res:
        return res

    ans = res["answers"]
    if "claims_full_visual_inspection" in ans:
        claimed_all = ans["claims_full_visual_inspection"]["noul"]
        uninspected = (local_facts.get("pdf") or {}).get("uninspected_pages") or []
        if claimed_all >= 0.5 and uninspected:
            review_queue.append({
                "source": "decider_vs_local_fact",
                "code": "unverified_pages_claimed_complete",
                "claim_probability": claimed_all,
                "uninspected_pages": uninspected,
                "detail": f"보고서는 전체 검수를 주장(P={claimed_all:.2%})했으나 미검수 페이지 {uninspected}가 존재합니다.",
            })
    if "claims_zero_intersections" in ans:
        claimed_zero = ans["claims_zero_intersections"]["noul"]
        unassessed = int((local_facts.get("intersect") or {}).get("unassessed_pairs") or 0)
        if claimed_zero >= 0.5 and unassessed > 0:
            review_queue.append({
                "source": "decider_vs_local_fact",
                "code": "unassessed_intersections_claimed_zero",
                "claim_probability": claimed_zero,
                "unassessed_pairs": unassessed,
                "detail": f"보고서는 간섭 통과를 주장(P={claimed_zero:.2%})했으나 미판정 쌍 {unassessed}건이 남아 있습니다.",
            })
    if "takeaways_quality" in ans and ans["takeaways_quality"]["choice"] != "architectural_outcome":
        tq = ans["takeaways_quality"]
        review_queue.append({
            "source": "decider_plan_audit",
            "code": "takeaways_not_architectural_outcome",
            "choice": tq["choice"],
            "probability": tq["probabilities"][tq["choice"]],
        })

    return {
        "mode": "live",
        "deterministic_facts": local_facts,
        "plan_record": plan_record,
        "model_answers": ans,
        "review_queue": review_queue,
        "usage": _sum_usage([res["usage"]]),
    }
