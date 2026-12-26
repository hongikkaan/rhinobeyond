"""Local zero-Rhino-roundtrip crop and zoom for inspecting saved PNG/image or PDF files."""
from __future__ import annotations

import base64
import io
import json
import math
import os
from pathlib import Path
import time
from typing import Callable, Literal

from fastmcp.tools import ToolResult
from mcp.types import ImageContent, TextContent
from PIL import Image as PillowImage
from PIL import ImageDraw

from rhinobeyond.capture.capture_artifacts import capture_directory, sanitize_capture_file_name, save_png
from rhinobeyond.managed_paths import project_path, relative_path
from rhinobeyond.tool_response import error_payload

RegionPreset = Literal["full", "top_left", "top_right", "bottom_left", "bottom_right", "center"]

REGION_BOXES: dict[str, tuple[float, float, float, float]] = {
    "full": (0.0, 0.0, 1.0, 1.0),
    "top_left": (0.0, 0.0, 0.55, 0.55),
    "top_right": (0.45, 0.0, 1.0, 0.55),
    "bottom_left": (0.0, 0.45, 0.55, 1.0),
    "bottom_right": (0.45, 0.45, 1.0, 1.0),
    "center": (0.2, 0.2, 0.8, 0.8),
}

RASTER_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
ALLOWED_SUFFIXES = RASTER_SUFFIXES | {".pdf"}
MAX_SOURCE_BYTES = 32 * 1024 * 1024
MAX_PDF_BYTES = 128 * 1024 * 1024
MAX_OUTPUT_BYTES = 4 * 1024 * 1024
MAX_MULTI_REGIONS = 9
MAX_MULTI_PAGES = 16
OVERVIEW_PDF_DPI = 150
ZOOM_PDF_DPI = 300
THUMBNAIL_PDF_DPI = 120
DEFAULT_PDF_DPI = OVERVIEW_PDF_DPI
MIN_PDF_DPI = 72
MAX_PDF_DPI = 600


def _error(code: str, message: str) -> ToolResult:
    payload = error_payload(message, error_code=code)
    return ToolResult(
        content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
        structured_content=payload,
        is_error=True,
    )


def _resolve_box(
    crop_box: list[float] | None,
    region: str | None,
) -> tuple[float, float, float, float]:
    if crop_box is not None and region is not None:
        raise ValueError("Specify either crop_box or region, not both.")
    if crop_box is not None:
        if not isinstance(crop_box, list) or len(crop_box) != 4:
            raise ValueError("crop_box must be [x0, y0, x1, y1] with 4 numbers in 0.0..1.0.")
        coords = []
        for item in crop_box:
            if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item):
                raise ValueError("crop_box values must be finite numbers in 0.0..1.0.")
            val = float(item)
            if not 0.0 <= val <= 1.0:
                raise ValueError("crop_box values must be within 0.0..1.0.")
            coords.append(val)
        x0, y0, x1, y1 = coords
        if x1 <= x0 or y1 <= y0:
            raise ValueError("crop_box must satisfy x0 < x1 and y0 < y1.")
        return (x0, y0, x1, y1)
    selected = region or "full"
    if selected not in REGION_BOXES:
        raise ValueError(f"region must be one of {', '.join(REGION_BOXES)}.")
    return REGION_BOXES[selected]


def _draw_grid_overlay(image: PillowImage.Image) -> PillowImage.Image:
    base = image.convert("RGBA")
    overlay = PillowImage.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    w, h = base.size
    cols = ("A", "B", "C", "D")
    line_color = (220, 40, 40, 120)
    tag_bg = (255, 255, 255, 195)
    tag_fg = (180, 20, 20, 240)
    for i in range(1, 4):
        x = round(w * i / 4)
        y = round(h * i / 4)
        draw.line([(x, 0), (x, h)], fill=line_color, width=1)
        draw.line([(0, y), (w, y)], fill=line_color, width=1)
    for row in range(4):
        for col in range(4):
            label = f"{cols[col]}{row + 1}"
            lx = round(w * col / 4) + 4
            ly = round(h * row / 4) + 4
            draw.rectangle([lx - 2, ly - 1, lx + 20, ly + 13], fill=tag_bg)
            draw.text((lx, ly), label, fill=tag_fg)
    return PillowImage.alpha_composite(base, overlay).convert("RGB")


def _encode_png(image: PillowImage.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    raw = buf.getvalue()
    if len(raw) <= MAX_OUTPUT_BYTES:
        return raw
    # Downscale gracefully if a dense crop exceeds the 4 MiB MCP image cap.
    cur = image
    for scale in (0.75, 0.5, 0.35):
        resized = cur.resize((max(1, int(cur.width * scale)), max(1, int(cur.height * scale))), PillowImage.Resampling.LANCZOS)
        buf = io.BytesIO()
        resized.save(buf, format="PNG", optimize=True)
        raw = buf.getvalue()
        if len(raw) <= MAX_OUTPUT_BYTES:
            return raw
    raise ValueError("Cropped PNG exceeds the 4 MiB MCP image budget; use a smaller max_dimension or tighter crop_box.")


def _flatten_alpha(image: PillowImage.Image) -> PillowImage.Image:
    """Composite transparent inputs (such as LA/RGBA line drawings) onto opaque white."""
    if image.mode in ("RGBA", "LA", "PA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        white = PillowImage.new("RGBA", rgba.size, (255, 255, 255, 255))
        return PillowImage.alpha_composite(white, rgba).convert("RGB")
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def _crop_pixels_for_size(src_w: int, src_h: int, box: tuple[float, float, float, float]) -> list[int]:
    x0, y0, x1, y1 = box
    left = max(0, min(src_w - 1, int(math.floor(x0 * src_w))))
    top = max(0, min(src_h - 1, int(math.floor(y0 * src_h))))
    right = max(left + 1, min(src_w, int(math.ceil(x1 * src_w))))
    bottom = max(top + 1, min(src_h, int(math.ceil(y1 * src_h))))
    return [left, top, right, bottom]


def _crop_region(
    src: PillowImage.Image,
    box: tuple[float, float, float, float],
    *,
    grid_overlay: bool,
) -> tuple[PillowImage.Image, list[int]]:
    src_w, src_h = src.size
    left, top, right, bottom = _crop_pixels_for_size(src_w, src_h, box)
    cropped = _flatten_alpha(src.crop((left, top, right, bottom)))
    if grid_overlay:
        cropped = _draw_grid_overlay(cropped)
    return cropped, [left, top, right, bottom]


def _fit_within(image: PillowImage.Image, max_dimension: int) -> PillowImage.Image:
    longest = max(image.size)
    if longest <= max_dimension:
        return image
    ratio = max_dimension / float(longest)
    return image.resize(
        (max(1, round(image.width * ratio)), max(1, round(image.height * ratio))),
        PillowImage.Resampling.LANCZOS,
    )


def _pack_sheet_grid(
    rendered_tiles: list[tuple[str, PillowImage.Image]],
    *,
    cols: int,
    max_dimension: int,
) -> PillowImage.Image:
    n = len(rendered_tiles)
    rows = (n + cols - 1) // cols
    gap = 8
    header_h = 20
    cell_w = max(img.width for _, img in rendered_tiles)
    cell_h = max(img.height for _, img in rendered_tiles) + header_h
    sheet_w = cols * cell_w + (cols + 1) * gap
    sheet_h = rows * cell_h + (rows + 1) * gap
    sheet = PillowImage.new("RGB", (sheet_w, sheet_h), (242, 244, 247))
    draw = ImageDraw.Draw(sheet)
    for i, (tag, img) in enumerate(rendered_tiles):
        r, c = divmod(i, cols)
        x = gap + c * (cell_w + gap)
        y = gap + r * (cell_h + gap)
        draw.rectangle([x, y, x + cell_w - 1, y + header_h - 1], fill=(28, 34, 43))
        draw.text((x + 6, y + 4), tag, fill=(255, 255, 255))
        draw.rectangle([x, y + header_h, x + cell_w - 1, y + cell_h - 1], fill=(255, 255, 255), outline=(200, 205, 212))
        sheet.paste(img, (x, y + header_h))
    return _fit_within(sheet, max_dimension)


def _pack_contact_sheet(
    regions: list[dict],
    render_tile: Callable[[tuple[float, float, float, float], int], tuple[PillowImage.Image, dict]],
    *,
    max_dimension: int,
) -> tuple[PillowImage.Image, list[dict]]:
    if not isinstance(regions, list) or not 1 <= len(regions) <= MAX_MULTI_REGIONS:
        raise ValueError(f"regions must be an array of 1..{MAX_MULTI_REGIONS} region specs.")
    n = len(regions)
    cols = 1 if n == 1 else (2 if n <= 4 else 3)
    gap = 8
    per_tile_cap = max(128, (max_dimension - gap * (cols + 1)) // cols)

    rendered_tiles = []
    tile_meta = []
    for idx, spec in enumerate(regions, start=1):
        if not isinstance(spec, dict):
            raise ValueError("Each regions item must be an object with crop_box or region.")
        extra = set(spec) - {"crop_box", "region", "label"}
        if extra:
            raise ValueError(f"Unsupported keys in regions[{idx - 1}]: {', '.join(sorted(extra))}.")
        has_crop = "crop_box" in spec
        has_region = "region" in spec
        if has_crop == has_region:
            raise ValueError("Each regions item must specify either crop_box or region, not both or neither.")
        if has_crop and spec["crop_box"] is None:
            raise ValueError("regions[].crop_box cannot be null.")
        if has_region and spec["region"] is None:
            raise ValueError("regions[].region cannot be null.")
        box = _resolve_box(spec.get("crop_box"), spec.get("region"))
        label = spec.get("label")
        if label is not None and (not isinstance(label, str) or len(label) > 64):
            raise ValueError("regions[].label must be a string up to 64 characters.")
        tag = f"#{idx}" if not (label and label.strip()) else f"#{idx} {label.strip()}"
        tile_img, extra_meta = render_tile(box, per_tile_cap)
        tile_img = _fit_within(tile_img, per_tile_cap)
        rendered_tiles.append((tag, tile_img))
        entry = {
            "index": idx,
            "label": tag,
            "normalized_box": [round(box[0], 4), round(box[1], 4), round(box[2], 4), round(box[3], 4)],
            "tile_size": [tile_img.width, tile_img.height],
        }
        entry.update(extra_meta)
        tile_meta.append(entry)

    return _pack_sheet_grid(rendered_tiles, cols=cols, max_dimension=max_dimension), tile_meta


def _render_pdf_clip(
    pdf_page,
    pt_w: float,
    pt_h: float,
    box: tuple[float, float, float, float],
    *,
    target_dpi: int,
    pixel_cap: int,
    grid_overlay: bool,
) -> tuple[PillowImage.Image, dict]:
    """Render a normalized top-left-origin box directly from PDF vector paths."""
    x0, y0, x1, y1 = box
    clip_w_pt = max(1e-3, (x1 - x0) * pt_w)
    clip_h_pt = max(1e-3, (y1 - y0) * pt_h)
    eff_dpi = max(1.0, min(float(target_dpi), (pixel_cap * 72.0) / max(clip_w_pt, clip_h_pt)))
    margins = (x0 * pt_w, (1.0 - y1) * pt_h, (1.0 - x1) * pt_w, y0 * pt_h)
    bitmap = pdf_page.render(scale=eff_dpi / 72.0, crop=margins)
    try:
        rendered = _flatten_alpha(bitmap.to_pil())
    finally:
        close = getattr(bitmap, "close", None)
        if callable(close):
            close()
    if grid_overlay:
        rendered = _draw_grid_overlay(rendered)
    rendered = _fit_within(rendered, pixel_cap)
    ref_w = max(1, round(pt_w * target_dpi / 72.0))
    ref_h = max(1, round(pt_h * target_dpi / 72.0))
    return rendered, {
        "crop_pixels": _crop_pixels_for_size(ref_w, ref_h, box),
        "effective_dpi": round(eff_dpi, 1),
    }


def _inspect_pdf(
    resolved: Path,
    *,
    page: int,
    pages: list[int] | None,
    dpi: int,
    box: tuple[float, float, float, float] | None,
    regions: list[dict] | None,
    grid_overlay: bool,
    max_dimension: int,
) -> tuple[int, int, int, int, bytes, dict]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(resolved))
    try:
        page_count = len(doc)
        if pages is not None:
            for p in pages:
                if p < 1 or p > page_count:
                    raise ValueError(f"pages entries must be between 1 and {page_count} for this PDF.")
            n = len(pages)
            cols = 1 if n == 1 else (2 if n <= 4 else (3 if n <= 9 else 4))
            gap = 8
            per_tile_cap = max(128, (max_dimension - gap * (cols + 1)) // cols)
            rendered_tiles = []
            tiles_meta = []
            for idx, p in enumerate(pages, start=1):
                pdf_page = doc[p - 1]
                try:
                    pt_w, pt_h = pdf_page.get_size()
                    if pt_w <= 0 or pt_h <= 0:
                        raise ValueError(f"PDF page {p} has invalid dimensions.")
                    tile_img, clip_meta = _render_pdf_clip(
                        pdf_page, pt_w, pt_h, (0.0, 0.0, 1.0, 1.0),
                        target_dpi=dpi, pixel_cap=per_tile_cap, grid_overlay=grid_overlay,
                    )
                    tile_img = _fit_within(tile_img, per_tile_cap)
                    tag = f"P{p}"
                    rendered_tiles.append((tag, tile_img))
                    tiles_meta.append({
                        "index": idx,
                        "page": p,
                        "label": tag,
                        "normalized_box": [0.0, 0.0, 1.0, 1.0],
                        "tile_size": [tile_img.width, tile_img.height],
                        **clip_meta,
                    })
                finally:
                    close_page = getattr(pdf_page, "close", None)
                    if callable(close_page):
                        close_page()
            output_img = _pack_sheet_grid(rendered_tiles, cols=cols, max_dimension=max_dimension)
            out_w, out_h = output_img.size
            raw = _encode_png(output_img)
            return out_w, out_h, out_w, out_h, raw, {
                "pages": pages,
                "page_count": page_count,
                "render_dpi": dpi,
                "tiles": tiles_meta,
            }

        if page < 1 or page > page_count:
            raise ValueError(f"page must be between 1 and {page_count} for this PDF.")
        pdf_page = doc[page - 1]
        try:
            pt_w, pt_h = pdf_page.get_size()
            if pt_w <= 0 or pt_h <= 0:
                raise ValueError("PDF page has invalid dimensions.")
            src_w = max(1, round(pt_w * dpi / 72.0))
            src_h = max(1, round(pt_h * dpi / 72.0))
            extra_meta: dict = {"page": page, "page_count": page_count, "render_dpi": dpi}
            if regions is not None:
                output_img, tiles_meta = _pack_contact_sheet(
                    regions,
                    lambda tile_box, cap: _render_pdf_clip(
                        pdf_page, pt_w, pt_h, tile_box,
                        target_dpi=dpi, pixel_cap=cap, grid_overlay=grid_overlay,
                    ),
                    max_dimension=max_dimension,
                )
                extra_meta["tiles"] = tiles_meta
            else:
                output_img, clip_meta = _render_pdf_clip(
                    pdf_page, pt_w, pt_h, box,
                    target_dpi=dpi, pixel_cap=max_dimension, grid_overlay=grid_overlay,
                )
                extra_meta.update(clip_meta)
                extra_meta["normalized_box"] = [round(box[0], 4), round(box[1], 4), round(box[2], 4), round(box[3], 4)]
            out_w, out_h = output_img.size
            raw = _encode_png(output_img)
            return src_w, src_h, out_w, out_h, raw, extra_meta
        finally:
            close_page = getattr(pdf_page, "close", None)
            if callable(close_page):
                close_page()
    finally:
        doc.close()


def execute(
    image_path: str,
    *,
    crop_box: list[float] | None = None,
    region: str | None = None,
    regions: list[dict] | None = None,
    grid_overlay: bool = False,
    max_dimension: int = 1280,
    page: int | None = None,
    pages: list[int] | None = None,
    dpi: int | None = None,
    save_mode: str = "temp",
    file_name: str = "",
    include_image: bool = False,
) -> ToolResult:
    started = time.perf_counter()
    if not isinstance(image_path, str) or not image_path.strip():
        return _error("invalid_arguments", "image_path must be a nonempty project-relative image or PDF path.")
    if type(grid_overlay) is not bool or type(include_image) is not bool:
        return _error("invalid_arguments", "grid_overlay and include_image must be booleans.")
    if save_mode not in {"temp", "save"} or not isinstance(file_name, str):
        return _error("invalid_arguments", "save_mode must be 'temp' or 'save' and file_name must be a string.")
    if type(max_dimension) is not int or not 256 <= max_dimension <= 2048:
        return _error("invalid_arguments", "max_dimension must be an integer between 256 and 2048.")
    if page is not None and (type(page) is not int or page < 1):
        return _error("invalid_arguments", "page must be a positive integer (1-based).")
    if pages is not None:
        if page is not None:
            return _error("invalid_arguments", "Specify either page or pages, not both.")
        if (
            not isinstance(pages, list)
            or not 1 <= len(pages) <= MAX_MULTI_PAGES
            or any(type(item) is not int or item < 1 for item in pages)
            or len(set(pages)) != len(pages)
        ):
            return _error("invalid_arguments", f"pages must be a list of 1..{MAX_MULTI_PAGES} distinct positive 1-based integers.")
        if regions is not None or crop_box is not None or region is not None:
            return _error("invalid_arguments", "pages renders full-page thumbnails; omit crop_box, region, and regions.")
    if dpi is not None and (type(dpi) is not int or not MIN_PDF_DPI <= dpi <= MAX_PDF_DPI):
        return _error("invalid_arguments", f"dpi must be an integer between {MIN_PDF_DPI} and {MAX_PDF_DPI}.")
    if regions is not None and (crop_box is not None or region is not None):
        return _error("invalid_arguments", "Specify either regions or crop_box/region, not both.")
    try:
        sanitize_capture_file_name(file_name)
        if save_mode == "save":
            capture_directory("save")
        box = None if (regions is not None or pages is not None) else _resolve_box(crop_box, region)
    except (ValueError, KeyError) as exc:
        return _error("invalid_arguments", str(exc))

    base_root = Path(os.environ.get("RHINOBEYOND_PROJECT_ROOT") or os.getcwd()).resolve()
    try:
        resolved = project_path(image_path.strip(), base=base_root)
    except ValueError as exc:
        return _error("invalid_path", str(exc))

    if not resolved.is_file():
        return _error("file_not_found", f"Image file not found: {image_path}")
    suffix = resolved.suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        return _error("unsupported_image_format", f"Unsupported image or PDF extension: {resolved.suffix}")
    is_pdf = suffix == ".pdf"
    if not is_pdf and (page is not None or pages is not None or dpi is not None):
        return _error("invalid_arguments", "page, pages, and dpi apply only when image_path is a PDF file.")
    max_bytes = MAX_PDF_BYTES if is_pdf else MAX_SOURCE_BYTES
    if resolved.stat().st_size > max_bytes:
        limit_mb = max_bytes // (1024 * 1024)
        return _error("image_too_large", f"Source file exceeds the {limit_mb} MiB inspection limit.")

    extra_meta: dict = {}
    try:
        if is_pdf:
            try:
                import pypdfium2 as _pdfium  # noqa: F401
            except ImportError:
                return _error(
                    "pdf_renderer_unavailable",
                    "PDF rendering requires pypdfium2 in the runtime environment. Close active Rhino/MCP hosts and run ./src/mcp/rebuild_environment.ps1.",
                )
            if dpi is not None:
                resolved_dpi = dpi
            elif pages is not None:
                resolved_dpi = THUMBNAIL_PDF_DPI
            elif regions is not None or crop_box is not None or (region is not None and region != "full"):
                resolved_dpi = ZOOM_PDF_DPI
            else:
                resolved_dpi = OVERVIEW_PDF_DPI
            src_w, src_h, out_w, out_h, raw, extra_meta = _inspect_pdf(
                resolved,
                page=1 if page is None else page,
                pages=pages,
                dpi=resolved_dpi,
                box=box,
                regions=regions,
                grid_overlay=grid_overlay,
                max_dimension=max_dimension,
            )
        else:
            with PillowImage.open(resolved) as src:
                src.load()
                src_w, src_h = src.size
                if src_w < 1 or src_h < 1:
                    raise ValueError("Source image has invalid dimensions.")
                if regions is not None:
                    def _render_raster_tile(tile_box: tuple[float, float, float, float], _cap: int) -> tuple[PillowImage.Image, dict]:
                        tile_img, crop_px = _crop_region(src, tile_box, grid_overlay=grid_overlay)
                        return tile_img, {"crop_pixels": crop_px}

                    output_img, tiles_meta = _pack_contact_sheet(
                        regions,
                        _render_raster_tile,
                        max_dimension=max_dimension,
                    )
                    extra_meta["tiles"] = tiles_meta
                else:
                    cropped, crop_pixels = _crop_region(src, box, grid_overlay=grid_overlay)
                    output_img = _fit_within(cropped, max_dimension)
                    extra_meta["crop_pixels"] = crop_pixels
                    extra_meta["normalized_box"] = [round(box[0], 4), round(box[1], 4), round(box[2], 4), round(box[3], 4)]
                out_w, out_h = output_img.size
                raw = _encode_png(output_img)
    except ValueError as exc:
        return _error("invalid_arguments", str(exc))
    except Exception as exc:
        return _error("image_read_failed", f"Could not inspect {'PDF' if is_pdf else 'image'}: {exc}")

    metadata: dict = {
        "status": "executed",
        "source_path": relative_path(str(resolved), str(base_root)),
        "source_size": [src_w, src_h],
        "output_size": [out_w, out_h],
        "grid_overlay": grid_overlay,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "image_file": save_png(raw, "context", save_mode=save_mode, file_name=file_name),
        **extra_meta,
    }

    content = [ImageContent(type="image", data=base64.b64encode(raw).decode("ascii"), mimeType="image/png")] if include_image else []
    return ToolResult(content=content, structured_content=metadata)
