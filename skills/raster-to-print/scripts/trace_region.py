"""Trace logos, icons, display typography, or QR regions into pure vector SVG <path> elements.

Features:
- RGBA-aware and gradient-aware background removal (flat median or robust 2D border plane fit).
- Adaptive 50% contrast threshold with low-gradient pastel fill protection.
- Automatic sub-pixel supersampling (2x/4x) for small logos and thin typography.
- Sub-pixel physical stroke width estimation (distance transform) with Traceability WARN (< 2.8 px).
- Deterministic resvg-py fidelity verification (IoU, AreaRatio, intersection Color MAE)
  with single-pass auto-calibration and optional 3-panel diff heatmap output.
"""

import argparse
import html
import io
import json
import math
import os
import re
import sys

import numpy as np
from PIL import Image

MIN_TRACE_STROKE_PX = 2.8


def build_mask(arr: np.ndarray, mode: str) -> np.ndarray:
    """Create a binary foreground mask from an RGB array."""
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    if mode == "dark":
        gray = 0.299 * r + 0.587 * g + 0.114 * b
        return (gray < 110).astype(np.float32)
    if mode == "blue-cyan":
        return ((b - r) > 50).astype(np.float32)
    gray = 0.299 * r + 0.587 * g + 0.114 * b
    return (gray < 235).astype(np.float32)


def trace_contours_to_svg(
    mask: np.ndarray,
    offset_x: int,
    offset_y: int,
    fill: str,
    tolerance: float,
    smooth: bool,
) -> str:
    """Trace a binary mask into an SVG <path> string."""
    from skimage import measure

    padded = np.pad(mask.astype(np.float32), 2, mode="constant", constant_values=0)
    contours = measure.find_contours(padded, 0.5)
    paths = []
    for c in contours:
        pts = c[:, ::-1] - 2.0
        simp = measure.approximate_polygon(pts, tolerance=tolerance)
        if len(simp) < 4:
            continue
        d = [f"M{offset_x + simp[0][0]:.2f},{offset_y + simp[0][1]:.2f}"]
        if smooth:
            for i in range(1, len(simp) - 1):
                x1, y1 = offset_x + simp[i][0], offset_y + simp[i][1]
                x2, y2 = offset_x + simp[i + 1][0], offset_y + simp[i + 1][1]
                mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                d.append(f"Q{x1:.2f},{y1:.2f} {mx:.2f},{my:.2f}")
        else:
            for p in simp[1:]:
                d.append(f"L{offset_x + p[0]:.2f},{offset_y + p[1]:.2f}")
        d.append("Z")
        paths.append("".join(d))
    if not paths:
        return ""
    return f'<path d="{"".join(paths)}" fill="{fill}" fill-rule="evenodd"/>'


def choose_supersample_scale(width: int, height: int) -> int:
    """Select an automatic upscaling factor (1x, 2x, or 4x) capped to keep tracing fast."""
    short_edge = min(width, height)
    long_edge = max(width, height)
    scale = 4 if short_edge < 250 else (2 if short_edge < 500 else 1)
    while scale > 1 and long_edge * scale > 6000:
        scale //= 2
    return max(1, scale)


def estimate_stroke_width(fg_mask: np.ndarray, scale: int = 1) -> float:
    """Estimate typical physical stroke width in source pixels via Euclidean distance transform ridges."""
    if not fg_mask.any():
        return 0.0
    try:
        from scipy import ndimage

        dt = ndimage.distance_transform_edt(fg_mask)
        local_max = ndimage.maximum_filter(dt, size=3)
    except ImportError:
        import cv2

        dt = cv2.distanceTransform(fg_mask.astype(np.uint8), cv2.DIST_L2, 5)
        local_max = cv2.dilate(dt, np.ones((3, 3), np.uint8))

    ridges = dt[fg_mask & (dt >= local_max - 1e-4) & (dt > 0.5)]
    if ridges.size == 0:
        ridges = dt[fg_mask]
    return float(2.0 * np.median(ridges) / max(1, scale))


def estimate_bg_surface(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, bool]:
    """Estimate background RGB surface: flat median for solid backgrounds, robust 2D plane fit for gradients."""
    h, w = rgb.shape[:2]
    border = np.concatenate([rgb[0, :], rgb[-1, :], rgb[:, 0], rgb[:, -1]], axis=0)
    bg_rgb = np.median(border, axis=0)
    border_std = float(np.std(border, axis=0).max())
    if border_std < 8.0:
        return np.broadcast_to(bg_rgb[None, None, :], rgb.shape).copy(), bg_rgb, False

    xs_h = np.arange(w, dtype=np.float32)
    ys_v = np.arange(h, dtype=np.float32)
    bx = np.concatenate([xs_h, xs_h, np.zeros(h, dtype=np.float32), np.full(h, w - 1, dtype=np.float32)])
    by = np.concatenate([np.zeros(w, dtype=np.float32), np.full(w, h - 1, dtype=np.float32), ys_v, ys_v])
    design = np.stack([bx, by, np.ones_like(bx)], axis=1)

    # Initial fit and 1-step outlier trimming so stray elements touching the border do not skew the gradient plane
    init_pred = np.zeros_like(border)
    for ch in range(3):
        coef, *_ = np.linalg.lstsq(design, border[:, ch], rcond=None)
        init_pred[:, ch] = design @ coef
    res = np.linalg.norm(border - init_pred, axis=1)
    med_res = float(np.median(res))
    inliers = res <= max(18.0, med_res * 2.5 + 6.0)
    if int(inliers.sum()) < 6:
        inliers = np.ones(len(border), dtype=bool)

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    bg_surface = np.zeros_like(rgb)
    for ch in range(3):
        coef, *_ = np.linalg.lstsq(design[inliers], border[inliers, ch], rcond=None)
        bg_surface[:, :, ch] = np.clip(coef[0] * xx + coef[1] * yy + coef[2], 0.0, 255.0)
    return bg_surface, bg_rgb, True


def _label_connected_4(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """Label 4-connected foreground regions using scipy.ndimage or OpenCV fallback."""
    try:
        from scipy import ndimage

        structure = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=np.int32)
        labels, num = ndimage.label(mask, structure=structure)
        return labels, int(num)
    except ImportError:
        import cv2

        num, labels = cv2.connectedComponents(mask.astype(np.uint8), connectivity=4)
        return labels, int(num - 1)


def _floodfill_exterior_bg(bg_candidate: np.ndarray) -> np.ndarray:
    """Return boolean mask of bg_candidate pixels connected to the outer image border."""
    labels, num = _label_connected_4(bg_candidate)
    if num <= 0:
        return np.zeros_like(bg_candidate, dtype=bool)
    border_labels = np.unique(np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]]))
    border_labels = border_labels[border_labels > 0]
    if border_labels.size == 0:
        return np.zeros_like(bg_candidate, dtype=bool)
    return np.isin(labels, border_labels)


def _remove_tiny_speckles(fg_mask: np.ndarray, min_area: int = 3) -> np.ndarray:
    """Drop isolated tiny noise specks without eroding thin strokes or rings."""
    if min_area <= 1 or not fg_mask.any():
        return fg_mask
    labels, num = _label_connected_4(fg_mask)
    if num <= 1:
        return fg_mask
    counts = np.bincount(labels.ravel())
    counts[0] = 0
    if int(counts.max()) < min_area:
        return fg_mask
    keep = counts >= min_area
    return keep[labels]


def extract_bg_and_mask(
    crop_rgba: Image.Image,
    threshold_scale: float = 1.0,
    bg_mode: str = "floodfill",
    bg_threshold: float = 8.0,
) -> tuple[np.ndarray, np.ndarray, float, bool, bool]:
    """Build an adaptive foreground mask with border flood-fill or global contrast thresholding.

    For solid backgrounds in ``floodfill`` mode (default), exterior background is flooded
    inward from image borders so interior white highlights (eyes, reflections) and pale
    foreground edges (such as cream tones near white) are preserved. Anti-aliased high-gradient
    outer fringes are still trimmed cleanly so thin text strokes keep accurate width.

    Args:
        crop_rgba: Cropped RGBA PIL image containing foreground graphics.
        threshold_scale: Multiplier applied to the adaptive contrast threshold.
        bg_mode: Background removal strategy (``floodfill`` or ``global``).
        bg_threshold: Euclidean RGB distance ceiling for exterior flood-fill background.

    Returns:
        A tuple of (fg_mask, bg_rgb, threshold, is_transparent_bg, is_gradient_bg).
    """
    arr_rgba = np.array(crop_rgba.convert("RGBA"), dtype=np.float32)
    rgb = arr_rgba[:, :, :3]
    alpha = arr_rgba[:, :, 3]

    border_alpha = np.concatenate([alpha[0, :], alpha[-1, :], alpha[:, 0], alpha[:, -1]], axis=0)
    if float(np.median(border_alpha)) < 128.0:
        thr = float(np.clip(128.0 * threshold_scale, 32.0, 224.0))
        fg_mask = alpha >= thr
        fg_pixels = rgb[fg_mask]
        mean_lum = float(fg_pixels.mean()) if fg_pixels.size > 0 else 0.0
        bg_rgb = np.array([32.0, 32.0, 32.0] if mean_lum > 200.0 else [255.0, 255.0, 255.0], dtype=np.float32)
        return fg_mask, bg_rgb, thr, True, False

    bg_surface, bg_rgb, is_grad = estimate_bg_surface(rgb)
    dist = np.linalg.norm(rgb - bg_surface, axis=2)

    fg_candidates = dist[dist > 24.0]
    fg_ref = float(np.percentile(fg_candidates, 90)) if fg_candidates.size > 0 else 128.0
    base_thr = float(np.clip(fg_ref * 0.48, 32.0, 160.0))
    thr = float(np.clip(base_thr * threshold_scale, 24.0, 220.0))

    gx = np.abs(np.diff(rgb, axis=1, prepend=rgb[:, :1, :])).mean(axis=2)
    gy = np.abs(np.diff(rgb, axis=0, prepend=rgb[:1, :, :])).mean(axis=2)
    grad = gx + gy

    if bg_mode == "floodfill" and not is_grad:
        eff_bg_thr = float(np.clip(bg_threshold * threshold_scale, 2.0, 60.0))
        # Flood exterior flat background and high-gradient AA fringes, while stopping at pale fills
        bg_cand = (dist <= eff_bg_thr) | ((dist <= thr) & (grad >= 15.0))
        ext_bg = _floodfill_exterior_bg(bg_cand)
        fg_mask = _remove_tiny_speckles(~ext_bg, min_area=3)
        return fg_mask, bg_rgb, thr, False, False

    # Global contrast mode (or gradient background plane removal)
    pastel_dist_thr = max(40.0, 40.0 * threshold_scale)
    fg_mask = (dist > thr) | ((dist > pastel_dist_thr) & (grad < 3.5))
    return fg_mask, bg_rgb, thr, False, is_grad


def save_three_panel_diff(orig_rgb: np.ndarray, ren_rgb: np.ndarray, out_path: str) -> None:
    """Save a 3-panel comparison image: Original | Vector Render | Red Diff Heatmap."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    h = orig_rgb.shape[0]
    diff_mag = np.abs(ren_rgb - orig_rgb).mean(axis=2)

    heat = (orig_rgb * 0.35 + 255.0 * 0.65).astype(np.uint8)
    heat[diff_mag > 20.0] = np.array([255, 0, 64], dtype=np.uint8)

    divider = np.full((h, 4, 3), 180, dtype=np.uint8)
    panel = np.concatenate(
        [
            np.clip(orig_rgb, 0, 255).astype(np.uint8),
            divider,
            np.clip(ren_rgb, 0, 255).astype(np.uint8),
            divider,
            heat,
        ],
        axis=1,
    )
    Image.fromarray(panel, mode="RGB").save(out_path)


def verify_trace_fidelity(
    crop_rgba: Image.Image,
    svg_markup: str,
    offset_x: int,
    offset_y: int,
    bg_rgb: np.ndarray,
    threshold: float,
    is_transparent_bg: bool,
    is_gradient_bg: bool = False,
    diff_out: str | None = None,
) -> dict[str, float | bool] | None:
    """Render traced SVG back to pixels via resvg-py and measure fidelity against the source crop."""
    try:
        import resvg_py
    except ImportError:
        return None

    w, h = crop_rgba.size
    orig_rgba = np.array(crop_rgba.convert("RGBA"), dtype=np.float32)
    orig_alpha = orig_rgba[:, :, 3] / 255.0
    orig_rgb = orig_rgba[:, :, :3] * orig_alpha[:, :, None] + bg_rgb[None, None, :] * (1.0 - orig_alpha[:, :, None])

    if is_transparent_bg or is_gradient_bg:
        full_svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
            f'viewBox="{offset_x} {offset_y} {w} {h}">{svg_markup}</svg>'
        )
        png_bytes = resvg_py.svg_to_bytes(svg_string=full_svg, width=w, height=h)
        ren_rgba = np.array(Image.open(io.BytesIO(bytes(png_bytes))).convert("RGBA"), dtype=np.float32)
        ren_alpha = ren_rgba[:, :, 3] / 255.0
        if is_gradient_bg:
            bg_surface_1x, _, _ = estimate_bg_surface(orig_rgb)
            ren_rgb = ren_rgba[:, :, :3] * ren_alpha[:, :, None] + bg_surface_1x * (1.0 - ren_alpha[:, :, None])
            orig_fg = np.linalg.norm(orig_rgb - bg_surface_1x, axis=2) > threshold
            ren_fg = ren_rgba[:, :, 3] >= 128.0
        else:
            ren_rgb = ren_rgba[:, :, :3] * ren_alpha[:, :, None] + bg_rgb[None, None, :] * (1.0 - ren_alpha[:, :, None])
            orig_fg = orig_rgba[:, :, 3] >= 128.0
            ren_fg = ren_rgba[:, :, 3] >= 128.0
    else:
        bg_hex = f"#{int(round(bg_rgb[0])):02x}{int(round(bg_rgb[1])):02x}{int(round(bg_rgb[2])):02x}"
        full_svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
            f'viewBox="{offset_x} {offset_y} {w} {h}">'
            f'<rect x="{offset_x}" y="{offset_y}" width="{w}" height="{h}" fill="{bg_hex}"/>'
            f"{svg_markup}</svg>"
        )
        png_bytes = resvg_py.svg_to_bytes(svg_string=full_svg, width=w, height=h)
        ren_rgb = np.array(Image.open(io.BytesIO(bytes(png_bytes))).convert("RGB"), dtype=np.float32)
        orig_dist = np.linalg.norm(orig_rgb - bg_rgb, axis=2)
        ren_dist = np.linalg.norm(ren_rgb - bg_rgb, axis=2)
        orig_fg = orig_dist > threshold
        ren_fg = ren_dist > threshold

    inter_mask = np.logical_and(orig_fg, ren_fg)
    union = int(np.logical_or(orig_fg, ren_fg).sum())
    inter = int(inter_mask.sum())
    orig_area = int(orig_fg.sum())
    ren_area = int(ren_fg.sum())

    iou = inter / union if union > 0 else 1.0
    area_ratio = ren_area / orig_area if orig_area > 0 else (1.0 if ren_area == 0 else 9.99)
    # Measure color accuracy over overlapping foreground pixels so 1px edge shifts do not mask true color fidelity
    if inter_mask.any():
        mae = float(np.abs(ren_rgb[inter_mask] - orig_rgb[inter_mask]).mean())
    else:
        mae = float(np.abs(ren_rgb - orig_rgb).mean())

    passed = (iou >= 0.90) and (0.92 <= area_ratio <= 1.08) and (mae <= 18.0)

    if diff_out:
        save_three_panel_diff(orig_rgb, ren_rgb, diff_out)

    return {
        "iou": iou,
        "area_ratio": area_ratio,
        "mae": mae,
        "passed": passed,
    }


def _clean_stray_border_speckles(fg_mask: np.ndarray, scale: int, max_colors: int) -> np.ndarray:
    """Remove tiny border-touching noise flecks (and 1-3 px isolated dust when max_colors <= 2)."""
    if not fg_mask.any():
        return fg_mask
    try:
        from skimage import measure
    except ImportError:
        return fg_mask

    h, w = fg_mask.shape
    labeled = measure.label(fg_mask, connectivity=2)
    props = measure.regionprops(labeled)
    if not props:
        return fg_mask

    max_border_area = max(12 * scale * scale, min(64 * scale * scale, int(0.005 * w * h)))
    min_isolated_area = (4 * scale * scale) if max_colors <= 2 else 0
    cleaned = fg_mask.copy()
    for prop in props:
        min_r, min_c, max_r, max_c = prop.bbox
        touches_border = min_r == 0 or min_c == 0 or max_r >= h or max_c >= w
        if touches_border and prop.area <= max_border_area or min_isolated_area > 0 and prop.area < min_isolated_area:
            cleaned[labeled == prop.label] = False
    return cleaned


def _filter_bg_fill_paths(paths: list[str], bg_rgb: np.ndarray, bg_threshold: float) -> list[str]:
    """Drop traced paths whose solid hex fill color matches the detected flat background."""
    kept: list[str] = []
    tol = max(float(bg_threshold), 10.0)
    for tag in paths:
        m = re.search(r'fill="#([0-9a-fA-F]{6})"', tag)
        if m:
            hx = m.group(1)
            rgb = np.array([int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)], dtype=np.float32)
            if float(np.linalg.norm(rgb - bg_rgb)) <= tol:
                continue
        kept.append(tag)
    return kept


def _run_vtracer_pass(
    crop_rgba: Image.Image,
    offset_x: int,
    offset_y: int,
    max_colors: int,
    scale: int,
    threshold_scale: float,
    sharp: bool = False,
    group_id: str | None = None,
    bg_mode: str = "floodfill",
    bg_threshold: float = 8.0,
) -> tuple[str, np.ndarray, float, bool, bool, np.ndarray]:
    """Execute one vtracer pass at the chosen supersample scale and threshold multiplier."""
    import vtracer

    resample = Image.Resampling.NEAREST if sharp else Image.Resampling.LANCZOS
    if scale > 1:
        work_img = crop_rgba.resize((crop_rgba.width * scale, crop_rgba.height * scale), resample)
    else:
        work_img = crop_rgba
    fg_mask, bg_rgb, thr, is_trans, is_grad = extract_bg_and_mask(
        work_img, threshold_scale=threshold_scale, bg_mode=bg_mode, bg_threshold=bg_threshold
    )
    if not sharp and not is_trans:
        fg_mask = _clean_stray_border_speckles(fg_mask, scale=scale, max_colors=max_colors)

    rgb_work = np.array(work_img.convert("RGB"), dtype=np.float32)
    rgba = np.zeros((work_img.height, work_img.width, 4), dtype=np.uint8)
    rgba[:, :, :3] = rgb_work.astype(np.uint8)
    rgba[:, :, 3] = np.where(fg_mask, 255, 0).astype(np.uint8)

    # Measure stroke width on non-background foreground strokes so enclosed counters do not skew thickness
    if not is_trans and not is_grad:
        stroke_mask = fg_mask & (np.linalg.norm(rgb_work - bg_rgb, axis=2) > bg_threshold)
    else:
        stroke_mask = fg_mask

    cfg = vtracer.Config(
        clustering="color-cluster",
        hierarchical="stacked",
        mode="polygon" if sharp else "spline",
        filter_speckle=max(1, scale) if sharp else 4 * scale,
        color_precision=6,
        layer_difference=16,
        corner_threshold=45 if sharp else 60,
        max_colors=max_colors,
    )
    svg_str = vtracer.convert_pixels(rgba.tobytes(), work_img.width, work_img.height, cfg)
    paths = re.findall(r"<path\b[^>]*/>", svg_str)
    if not sharp and not is_trans and not is_grad:
        paths = _filter_bg_fill_paths(paths, bg_rgb, bg_threshold)
    if not paths:
        return "", bg_rgb, thr, is_trans, is_grad, stroke_mask
    inner = "\n    ".join(paths)
    if scale > 1:
        transform = f"translate({offset_x},{offset_y}) scale({1.0 / scale:.4f})"
    else:
        transform = f"translate({offset_x},{offset_y})"
    id_attr = f' id="{html.escape(group_id, quote=True)}"' if group_id else ""
    return f'<g{id_attr} transform="{transform}">\n    {inner}\n  </g>', bg_rgb, thr, is_trans, is_grad, stroke_mask


def _fidelity_score(metrics: dict[str, float | bool]) -> float:
    """Rank fidelity candidates (passing results always beat failing ones)."""
    bonus = 10.0 if metrics["passed"] else 0.0
    return bonus + float(metrics["iou"]) - 0.5 * abs(float(metrics["area_ratio"]) - 1.0)


def trace_vtracer(
    crop: Image.Image,
    offset_x: int,
    offset_y: int,
    max_colors: int,
    diff_out: str | None = None,
    sharp: bool = False,
    group_id: str | None = None,
    bg_mode: str = "floodfill",
    bg_threshold: float = 8.0,
    upscale: int | None = None,
) -> str:
    """Trace a foreground region with adaptive/gradient removal, auto-supersampling, and fidelity verification."""
    crop_rgba = crop.convert("RGBA")
    scale = max(1, int(upscale)) if upscale is not None else choose_supersample_scale(crop_rgba.width, crop_rgba.height)

    best_svg, best_bg, best_thr, best_trans, best_grad, best_mask = _run_vtracer_pass(
        crop_rgba,
        offset_x,
        offset_y,
        max_colors,
        scale,
        threshold_scale=1.0,
        sharp=sharp,
        group_id=group_id,
        bg_mode=bg_mode,
        bg_threshold=bg_threshold,
    )
    best_metrics = verify_trace_fidelity(
        crop_rgba, best_svg, offset_x, offset_y, best_bg, best_thr, best_trans, best_grad
    )

    # Single-pass auto-calibration if stroke area is too thick or too thin
    if best_metrics and not best_metrics["passed"]:
        retry_scale = None
        if float(best_metrics["area_ratio"]) > 1.08:
            retry_scale = 1.20
        elif float(best_metrics["area_ratio"]) < 0.92:
            retry_scale = 0.80

        if retry_scale is not None:
            cand_svg, cand_bg, cand_thr, cand_trans, cand_grad, cand_mask = _run_vtracer_pass(
                crop_rgba,
                offset_x,
                offset_y,
                max_colors,
                scale,
                threshold_scale=retry_scale,
                sharp=sharp,
                group_id=group_id,
                bg_mode=bg_mode,
                bg_threshold=bg_threshold,
            )
            cand_metrics = verify_trace_fidelity(
                crop_rgba, cand_svg, offset_x, offset_y, cand_bg, cand_thr, cand_trans, cand_grad
            )
            if cand_metrics and _fidelity_score(cand_metrics) > _fidelity_score(best_metrics):
                best_svg, best_bg, best_thr, best_trans, best_grad, best_mask, best_metrics = (
                    cand_svg,
                    cand_bg,
                    cand_thr,
                    cand_trans,
                    cand_grad,
                    cand_mask,
                    cand_metrics,
                )

    stroke_px = estimate_stroke_width(best_mask, scale=scale)
    if 0.0 < stroke_px < MIN_TRACE_STROKE_PX:
        print(
            f"[Traceability WARN] stroke={stroke_px:.1f}px (< {MIN_TRACE_STROKE_PX:.1f}px) — "
            "strokes may be too thin for crisp tracing; consider <text> outlining fallback.",
            file=sys.stderr,
        )

    if best_metrics is None:
        print(
            f"[Logo Fidelity SKIP] resvg-py not installed (stroke={stroke_px:.1f}px); pass --with resvg-py to verify.",
            file=sys.stderr,
        )
        return best_svg

    status = "PASS" if best_metrics["passed"] else "FAIL"
    bg_tag = "grad" if best_grad else ("alpha" if best_trans else "flat")
    print(
        f"[Logo Fidelity {status}] IoU={best_metrics['iou']:.2f} | "
        f"AreaRatio={best_metrics['area_ratio']:.2f} | MAE={best_metrics['mae']:.1f} | "
        f"stroke={stroke_px:.1f}px | scale={scale}x | thr={best_thr:.0f} | bg={bg_tag}",
        file=sys.stderr,
    )

    out_diff = diff_out or (None if best_metrics["passed"] else f"/tmp/trace_diff_{offset_x}_{offset_y}.png")
    if out_diff:
        verify_trace_fidelity(
            crop_rgba,
            best_svg,
            offset_x,
            offset_y,
            best_bg,
            best_thr,
            best_trans,
            best_grad,
            diff_out=out_diff,
        )
        print(f"[Logo Fidelity Diff] Saved 3-panel comparison to {out_diff}", file=sys.stderr)

    return best_svg


def _rgb_to_hex(rgb: np.ndarray | tuple[float, float, float], snap_black: bool = True) -> str:
    """Convert an RGB triplet to #rrggbb, snapping near-black neutral tones to pure 100% K #000000."""
    r = int(np.clip(round(float(rgb[0])), 0, 255))
    g = int(np.clip(round(float(rgb[1])), 0, 255))
    b = int(np.clip(round(float(rgb[2])), 0, 255))
    if snap_black and max(r, g, b) < 48 and (max(r, g, b) - min(r, g, b)) < 20:
        return "#000000"
    return f"#{r:02x}{g:02x}{b:02x}"


def _matrix_to_orthogonal_path(
    matrix: np.ndarray,
    ox: float,
    oy: float,
    cw: float,
    ch: float,
) -> str:
    """Convert a boolean N x N QR matrix into a zero-seam, strictly orthogonal M/H/V/Z SVG path."""
    rows, cols = matrix.shape
    outgoing: dict[tuple[int, int], list[tuple[int, int]]] = {}

    def _add_edge(u: tuple[int, int], v: tuple[int, int]) -> None:
        outgoing.setdefault(u, []).append(v)

    for r in range(rows):
        for c in range(cols):
            if not matrix[r, c]:
                continue
            if r == 0 or not matrix[r - 1, c]:
                _add_edge((c, r), (c + 1, r))
            if c == cols - 1 or not matrix[r, c + 1]:
                _add_edge((c + 1, r), (c + 1, r + 1))
            if r == rows - 1 or not matrix[r + 1, c]:
                _add_edge((c + 1, r + 1), (c, r + 1))
            if c == 0 or not matrix[r, c - 1]:
                _add_edge((c, r + 1), (c, r))

    # Trace non-crossing closed orthogonal loops (prefer right turn at diagonal saddle vertices)
    loops: list[list[tuple[int, int]]] = []
    for start_u in sorted(outgoing.keys()):
        while outgoing.get(start_u):
            v = outgoing[start_u].pop(0)
            pts = [start_u, v]
            prev, cur = start_u, v
            while cur != start_u:
                cands = outgoing.get(cur)
                if not cands:
                    break
                if len(cands) == 1:
                    nxt = cands.pop(0)
                else:
                    dx, dy = cur[0] - prev[0], cur[1] - prev[1]
                    right_dir = (-dy, dx)
                    pick_idx = 0
                    for idx, cand in enumerate(cands):
                        if (cand[0] - cur[0], cand[1] - cur[1]) == right_dir:
                            pick_idx = idx
                            break
                    nxt = cands.pop(pick_idx)
                pts.append(nxt)
                prev, cur = cur, nxt
            if len(pts) >= 4 and pts[0] == pts[-1]:
                # Collapse collinear consecutive grid edges so every segment alternates H and V
                raw_ring = pts[:-1]
                simplified: list[tuple[int, int]] = []
                n_pts = len(raw_ring)
                for idx in range(n_pts):
                    p_prev = raw_ring[(idx - 1) % n_pts]
                    p_cur = raw_ring[idx]
                    p_next = raw_ring[(idx + 1) % n_pts]
                    if (p_prev[0] == p_cur[0] == p_next[0]) or (p_prev[1] == p_cur[1] == p_next[1]):
                        continue
                    simplified.append(p_cur)
                if len(simplified) >= 4:
                    loops.append(simplified)

    cmds: list[str] = []
    for ring in loops:
        x0 = ox + ring[0][0] * cw
        y0 = oy + ring[0][1] * ch
        segs = [f"M{x0:.2f},{y0:.2f}"]
        py = ring[0][1]
        for gx, gy in ring[1:]:
            if gy == py:
                segs.append(f"H{ox + gx * cw:.2f}")
            else:
                segs.append(f"V{oy + gy * ch:.2f}")
            py = gy
        segs.append("Z")
        cmds.append(" ".join(segs))
    return " ".join(cmds)


def _finder_pattern_mask(n: int) -> np.ndarray:
    """Return boolean mask covering the three 7x7 QR corner finder patterns."""
    m = np.zeros((n, n), dtype=bool)
    m[0:7, 0:7] = True
    m[0:7, n - 7 : n] = True
    m[n - 7 : n, 0:7] = True
    return m


def _build_qr_matrix_zxing(
    payload: str,
    ec_level: str | None = None,
    version: int | None = None,
    data_mask: int | None = None,
) -> np.ndarray | None:
    """Generate the exact N x N boolean QR matrix using zxing-cpp built-in Zint encoder."""
    try:
        import zxingcpp  # type: ignore[import-not-found]
    except ImportError:
        return None
    kwargs: dict[str, object] = {}
    if ec_level:
        kwargs["ec_level"] = ec_level.upper()
    if version is not None and version > 0:
        kwargs["version"] = int(version)
    if data_mask is not None and 0 <= data_mask <= 7:
        kwargs["data_mask"] = int(data_mask)
    try:
        bc = zxingcpp.create_barcode(payload, zxingcpp.BarcodeFormat.QRCode, **kwargs)
        mat = np.array(bc.to_image(scale=1, add_quiet_zones=False))
    except Exception:
        return None
    if mat.ndim == 3:
        mat = mat[:, :, 0]
    return mat < 128


def _measure_qr_dark_mask(qr_arr: np.ndarray, mat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute source binary dark mask and estimated background RGB inside the QR symbol box."""
    qh, qw = qr_arr.shape[:2]
    n = mat.shape[0]
    ys = np.clip((np.arange(qh) * n // max(1, qh)), 0, n - 1)
    xs = np.clip((np.arange(qw) * n // max(1, qw)), 0, n - 1)
    mat_px = mat[ys[:, None], xs[None, :]]

    # Sample background color from light outer-ring pixels (excluding central 38% logo zone)
    c0, c1 = int(round(n * 0.31)), int(round(n * 0.69))
    center_px = (ys[:, None] >= c0) & (ys[:, None] < c1) & (xs[None, :] >= c0) & (xs[None, :] < c1)
    light_outer = (~mat_px) & (~center_px)
    if int(light_outer.sum()) >= 32:
        bg_col = np.median(qr_arr[light_outer], axis=0).astype(np.float32)
    else:
        bg_col = np.array([255.0, 255.0, 255.0], dtype=np.float32)

    dist_bg = np.linalg.norm(qr_arr - bg_col[None, None, :], axis=2)
    dark_outer = mat_px & (~center_px)
    if int(dark_outer.sum()) >= 32 and int(light_outer.sum()) >= 32:
        hi = float(np.percentile(dist_bg[dark_outer], 65))
        lo = float(np.percentile(dist_bg[light_outer], 85))
        thr = float(np.clip(0.5 * (hi + lo), 28.0, 160.0))
    else:
        thr = 45.0
    return dist_bg > thr, bg_col


def _analyze_qr_style_and_logo(
    qr_arr: np.ndarray,
    src_dark: np.ndarray,
    mat: np.ndarray,
    requested_style: str = "auto",
) -> dict[str, object]:
    """Analyze module style (square/rounded/dot), eye style, brand colors, and optional center logo box."""
    qh, qw = qr_arr.shape[:2]
    n = mat.shape[0]
    cw = qw / float(n)
    ch = qh / float(n)
    finder_mask = _finder_pattern_mask(n)

    # Compute per-cell inner 60% dark coverage and median foreground RGB
    cell_cov = np.zeros((n, n), dtype=np.float32)
    cell_rgb = np.zeros((n, n, 3), dtype=np.float32)
    for r in range(n):
        y0 = max(0, int(round((r + 0.2) * ch)))
        y1 = min(qh, max(y0 + 1, int(round((r + 0.8) * ch))))
        for c in range(n):
            x0 = max(0, int(round((c + 0.2) * cw)))
            x1 = min(qw, max(x0 + 1, int(round((c + 0.8) * cw))))
            patch_d = src_dark[y0:y1, x0:x1]
            cell_cov[r, c] = float(patch_d.mean())
            if patch_d.any():
                cell_rgb[r, c] = np.median(qr_arr[y0:y1, x0:x1][patch_d], axis=0)

    # Outer ring agreement (excludes central 38% box where a brand logo may sit)
    c_lo = int(math.floor(n * 0.31))
    c_hi = int(math.ceil(n * 0.69))
    center_zone = np.zeros((n, n), dtype=bool)
    center_zone[c_lo:c_hi, c_lo:c_hi] = True
    outer_zone = ~center_zone

    outer_dark = outer_zone & mat
    outer_light = outer_zone & (~mat)
    dark_recall = float((cell_cov[outer_dark] >= 0.35).mean()) if outer_dark.any() else 0.0
    light_spec = float((cell_cov[outer_light] <= 0.35).mean()) if outer_light.any() else 0.0
    outer_acc = 0.5 * (dark_recall + light_spec)

    # Sample data module color from outer non-finder dark cells
    data_sample_mask = outer_dark & (~finder_mask) & (cell_cov >= 0.45)
    if data_sample_mask.any():
        data_rgb = np.median(cell_rgb[data_sample_mask], axis=0)
    else:
        data_rgb = np.array([0.0, 0.0, 0.0], dtype=np.float32)

    # Sample finder outer ring & inner 3x3 eye colors separately (supports accented brand eyes)
    eye_outer_m = np.zeros((n, n), dtype=bool)
    eye_inner_m = np.zeros((n, n), dtype=bool)
    for fr, fc in ((0, 0), (0, n - 7), (n - 7, 0)):
        eye_outer_m[fr : fr + 7, fc : fc + 7] = True
        eye_outer_m[fr + 1 : fr + 6, fc + 1 : fc + 6] = False
        eye_inner_m[fr + 2 : fr + 5, fc + 2 : fc + 5] = True

    eye_outer_sample = eye_outer_m & (cell_cov >= 0.45)
    eye_inner_sample = eye_inner_m & (cell_cov >= 0.45)
    eye_outer_rgb = np.median(cell_rgb[eye_outer_sample], axis=0) if eye_outer_sample.any() else data_rgb
    eye_inner_rgb = np.median(cell_rgb[eye_inner_sample], axis=0) if eye_inner_sample.any() else eye_outer_rgb

    # Detect center logo cutout inside center_zone (cleared modules, unexpected logo fills, or brand logo colors)
    logo_cells = np.zeros((n, n), dtype=bool)
    for r in range(c_lo, c_hi):
        for c in range(c_lo, c_hi):
            mismatch = (mat[r, c] and cell_cov[r, c] < 0.25) or ((not mat[r, c]) and cell_cov[r, c] > 0.50)
            color_diff = (cell_cov[r, c] > 0.30) and float(np.linalg.norm(cell_rgb[r, c] - data_rgb)) > 55.0
            if mismatch or color_diff:
                logo_cells[r, c] = True

    logo_grid_box: tuple[int, int, int, int] | None = None
    if int(logo_cells.sum()) >= 4:
        ys_l, xs_l = np.where(logo_cells)
        lr0, lr1 = int(ys_l.min()), int(ys_l.max()) + 1
        lc0, lc1 = int(xs_l.min()), int(xs_l.max()) + 1
        # Keep cutout bounded to <= 38% of QR width/height so error correction stays decodable
        max_span = max(3, int(round(n * 0.38)))
        if (lr1 - lr0) <= max_span and (lc1 - lc0) <= max_span:
            logo_grid_box = (lr0, lc0, lr1, lc1)

    # Classify module style from isolated 1x1 dark modules + adjacent-module shared-edge pinch
    module_style = requested_style
    dot_radius_ratio = 0.44
    if module_style == "auto":
        iso_patches: list[np.ndarray] = []
        for r in range(1, n - 1):
            for c in range(1, n - 1):
                if finder_mask[r, c] or center_zone[r, c] or not mat[r, c]:
                    continue
                if mat[r - 1, c] or mat[r + 1, c] or mat[r, c - 1] or mat[r, c + 1]:
                    continue
                y0 = max(0, int(round(r * ch)))
                y1 = min(qh, max(y0 + 1, int(round((r + 1) * ch))))
                x0 = max(0, int(round(c * cw)))
                x1 = min(qw, max(x0 + 1, int(round((c + 1) * cw))))
                patch_im = Image.fromarray((src_dark[y0:y1, x0:x1].astype(np.uint8) * 255), mode="L").resize(
                    (12, 12), Image.Resampling.BILINEAR
                )
                iso_patches.append(np.array(patch_im, dtype=np.float32) / 255.0)

        # Measure shared-edge top/bottom corner pinch between horizontally adjacent dark modules:
        # Solid square bars fill the seam corners (~0.8-1.0); separate dots/rounded squares pinch inward (< 0.45)
        pinch_vals: list[float] = []
        for r in range(1, n - 1):
            for c in range(1, n - 2):
                if finder_mask[r, c] or finder_mask[r, c + 1] or center_zone[r, c] or center_zone[r, c + 1]:
                    continue
                if not (mat[r, c] and mat[r, c + 1]):
                    continue
                if mat[r - 1, c] or mat[r - 1, c + 1] or mat[r + 1, c] or mat[r + 1, c + 1]:
                    continue
                sx = min(qw - 1, max(0, int(round((c + 1.0) * cw))))
                yt = min(qh - 1, max(0, int(round((r + 0.12) * ch))))
                yb = min(qh - 1, max(0, int(round((r + 0.88) * ch))))
                pinch_vals.append(0.5 * (float(src_dark[yt, sx]) + float(src_dark[yb, sx])))
        seam_pinch_fill = float(np.mean(pinch_vals)) if pinch_vals else 1.0

        if iso_patches and min(cw, ch) >= 7.0:
            avg_p = np.mean(iso_patches, axis=0)
            corners = np.concatenate(
                [
                    avg_p[0:2, 0:2].ravel(),
                    avg_p[0:2, 10:12].ravel(),
                    avg_p[10:12, 0:2].ravel(),
                    avg_p[10:12, 10:12].ravel(),
                ]
            )
            corner_fill = float(corners.mean())
            total_fill = float(avg_p.mean())
            if corner_fill < 0.22 and total_fill < 0.78 and seam_pinch_fill < 0.45:
                module_style = "dot"
                dot_radius_ratio = float(np.clip(math.sqrt(max(0.25, total_fill) / math.pi), 0.34, 0.47))
            elif corner_fill < 0.45 and total_fill < 0.86 and seam_pinch_fill < 0.55:
                module_style = "rounded"
            else:
                module_style = "square"
        else:
            module_style = "square"

    # Classify finder eye style (square vs rounded vs circle) by checking outer 7x7 corners
    eye_corner_vals: list[float] = []
    for fr, fc in ((0, 0), (0, n - 7), (n - 7, 0)):
        y0, y1 = int(round(fr * ch)), int(round((fr + 7) * ch))
        x0, x1 = int(round(fc * cw)), int(round((fc + 7) * cw))
        if y1 > y0 + 6 and x1 > x0 + 6:
            ep = Image.fromarray((src_dark[y0:y1, x0:x1].astype(np.uint8) * 255), mode="L").resize(
                (28, 28), Image.Resampling.BILINEAR
            )
            ea = np.array(ep, dtype=np.float32) / 255.0
            c_vals = np.concatenate(
                [ea[0:3, 0:3].ravel(), ea[0:3, 25:28].ravel(), ea[25:28, 0:3].ravel(), ea[25:28, 25:28].ravel()]
            )
            eye_corner_vals.append(float(c_vals.mean()))
    eye_corner_mean = float(np.mean(eye_corner_vals)) if eye_corner_vals else 1.0
    if eye_corner_mean < 0.15:
        eye_style = "circle"
    elif eye_corner_mean < 0.48:
        eye_style = "rounded"
    else:
        eye_style = "square"

    return {
        "outer_acc": round(outer_acc, 4),
        "module_style": module_style,
        "dot_radius_ratio": round(dot_radius_ratio, 3),
        "eye_style": eye_style,
        "data_hex": _rgb_to_hex(data_rgb, snap_black=True),
        "eye_outer_hex": _rgb_to_hex(eye_outer_rgb, snap_black=True),
        "eye_inner_hex": _rgb_to_hex(eye_inner_rgb, snap_black=True),
        "logo_grid_box": logo_grid_box,
    }


def _emit_finder_eyes_svg(
    n: int,
    ox: float,
    oy: float,
    cw: float,
    ch: float,
    eye_style: str,
    outer_hex: str,
    inner_hex: str,
) -> list[str]:
    """Emit crisp vector geometry for the three 7x7 QR corner finder patterns."""
    tags: list[str] = []
    origins = [(0, 0), (n - 7, 0), (0, n - 7)]
    for fc, fr in origins:
        ex, ey = ox + fc * cw, oy + fr * ch
        ew, eh = 7.0 * cw, 7.0 * ch
        if eye_style == "circle":
            cx, cy = ex + ew / 2.0, ey + eh / 2.0
            r_mid = 3.0 * (cw + ch) / 2.0
            sw = (cw + ch) / 2.0
            r_in = 1.5 * (cw + ch) / 2.0
            tags.append(
                f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r_mid:.2f}" '
                f'fill="none" stroke="{outer_hex}" stroke-width="{sw:.2f}"/>'
            )
            tags.append(f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{r_in:.2f}" fill="{inner_hex}"/>')
        elif eye_style == "rounded":
            sw = (cw + ch) / 2.0
            rx_out = 1.6 * sw
            rx_in = 0.85 * sw
            tags.append(
                f'<rect x="{ex + 0.5 * cw:.2f}" y="{ey + 0.5 * ch:.2f}" '
                f'width="{6.0 * cw:.2f}" height="{6.0 * ch:.2f}" rx="{rx_out:.2f}" ry="{rx_out:.2f}" '
                f'fill="none" stroke="{outer_hex}" stroke-width="{sw:.2f}"/>'
            )
            tags.append(
                f'<rect x="{ex + 2.0 * cw:.2f}" y="{ey + 2.0 * ch:.2f}" '
                f'width="{3.0 * cw:.2f}" height="{3.0 * ch:.2f}" rx="{rx_in:.2f}" ry="{rx_in:.2f}" '
                f'fill="{inner_hex}"/>'
            )
        else:
            # Exact orthogonal square ring (outer 7x7 minus inner 5x5) + solid 3x3 core
            ring_d = (
                f"M{ex:.2f},{ey:.2f} H{ex + ew:.2f} V{ey + eh:.2f} H{ex:.2f} Z "
                f"M{ex + cw:.2f},{ey + ch:.2f} H{ex + 6 * cw:.2f} V{ey + 6 * ch:.2f} H{ex + cw:.2f} Z"
            )
            tags.append(f'<path d="{ring_d}" fill="{outer_hex}" fill-rule="evenodd"/>')
            core_d = f"M{ex + 2 * cw:.2f},{ey + 2 * ch:.2f} H{ex + 5 * cw:.2f} V{ey + 5 * ch:.2f} H{ex + 2 * cw:.2f} Z"
            tags.append(f'<path d="{core_d}" fill="{inner_hex}"/>')
    return tags


def _verify_reconstructed_qr_svg(
    svg_fragment: str,
    crop_w: int,
    crop_h: int,
    offset_x: int,
    offset_y: int,
    expected_payload: str,
    bg_rgb: np.ndarray,
) -> tuple[bool, str | None]:
    """Render reconstructed QR SVG via resvg-py and verify zxing-cpp decodes the exact payload."""
    try:
        import resvg_py
    except ImportError:
        return True, None
    script_dir = os.path.dirname(os.path.abspath(__file__))
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    import inspect_image

    pad = max(24, int(round(max(crop_w, crop_h) * 0.15)))
    ren_scale = max(1, int(math.ceil(360.0 / max(1, min(crop_w, crop_h)))))
    bg_hex = _rgb_to_hex(bg_rgb, snap_black=False)
    vx, vy, vw, vh = offset_x - pad, offset_y - pad, crop_w + 2 * pad, crop_h + 2 * pad
    full_svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{vw * ren_scale}" height="{vh * ren_scale}" '
        f'viewBox="{vx} {vy} {vw} {vh}">'
        f'<rect x="{vx}" y="{vy}" width="{vw}" height="{vh}" fill="{bg_hex}"/>'
        f"{svg_fragment}</svg>"
    )
    png_bytes = resvg_py.svg_to_bytes(svg_string=full_svg, width=vw * ren_scale, height=vh * ren_scale)
    ren_img = Image.open(io.BytesIO(bytes(png_bytes))).convert("RGB")
    decoded = inspect_image.detect_qr_codes_detailed(ren_img, prefer_zxing=True)
    for item in decoded:
        if str(item["payload"]) == expected_payload:
            return True, str(item.get("ec_level") or "") or None
    return False, None


def reconstruct_qr_region(
    crop_rgba: Image.Image,
    offset_x: int,
    offset_y: int,
    max_colors: int = 8,
    group_id: str | None = None,
    qr_payload: str | None = None,
    ec_level: str | None = None,
    qr_style: str = "auto",
    fill_override: str | None = None,
    bg_mode: str = "floodfill",
    bg_threshold: float = 8.0,
) -> str:
    """Structure-aware QR vectorizer: reconstructs square/rounded/dot modules, eyes, colors, and center logo."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    import inspect_image

    w, h = crop_rgba.size
    white_bg = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    crop_rgb_im = Image.alpha_composite(white_bg, crop_rgba.convert("RGBA")).convert("RGB")
    crop_arr = np.array(crop_rgb_im, dtype=np.float32)

    detected = inspect_image.detect_qr_codes_detailed(crop_rgb_im, prefer_zxing=True)
    det = detected[0] if detected else None

    payload = qr_payload or (str(det["payload"]) if det else None)
    if not payload:
        print(
            "[QR Reconstruct Fallback] Could not decode QR payload; falling back to vtracer --sharp.",
            file=sys.stderr,
        )
        return trace_vtracer(
            crop_rgba,
            offset_x,
            offset_y,
            max_colors=max(8, max_colors),
            sharp=True,
            group_id=group_id,
            bg_mode=bg_mode,
            bg_threshold=bg_threshold,
        )

    eff_ec = (ec_level or (str(det.get("ec_level") or "") if det else "") or "M").upper()
    det_ver = int(det["version"]) if (det and det.get("version") is not None) else None
    det_mask = int(det["data_mask"]) if (det and det.get("data_mask") is not None) else None

    if det and "bbox" in det:
        qx, qy, qw, qh = [int(v) for v in det["bbox"]]  # type: ignore[index]
    else:
        qx, qy, qw, qh = 0, 0, w, h

    qx = max(0, min(w - 1, qx))
    qy = max(0, min(h - 1, qy))
    qw = max(16, min(w - qx, qw))
    qh = max(16, min(h - qy, qh))

    qr_arr = crop_arr[qy : qy + qh, qx : qx + qw]

    # Build exact matrix via zxing-cpp; if data_mask was missing, pick best IoU across masks 0..7
    mat = _build_qr_matrix_zxing(payload, ec_level=eff_ec, version=det_ver, data_mask=det_mask)
    chosen_mask = det_mask
    if mat is None or det_mask is None:
        best_mat = mat
        best_score = -1.0
        for cand_mask in range(8):
            cand_m = _build_qr_matrix_zxing(payload, ec_level=eff_ec, version=det_ver, data_mask=cand_mask)
            if cand_m is None:
                continue
            cand_dark, _ = _measure_qr_dark_mask(qr_arr, cand_m)
            info = _analyze_qr_style_and_logo(qr_arr, cand_dark, cand_m, requested_style="square")
            score = float(info["outer_acc"])
            if score > best_score:
                best_score = score
                best_mat = cand_m
                chosen_mask = cand_mask
        mat = best_mat

    if mat is None:
        print(
            "[QR Reconstruct Fallback] zxing-cpp encoder unavailable; falling back to vtracer --sharp.",
            file=sys.stderr,
        )
        return trace_vtracer(
            crop_rgba,
            offset_x,
            offset_y,
            max_colors=max(8, max_colors),
            sharp=True,
            group_id=group_id,
            bg_mode=bg_mode,
            bg_threshold=bg_threshold,
        )

    # Refine tight dark bbox slightly (1-3 px) if zxing corners were slightly loose/tight on blurred AI images
    src_dark, bg_col = _measure_qr_dark_mask(qr_arr, mat)
    info = _analyze_qr_style_and_logo(qr_arr, src_dark, mat, requested_style=qr_style)
    outer_acc = float(info["outer_acc"])

    if outer_acc < 0.78:
        print(
            f"[QR Reconstruct Fallback] Outer module agreement={outer_acc:.2f} (< 0.78; likely artistic/custom QR); "
            "falling back to vtracer --sharp to preserve artwork.",
            file=sys.stderr,
        )
        return trace_vtracer(
            crop_rgba,
            offset_x,
            offset_y,
            max_colors=max(8, max_colors),
            sharp=True,
            group_id=group_id,
            bg_mode=bg_mode,
            bg_threshold=bg_threshold,
        )

    n = mat.shape[0]
    ox = float(offset_x + qx)
    oy = float(offset_y + qy)
    cw = qw / float(n)
    ch = qh / float(n)

    module_style = str(info["module_style"])
    dot_r_ratio = float(info["dot_radius_ratio"])
    eye_style = str(info["eye_style"])
    data_hex = fill_override if fill_override else str(info["data_hex"])
    eye_outer_hex = fill_override if fill_override else str(info["eye_outer_hex"])
    eye_inner_hex = fill_override if fill_override else str(info["eye_inner_hex"])
    logo_grid_box: tuple[int, int, int, int] | None = info["logo_grid_box"]  # type: ignore[assignment]

    render_mat = mat.copy()
    logo_svg = ""
    if logo_grid_box is not None:
        lr0, lc0, lr1, lc1 = logo_grid_box
        render_mat[lr0:lr1, lc0:lc1] = False
        lx0 = max(0, int(math.floor(qx + lc0 * cw)))
        ly0 = max(0, int(math.floor(qy + lr0 * ch)))
        lx1 = min(w, int(math.ceil(qx + lc1 * cw)))
        ly1 = min(h, int(math.ceil(qy + lr1 * ch)))
        if lx1 - lx0 >= 8 and ly1 - ly0 >= 8:
            logo_crop = crop_rgba.crop((lx0, ly0, lx1, ly1))
            logo_arr = np.array(logo_crop.convert("RGB"), dtype=np.float32)
            # Only trace center logo if it contains real foreground content distinct from QR background
            if float(np.linalg.norm(logo_arr - bg_col[None, None, :], axis=2).max()) > 35.0:
                # Pad 4 px with QR background color so border flood-fill never eats a logo filling its cutout box
                pad_l = 4
                bg_t = (int(round(bg_col[0])), int(round(bg_col[1])), int(round(bg_col[2])), 255)
                padded_logo = Image.new("RGBA", (logo_crop.width + 2 * pad_l, logo_crop.height + 2 * pad_l), bg_t)
                padded_logo.paste(logo_crop, (pad_l, pad_l))
                logo_svg = trace_vtracer(
                    padded_logo,
                    offset_x + lx0 - pad_l,
                    offset_y + ly0 - pad_l,
                    max_colors=max(6, max_colors),
                    sharp=False,
                    group_id=f"{group_id}-logo" if group_id else "qr-center-logo",
                    bg_mode=bg_mode,
                    bg_threshold=bg_threshold,
                )

    svg_elems: list[str] = []
    unified_square = module_style == "square" and eye_style == "square" and data_hex == eye_outer_hex == eye_inner_hex
    if unified_square:
        d_str = _matrix_to_orthogonal_path(render_mat, ox, oy, cw, ch)
        if d_str:
            svg_elems.append(f'<path d="{d_str}" fill="{data_hex}" fill-rule="evenodd"/>')
    else:
        svg_elems.extend(_emit_finder_eyes_svg(n, ox, oy, cw, ch, eye_style, eye_outer_hex, eye_inner_hex))
        data_only = render_mat & (~_finder_pattern_mask(n))
        if module_style == "square":
            d_str = _matrix_to_orthogonal_path(data_only, ox, oy, cw, ch)
            if d_str:
                svg_elems.append(f'<path d="{d_str}" fill="{data_hex}" fill-rule="evenodd"/>')
        elif module_style == "dot":
            r_px = dot_r_ratio * (cw + ch) / 2.0
            dot_cmds: list[str] = []
            for r in range(n):
                for c in range(n):
                    if not data_only[r, c]:
                        continue
                    cx = ox + (c + 0.5) * cw
                    cy = oy + (r + 0.5) * ch
                    dot_cmds.append(
                        f"M{cx - r_px:.2f},{cy:.2f} "
                        f"a{r_px:.2f},{r_px:.2f} 0 1,0 {2 * r_px:.2f},0 "
                        f"a{r_px:.2f},{r_px:.2f} 0 1,0 {-2 * r_px:.2f},0 Z"
                    )
            if dot_cmds:
                svg_elems.append(f'<path d="{" ".join(dot_cmds)}" fill="{data_hex}"/>')
        else:
            # Rounded square modules emitted cleanly as a single combined path
            rx = 0.28 * min(cw, ch)
            pad_m = 0.04 * min(cw, ch)
            rr_cmds: list[str] = []
            for r in range(n):
                for c in range(n):
                    if not data_only[r, c]:
                        continue
                    x0 = ox + c * cw + pad_m
                    y0 = oy + r * ch + pad_m
                    rw_m = cw - 2.0 * pad_m
                    rh_m = ch - 2.0 * pad_m
                    x1 = x0 + rw_m
                    y1 = y0 + rh_m
                    rr_cmds.append(
                        f"M{x0 + rx:.2f},{y0:.2f} H{x1 - rx:.2f} "
                        f"A{rx:.2f},{rx:.2f} 0 0,1 {x1:.2f},{y0 + rx:.2f} V{y1 - rx:.2f} "
                        f"A{rx:.2f},{rx:.2f} 0 0,1 {x1 - rx:.2f},{y1:.2f} H{x0 + rx:.2f} "
                        f"A{rx:.2f},{rx:.2f} 0 0,1 {x0:.2f},{y1 - rx:.2f} V{y0 + rx:.2f} "
                        f"A{rx:.2f},{rx:.2f} 0 0,1 {x0 + rx:.2f},{y0:.2f} Z"
                    )
            if rr_cmds:
                svg_elems.append(f'<path d="{" ".join(rr_cmds)}" fill="{data_hex}"/>')

    if logo_svg:
        svg_elems.append(logo_svg)

    id_attr = f' id="{html.escape(group_id, quote=True)}"' if group_id else ' id="qr-reconstructed"'
    inner = "\n  ".join(svg_elems)
    fragment = f"<g{id_attr}>\n  {inner}\n</g>"

    ok_decode, dec_ec = _verify_reconstructed_qr_svg(fragment, w, h, offset_x, offset_y, payload, bg_col)
    if not ok_decode:
        print(
            "[QR Reconstruct Fallback] Reconstructed SVG failed zxing-cpp self-decode; "
            "falling back to vtracer --sharp.",
            file=sys.stderr,
        )
        return trace_vtracer(
            crop_rgba,
            offset_x,
            offset_y,
            max_colors=max(8, max_colors),
            sharp=True,
            group_id=group_id,
            bg_mode=bg_mode,
            bg_threshold=bg_threshold,
        )

    logo_tag = f"center_logo={logo_grid_box}" if logo_grid_box else "center_logo=none"
    print(
        f"[QR Reconstruct PASS] {n}x{n} | EC={dec_ec or eff_ec} | mask={chosen_mask} | "
        f"style={module_style} | eyes={eye_style} | color={data_hex} | {logo_tag} | outer_acc={outer_acc:.3f}",
        file=sys.stderr,
    )
    return fragment


def trace_region(
    image_path: str,
    x: int,
    y: int,
    w: int,
    h: int,
    mode: str,
    fill: str,
    tolerance: float,
    smooth: bool,
    max_colors: int = 8,
    diff_out: str | None = None,
    sharp: bool = False,
    group_id: str | None = None,
    bg_mode: str = "floodfill",
    bg_threshold: float = 8.0,
    upscale: int | None = None,
    qr_payload: str | None = None,
    ec_level: str | None = None,
    qr_style: str = "auto",
) -> str:
    """Extract vector paths from the cropped image region."""
    Image.MAX_IMAGE_PIXELS = None
    img = Image.open(image_path).convert("RGBA")
    crop = img.crop((x, y, x + w, y + h))
    if mode == "qr-reconstruct":
        fill_ov = None if fill in ("#111111", "auto", "") else fill
        return reconstruct_qr_region(
            crop,
            x,
            y,
            max_colors=max_colors,
            group_id=group_id,
            qr_payload=qr_payload,
            ec_level=ec_level,
            qr_style=qr_style,
            fill_override=fill_ov,
            bg_mode=bg_mode,
            bg_threshold=bg_threshold,
        )
    if mode == "vtracer":
        return trace_vtracer(
            crop,
            x,
            y,
            max_colors,
            diff_out=diff_out,
            sharp=sharp,
            group_id=group_id,
            bg_mode=bg_mode,
            bg_threshold=bg_threshold,
            upscale=upscale,
        )
    arr = np.array(crop.convert("RGB"), dtype=np.float32)
    mask = build_mask(arr, mode)
    eff_tol = min(tolerance, 0.15) if sharp else tolerance
    eff_smooth = False if sharp else smooth
    svg_path = trace_contours_to_svg(mask, x, y, fill, eff_tol, eff_smooth)
    _fg_mask, bg_rgb, thr, is_trans, is_grad = extract_bg_and_mask(crop, bg_mode=bg_mode, bg_threshold=bg_threshold)
    metrics = verify_trace_fidelity(crop, svg_path, x, y, bg_rgb, thr, is_trans, is_grad, diff_out=diff_out)
    if metrics is not None:
        status = "PASS" if metrics["passed"] else "FAIL"
        print(
            f"[Logo Fidelity {status}] IoU={metrics['iou']:.2f} | "
            f"AreaRatio={metrics['area_ratio']:.2f} | MAE={metrics['mae']:.1f} | mode={mode}",
            file=sys.stderr,
        )
    if group_id and svg_path:
        return f'<g id="{html.escape(group_id, quote=True)}">\n  {svg_path}\n</g>'
    return svg_path


def write_fragment_file(out_path: str, svg_fragment: str) -> tuple[int, int]:
    """Write traced SVG fragment to disk and return (path_count, byte_count)."""
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    payload = svg_fragment if svg_fragment.endswith("\n") else f"{svg_fragment}\n"
    encoded = payload.encode("utf-8")
    with open(out_path, "wb") as f:
        f.write(encoded)
    path_count = len(re.findall(r"<path\b", svg_fragment))
    return path_count, len(encoded)


def _register_protected_region(
    manifest_path: str,
    region_id: str,
    bbox: tuple[int, int, int, int],
    mode: str = "vtracer",
) -> None:
    """Append or update a traced CIS/Logo bounding box in a JSON manifest without requiring OpenCV."""
    data: dict[str, object] = {"regions": []}
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict) and isinstance(loaded.get("regions"), list):
                data = loaded
        except Exception:
            data = {"regions": []}

    regions: list[dict[str, object]] = list(data["regions"])  # type: ignore[arg-type]
    entry = {"id": region_id, "bbox": [int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3])], "mode": mode}
    replaced = False
    for idx, item in enumerate(regions):
        if item.get("id") == region_id and item.get("bbox") == entry["bbox"]:
            regions[idx] = entry
            replaced = True
            break
    if not replaced:
        regions.append(entry)
    data["regions"] = regions
    parent = os.path.dirname(os.path.abspath(manifest_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def main() -> None:
    parser = argparse.ArgumentParser(description="Trace an image region to an SVG path.")
    parser.add_argument("--image", required=True, help="Path to source raster image")
    parser.add_argument("--x", type=int, required=True, help="Crop left X")
    parser.add_argument("--y", type=int, required=True, help="Crop top Y")
    parser.add_argument("--w", type=int, required=True, help="Crop width")
    parser.add_argument("--h", type=int, required=True, help="Crop height")
    parser.add_argument(
        "--mode",
        choices=["dark", "blue-cyan", "non-white", "vtracer", "qr-reconstruct"],
        default="dark",
    )
    parser.add_argument("--fill", default="#111111", help="SVG fill color (single-color / qr-reconstruct override)")
    parser.add_argument("--colors", type=int, default=8, help="Max quantized colors for vtracer mode")
    parser.add_argument("--qr-payload", default=None, help="Optional explicit QR payload for --mode qr-reconstruct")
    parser.add_argument(
        "--ec-level",
        choices=["L", "M", "Q", "H"],
        default=None,
        help="Optional explicit QR error-correction level for --mode qr-reconstruct",
    )
    parser.add_argument(
        "--qr-style",
        choices=["auto", "square", "rounded", "dot"],
        default="auto",
        help="QR module style for --mode qr-reconstruct (default: auto-detected from source crop)",
    )
    parser.add_argument("--tolerance", type=float, default=0.5, help="Polygon simplification tolerance")
    parser.add_argument("--smooth", action="store_true", help="Use quadratic Bezier smoothing")
    parser.add_argument(
        "--sharp",
        action="store_true",
        help="Use sharp 90-degree polygon tracing and low speckle filtering (ideal for colored/branded QR codes)",
    )
    parser.add_argument(
        "--bg-mode",
        choices=["floodfill", "global"],
        default="floodfill",
        help="Background removal strategy for flat backgrounds (default: floodfill)",
    )
    parser.add_argument(
        "--bg-threshold",
        type=float,
        default=8.0,
        help="RGB Euclidean distance threshold for border flood-fill background removal (default: 8.0)",
    )
    parser.add_argument(
        "--upscale",
        type=int,
        default=None,
        help="Optional explicit supersampling factor (e.g. 2 or 4) overriding automatic scale selection",
    )
    parser.add_argument("--id", dest="group_id", default=None, help="Optional semantic id attribute for outer <g>")
    parser.add_argument("-o", "--out", default=None, help="Write SVG fragment to file and print compact summary")
    parser.add_argument(
        "--protect-manifest",
        default=None,
        help="Optional JSON manifest path to record this traced CIS/Logo bounding box for verify_print.py",
    )
    parser.add_argument("--diff-out", default=None, help="Optional path to save 3-panel visual diff PNG")
    args = parser.parse_args()

    svg_fragment = trace_region(
        args.image,
        args.x,
        args.y,
        args.w,
        args.h,
        args.mode,
        args.fill,
        args.tolerance,
        args.smooth,
        args.colors,
        diff_out=args.diff_out,
        sharp=args.sharp,
        group_id=args.group_id,
        bg_mode=args.bg_mode,
        bg_threshold=args.bg_threshold,
        upscale=args.upscale,
        qr_payload=args.qr_payload,
        ec_level=args.ec_level,
        qr_style=args.qr_style,
    )
    if args.protect_manifest:
        reg_id = args.group_id or f"traced_{args.x}_{args.y}"
        _register_protected_region(args.protect_manifest, reg_id, (args.x, args.y, args.w, args.h), mode=args.mode)
    if args.out:
        path_count, byte_count = write_fragment_file(args.out, svg_fragment)
        print(
            f"Saved SVG fragment: {args.out} | mode={args.mode} | paths={path_count} | "
            f"bytes={byte_count} | bbox=({args.x},{args.y},{args.w},{args.h})"
        )
    else:
        print(svg_fragment)


if __name__ == "__main__":
    main()
