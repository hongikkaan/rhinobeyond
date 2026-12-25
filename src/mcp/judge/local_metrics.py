"""Deterministic local metrics, PDF/image cropping, diff ROI detection, markup clustering, and read-only DB checks."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any

from PIL import Image
import pypdfium2 as pdfium

A4_MM = (210.0, 297.0)
LAYER_ALLOWED_RE = re.compile(r"^(?:M::[^:]+::.+|ASSETS::ASSETS|D::.+|Defpoints|Default)$", re.IGNORECASE)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pixels(image: Image.Image) -> list[Any]:
    getter = getattr(image, "get_flattened_data", None)
    return list(getter()) if callable(getter) else list(image.getdata())


def flatten_rgb(image: Image.Image) -> Image.Image:
    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        return Image.alpha_composite(white, rgba).convert("RGB")
    return image.convert("RGB") if image.mode != "RGB" else image


def render_pdf_region(
    doc: pdfium.PdfDocument,
    page_no: int,
    box: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    *,
    dpi: int = 150,
    max_px: int = 1800,
) -> tuple[Image.Image, dict[str, Any]]:
    page = doc[page_no - 1]
    try:
        pt_w, pt_h = page.get_size()
        x0, y0, x1, y1 = box
        clip_w_pt = max(1e-3, (x1 - x0) * pt_w)
        clip_h_pt = max(1e-3, (y1 - y0) * pt_h)
        eff_dpi = max(36.0, min(float(dpi), (max_px * 72.0) / max(clip_w_pt, clip_h_pt)))
        margins = (x0 * pt_w, (1.0 - y1) * pt_h, (1.0 - x1) * pt_w, y0 * pt_h)
        bitmap = page.render(scale=eff_dpi / 72.0, crop=margins)
        try:
            img = flatten_rgb(bitmap.to_pil())
        finally:
            close_bm = getattr(bitmap, "close", None)
            if callable(close_bm):
                close_bm()
        if max(img.size) > max_px:
            ratio = max_px / float(max(img.size))
            img = img.resize(
                (max(1, round(img.width * ratio)), max(1, round(img.height * ratio))),
                Image.Resampling.LANCZOS,
            )
        mm_w = round(pt_w * 25.4 / 72.0, 1)
        mm_h = round(pt_h * 25.4 / 72.0, 1)
        short_mm, long_mm = sorted((mm_w, mm_h))
        is_a4 = abs(short_mm - A4_MM[0]) <= 2.5 and abs(long_mm - A4_MM[1]) <= 2.5
        return img, {
            "page": page_no,
            "page_size_mm": [mm_w, mm_h],
            "orientation": "landscape" if mm_w > mm_h else "portrait",
            "is_a4": is_a4,
            "effective_dpi": round(eff_dpi, 1),
            "pixel_size": [img.width, img.height],
            "normalized_box": [round(v, 4) for v in box],
        }
    finally:
        close_pg = getattr(page, "close", None)
        if callable(close_pg):
            close_pg()


def analyze_sheet_image(image: Image.Image) -> dict[str, Any]:
    """Compute exact pixel occupancy, dark-fill ratio, top/bottom band density, and dense detail box."""
    gray = flatten_rgb(image).convert("L")
    w, h = gray.size
    if w < 8 or h < 8:
        return {
            "ink_ratio": 0.0,
            "dark_fill_body_ratio": 0.0,
            "content_bbox_norm": [0.0, 0.0, 1.0, 1.0],
            "content_bbox_area_ratio": 0.0,
            "top_band_ink_ratio": 0.0,
            "bottom_band_ink_ratio": 0.0,
            "dense_detail_box": [0.25, 0.25, 0.75, 0.75],
            "is_nearly_blank": True,
        }
    scale = min(1.0, 480.0 / max(w, h))
    sw, sh = max(16, round(w * scale)), max(16, round(h * scale))
    small = gray.resize((sw, sh), Image.Resampling.BILINEAR)
    px = _pixels(small)
    total = sw * sh

    ink_count = 0
    min_x, min_y, max_x, max_y = sw, sh, -1, -1
    top_end = max(1, round(sh * 0.09))
    bot_start = min(sh - 1, round(sh * 0.88))
    top_ink = 0
    bot_ink = 0
    body_dark = 0
    body_total = 0

    gx, gy = 16, 16
    grid_ink = [[0] * gx for _ in range(gy)]
    grid_transitions = [[0] * gx for _ in range(gy)]

    for y in range(sh):
        row_off = y * sw
        cy = min(gy - 1, (y * gy) // sh)
        in_body = top_end <= y < bot_start
        prev_val = px[row_off]
        for x in range(sw):
            v = px[row_off + x]
            is_ink = v < 238
            if is_ink:
                ink_count += 1
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
                cx = min(gx - 1, (x * gx) // sw)
                grid_ink[cy][cx] += 1
                if y < top_end:
                    top_ink += 1
                elif y >= bot_start:
                    bot_ink += 1
            if in_body:
                body_total += 1
                if v < 160:
                    body_dark += 1
            if abs(v - prev_val) > 32:
                cx = min(gx - 1, (x * gx) // sw)
                grid_transitions[cy][cx] += 1
            prev_val = v

    if max_x < min_x:
        bbox_norm = [0.0, 0.0, 0.0, 0.0]
        bbox_area = 0.0
    else:
        bbox_norm = [
            round(min_x / sw, 4),
            round(min_y / sh, 4),
            round((max_x + 1) / sw, 4),
            round((max_y + 1) / sh, 4),
        ]
        bbox_area = round(((max_x - min_x + 1) / sw) * ((max_y - min_y + 1) / sh), 4)

    win = 5
    best_score = -1
    best_rc = (5, 5)
    for r in range(1, gy - win):
        for c in range(1, gx - win + 1):
            if r >= gy - win - 1 and c >= gx - win - 1:
                continue
            sc = sum(
                grid_transitions[rr][cc]
                for rr in range(r, r + win)
                for cc in range(c, c + win)
            )
            if sc > best_score:
                best_score = sc
                best_rc = (r, c)
    br, bc = best_rc
    detail_box = [
        round(bc / gx, 4),
        round(br / gy, 4),
        round(min(1.0, (bc + win) / gx), 4),
        round(min(1.0, (br + win) / gy), 4),
    ]

    ink_ratio = round(ink_count / total, 4)
    dark_ratio = round(body_dark / max(1, body_total), 4)
    return {
        "ink_ratio": ink_ratio,
        "dark_fill_body_ratio": dark_ratio,
        "content_bbox_norm": bbox_norm,
        "content_bbox_area_ratio": bbox_area,
        "top_band_ink_ratio": round(top_ink / max(1, top_end * sw), 4),
        "bottom_band_ink_ratio": round(bot_ink / max(1, (sh - bot_start) * sw), 4),
        "dense_detail_box": detail_box,
        "is_nearly_blank": ink_ratio < 0.003,
    }


def page_signature(image: Image.Image, side: int = 64, blocks: int = 8) -> tuple[str, list[tuple[float, float]]]:
    """Compute 8x8 spatial block signature of (ink_density, edge_density) resilient to localized regressions."""
    orient = "L" if image.width >= image.height else "P"
    small = flatten_rgb(image).convert("L").resize((side, side), Image.Resampling.BILINEAR)
    px = _pixels(small)
    cell = side // blocks
    sig: list[tuple[float, float]] = []
    for br in range(blocks):
        for bc in range(blocks):
            ink_sum = 0.0
            edge_sum = 0.0
            cnt = 0
            for y in range(br * cell, (br + 1) * cell):
                off = y * side
                for x in range(bc * cell, (bc + 1) * cell):
                    v = px[off + x]
                    ink_sum += (255.0 - v) / 255.0
                    gx = abs(v - px[off + min(side - 1, x + 1)])
                    gy = abs(v - px[min(side - 1, y + 1) * side + x])
                    edge_sum += min(1.0, (gx + gy) / 160.0)
                    cnt += 1
            sig.append((ink_sum / max(1, cnt), edge_sum / max(1, cnt)))
    return orient, sig


def _signature_distance(sig_a: list[tuple[float, float]], sig_b: list[tuple[float, float]]) -> float:
    block_dists = sorted(
        0.35 * abs(ia - ib) + 0.65 * abs(ea - eb)
        for (ia, ea), (ib, eb) in zip(sig_a, sig_b)
    )
    keep = max(1, int(len(block_dists) * 0.62))
    trimmed = sum(block_dists[:keep]) / keep
    full = sum(block_dists) / max(1, len(block_dists))
    return 0.78 * trimmed + 0.22 * full


def match_pages_across_versions(
    prev_images: dict[int, Image.Image],
    curr_images: dict[int, Image.Image],
) -> dict[int, dict[str, Any]]:
    """Order-preserving (monotonic DP) sheet alignment resilient to sheet insertion/deletion and localized regressions."""
    prev_pages = sorted(prev_images)
    curr_pages = sorted(curr_images)
    if not prev_pages or not curr_pages:
        return {
            cp: {"matched_previous_page": None, "page_index_shifted": False, "coarse_l1_distance": None}
            for cp in curr_pages
        }
    prev_sigs = {p: page_signature(prev_images[p]) for p in prev_pages}
    curr_sigs = {p: page_signature(curr_images[p]) for p in curr_pages}

    n, m = len(curr_pages), len(prev_pages)
    skip_prev = 0.018
    skip_curr = 0.14
    inf = 1e9
    dp = [[inf] * (m + 1) for _ in range(n + 1)]
    back: list[list[tuple[int, int, int | None] | None]] = [[None] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for j in range(1, m + 1):
        dp[0][j] = j * skip_prev
        back[0][j] = (0, j - 1, None)
    for i in range(1, n + 1):
        dp[i][0] = i * skip_curr
        back[i][0] = (i - 1, 0, None)

    raw_dist: dict[tuple[int, int], float] = {}
    for i, cp in enumerate(curr_pages, start=1):
        c_orient, c_sig = curr_sigs[cp]
        for j, pp in enumerate(prev_pages, start=1):
            if dp[i][j - 1] + skip_prev < dp[i][j]:
                dp[i][j] = dp[i][j - 1] + skip_prev
                back[i][j] = (i, j - 1, None)
            if dp[i - 1][j] + skip_curr < dp[i][j]:
                dp[i][j] = dp[i - 1][j] + skip_curr
                back[i][j] = (i - 1, j, None)
            p_orient, p_sig = prev_sigs[pp]
            if c_orient == p_orient:
                d = _signature_distance(c_sig, p_sig)
                raw_dist[(cp, pp)] = d
                cand = dp[i - 1][j - 1] + d + (0.0 if cp == pp else 0.002)
                if cand < dp[i][j]:
                    dp[i][j] = cand
                    back[i][j] = (i - 1, j - 1, pp)

    assigned: dict[int, int | None] = {cp: None for cp in curr_pages}
    ci, cj = n, m
    while ci > 0 or cj > 0:
        step = back[ci][cj]
        if step is None:
            break
        pi, pj, matched_pp = step
        if pi == ci - 1 and matched_pp is not None:
            assigned[curr_pages[ci - 1]] = matched_pp
        ci, cj = pi, pj

    return {
        cp: {
            "matched_previous_page": assigned[cp],
            "page_index_shifted": assigned[cp] is not None and assigned[cp] != cp,
            "coarse_l1_distance": round(raw_dist[(cp, assigned[cp])], 4) if assigned[cp] is not None else None,
        }
        for cp in curr_pages
    }


def extract_diff_boxes(
    prev_img: Image.Image,
    curr_img: Image.Image,
    *,
    grid: int = 16,
    max_boxes: int = 3,
) -> list[dict[str, Any]]:
    """Find localized bounding boxes with the largest ink/dark-fill change between two sheets."""
    size = (384, 384)
    p_gray = flatten_rgb(prev_img).convert("L").resize(size, Image.Resampling.BILINEAR)
    c_gray = flatten_rgb(curr_img).convert("L").resize(size, Image.Resampling.BILINEAR)
    p_px = _pixels(p_gray)
    c_px = _pixels(c_gray)
    w, h = size

    cell_diff = [[0.0] * grid for _ in range(grid)]
    cell_lost = [[0.0] * grid for _ in range(grid)]
    cell_dark_gain = [[0.0] * grid for _ in range(grid)]
    cell_counts = [[0] * grid for _ in range(grid)]

    for y in range(h):
        gy = min(grid - 1, (y * grid) // h)
        off = y * w
        for x in range(w):
            gx = min(grid - 1, (x * grid) // w)
            pv = p_px[off + x]
            cv = c_px[off + x]
            cell_counts[gy][gx] += 1
            diff = abs(pv - cv)
            if diff > 24:
                cell_diff[gy][gx] += diff / 255.0
            if pv < 210 and cv > 240:
                cell_lost[gy][gx] += 1.0
            if cv < 150 and pv > 195:
                cell_dark_gain[gy][gx] += 1.0

    active: set[tuple[int, int]] = set()
    for r in range(grid):
        for c in range(grid):
            cnt = max(1, cell_counts[r][c])
            cell_diff[r][c] /= cnt
            cell_lost[r][c] /= cnt
            cell_dark_gain[r][c] /= cnt
            if cell_diff[r][c] >= 0.018 or cell_lost[r][c] >= 0.025 or cell_dark_gain[r][c] >= 0.025:
                active.add((r, c))

    clusters: list[list[tuple[int, int]]] = []
    visited: set[tuple[int, int]] = set()
    for cell in sorted(active):
        if cell in visited:
            continue
        queue = [cell]
        visited.add(cell)
        comp = []
        while queue:
            cr, cc = queue.pop()
            comp.append((cr, cc))
            for nr in range(max(0, cr - 1), min(grid, cr + 2)):
                for nc in range(max(0, cc - 1), min(grid, cc + 2)):
                    if (nr, nc) in active and (nr, nc) not in visited:
                        visited.add((nr, nc))
                        queue.append((nr, nc))
        clusters.append(comp)

    boxes: list[dict[str, Any]] = []
    win = 4
    for comp in clusters:
        r0 = min(r for r, _ in comp)
        r1 = max(r for r, _ in comp) + 1
        c0 = min(c for _, c in comp)
        c1 = max(c for _, c in comp) + 1
        if (r1 - r0) > grid // 2 or (c1 - c0) > grid // 2:
            candidates: list[tuple[float, int, int]] = []
            for wr in range(r0, max(r0 + 1, r1 - win + 1)):
                for wc in range(c0, max(c0 + 1, c1 - win + 1)):
                    w_cells = [
                        (rr, cc)
                        for rr in range(wr, min(grid, wr + win))
                        for cc in range(wc, min(grid, wc + win))
                    ]
                    score = sum(
                        cell_diff[rr][cc] + 0.6 * cell_lost[rr][cc] + 0.6 * cell_dark_gain[rr][cc]
                        for rr, cc in w_cells
                    )
                    candidates.append((score, wr, wc))
            candidates.sort(reverse=True)
            picked: list[tuple[int, int]] = []
            for _, wr, wc in candidates:
                if all(abs(wr - pr) >= 3 or abs(wc - pc) >= 3 for pr, pc in picked):
                    picked.append((wr, wc))
                    sub_comp = [
                        (rr, cc)
                        for rr in range(wr, min(grid, wr + win))
                        for cc in range(wc, min(grid, wc + win))
                    ]
                    sr0, sr1 = wr, min(grid, wr + win)
                    sc0, sc1 = wc, min(grid, wc + win)
                    max_lost = max(cell_lost[r][c] for r, c in sub_comp)
                    max_dark = max(cell_dark_gain[r][c] for r, c in sub_comp)
                    dominant_hint = (
                        "dark_fill_surge"
                        if max_dark >= 0.06 and max_dark >= max_lost
                        else ("ink_disappeared" if max_lost >= 0.05 else "modified_elements")
                    )
                    boxes.append({
                        "normalized_box": [
                            round(max(0.0, sc0 / grid - 0.03), 4),
                            round(max(0.0, sr0 / grid - 0.03), 4),
                            round(min(1.0, sc1 / grid + 0.03), 4),
                            round(min(1.0, sr1 / grid + 0.03), 4),
                        ],
                        "change_magnitude": round(sum(cell_diff[r][c] for r, c in sub_comp), 4),
                        "peak_lost_ink_ratio": round(max_lost, 4),
                        "peak_dark_gain_ratio": round(max_dark, 4),
                        "local_hint": dominant_hint,
                    })
                    if len(picked) >= max_boxes:
                        break
            continue

        total_diff = sum(cell_diff[r][c] for r, c in comp)
        max_lost = max(cell_lost[r][c] for r, c in comp)
        max_dark = max(cell_dark_gain[r][c] for r, c in comp)
        pad = 0.04
        x0 = max(0.0, c0 / grid - pad)
        y0 = max(0.0, r0 / grid - pad)
        x1 = min(1.0, c1 / grid + pad)
        y1 = min(1.0, r1 / grid + pad)
        if x1 - x0 < 0.18:
            mid = 0.5 * (x0 + x1)
            x0, x1 = max(0.0, mid - 0.09), min(1.0, mid + 0.09)
        if y1 - y0 < 0.18:
            mid = 0.5 * (y0 + y1)
            y0, y1 = max(0.0, mid - 0.09), min(1.0, mid + 0.09)
        dominant_hint = (
            "dark_fill_surge"
            if max_dark >= 0.06 and max_dark >= max_lost
            else ("ink_disappeared" if max_lost >= 0.05 else "modified_elements")
        )
        boxes.append({
            "normalized_box": [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)],
            "change_magnitude": round(total_diff, 4),
            "peak_lost_ink_ratio": round(max_lost, 4),
            "peak_dark_gain_ratio": round(max_dark, 4),
            "local_hint": dominant_hint,
        })

    boxes.sort(key=lambda b: b["change_magnitude"], reverse=True)
    return boxes[:max_boxes]


def extract_markup_boxes(
    feedback_img: Image.Image,
    base_img: Image.Image | None = None,
    *,
    grid: int = 20,
    max_boxes: int = 6,
) -> list[dict[str, Any]]:
    """Detect colored markup clusters (red/blue/orange/green annotations) or diff clusters vs base_img."""
    fb = flatten_rgb(feedback_img)
    sample_size = (440, 440)
    fb_s = fb.resize(sample_size, Image.Resampling.BILINEAR)
    fb_px = _pixels(fb_s)
    base_px = (
        _pixels(flatten_rgb(base_img).resize(sample_size, Image.Resampling.BILINEAR))
        if base_img is not None
        else None
    )
    w, h = sample_size
    cell_score = [[0.0] * grid for _ in range(grid)]
    cell_color = [[{"red": 0, "blue": 0, "orange": 0, "other": 0} for _ in range(grid)] for _ in range(grid)]
    cell_cnt = [[0] * grid for _ in range(grid)]

    for y in range(h):
        gy = min(grid - 1, (y * grid) // h)
        off = y * w
        for x in range(w):
            gx = min(grid - 1, (x * grid) // w)
            r, g, b = fb_px[off + x]
            cell_cnt[gy][gx] += 1
            mx, mn = max(r, g, b), min(r, g, b)
            chroma = mx - mn
            is_colored = chroma >= 42 and mx >= 75
            is_diff = False
            if base_px is not None:
                br, bg, bb = base_px[off + x]
                if max(abs(r - br), abs(g - bg), abs(b - bb)) > 48 and (is_colored or mx < 165):
                    is_diff = True
            if is_colored or is_diff:
                weight = 1.5 if is_colored else 0.7
                cell_score[gy][gx] += weight
                if is_colored:
                    if r > g + 35 and g > b + 20 and r > 170:
                        cell_color[gy][gx]["orange"] += 1
                    elif r >= max(g, b) + 30:
                        cell_color[gy][gx]["red"] += 1
                    elif b >= max(r, g) + 25:
                        cell_color[gy][gx]["blue"] += 1
                    else:
                        cell_color[gy][gx]["other"] += 1

    active: set[tuple[int, int]] = set()
    for r in range(grid):
        for c in range(grid):
            cell_score[r][c] /= max(1, cell_cnt[r][c])
            if cell_score[r][c] >= 0.015:
                active.add((r, c))

    clusters: list[list[tuple[int, int]]] = []
    visited: set[tuple[int, int]] = set()
    for cell in sorted(active):
        if cell in visited:
            continue
        queue = [cell]
        visited.add(cell)
        comp = []
        while queue:
            cr, cc = queue.pop()
            comp.append((cr, cc))
            for nr in range(max(0, cr - 1), min(grid, cr + 2)):
                for nc in range(max(0, cc - 1), min(grid, cc + 2)):
                    if (nr, nc) in active and (nr, nc) not in visited:
                        visited.add((nr, nc))
                        queue.append((nr, nc))
        clusters.append(comp)

    results: list[dict[str, Any]] = []
    for comp in clusters:
        r0 = min(r for r, _ in comp)
        r1 = max(r for r, _ in comp) + 1
        c0 = min(c for _, c in comp)
        c1 = max(c for _, c in comp) + 1
        score = sum(cell_score[r][c] for r, c in comp)
        totals = {"red": 0, "blue": 0, "orange": 0, "other": 0}
        for r, c in comp:
            for k in totals:
                totals[k] += cell_color[r][c][k]
        dom_color = max(totals, key=totals.get) if any(totals.values()) else "neutral_diff"
        pad = 0.045
        x0 = max(0.0, c0 / grid - pad)
        y0 = max(0.0, r0 / grid - pad)
        x1 = min(1.0, c1 / grid + pad)
        y1 = min(1.0, r1 / grid + pad)
        if x1 - x0 < 0.22:
            mid = 0.5 * (x0 + x1)
            x0, x1 = max(0.0, mid - 0.11), min(1.0, mid + 0.11)
        if y1 - y0 < 0.22:
            mid = 0.5 * (y0 + y1)
            y0, y1 = max(0.0, mid - 0.11), min(1.0, mid + 0.11)
        results.append({
            "normalized_box": [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)],
            "markup_density": round(score, 4),
            "dominant_color": dom_color,
        })

    results.sort(key=lambda item: item["markup_density"], reverse=True)
    return results[:max_boxes]


def crop_normalized(image: Image.Image, box: list[float] | tuple[float, float, float, float], *, min_px: int = 360) -> Image.Image:
    src = flatten_rgb(image)
    w, h = src.size
    x0, y0, x1, y1 = box
    left = max(0, min(w - 1, int(math.floor(x0 * w))))
    top = max(0, min(h - 1, int(math.floor(y0 * h))))
    right = max(left + 1, min(w, int(math.ceil(x1 * w))))
    bottom = max(top + 1, min(h, int(math.ceil(y1 * h))))
    cropped = src.crop((left, top, right, bottom))
    if max(cropped.size) < min_px:
        factor = min(4.0, min_px / float(max(1, max(cropped.size))))
        cropped = cropped.resize(
            (max(1, round(cropped.width * factor)), max(1, round(cropped.height * factor))),
            Image.Resampling.NEAREST,
        )
    return cropped


def read_plan_record_readonly(
    scene_db_path: Path,
    *,
    plan_id: str,
    version_no: int | None = None,
    project_root: Path | None = None,
) -> dict[str, Any]:
    """Read Plan & PlanVersion fields strictly in read-only mode without mutating WAL or schema."""
    uri = "file:" + scene_db_path.resolve(strict=True).as_posix() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        plan_row = conn.execute(
            "SELECT plan_id, title, version_no, artifact_dir, completed_summary "
            "FROM generation_plans WHERE plan_id = ?",
            (plan_id,),
        ).fetchone()
        if plan_row is None:
            return {"found": False, "plan_id": plan_id}
        target_ver = version_no if version_no is not None else int(plan_row["version_no"])
        ver_row = conn.execute(
            "SELECT version_no, grounding, goal, takeaways, design_rationale, "
            "input_refs_json, output_refs_json, artifact_dir, feedback, status "
            "FROM plan_versions WHERE plan_id = ? AND version_no = ?",
            (plan_id, target_ver),
        ).fetchone()
        record: dict[str, Any] = {
            "found": True,
            "plan_id": plan_row["plan_id"],
            "title": plan_row["title"],
            "active_version_no": int(plan_row["version_no"]),
            "plan_artifact_dir": plan_row["artifact_dir"],
            "completed_summary": plan_row["completed_summary"],
        }
        if ver_row is not None:
            out_refs = json.loads(ver_row["output_refs_json"] or "[]")
            in_refs = json.loads(ver_row["input_refs_json"] or "[]")
            missing_refs: list[str] = []
            dot_3dm_in_output_refs = [r for r in out_refs if isinstance(r, str) and r.lower().endswith(".3dm")]
            if project_root is not None:
                for ref in out_refs:
                    if not isinstance(ref, str):
                        continue
                    clean_ref = re.sub(r"^file:\s*", "", ref.strip(), flags=re.IGNORECASE)
                    if not clean_ref:
                        continue
                    ref_p = Path(clean_ref)
                    if ref_p.is_absolute():
                        exists = ref_p.exists()
                    else:
                        exists = (project_root / ref_p).exists() or (project_root.parent / ref_p).exists()
                    if not exists:
                        missing_refs.append(ref)
            record.update({
                "inspected_version_no": int(ver_row["version_no"]),
                "status": ver_row["status"],
                "grounding": ver_row["grounding"],
                "goal": ver_row["goal"],
                "takeaways": ver_row["takeaways"],
                "design_rationale": ver_row["design_rationale"],
                "feedback": ver_row["feedback"],
                "version_artifact_dir": ver_row["artifact_dir"],
                "input_refs_count": len(in_refs),
                "output_refs": out_refs,
                "missing_output_refs": missing_refs,
                "forbidden_3dm_in_output_refs": dot_3dm_in_output_refs,
            })
        return record
    finally:
        conn.close()


def check_deterministic_facts(
    *,
    pdf_path: Path | None = None,
    inspected_pages: list[int] | None = None,
    receipt_path: Path | None = None,
    intersect_summary: dict[str, Any] | None = None,
    layer_names: list[str] | None = None,
    plotbox_check: dict[str, float] | None = None,
    plan_record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate exact deterministic facts without delegating arithmetic or file checks to an LLM."""
    facts: dict[str, Any] = {"issues": []}

    if pdf_path is not None and pdf_path.is_file():
        sha = file_sha256(pdf_path)
        doc = pdfium.PdfDocument(str(pdf_path))
        try:
            page_count = len(doc)
        finally:
            doc.close()
        facts["pdf"] = {"name": pdf_path.name, "sha256": sha, "page_count": page_count}
        if inspected_pages is not None:
            valid_seen = sorted({p for p in inspected_pages if 1 <= p <= page_count})
            uninspected = [p for p in range(1, page_count + 1) if p not in valid_seen]
            facts["pdf"]["inspected_pages"] = valid_seen
            facts["pdf"]["uninspected_pages"] = uninspected
            if uninspected:
                facts["issues"].append({
                    "code": "partial_pdf_inspection",
                    "detail": f"총 {page_count}쪽 중 미확인 페이지 {uninspected}가 남아 있습니다.",
                })
        if receipt_path is not None and receipt_path.is_file():
            try:
                receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                prev_sha = receipt.get("pdf_sha256")
                facts["pdf"]["receipt_matches_current_sha256"] = prev_sha == sha
                if prev_sha != sha:
                    facts["issues"].append({
                        "code": "stale_verification_receipt",
                        "detail": "검수 기록 이후 PDF가 재출력되어 SHA-256 해시가 변경되었습니다.",
                    })
            except (OSError, ValueError):
                facts["pdf"]["receipt_matches_current_sha256"] = False

    if intersect_summary is not None:
        unassessed = int(intersect_summary.get("unassessed_pairs") or 0)
        intersections = int(intersect_summary.get("intersections") or 0)
        assessment = str(intersect_summary.get("assessment") or "complete")
        recheck_failed = bool(intersect_summary.get("intersection_recheck_failed"))
        facts["intersect"] = {
            "intersections": intersections,
            "unassessed_pairs": unassessed,
            "assessment": assessment,
            "recheck_failed": recheck_failed,
        }
        if unassessed > 0 or assessment != "complete" or recheck_failed:
            facts["issues"].append({
                "code": "incomplete_intersection_assessment",
                "detail": f"intersections={intersections}이나 unassessed_pairs={unassessed}, assessment={assessment} 상태입니다.",
            })

    if layer_names is not None:
        noncompliant = [name for name in layer_names if not LAYER_ALLOWED_RE.match(name.strip())]
        facts["layers"] = {"total_checked": len(layer_names), "noncompliant_layers": noncompliant}
        if noncompliant:
            facts["issues"].append({
                "code": "noncompliant_layer_names",
                "detail": f"규약(M::*, D::*, ASSETS::ASSETS) 외 레이어 감지: {noncompliant[:10]}",
            })

    if plotbox_check is not None:
        draw_w = float(plotbox_check.get("drawing_width_m", 0.0))
        draw_h = float(plotbox_check.get("drawing_height_m", 0.0))
        box_w = float(plotbox_check.get("plotbox_width_m", 0.0))
        box_h = float(plotbox_check.get("plotbox_height_m", 0.0))
        over_w = round(max(0.0, draw_w - box_w), 3) if box_w > 0 else 0.0
        over_h = round(max(0.0, draw_h - box_h), 3) if box_h > 0 else 0.0
        facts["plotbox"] = {
            "drawing_size_m": [draw_w, draw_h],
            "plotbox_size_m": [box_w, box_h],
            "overflow_m": [over_w, over_h],
        }
        if over_w > 0 or over_h > 0:
            facts["issues"].append({
                "code": "plotbox_overflow",
                "detail": f"도면 범위가 플롯박스를 초과했습니다 (가로 +{over_w}m, 세로 +{over_h}m).",
            })

    if plan_record and plan_record.get("found"):
        missing_refs = plan_record.get("missing_output_refs") or []
        bad_3dm = plan_record.get("forbidden_3dm_in_output_refs") or []
        ver_dir = str(plan_record.get("version_artifact_dir") or "")
        if missing_refs:
            facts["issues"].append({
                "code": "missing_output_ref_files",
                "detail": f"output_refs 중 실제 경로에 없는 파일: {missing_refs}",
            })
        if bad_3dm:
            facts["issues"].append({
                "code": "model_3dm_in_output_refs",
                "detail": f"output_refs에 제외 대상인 .3dm 파일이 포함됨: {bad_3dm}",
            })
        if ver_dir and re.search(r"(?:^|[/\\])v\d{2}(?:$|[/\\])", ver_dir, re.IGNORECASE):
            facts["issues"].append({
                "code": "legacy_v_prefixed_version_folder",
                "detail": f"회차 폴더는 접두사 없는 2자리 숫자(<NN>/)여야 합니다: {ver_dir}",
            })

    return facts
