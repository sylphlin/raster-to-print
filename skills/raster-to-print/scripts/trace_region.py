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
) -> str:
    """Extract vector paths from the cropped image region."""
    Image.MAX_IMAGE_PIXELS = None
    img = Image.open(image_path).convert("RGBA")
    crop = img.crop((x, y, x + w, y + h))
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
        choices=["dark", "blue-cyan", "non-white", "vtracer"],
        default="dark",
    )
    parser.add_argument("--fill", default="#111111", help="SVG fill color (single-color modes)")
    parser.add_argument("--colors", type=int, default=8, help="Max quantized colors for vtracer mode")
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
