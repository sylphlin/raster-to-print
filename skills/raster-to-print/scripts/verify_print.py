"""Unified end-to-end print fidelity verifier for SVG renders, upscaled masters, and final CMYK PDF/X-1a.

Verifies that delivered print outputs match the original source across four complementary checks:
1. Native-resolution Protected CIS / Brand Lockup Gate (IoU, AreaRatio, Edge F1, P95 Boundary Shift,
   SSIM, P95 Color Drift, and dominant brand-palette retention).
2. Whole-image Fine-Grid Worst-Patch Gate (automatically flags localized mascot eye/line/glyph drift
   without requiring manual bounding-box annotations).
3. Anti-Omission & Ghosting Cluster Gate (erodes 1-2 px anti-aliasing jitter and catches missing logos,
   sub-brand lockups, icons, or text lines with exact bounding boxes).
4. Optional QR Payload Parity Gate + automatic 200-300% visual Audit Contact Sheet (<stem>_audit_sheet.png).
"""

import argparse
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile

import cv2
import numpy as np
from PIL import Image, ImageDraw

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import inspect_image  # noqa: E402
import trace_region  # noqa: E402

PROFILES: dict[str, dict[str, float]] = {
    "svg": {
        "region_min_iou": 0.92,
        "region_area_lo": 0.93,
        "region_area_hi": 1.07,
        "region_min_edge_f1": 0.90,
        "region_max_p95_shift": 1.5,
        "region_min_ssim": 0.92,
        "region_max_p95_color": 24.0,
        "palette_tolerance": 30.0,
        "max_shift_px": 2.0,
        "patch_min_ssim": 0.88,
        "patch_min_edge_f1": 0.85,
        "patch_max_p95_shift": 2.0,
        "omission_diff_thr": 34.0,
        "omission_min_px": 100.0,
    },
    "raster": {
        "region_min_iou": 0.92,
        "region_area_lo": 0.93,
        "region_area_hi": 1.07,
        "region_min_edge_f1": 0.90,
        "region_max_p95_shift": 1.5,
        "region_min_ssim": 0.92,
        "region_max_p95_color": 24.0,
        "palette_tolerance": 30.0,
        "max_shift_px": 2.0,
        "patch_min_ssim": 0.90,
        "patch_min_edge_f1": 0.88,
        "patch_max_p95_shift": 1.8,
        "omission_diff_thr": 34.0,
        "omission_min_px": 100.0,
    },
    "cmyk-pdf": {
        # Geometry, edges, boundary shift, and omission stay strict; color absorbs RGB->CMYK gamut shift
        "region_min_iou": 0.90,
        "region_area_lo": 0.92,
        "region_area_hi": 1.08,
        "region_min_edge_f1": 0.88,
        "region_max_p95_shift": 2.0,
        "region_min_ssim": 0.85,
        "region_max_p95_color": 48.0,
        "palette_tolerance": 55.0,
        "max_shift_px": 2.5,
        "patch_min_ssim": 0.82,
        "patch_min_edge_f1": 0.84,
        "patch_max_p95_shift": 2.2,
        "omission_diff_thr": 48.0,
        "omission_min_px": 120.0,
    },
}


def parse_ignore_region_arg(spec: str) -> tuple[int, int, int, int]:
    """Parse 'x,y,w,h[:label]' into an (x, y, w, h) source-pixel exclusion box."""
    coords_s = spec.split(":", 1)[0]
    parts = [p.strip() for p in coords_s.split(",")]
    if len(parts) != 4:
        raise ValueError(f"Expected --ignore-region x,y,w,h[:label], got: {spec}")
    x, y, w, h = (int(v) for v in parts)
    if w <= 0 or h <= 0:
        raise ValueError(f"Ignore region width and height must be positive, got: {spec}")
    return (x, y, w, h)


def parse_protect_region_arg(spec: str) -> dict[str, object]:
    """Parse 'x,y,w,h[:label]' into a protected region dictionary."""
    if ":" in spec:
        coords_s, label = spec.split(":", 1)
        label = label.strip() or "protected"
    else:
        coords_s, label = spec, "protected"
    parts = [p.strip() for p in coords_s.split(",")]
    if len(parts) != 4:
        raise ValueError(f"Expected --protect-region x,y,w,h[:label], got: {spec}")
    x, y, w, h = (int(v) for v in parts)
    if w <= 0 or h <= 0:
        raise ValueError(f"Protected region width and height must be positive, got: {spec}")
    return {"id": label, "bbox": [x, y, w, h]}


def load_protected_regions(
    manifest_path: str | None = None,
    explicit_specs: list[str] | None = None,
) -> list[dict[str, object]]:
    """Load protected CIS/Logo regions from an optional JSON manifest and explicit CLI region specs."""
    regions: list[dict[str, object]] = []
    if manifest_path and os.path.isfile(manifest_path):
        with open(manifest_path, encoding="utf-8") as f:
            data = json.load(f)
        entries = data.get("regions", data) if isinstance(data, dict) else data
        if isinstance(entries, list):
            for idx, item in enumerate(entries):
                if isinstance(item, dict) and "bbox" in item and len(item["bbox"]) == 4:
                    regions.append(
                        {
                            "id": str(item.get("id") or f"region-{idx}"),
                            "bbox": [int(v) for v in item["bbox"]],
                        }
                    )
    for spec in explicit_specs or []:
        regions.append(parse_protect_region_arg(spec))
    return regions


def register_protected_region(
    manifest_path: str,
    region_id: str,
    bbox: tuple[int, int, int, int],
    mode: str = "vtracer",
) -> None:
    """Append or update a traced CIS/Logo region inside a protected-regions JSON manifest."""
    existing: list[dict[str, object]] = []
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as f:
                data = json.load(f)
            raw_list = data.get("regions", data) if isinstance(data, dict) else data
            if isinstance(raw_list, list):
                existing = [r for r in raw_list if isinstance(r, dict) and "bbox" in r]
        except (OSError, ValueError):
            existing = []

    entry = {"id": region_id, "bbox": [int(v) for v in bbox], "mode": mode}
    updated = False
    for idx, item in enumerate(existing):
        if item.get("id") == region_id and item.get("bbox") == entry["bbox"]:
            existing[idx] = entry
            updated = True
            break
    if not updated:
        existing.append(entry)

    parent = os.path.dirname(os.path.abspath(manifest_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump({"regions": existing}, f, ensure_ascii=False, indent=2)


def _load_rgb_composited(image_or_path: str | Image.Image) -> Image.Image:
    """Load an image path or PIL Image into opaque RGB (compositing alpha over white)."""
    Image.MAX_IMAGE_PIXELS = None
    if isinstance(image_or_path, Image.Image):
        rgba = image_or_path.convert("RGBA")
    else:
        with Image.open(image_or_path) as im:
            rgba = im.convert("RGBA")
    white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    return Image.alpha_composite(white, rgba).convert("RGB")


def render_cmyk_pdf_trimbox(pdf_path: str, out_png: str, max_long_edge: int = 2400) -> Image.Image:
    """Rasterize page 1 of a CMYK PDF/X-1a strictly inside TrimBox using Ghostscript."""
    gs = shutil.which("gs")
    if not gs:
        raise SystemExit("[Print Verify FAIL] Ghostscript (gs) is required to rasterize CMYK PDF for verification.")

    import pikepdf

    with pikepdf.open(pdf_path) as pdf:
        page = pdf.pages[0]
        box = page.get("/TrimBox") or page.get("/MediaBox")
        w_pt = abs(float(box[2]) - float(box[0]))
        h_pt = abs(float(box[3]) - float(box[1]))
    long_in = max(0.1, max(w_pt, h_pt) / 72.0)
    target_dpi = max(72, min(300, int(round(max_long_edge / long_in))))

    cmd = [
        gs,
        "-dSAFER",
        "-dBATCH",
        "-dNOPAUSE",
        "-dFirstPage=1",
        "-dLastPage=1",
        "-dUseTrimBox",
        "-sDEVICE=png16m",
        f"-r{target_dpi}",
        "-dGraphicsAlphaBits=4",
        "-dTextAlphaBits=4",
        f"-sOutputFile={out_png}",
        pdf_path,
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return _load_rgb_composited(out_png)


def render_svg_to_rgb(svg_path: str, target_w: int, target_h: int) -> Image.Image:
    """Render an SVG file via resvg-py to an opaque RGB PIL image preserving the SVG viewBox aspect ratio."""
    import resvg_py

    with open(svg_path, encoding="utf-8") as f:
        svg_str = f.read()
    render_w, render_h = target_w, target_h
    vb_m = re.search(r'viewBox="([^"]+)"', svg_str)
    if vb_m:
        parts = [float(v) for v in vb_m.group(1).split()]
        if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
            vb_ar = parts[2] / parts[3]
            long_edge = max(target_w, target_h)
            if vb_ar >= 1.0:
                render_w = long_edge
                render_h = max(1, int(round(long_edge / vb_ar)))
            else:
                render_h = long_edge
                render_w = max(1, int(round(long_edge * vb_ar)))
    svg_norm = re.sub(r'(<svg[^>]*\bwidth=")[^"]+(")', rf"\g<1>{render_w}\g<2>", svg_str, count=1)
    svg_norm = re.sub(r'(<svg[^>]*\bheight=")[^"]+(")', rf"\g<1>{render_h}\g<2>", svg_norm, count=1)
    png_bytes = resvg_py.svg_to_bytes(svg_string=svg_norm, width=render_w, height=render_h)
    return _load_rgb_composited(Image.open(io.BytesIO(bytes(png_bytes))))


def _compute_ssim_windowed(src_gray: np.ndarray, ren_gray: np.ndarray) -> float:
    """Compute Gaussian-windowed structural similarity (SSIM) on float32 [0, 255] grayscale arrays."""
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    ksize = (11, 11) if min(src_gray.shape[:2]) >= 15 else (5, 5)
    mu1 = cv2.GaussianBlur(src_gray, ksize, 1.5)
    mu2 = cv2.GaussianBlur(ren_gray, ksize, 1.5)
    mu1_sq = mu1 * mu1
    mu2_sq = mu2 * mu2
    mu1_mu2 = mu1 * mu2
    sigma1_sq = np.maximum(0.0, cv2.GaussianBlur(src_gray * src_gray, ksize, 1.5) - mu1_sq)
    sigma2_sq = np.maximum(0.0, cv2.GaussianBlur(ren_gray * ren_gray, ksize, 1.5) - mu2_sq)
    sigma12 = cv2.GaussianBlur(src_gray * ren_gray, ksize, 1.5) - mu1_mu2
    num = (2.0 * mu1_mu2 + c1) * (2.0 * sigma12 + c2)
    den = (mu1_sq + mu2_sq + c1) * (sigma1_sq + sigma2_sq + c2)
    return float(np.mean(num / np.maximum(den, 1e-8)))


def _estimate_shift_and_align(
    src_arr: np.ndarray,
    ren_arr: np.ndarray,
    max_compensate_px: float = 2.5,
) -> tuple[np.ndarray, float]:
    """Estimate translational shift via phase correlation and compensate tiny sub-pixel shifts."""
    h, w = src_arr.shape[:2]
    if min(h, w) < 16:
        return ren_arr, 0.0
    s_gray = cv2.cvtColor(src_arr.astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
    r_gray = cv2.cvtColor(ren_arr.astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
    win = cv2.createHanningWindow((w, h), cv2.CV_32F)
    (dx, dy), response = cv2.phaseCorrelate(s_gray, r_gray, win)
    shift = float(math.hypot(dx, dy))
    if response < 0.08 or shift < 0.15:
        return ren_arr, 0.0
    if shift <= max_compensate_px:
        mat = np.array([[1.0, 0.0, -dx], [0.0, 1.0, -dy]], dtype=np.float32)
        aligned = cv2.warpAffine(ren_arr, mat, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return aligned, round(shift, 2)
    return ren_arr, round(shift, 2)


def compute_edge_metrics(src_gray_u8: np.ndarray, ren_gray_u8: np.ndarray) -> dict[str, float | bool]:
    """Compute 1px-tolerance Canny Edge F1 and bidirectional P95 boundary shift (in pixels)."""
    s_blur = cv2.GaussianBlur(src_gray_u8, (3, 3), 0.7)
    r_blur = cv2.GaussianBlur(ren_gray_u8, (3, 3), 0.7)
    e_src = cv2.Canny(s_blur, 60, 160) > 0
    e_ren = cv2.Canny(r_blur, 60, 160) > 0
    n_src = int(e_src.sum())
    n_ren = int(e_ren.sum())
    if n_src < 10 and n_ren < 10:
        return {"has_edges": False, "edge_f1": 1.0, "p95_shift": 0.0}
    if n_src == 0 or n_ren == 0:
        return {"has_edges": True, "edge_f1": 0.0, "p95_shift": 99.0}

    d_to_ren = cv2.distanceTransform((~e_ren).astype(np.uint8), cv2.DIST_L2, 5)
    d_to_src = cv2.distanceTransform((~e_src).astype(np.uint8), cv2.DIST_L2, 5)
    src_dists = d_to_ren[e_src]
    ren_dists = d_to_src[e_ren]

    recall = float((src_dists <= 1.5).mean())
    precision = float((ren_dists <= 1.5).mean())
    edge_f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    p95_shift = float(max(np.percentile(src_dists, 95), np.percentile(ren_dists, 95)))
    return {"has_edges": True, "edge_f1": round(edge_f1, 4), "p95_shift": round(p95_shift, 2)}


def _interior_non_edge_mask(rgb_arr: np.ndarray, fg_mask: np.ndarray) -> np.ndarray:
    """Return foreground pixels away from 1-2 px anti-aliased high-gradient transition halos."""
    gray = cv2.cvtColor(np.clip(rgb_arr, 0, 255).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)) / 4.0
    gy = np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)) / 4.0
    low_grad = (gx + gy) < 18.0
    eroded1 = cv2.erode(fg_mask.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=1) > 0
    core = eroded1 & low_grad
    if int(core.sum()) >= 24:
        return core
    if int((fg_mask & low_grad).sum()) >= 24:
        return fg_mask & low_grad
    if int(eroded1.sum()) >= 24:
        return eroded1
    return fg_mask


def check_palette_retention(
    src_arr: np.ndarray,
    ren_arr: np.ndarray,
    fg_mask: np.ndarray,
    color_tol: float,
) -> list[str]:
    """Verify every dominant interior foreground brand color (>= 3% of fg) survives in the rendered output."""
    sample_mask = _interior_non_edge_mask(src_arr, fg_mask)
    sample_count = int(sample_mask.sum())
    if sample_count < 32:
        return []
    src_fg = src_arr[sample_mask].astype(np.uint8)
    ren_fg = ren_arr[fg_mask].astype(np.float32)

    # Quantize source interior foreground into up to 6 distinct brand colors via PIL median-cut
    strip = Image.fromarray(src_fg.reshape(1, -1, 3), mode="RGB")
    q_strip = strip.quantize(colors=6, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = np.array(q_strip.getpalette()[: 6 * 3], dtype=np.float32).reshape(-1, 3)
    labels = np.array(q_strip, dtype=np.int32).ravel()

    lost_notes: list[str] = []
    for idx in range(len(pal)):
        cnt = int((labels == idx).sum())
        share = cnt / float(sample_count)
        if share < 0.03:
            continue
        color = pal[idx]
        # Skip near-white specular highlights
        if float(color.min()) > 242.0:
            continue
        matched = int((np.linalg.norm(ren_fg - color[None, :], axis=1) <= color_tol).sum())
        if matched < max(8, int(cnt * 0.25)):
            hex_c = f"#{int(round(color[0])):02x}{int(round(color[1])):02x}{int(round(color[2])):02x}"
            lost_notes.append(f"color {hex_c} ({share * 100:.0f}% of fg) shifted or missing")
    return lost_notes


def _detect_diecut_overlay_mask(src_arr: np.ndarray, ren_arr: np.ndarray) -> np.ndarray:
    """Identify intentional thin pure-magenta die-cut strokes drawn outside artwork over light margins."""
    r, g, b = ren_arr[:, :, 0], ren_arr[:, :, 1], ren_arr[:, :, 2]
    src_is_light = src_arr.min(axis=2) > 220.0
    is_magenta = (r > 180.0) & (g < 100.0) & (b > 100.0) & ((r - g) > 90.0)
    raw = (src_is_light & is_magenta).astype(np.uint8)
    if not raw.any():
        return np.zeros(src_arr.shape[:2], dtype=bool)
    return cv2.dilate(raw, np.ones((5, 5), np.uint8)) > 0


def evaluate_protected_region(
    src_rgb: Image.Image,
    ren_rgb: Image.Image,
    region: dict[str, object],
    cfg: dict[str, float],
) -> dict[str, object]:
    """Evaluate one protected CIS/Logo region at native source resolution."""
    sw, sh = src_rgb.size
    rw, rh = ren_rgb.size
    bx, by, bw, bh = [int(v) for v in region["bbox"]]  # type: ignore[index]
    x0 = max(0, min(sw - 1, bx))
    y0 = max(0, min(sh - 1, by))
    x1 = max(x0 + 1, min(sw, bx + bw))
    y1 = max(y0 + 1, min(sh, by + bh))

    s_crop = src_rgb.crop((x0, y0, x1, y1))
    rx0 = max(0, min(rw - 1, int(round(x0 / sw * rw))))
    ry0 = max(0, min(rh - 1, int(round(y0 / sh * rh))))
    rx1 = max(rx0 + 1, min(rw, int(round(x1 / sw * rw))))
    ry1 = max(ry0 + 1, min(rh, int(round(y1 / sh * rh))))
    r_crop = ren_rgb.crop((rx0, ry0, rx1, ry1)).resize(s_crop.size, Image.Resampling.BILINEAR)

    s_arr = np.array(s_crop, dtype=np.float32)
    r_arr = np.array(r_crop, dtype=np.float32)
    r_aligned, shift_px = _estimate_shift_and_align(s_arr, r_arr, max_compensate_px=cfg["max_shift_px"])

    s_gray_u8 = cv2.cvtColor(s_arr.astype(np.uint8), cv2.COLOR_RGB2GRAY)
    r_gray_u8 = cv2.cvtColor(r_aligned.astype(np.uint8), cv2.COLOR_RGB2GRAY)
    ssim = _compute_ssim_windowed(s_gray_u8.astype(np.float32), r_gray_u8.astype(np.float32))
    edge_m = compute_edge_metrics(s_gray_u8, r_gray_u8)

    # Foreground shape fidelity via flood-fill mask on source and rendered crop
    s_fg, _s_bg, _s_thr, _st, _sg = trace_region.extract_bg_and_mask(s_crop.convert("RGBA"), bg_mode="floodfill")
    r_aligned_im = Image.fromarray(np.clip(r_aligned, 0, 255).astype(np.uint8), mode="RGB")
    r_fg, _r_bg, _r_thr, _rt, _rg = trace_region.extract_bg_and_mask(r_aligned_im.convert("RGBA"), bg_mode="floodfill")

    inter_m = np.logical_and(s_fg, r_fg)
    union = int(np.logical_or(s_fg, r_fg).sum())
    s_area = int(s_fg.sum())
    r_area = int(r_fg.sum())
    iou = int(inter_m.sum()) / union if union > 0 else 1.0
    area_ratio = r_area / s_area if s_area > 0 else (1.0 if r_area == 0 else 9.99)

    diff_rgb = np.linalg.norm(r_aligned - s_arr, axis=2)
    high_geom_match = bool(
        edge_m["has_edges"] and float(edge_m["edge_f1"]) >= 0.94 and float(edge_m["p95_shift"]) <= 1.5
    )
    if inter_m.any():
        mae = float(np.abs(r_aligned[inter_m] - s_arr[inter_m]).mean())
        if high_geom_match:
            # Evaluate low-gradient interior core pixels so removing 1-2 px AA gray halos avoids false P95Color FAILs
            core_m = _interior_non_edge_mask(s_arr, inter_m)
            if int(core_m.sum()) >= 24 and core_m is not inter_m:
                p95_color = float(np.percentile(diff_rgb[core_m], 95))
            else:
                p95_color = float(np.median(diff_rgb[inter_m]))
        else:
            p95_color = float(np.percentile(diff_rgb[inter_m], 95))
    else:
        mae = float(np.abs(r_aligned - s_arr).mean())
        p95_color = float(np.percentile(diff_rgb, 95))

    lost_colors = check_palette_retention(s_arr, r_aligned, s_fg, cfg["palette_tolerance"])

    # When geometry is tightly locked (EdgeF1 >= 0.95, P95Shift <= 1.5 px) and SSIM passes,
    # relax AA-sensitive mask area/IoU/P95Color bounds so crisp vector reconstructions do not false-fail
    sharp_geom_locked = bool(
        edge_m["has_edges"]
        and float(edge_m["edge_f1"]) >= 0.95
        and float(edge_m["p95_shift"]) <= 1.5
        and ssim >= cfg["region_min_ssim"]
    )
    eff_min_iou = min(cfg["region_min_iou"], 0.75) if sharp_geom_locked else cfg["region_min_iou"]
    eff_area_lo = min(cfg["region_area_lo"], 0.85) if sharp_geom_locked else cfg["region_area_lo"]
    eff_area_hi = max(cfg["region_area_hi"], 1.15) if sharp_geom_locked else cfg["region_area_hi"]
    eff_max_p95_color = (cfg["region_max_p95_color"] + 6.0) if sharp_geom_locked else cfg["region_max_p95_color"]

    reasons: list[str] = []
    if shift_px > cfg["max_shift_px"]:
        reasons.append(f"shift={shift_px:.1f}px (> {cfg['max_shift_px']:.1f}px)")
    if iou < eff_min_iou:
        reasons.append(f"IoU={iou:.3f} (< {eff_min_iou:.2f})")
    if not (eff_area_lo <= area_ratio <= eff_area_hi):
        reasons.append(f"AreaRatio={area_ratio:.3f} (outside {eff_area_lo:.2f}..{eff_area_hi:.2f})")
    if edge_m["has_edges"] and float(edge_m["edge_f1"]) < cfg["region_min_edge_f1"]:
        reasons.append(f"EdgeF1={edge_m['edge_f1']:.3f} (< {cfg['region_min_edge_f1']:.2f})")
    if edge_m["has_edges"] and float(edge_m["p95_shift"]) > cfg["region_max_p95_shift"]:
        reasons.append(f"P95Shift={edge_m['p95_shift']:.2f}px (> {cfg['region_max_p95_shift']:.1f}px)")
    if ssim < cfg["region_min_ssim"]:
        reasons.append(f"SSIM={ssim:.3f} (< {cfg['region_min_ssim']:.2f})")
    if p95_color > eff_max_p95_color:
        reasons.append(f"P95Color={p95_color:.1f} (> {eff_max_p95_color:.0f})")
    reasons.extend(lost_colors)

    return {
        "id": str(region["id"]),
        "bbox": [x0, y0, x1 - x0, y1 - y0],
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "shift_px": shift_px,
        "iou": round(iou, 4),
        "area_ratio": round(area_ratio, 4),
        "edge_f1": float(edge_m["edge_f1"]),
        "p95_shift": float(edge_m["p95_shift"]),
        "ssim": round(ssim, 4),
        "mae": round(mae, 2),
        "p95_color": round(p95_color, 1),
    }


def scan_fine_grid_and_omissions(
    src_rgb: Image.Image,
    ren_rgb: Image.Image,
    cfg: dict[str, float],
    ignore_diecut: bool = False,
    ignore_regions: list[tuple[int, int, int, int]] | None = None,
    top_k_hotspots: int = 3,
) -> dict[str, object]:
    """Scan whole artwork via fine patch grid (worst SSIM/EdgeF1/P95Shift) and detect omitted/ghosted blobs."""
    sw, sh = src_rgb.size
    max_eval = min(1600, max(sw, sh))
    scale = max_eval / max(1.0, float(max(sw, sh)))
    ew = max(64, int(round(sw * scale)))
    eh = max(64, int(round(sh * scale)))

    s_ref = src_rgb.resize((ew, eh), Image.Resampling.BILINEAR)
    r_ref = ren_rgb.resize((ew, eh), Image.Resampling.BILINEAR)
    s_arr = np.array(s_ref, dtype=np.float32)
    r_arr = np.array(r_ref, dtype=np.float32)

    if ignore_regions:
        r_arr = r_arr.copy()
        for ix, iy, iw, ih in ignore_regions:
            ex0 = max(0, min(ew, int(math.floor(ix * scale))))
            ey0 = max(0, min(eh, int(math.floor(iy * scale))))
            ex1 = max(ex0, min(ew, int(math.ceil((ix + iw) * scale))))
            ey1 = max(ey0, min(eh, int(math.ceil((iy + ih) * scale))))
            if ex1 > ex0 and ey1 > ey0:
                r_arr[ey0:ey1, ex0:ex1] = s_arr[ey0:ey1, ex0:ex1]

    if ignore_diecut:
        die_mask = _detect_diecut_overlay_mask(s_arr, r_arr)
        if die_mask.any():
            r_arr = r_arr.copy()
            r_arr[die_mask] = s_arr[die_mask]

    r_aligned, global_shift = _estimate_shift_and_align(s_arr, r_arr, max_compensate_px=cfg["max_shift_px"])
    s_gray_u8 = cv2.cvtColor(s_arr.astype(np.uint8), cv2.COLOR_RGB2GRAY)
    r_gray_u8 = cv2.cvtColor(r_aligned.astype(np.uint8), cv2.COLOR_RGB2GRAY)

    # Compute full-image Canny edges & distance transforms once so patch borders never truncate contours
    s_blur = cv2.GaussianBlur(s_gray_u8, (3, 3), 0.7)
    r_blur = cv2.GaussianBlur(r_gray_u8, (3, 3), 0.7)
    full_e_src = cv2.Canny(s_blur, 60, 160) > 0
    full_e_ren = cv2.Canny(r_blur, 60, 160) > 0
    full_d_to_ren = cv2.distanceTransform((~full_e_ren).astype(np.uint8), cv2.DIST_L2, 5)
    full_d_to_src = cv2.distanceTransform((~full_e_src).astype(np.uint8), cv2.DIST_L2, 5)

    # 1. Fine-grid patch scan (~128px cells, clamped to 4..12 cells per axis)
    gx = max(4, min(12, int(round(ew / 128.0))))
    gy = max(4, min(12, int(round(eh / 128.0))))
    patches: list[dict[str, object]] = []
    for row in range(gy):
        y0 = int(row * eh / gy)
        y1 = int((row + 1) * eh / gy)
        for col in range(gx):
            x0 = int(col * ew / gx)
            x1 = int((col + 1) * ew / gx)
            sg = s_gray_u8[y0:y1, x0:x1]
            rg = r_gray_u8[y0:y1, x0:x1]
            sa = s_arr[y0:y1, x0:x1]
            ra = r_aligned[y0:y1, x0:x1]
            # Skip completely flat uniform empty background patches
            if float(sg.std()) < 2.0 and float(rg.std()) < 2.0 and float(np.abs(ra - sa).mean()) < 2.0:
                continue
            ssim = _compute_ssim_windowed(sg.astype(np.float32), rg.astype(np.float32))
            p_es = full_e_src[y0:y1, x0:x1]
            p_er = full_e_ren[y0:y1, x0:x1]
            ns, nr = int(p_es.sum()), int(p_er.sum())
            if ns < 20 and nr < 20:
                edge_m: dict[str, float | bool] = {"has_edges": False, "edge_f1": 1.0, "p95_shift": 0.0}
            elif ns == 0 or nr == 0:
                edge_m = {"has_edges": True, "edge_f1": 0.0, "p95_shift": 99.0}
            else:
                sd = full_d_to_ren[y0:y1, x0:x1][p_es]
                rd = full_d_to_src[y0:y1, x0:x1][p_er]
                rec = float((sd <= 1.5).mean())
                prec = float((rd <= 1.5).mean())
                ef1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
                p95 = float(max(np.percentile(sd, 95), np.percentile(rd, 95)))
                edge_m = {"has_edges": True, "edge_f1": round(ef1, 4), "p95_shift": round(p95, 2)}
            mae = float(np.abs(ra - sa).mean())
            # Suppress Canny edge & low-variance SSIM false alarms on visually near-identical faint background grids
            if mae < 3.0 and (ssim >= 0.95 or max(float(sg.std()), float(rg.std())) < 6.0):
                edge_m = {"has_edges": False, "edge_f1": 1.0, "p95_shift": 0.0}
                ssim = max(ssim, 0.98)
            # Map bbox back to original source pixel coordinates
            ox0 = int(round(x0 / scale))
            oy0 = int(round(y0 / scale))
            ow = max(1, int(round((x1 - x0) / scale)))
            oh = max(1, int(round((y1 - y0) / scale)))
            severity = (1.0 - ssim) * 2.0 + (1.0 - float(edge_m["edge_f1"])) * 2.0 + float(edge_m["p95_shift"]) * 0.2
            patches.append(
                {
                    "id": f"hotspot-r{row + 1}c{col + 1}",
                    "bbox": [ox0, oy0, ow, oh],
                    "ssim": round(ssim, 4),
                    "edge_f1": float(edge_m["edge_f1"]),
                    "p95_shift": float(edge_m["p95_shift"]),
                    "mae": round(mae, 2),
                    "has_edges": bool(edge_m["has_edges"]),
                    "severity": round(severity, 4),
                }
            )

    patches.sort(key=lambda item: float(item["severity"]), reverse=True)
    hotspots = patches[:top_k_hotspots]

    patch_issues: list[str] = []
    worst_ssim = min((float(p["ssim"]) for p in patches), default=1.0)
    worst_edge_f1 = min((float(p["edge_f1"]) for p in patches if p["has_edges"]), default=1.0)
    worst_p95_shift = max((float(p["p95_shift"]) for p in patches if p["has_edges"]), default=0.0)

    if global_shift > cfg["max_shift_px"]:
        patch_issues.append(f"Global artwork shift={global_shift:.1f}px (> {cfg['max_shift_px']:.1f}px)")

    for p in hotspots:
        p_reasons: list[str] = []
        if float(p["ssim"]) < cfg["patch_min_ssim"]:
            p_reasons.append(f"SSIM={p['ssim']:.3f}")
        if p["has_edges"] and float(p["edge_f1"]) < cfg["patch_min_edge_f1"]:
            p_reasons.append(f"EdgeF1={p['edge_f1']:.3f}")
        if p["has_edges"] and float(p["p95_shift"]) > cfg["patch_max_p95_shift"]:
            p_reasons.append(f"P95Shift={p['p95_shift']:.2f}px")
        if p_reasons:
            bx, by, bw, bh = p["bbox"]  # type: ignore[misc]
            patch_issues.append(
                f"Patch {p['id']} ({bx},{by},{bw},{bh}): " + ", ".join(p_reasons) + f", MAE={p['mae']:.1f}"
            )

    # 2. Anti-omission & ghosting cluster detector (erode 3x3 to ignore harmless 1-2 px AA/kerning jitter)
    diff_mag = np.abs(r_aligned - s_arr).mean(axis=2)
    high_diff = (diff_mag > cfg["omission_diff_thr"]).astype(np.uint8)
    eroded = cv2.erode(high_diff, np.ones((3, 3), np.uint8), iterations=1)
    num_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(eroded, connectivity=8)
    min_area_eval = max(int(cfg["omission_min_px"] * (scale**2)), 20)
    omissions: list[dict[str, object]] = []
    for idx in range(1, num_labels):
        area_eval = int(stats[idx, cv2.CC_STAT_AREA])
        if area_eval < min_area_eval:
            continue
        cx = int(round(stats[idx, cv2.CC_STAT_LEFT] / scale))
        cy = int(round(stats[idx, cv2.CC_STAT_TOP] / scale))
        cw = max(1, int(round(stats[idx, cv2.CC_STAT_WIDTH] / scale)))
        ch = max(1, int(round(stats[idx, cv2.CC_STAT_HEIGHT] / scale)))
        area_src = int(round(area_eval / max(1e-6, scale**2)))
        omissions.append({"bbox": [cx, cy, cw, ch], "area_px": area_src})

    omissions.sort(key=lambda item: int(item["area_px"]), reverse=True)
    for idx, om in enumerate(omissions[:5]):
        bx, by, bw, bh = om["bbox"]  # type: ignore[misc]
        patch_issues.append(f"Omission/Drift cluster #{idx + 1} at ({bx},{by},{bw},{bh}), area={om['area_px']} px^2")

    return {
        "global_shift_px": global_shift,
        "grid": [gx, gy],
        "worst_ssim": round(worst_ssim, 4),
        "worst_edge_f1": round(worst_edge_f1, 4),
        "worst_p95_shift": round(worst_p95_shift, 2),
        "hotspots": hotspots,
        "omissions": omissions[:10],
        "issues": patch_issues,
    }


def save_audit_sheet(
    src_rgb: Image.Image,
    ren_rgb: Image.Image,
    audit_items: list[dict[str, object]],
    out_path: str,
    panel_h: int = 240,
) -> str | None:
    """Build a side-by-side 200-300% visual audit contact sheet (Original | Output | Diff Heatmap)."""
    if not audit_items:
        return None
    sw, sh = src_rgb.size
    rw, rh = ren_rgb.size
    header_h = 28
    pad = 8
    divider_w = 4

    rows_imgs: list[Image.Image] = []
    max_row_w = 0

    for item in audit_items:
        bx, by, bw, bh = [int(v) for v in item["bbox"]]  # type: ignore[index]
        x0 = max(0, min(sw - 1, bx))
        y0 = max(0, min(sh - 1, by))
        x1 = max(x0 + 1, min(sw, bx + bw))
        y1 = max(y0 + 1, min(sh, by + bh))

        s_crop = src_rgb.crop((x0, y0, x1, y1))
        rx0 = max(0, min(rw - 1, int(round(x0 / sw * rw))))
        ry0 = max(0, min(rh - 1, int(round(y0 / sh * rh))))
        rx1 = max(rx0 + 1, min(rw, int(round(x1 / sw * rw))))
        ry1 = max(ry0 + 1, min(rh, int(round(y1 / sh * rh))))
        r_crop = ren_rgb.crop((rx0, ry0, rx1, ry1)).resize(s_crop.size, Image.Resampling.BILINEAR)

        s_arr = np.array(s_crop, dtype=np.float32)
        r_arr = np.array(r_crop, dtype=np.float32)
        diff_mag = np.abs(r_arr - s_arr).mean(axis=2)
        heat_arr = (s_arr * 0.35 + 255.0 * 0.65).astype(np.uint8)
        heat_arr[diff_mag > 22.0] = np.array([255, 0, 64], dtype=np.uint8)
        heat_im = Image.fromarray(heat_arr, mode="RGB")

        cw, ch = s_crop.size
        zoom = min(3.0, panel_h / max(1.0, float(ch)))
        pw = max(120, min(420, int(round(cw * zoom))))
        ph = max(90, min(panel_h, int(round(ch * zoom))))
        resamp = Image.Resampling.NEAREST if zoom >= 1.5 else Image.Resampling.LANCZOS

        s_vis = s_crop.resize((pw, ph), resamp)
        r_vis = r_crop.resize((pw, ph), resamp)
        h_vis = heat_im.resize((pw, ph), resamp)

        row_w = pw * 3 + divider_w * 2
        row_im = Image.new("RGB", (row_w, header_h + ph), (32, 36, 44))
        draw = ImageDraw.Draw(row_im)
        status_ok = bool(item.get("passed", True))
        bar_col = (26, 110, 60) if status_ok else (176, 36, 48)
        draw.rectangle((0, 0, row_w, header_h), fill=bar_col)
        tag = "PASS" if status_ok else "FAIL"
        lbl = (
            f"[{tag}] {item['id']} ({x0},{y0},{x1 - x0},{y1 - y0}) | "
            f"SSIM={item.get('ssim', 0):.3f} EdgeF1={item.get('edge_f1', 0):.3f} "
            f"P95Shift={item.get('p95_shift', 0):.2f}px MAE={item.get('mae', 0):.1f}"
        )
        draw.text((8, 7), lbl, fill=(255, 255, 255))
        row_im.paste(s_vis, (0, header_h))
        row_im.paste(r_vis, (pw + divider_w, header_h))
        row_im.paste(h_vis, (pw * 2 + divider_w * 2, header_h))
        rows_imgs.append(row_im)
        max_row_w = max(max_row_w, row_w)

    total_h = sum(im.height + pad for im in rows_imgs) + pad
    sheet = Image.new("RGB", (max_row_w + pad * 2, total_h), (240, 242, 245))
    y_cursor = pad
    for rim in rows_imgs:
        sheet.paste(rim, (pad, y_cursor))
        y_cursor += rim.height + pad

    parent = os.path.dirname(os.path.abspath(out_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    sheet.save(out_path, format="PNG")
    return out_path


def _crop_to_aspect(img: Image.Image, target_ar: float) -> tuple[Image.Image, int, int]:
    """Center-crop img to target_ar and return (cropped_img, offset_x, offset_y)."""
    w, h = img.size
    cur_ar = w / max(1.0, float(h))
    if cur_ar > target_ar:
        new_w = max(1, int(round(h * target_ar)))
        ox = (w - new_w) // 2
        return img.crop((ox, 0, ox + new_w, h)), ox, 0
    new_h = max(1, int(round(w / max(1e-6, target_ar))))
    oy = (h - new_h) // 2
    return img.crop((0, oy, w, oy + new_h)), 0, oy


def _shift_and_clip_box(
    box: tuple[int, int, int, int] | list[int],
    dx: int,
    dy: int,
    max_w: int,
    max_h: int,
) -> tuple[int, int, int, int] | None:
    """Shift a box by (dx, dy) and clip to [0..max_w, 0..max_h]; return None if completely outside."""
    bx, by, bw, bh = int(box[0]), int(box[1]), int(box[2]), int(box[3])
    x0 = max(0, min(max_w, bx + dx))
    y0 = max(0, min(max_h, by + dy))
    x1 = max(0, min(max_w, bx + bw + dx))
    y1 = max(0, min(max_h, by + bh + dy))
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def align_aspect_pair(
    src_rgb: Image.Image,
    ren_rgb: Image.Image,
    fit_mode: str = "auto",
    protected_regions: list[dict[str, object]] | None = None,
    ignore_regions: list[tuple[int, int, int, int]] | None = None,
) -> tuple[
    Image.Image,
    Image.Image,
    list[dict[str, object]],
    list[tuple[int, int, int, int]],
    str,
]:
    """Align source and rendered images when aspect ratios differ (e.g. 3:4 source -> A1 paper).

    Under 'contain', crops the centered active artwork area out of ren_rgb matching src_rgb's aspect ratio.
    Under 'cover', crops the centered visible area out of src_rgb matching ren_rgb's aspect ratio and shifts boxes.
    Under 'auto', picks whichever alignment yields lower thumbnail MAE.
    """
    prot_list = list(protected_regions or [])
    ign_list = list(ignore_regions or [])
    src_ar = src_rgb.width / max(1.0, float(src_rgb.height))
    ren_ar = ren_rgb.width / max(1.0, float(ren_rgb.height))
    if abs(src_ar - ren_ar) / max(src_ar, ren_ar) <= 0.02:
        return src_rgb, ren_rgb, prot_list, ign_list, "exact"

    mode = fit_mode.strip().lower()
    if mode not in ("auto", "contain", "cover"):
        mode = "auto"

    ren_contain, _, _ = _crop_to_aspect(ren_rgb, src_ar)
    src_cover, sx0, sy0 = _crop_to_aspect(src_rgb, ren_ar)

    if mode == "auto":

        def _thumb_mae(a: Image.Image, b: Image.Image) -> float:
            th_w = 256
            th_h = max(32, int(round(256.0 * a.height / max(1.0, float(a.width)))))
            aa = np.array(a.resize((th_w, th_h), Image.Resampling.BILINEAR), dtype=np.float32)
            bb = np.array(b.resize((th_w, th_h), Image.Resampling.BILINEAR), dtype=np.float32)
            return float(np.abs(aa - bb).mean())

        mode = "contain" if _thumb_mae(src_rgb, ren_contain) <= _thumb_mae(src_cover, ren_rgb) else "cover"

    if mode == "contain":
        return src_rgb, ren_contain, prot_list, ign_list, "contain"

    # mode == "cover": shift protected & ignored boxes into the visible center-cropped source coordinates
    vis_w, vis_h = src_cover.size
    shifted_prot: list[dict[str, object]] = []
    for reg in prot_list:
        clipped = _shift_and_clip_box(reg["bbox"], -sx0, -sy0, vis_w, vis_h)  # type: ignore[arg-type]
        if clipped is not None:
            shifted_prot.append({**reg, "bbox": list(clipped)})
    shifted_ign: list[tuple[int, int, int, int]] = []
    for box in ign_list:
        clipped = _shift_and_clip_box(box, -sx0, -sy0, vis_w, vis_h)
        if clipped is not None:
            shifted_ign.append(clipped)
    return src_cover, ren_rgb, shifted_prot, shifted_ign, "cover"


def verify_rendered_pair(
    source_image: str | Image.Image,
    rendered_image: str | Image.Image,
    profile: str = "svg",
    protected_regions: list[dict[str, object]] | None = None,
    ignore_diecut: bool = False,
    ignore_regions: list[tuple[int, int, int, int]] | None = None,
    fit_mode: str = "auto",
    check_qr: bool = True,
    audit_out: str | None = None,
) -> dict[str, object]:
    """Run unified print fidelity verification on (source_image, rendered_image).

    Args:
        source_image: Original high-resolution source raster path or PIL Image.
        rendered_image: Rendered SVG preview, upscaled master, or CMYK PDF TrimBox proof.
        profile: Calibration profile ('svg', 'raster', or 'cmyk-pdf').
        protected_regions: Optional list of {'id': str, 'bbox': [x, y, w, h]} brand/CIS lockups.
        ignore_diecut: Mask out intentional magenta die-cut lines outside artwork on white margins.
        ignore_regions: Optional list of (x, y, w, h) source boxes to exclude (e.g. intentionally removed watermarks).
        fit_mode: Aspect-ratio alignment mode ('auto', 'contain', or 'cover') when source and output ratios differ.
        check_qr: Run QR payload parity check when source contains QR code(s).
        audit_out: Optional path to save the side-by-side 200-300% audit contact sheet PNG.

    Returns:
        Structured report dict with passed status, protected region results, fine-grid results,
        omission clusters, QR parity result, and audit sheet path.
    """
    cfg = PROFILES.get(profile, PROFILES["svg"])
    raw_src_rgb = _load_rgb_composited(source_image)
    raw_ren_rgb = _load_rgb_composited(rendered_image)
    src_rgb, ren_rgb, eff_protected, eff_ignored, resolved_fit = align_aspect_pair(
        raw_src_rgb,
        raw_ren_rgb,
        fit_mode=fit_mode,
        protected_regions=protected_regions,
        ignore_regions=ignore_regions,
    )

    protected_results: list[dict[str, object]] = []
    issues: list[str] = []
    for reg in eff_protected:
        res = evaluate_protected_region(src_rgb, ren_rgb, reg, cfg)
        protected_results.append(res)
        if not res["passed"]:
            issues.append(f"Protected region '{res['id']}' {tuple(res['bbox'])}: " + "; ".join(res["reasons"]))

    grid_res = scan_fine_grid_and_omissions(
        src_rgb,
        ren_rgb,
        cfg,
        ignore_diecut=ignore_diecut,
        ignore_regions=eff_ignored,
        top_k_hotspots=3,
    )
    issues.extend(list(grid_res["issues"]))  # type: ignore[arg-type]

    qr_res: dict[str, object] | None = None
    if check_qr:
        expected_qr_ref: str | dict[str, object]
        if isinstance(source_image, str) and resolved_fit == "exact":
            expected_qr_ref = source_image
        else:
            expected_qr_ref = {
                "width": src_rgb.width,
                "height": src_rgb.height,
                "qr_codes": inspect_image.detect_qr_codes_detailed(src_rgb),
            }
        qr_res = inspect_image.verify_qr_parity(ren_rgb, expected_qr_ref, actual_is_trimmed=True)
        if not qr_res["passed"]:
            issues.append("QR payload parity check failed")

    # Assemble visual audit sheet rows: all protected regions + auto-discovered Top-3 hotspots
    audit_rows: list[dict[str, object]] = list(protected_results)
    for hp in grid_res["hotspots"]:  # type: ignore[union-attr]
        hp_passed = (
            float(hp["ssim"]) >= cfg["patch_min_ssim"]
            and (not hp["has_edges"] or float(hp["edge_f1"]) >= cfg["patch_min_edge_f1"])
            and (not hp["has_edges"] or float(hp["p95_shift"]) <= cfg["patch_max_p95_shift"])
        )
        audit_rows.append({**hp, "passed": hp_passed})

    saved_audit = save_audit_sheet(src_rgb, ren_rgb, audit_rows, audit_out) if audit_out else None
    passed = len(issues) == 0

    return {
        "passed": passed,
        "profile": profile,
        "aspect_fit": resolved_fit,
        "protected_regions": protected_results,
        "fine_grid": grid_res,
        "qr_parity": qr_res,
        "issues": issues,
        "audit_sheet": saved_audit,
    }


def format_verification_report(report: dict[str, object]) -> list[str]:
    """Format concise human- and agent-readable verification lines."""
    fg: dict[str, object] = report["fine_grid"]  # type: ignore[assignment]
    protected: list[dict[str, object]] = list(report["protected_regions"])  # type: ignore[arg-type]
    status = "PASS" if report["passed"] else "FAIL"
    fit_tag = report.get("aspect_fit")
    fit_str = f" | fit={fit_tag}" if fit_tag and fit_tag != "exact" else ""
    lines = [
        f"[Print Verify {status}] profile={report['profile']}{fit_str} | "
        f"WorstPatch SSIM={fg['worst_ssim']:.3f} EdgeF1={fg['worst_edge_f1']:.3f} "
        f"P95Shift={fg['worst_p95_shift']:.2f}px | "
        f"Protected={len(protected)} | Omissions={len(fg['omissions'])}"
    ]
    if report.get("audit_sheet"):
        lines.append(f"  Audit Sheet: {report['audit_sheet']}")
    for issue in report["issues"]:  # type: ignore[union-attr]
        lines.append(f"  - {issue}")
    return lines


def verify_print_deliverable(
    source_path: str,
    deliverable_path: str,
    profile: str = "auto",
    protect_manifest: str | None = None,
    protect_regions: list[str] | None = None,
    ignore_diecut: bool = False,
    ignore_regions: list[str] | None = None,
    fit_mode: str = "auto",
    audit_out: str | None = None,
    json_out: str | None = None,
) -> dict[str, object]:
    """Verify any print deliverable (.pdf, .svg, or raster image) end-to-end against source_path."""
    ext = os.path.splitext(deliverable_path)[1].lower()
    if profile == "auto":
        if ext == ".pdf":
            resolved_profile = "cmyk-pdf"
        elif ext == ".svg":
            resolved_profile = "svg"
        else:
            resolved_profile = "raster"
    else:
        resolved_profile = profile

    src_rgb = _load_rgb_composited(source_path)
    regions = load_protected_regions(protect_manifest, protect_regions)
    parsed_ignores = [parse_ignore_region_arg(spec) for spec in (ignore_regions or [])]

    with tempfile.TemporaryDirectory() as tmp:
        if ext == ".pdf":
            proof_png = os.path.join(tmp, "pdf_trim_proof.png")
            ren_rgb = render_cmyk_pdf_trimbox(deliverable_path, proof_png)
        elif ext == ".svg":
            ren_rgb = render_svg_to_rgb(deliverable_path, src_rgb.width, src_rgb.height)
        else:
            ren_rgb = _load_rgb_composited(deliverable_path)

        report = verify_rendered_pair(
            source_image=src_rgb,
            rendered_image=ren_rgb,
            profile=resolved_profile,
            protected_regions=regions,
            ignore_diecut=ignore_diecut,
            ignore_regions=parsed_ignores,
            fit_mode=fit_mode,
            check_qr=True,
            audit_out=audit_out,
        )

    if json_out:
        parent = os.path.dirname(os.path.abspath(json_out))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Verify SVG, upscaled raster, or final CMYK PDF/X-1a fidelity against source artwork."
    )
    parser.add_argument("--source", required=True, help="Path to original high-resolution source raster image")
    parser.add_argument("--output", required=True, help="Path to deliverable (.pdf, .svg, or rendered .png/.jpg)")
    parser.add_argument(
        "--profile",
        choices=["auto", "svg", "raster", "cmyk-pdf"],
        default="auto",
        help="Verification calibration profile (default: auto from output extension)",
    )
    parser.add_argument(
        "--protect-manifest",
        default=None,
        help="Optional JSON manifest of protected CIS/Logo bounding boxes from trace_region.py",
    )
    parser.add_argument(
        "--protect-region",
        action="append",
        default=[],
        help="Explicit protected CIS/Logo box as x,y,w,h[:label] (repeatable)",
    )
    parser.add_argument(
        "--ignore-diecut",
        action="store_true",
        help="Ignore intentional magenta die-cut contour strokes outside artwork on light margins",
    )
    parser.add_argument(
        "--ignore-region",
        action="append",
        default=[],
        help="Explicit source-pixel exclusion box as x,y,w,h[:label] (e.g. removed AI watermark corner; repeatable)",
    )
    parser.add_argument(
        "--fit",
        choices=["auto", "contain", "cover"],
        default="auto",
        help="Cross-aspect alignment mode when output paper ratio differs from source (default: auto)",
    )
    parser.add_argument(
        "--audit-out",
        default=None,
        help="Output path for 200-300%% side-by-side audit contact sheet PNG",
    )
    parser.add_argument("--json", dest="json_out", default=None, help="Optional JSON report path")
    parser.add_argument(
        "--warn-only",
        action="store_true",
        help="Exit 0 even on verification failure (useful when driving an iterative agent fix loop)",
    )
    args = parser.parse_args()

    default_audit = args.audit_out or (os.path.splitext(args.output)[0] + "_audit_sheet.png")
    report = verify_print_deliverable(
        source_path=args.source,
        deliverable_path=args.output,
        profile=args.profile,
        protect_manifest=args.protect_manifest,
        protect_regions=args.protect_region,
        ignore_diecut=args.ignore_diecut,
        ignore_regions=args.ignore_region,
        fit_mode=args.fit,
        audit_out=default_audit,
        json_out=args.json_out,
    )
    for line in format_verification_report(report):
        print(line)
    if not report["passed"] and not args.warn_only:
        sys.exit(2)


if __name__ == "__main__":
    main()
