"""Finalize a raw reconstructed SVG in one pass: overlap check, outline text, bleed/marks, and band previews."""

import argparse
import io
import os
import re
import sys
import tempfile

import resvg_py
from PIL import Image, ImageFilter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import assemble_svg  # noqa: E402
import inspect_image  # noqa: E402
import outline_svg_text  # noqa: E402
import trace_region  # noqa: E402
import verify_print  # noqa: E402

MM_PER_INCH = 25.4
_PATH_TOKEN_RE = re.compile(r"[MmLlHhVvCcQqZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")
_TRACED_G_RE = re.compile(
    r'<g\b(?P<attrs>[^>]*\btransform="translate\((?P<tx>[-+]?\d*\.?\d+),\s*(?P<ty>[-+]?\d*\.?\d+)\)'
    r'(?:\s+scale\((?P<scale>[-+]?\d*\.?\d+)\))?"[^>]*)>(?P<inner>[\s\S]*?)</g>'
)
_LAYOUT_CONTAINER_IDS = {"poster-content", "content", "canvas", "page", "artwork", "root"}


def _svg_path_bbox(d_str: str) -> tuple[float, float, float, float] | None:
    """Compute approximate (min_x, min_y, max_x, max_y) of an SVG path (handles M/m/L/l/H/h/V/v/C/c/Q/q)."""
    tokens = _PATH_TOKEN_RE.findall(d_str)
    i, n = 0, len(tokens)
    cmd = ""
    cx = cy = sx = sy = 0.0
    xs: list[float] = []
    ys: list[float] = []

    def is_num(tok: str) -> bool:
        return tok[0] not in "MmLlHhVvCcQqZz"

    while i < n:
        if not is_num(tokens[i]):
            cmd = tokens[i]
            i += 1
            if cmd in ("Z", "z"):
                cx, cy = sx, sy
            continue
        if cmd in ("M", "m", "L", "l"):
            if i + 1 >= n:
                break
            x, y = float(tokens[i]), float(tokens[i + 1])
            i += 2
            if cmd in ("m", "l"):
                cx, cy = cx + x, cy + y
            else:
                cx, cy = x, y
            if cmd in ("M", "m"):
                sx, sy = cx, cy
                cmd = "L" if cmd == "M" else "l"
            xs.append(cx)
            ys.append(cy)
        elif cmd in ("H", "h"):
            x = float(tokens[i])
            i += 1
            cx = cx + x if cmd == "h" else x
            xs.append(cx)
        elif cmd in ("V", "v"):
            y = float(tokens[i])
            i += 1
            cy = cy + y if cmd == "v" else y
            ys.append(cy)
        elif cmd in ("C", "c"):
            if i + 5 >= n:
                break
            pts = [float(tokens[i + k]) for k in range(6)]
            i += 6
            if cmd == "c":
                xs.extend([cx + pts[0], cx + pts[2], cx + pts[4]])
                ys.extend([cy + pts[1], cy + pts[3], cy + pts[5]])
                cx, cy = cx + pts[4], cy + pts[5]
            else:
                xs.extend([pts[0], pts[2], pts[4]])
                ys.extend([pts[1], pts[3], pts[5]])
                cx, cy = pts[4], pts[5]
        elif cmd in ("Q", "q"):
            if i + 3 >= n:
                break
            pts = [float(tokens[i + k]) for k in range(4)]
            i += 4
            if cmd == "q":
                xs.extend([cx + pts[0], cx + pts[2]])
                ys.extend([cy + pts[1], cy + pts[3]])
                cx, cy = cx + pts[2], cy + pts[3]
            else:
                xs.extend([pts[0], pts[2]])
                ys.extend([pts[1], pts[3]])
                cx, cy = pts[2], pts[3]
        else:
            i += 1

    return (min(xs), min(ys), max(xs), max(ys)) if xs and ys else None


def extract_traced_group_boxes(svg: str) -> list[tuple[str, float, float, float, float]]:
    """Return bounding boxes for leaf traced <g transform='translate(tx,ty) [scale(s)]'> groups."""
    canvas_area = 0.0
    vb_m = re.search(r'viewBox="([^"]+)"', svg)
    if vb_m:
        parts = [float(v) for v in vb_m.group(1).split()]
        if len(parts) == 4 and parts[2] > 0 and parts[3] > 0:
            canvas_area = parts[2] * parts[3]

    traced_boxes: list[tuple[str, float, float, float, float]] = []
    for gm in _TRACED_G_RE.finditer(svg):
        attrs = gm.group("attrs")
        inner = gm.group("inner")
        # Skip outer layout container groups (nested <g>, layer-*, poster-content, etc.)
        if re.search(r"<g\b", inner):
            continue
        id_m = re.search(r'\bid="([^"]+)"', attrs)
        gid = id_m.group(1).strip().lower() if id_m else ""
        if gid in _LAYOUT_CONTAINER_IDS:
            continue

        tx, ty = float(gm.group("tx")), float(gm.group("ty"))
        scale = float(gm.group("scale")) if gm.group("scale") else 1.0
        bxs: list[tuple[float, float, float, float]] = []
        for pm in re.finditer(r'\bd="([^"]+)"', inner):
            bb = _svg_path_bbox(pm.group(1))
            if bb:
                bxs.append(
                    (
                        tx + bb[0] * scale,
                        ty + bb[1] * scale,
                        tx + bb[2] * scale,
                        ty + bb[3] * scale,
                    )
                )
        if bxs:
            gx0 = min(b[0] for b in bxs)
            gy0 = min(b[1] for b in bxs)
            gx1 = max(b[2] for b in bxs)
            gy1 = max(b[3] for b in bxs)
            if canvas_area > 0 and ((gx1 - gx0) * (gy1 - gy0)) > 0.75 * canvas_area:
                continue
            scale_lbl = f" scale({scale:.4f})" if scale != 1.0 else ""
            traced_boxes.append((f"translate({tx:.0f},{ty:.0f}){scale_lbl}", gx0, gy0, gx1, gy1))
    return traced_boxes


def check_traced_text_overlaps(svg: str) -> list[str]:
    """Detect if any vtracer <g transform='translate(tx,ty) [scale(s)]'> group overlaps a <text> element."""
    traced_boxes = extract_traced_group_boxes(svg)

    warnings: list[str] = []
    if not traced_boxes:
        return warnings

    for tm in re.finditer(r"<text\s+([^>]*)>([\s\S]*?)</text>", svg):
        attrs = tm.group(1)
        plain = re.sub(r"<[^>]+>", "", tm.group(2)).strip()
        if not plain:
            continue
        x_m = re.search(r'\bx="([-+]?\d*\.?\d+)"', attrs)
        y_m = re.search(r'\by="([-+]?\d*\.?\d+)"', attrs)
        s_m = re.search(r'\bfont-size="([-+]?\d*\.?\d+)"', attrs)
        if not (x_m and y_m):
            continue
        x, y = float(x_m.group(1)), float(y_m.group(1))
        size = float(s_m.group(1)) if s_m else 90.0
        anchor_m = re.search(r'\btext-anchor="([^"]+)"', attrs)
        anchor = anchor_m.group(1) if anchor_m else "start"
        # Approximate visual width: CJK ~1.0*size, ASCII ~0.55*size
        est_w = sum(size if ord(ch) > 127 else size * 0.55 for ch in plain)
        tx0 = x - est_w / 2.0 if anchor == "middle" else (x - est_w if anchor == "end" else x)
        tx1 = tx0 + est_w
        ty0, ty1 = y - size * 0.85, y + size * 0.15

        for label, gx0, gy0, gx1, gy1 in traced_boxes:
            ov_x = min(gx1, tx1) - max(gx0, tx0)
            ov_y = min(gy1, ty1) - max(gy0, ty0)
            if ov_x > 8.0 and ov_y > 8.0:
                warnings.append(
                    f"[Overlap WARNING] Traced group {label} (x={gx0:.0f}..{gx1:.0f}, y={gy0:.0f}..{gy1:.0f}) "
                    f"overlaps text '{plain[:24]}' (x={tx0:.0f}..{tx1:.0f}, y={ty0:.0f}..{ty1:.0f}) "
                    f"by {ov_x:.0f}x{ov_y:.0f} px -> shrink trace_region --w/--h!"
                )
    return warnings


def parse_mm(value: str | None, fallback_px: float, dpi: float) -> float:
    """Parse an SVG length in mm, cm, in, or px into millimeters."""
    if not value:
        return fallback_px / dpi * MM_PER_INCH
    val = value.strip()
    if val.endswith("mm"):
        return float(val[:-2])
    if val.endswith("cm"):
        return float(val[:-2]) * 10.0
    if val.endswith("in"):
        return float(val[:-2]) * MM_PER_INCH
    if val.endswith("px"):
        return float(val[:-2]) / dpi * MM_PER_INCH
    return float(val) / dpi * MM_PER_INCH


def build_crop_marks(
    trim_w: float,
    trim_h: float,
    bleed_px: float,
    px_per_mm: float,
    vx: float = 0.0,
    vy: float = 0.0,
) -> str:
    """Build 4-corner trim crop marks outside the bleed zone around (vx, vy, trim_w, trim_h)."""
    offset = bleed_px + 1.5 * px_per_mm
    length = 5.0 * px_per_mm
    stroke_w = max(0.8, 0.25 * px_per_mm * 0.352778)
    x0, y0 = vx, vy
    x1, y1 = vx + trim_w, vy + trim_h
    lines = [
        (x0, y0 - offset, x0, y0 - offset - length),
        (x0 - offset, y0, x0 - offset - length, y0),
        (x1, y0 - offset, x1, y0 - offset - length),
        (x1 + offset, y0, x1 + offset + length, y0),
        (x0, y1 + offset, x0, y1 + offset + length),
        (x0 - offset, y1, x0 - offset - length, y1),
        (x1, y1 + offset, x1, y1 + offset + length),
        (x1 + offset, y1, x1 + offset + length, y1),
    ]
    segs = [f'<line x1="{lx1:.2f}" y1="{ly1:.2f}" x2="{lx2:.2f}" y2="{ly2:.2f}"/>' for lx1, ly1, lx2, ly2 in lines]
    return (
        f'<g id="layer-crop-marks" stroke="#000000" stroke-width="{stroke_w:.2f}" '
        f'stroke-linecap="square">\n    ' + "\n    ".join(segs) + "\n  </g>"
    )


def add_bleed_and_marks(
    input_svg: str,
    output_svg: str,
    bleed_mm: float,
    crop_marks: bool,
    dpi: float,
    target_width_mm: float | None = None,
    target_height_mm: float | None = None,
    preset: str | None = None,
    fit_mode: str = "auto",
) -> tuple[float, float, float, float]:
    """Adapt optional target paper/mm aspect ratio, expand bleed & crop marks, and return trim (vx, vy, vw, vh)."""
    with open(input_svg, encoding="utf-8") as f:
        svg = f.read()

    vb_match = re.search(r'viewBox="([^"]+)"', svg)
    if not vb_match:
        raise SystemExit("Input SVG must have a viewBox attribute.")
    orig_vx, orig_vy, orig_vw, orig_vh = (float(v) for v in vb_match.group(1).split())

    w_match = re.search(r'<svg[^>]*\bwidth="([^"]+)"', svg)
    h_match = re.search(r'<svg[^>]*\bheight="([^"]+)"', svg)

    tw = target_width_mm
    th = target_height_mm
    if preset:
        pw, ph = inspect_image.resolve_preset_mm(preset, orig_vw, orig_vh)
        tw = tw if tw is not None else pw
        th = th if th is not None else ph

    if tw is not None and th is None:
        th = tw * (orig_vh / max(1e-6, orig_vw))
    elif th is not None and tw is None:
        tw = th * (orig_vw / max(1e-6, orig_vh))

    if tw is not None and th is not None:
        trim_w_mm, trim_h_mm = float(tw), float(th)
    else:
        trim_w_mm = parse_mm(w_match.group(1) if w_match else None, orig_vw, dpi)
        trim_h_mm = parse_mm(h_match.group(1) if h_match else None, orig_vh, dpi)

    # Adapt SVG viewBox to match target paper aspect ratio without stretching (default: contain = extend vector bg)
    src_ar = orig_vw / max(1e-6, orig_vh)
    tgt_ar = trim_w_mm / max(1e-6, trim_h_mm)
    eff_fit = "contain" if fit_mode == "auto" else fit_mode
    vx, vy, vw, vh = orig_vx, orig_vy, orig_vw, orig_vh
    aspect_adapted = abs(src_ar - tgt_ar) / max(src_ar, tgt_ar) > 0.02
    if aspect_adapted:
        if eff_fit == "cover":
            if src_ar > tgt_ar:
                vw = orig_vh * tgt_ar
                vx = orig_vx + (orig_vw - vw) / 2.0
            else:
                vh = orig_vw / tgt_ar
                vy = orig_vy + (orig_vh - vh) / 2.0
            print(
                f"[Canvas Fit] Center-cropped SVG viewBox ({orig_vw:.0f}x{orig_vh:.0f} -> {vw:.1f}x{vh:.1f}) "
                f"for {trim_w_mm:.1f}x{trim_h_mm:.1f}mm (fit=cover)"
            )
        else:
            if src_ar > tgt_ar:
                vh = orig_vw / tgt_ar
                vy = orig_vy - (vh - orig_vh) / 2.0
            else:
                vw = orig_vh * tgt_ar
                vx = orig_vx - (vw - orig_vw) / 2.0
            print(
                f"[Canvas Fit] Extended SVG viewBox ({orig_vw:.0f}x{orig_vh:.0f} -> {vw:.1f}x{vh:.1f}) "
                f"for {trim_w_mm:.1f}x{trim_h_mm:.1f}mm (fit=contain, zero crop)"
            )

    px_per_mm = (vw / trim_w_mm + vh / trim_h_mm) / 2.0
    bleed_px = bleed_mm * px_per_mm
    margin_mm = (bleed_mm + 7.5) if crop_marks else bleed_mm
    margin_px = margin_mm * px_per_mm

    new_vx, new_vy = vx - margin_px, vy - margin_px
    new_vw, new_vh = vw + 2 * margin_px, vh + 2 * margin_px
    new_w_mm, new_h_mm = trim_w_mm + 2 * margin_mm, trim_h_mm + 2 * margin_mm

    if w_match:
        svg = re.sub(r'(<svg[^>]*\bwidth=")[^"]+(")', rf"\g<1>{new_w_mm:.2f}mm\g<2>", svg, count=1)
    else:
        svg = re.sub(r"(<svg\b)", rf'\g<1> width="{new_w_mm:.2f}mm"', svg, count=1)
    if h_match:
        svg = re.sub(r'(<svg[^>]*\bheight=")[^"]+(")', rf"\g<1>{new_h_mm:.2f}mm\g<2>", svg, count=1)
    else:
        svg = re.sub(r"(<svg\b)", rf'\g<1> height="{new_h_mm:.2f}mm"', svg, count=1)
    svg = re.sub(
        r'(<svg[^>]*\bviewBox=")[^"]+(")',
        rf"\g<1>{new_vx:.2f} {new_vy:.2f} {new_vw:.2f} {new_vh:.2f}\g<2>",
        svg,
        count=1,
    )

    bleed_x, bleed_y = vx - bleed_px, vy - bleed_px
    bleed_w, bleed_h = vw + 2 * bleed_px, vh + 2 * bleed_px

    def expand_bg_rect(match: re.Match[str]) -> str:
        tag = match.group(0)
        w_attr = re.search(r'\bwidth="([^"]+)"', tag)
        h_attr = re.search(r'\bheight="([^"]+)"', tag)
        x_attr = re.search(r'\bx="([^"]+)"', tag)
        y_attr = re.search(r'\by="([^"]+)"', tag)
        if not w_attr or not h_attr:
            return tag
        w_val, h_val = w_attr.group(1), h_attr.group(1)
        x_val = float(x_attr.group(1)) if x_attr else 0.0
        y_val = float(y_attr.group(1)) if y_attr else 0.0
        matches_orig = (
            (w_val == "100%" or w_val in (str(int(orig_vw)), str(orig_vw)))
            and (h_val == "100%" or h_val in (str(int(orig_vh)), str(orig_vh)))
            and abs(x_val - orig_vx) < 1e-3
            and abs(y_val - orig_vy) < 1e-3
        )
        matches_trim = (
            (w_val == "100%" or w_val in (str(int(vw)), str(vw)))
            and (h_val == "100%" or h_val in (str(int(vh)), str(vh)))
            and abs(x_val - vx) < 1e-3
            and abs(y_val - vy) < 1e-3
        )
        if matches_orig or matches_trim:
            fill_m = re.search(r'\bfill="([^"]+)"', tag)
            fill_attr = f'fill="{fill_m.group(1)}"' if fill_m else ""
            return (
                f'<rect x="{bleed_x:.2f}" y="{bleed_y:.2f}" width="{bleed_w:.2f}" height="{bleed_h:.2f}" {fill_attr}/>'
            )
        return tag

    svg = re.sub(r"<rect\b[^>]*/>", expand_bg_rect, svg)
    # In cover mode, clip artwork cleanly to the bleed box with a native PDF/X-1a vector <clipPath>
    if aspect_adapted and eff_fit == "cover":
        clip_def = (
            f'<defs><clipPath id="r2p-cover-bleed-clip">'
            f'<rect x="{bleed_x:.2f}" y="{bleed_y:.2f}" width="{bleed_w:.2f}" height="{bleed_h:.2f}"/>'
            f"</clipPath></defs>"
        )
        svg = re.sub(
            r"(<svg\b[^>]*>)", rf'\g<1>\n  {clip_def}\n  <g clip-path="url(#r2p-cover-bleed-clip)">', svg, count=1
        )
        svg = svg.replace("</svg>", "  </g>\n</svg>")

    if crop_marks:
        marks_xml = build_crop_marks(vw, vh, bleed_px, px_per_mm, vx=vx, vy=vy)
        svg = svg.replace("</svg>", f"  {marks_xml}\n</svg>")

    with open(output_svg, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"[Bleed] {output_svg} | Trim: {trim_w_mm:.2f}x{trim_h_mm:.2f}mm | Bleed: {bleed_mm:.1f}mm")
    return vx, vy, vw, vh


def _crop_preview_to_trim(
    preview_img: Image.Image,
    bleed_vb: tuple[float, float, float, float],
    trim_vb: tuple[float, float, float, float],
) -> Image.Image:
    """Crop a rendered bleed+marks preview PNG down to the exact pre-bleed trim area."""
    bx, by, bw, bh = bleed_vb
    tx, ty, tw, th = trim_vb
    pw, ph = preview_img.size
    px0 = max(0, min(pw - 1, int(round((tx - bx) / bw * pw))))
    py0 = max(0, min(ph - 1, int(round((ty - by) / bh * ph))))
    px1 = max(px0 + 1, min(pw, int(round((tx + tw - bx) / bw * pw))))
    py1 = max(py0 + 1, min(ph, int(round((ty + th - by) / bh * ph))))
    return preview_img.convert("RGB").crop((px0, py0, px1, py1))


def verify_visual_diff(
    source_image_path: str,
    preview_img: Image.Image,
    bleed_vb: tuple[float, float, float, float],
    trim_vb: tuple[float, float, float, float],
    traced_boxes: list[tuple[str, float, float, float, float]],
    diff_out: str,
    always_save_diff: bool = False,
    fit_mode: str = "auto",
) -> dict[str, object]:
    """Run two-tier visual verification against the source image.

    Tier 1 checks strict pixel fidelity (IoU, AreaRatio, Color MAE) on every traced
    <g> region. Tier 2 checks blurred coarse grid structural MAE across the full
    poster to absorb minor font kerning shifts.

    Args:
        source_image_path: Path to the original high-resolution raster source image.
        preview_img: Rendered PIL preview image of the finalized bleed SVG.
        bleed_vb: Full bleed canvas viewBox (x, y, w, h).
        trim_vb: Pre-bleed trim canvas viewBox (x, y, w, h).
        traced_boxes: Bounding boxes of traced groups as (label, x0, y0, x1, y1).
        diff_out: Output path for the 3-panel visual diff heatmap PNG.
        always_save_diff: When True, save the diff heatmap even if verification passes.
        fit_mode: Cross-aspect alignment mode ('auto', 'contain', or 'cover').

    Returns:
        A dict containing passed status, global_mae, worst_tile_mae, issues, and diff_path.
    """
    import numpy as np

    Image.MAX_IMAGE_PIXELS = None
    src_rgba = Image.open(source_image_path).convert("RGBA")
    bg_white = Image.new("RGBA", src_rgba.size, (255, 255, 255, 255))
    raw_src_rgb = Image.alpha_composite(bg_white, src_rgba).convert("RGB")

    tx, ty, tw, th = trim_vb
    raw_preview_trim = _crop_preview_to_trim(preview_img, bleed_vb, trim_vb)
    src_rgb, preview_trim, _, _, resolved_fit = verify_print.align_aspect_pair(
        raw_src_rgb, raw_preview_trim, fit_mode=fit_mode
    )
    if resolved_fit == "contain":
        # Traced boxes are in source coordinates (0..src_w, 0..src_h)
        tx, ty, tw, th = 0.0, 0.0, float(raw_src_rgb.width), float(raw_src_rgb.height)

    max_ref = min(1200, max(src_rgb.width, src_rgb.height))
    scale_ref = max_ref / max(1, max(src_rgb.width, src_rgb.height))
    ref_w = max(16, int(round(src_rgb.width * scale_ref)))
    ref_h = max(16, int(round(src_rgb.height * scale_ref)))

    src_ref = src_rgb.resize((ref_w, ref_h), Image.Resampling.LANCZOS)
    pre_ref = preview_trim.resize((ref_w, ref_h), Image.Resampling.LANCZOS)
    src_arr = np.array(src_ref, dtype=np.float32)
    pre_arr = np.array(pre_ref, dtype=np.float32)

    issues: list[str] = []

    # Tier 1: Strict fidelity check on every traced <g> logo/badge/QR region
    for label, gx0, gy0, gx1, gy1 in traced_boxes:
        rx0 = max(0, int(round((gx0 - tx) / tw * ref_w)) - 4)
        ry0 = max(0, int(round((gy0 - ty) / th * ref_h)) - 4)
        rx1 = min(ref_w, int(round((gx1 - tx) / tw * ref_w)) + 4)
        ry1 = min(ref_h, int(round((gy1 - ty) / th * ref_h)) + 4)
        if rx1 - rx0 < 8 or ry1 - ry0 < 8:
            continue

        sg = src_arr[ry0:ry1, rx0:rx1]
        pg = pre_arr[ry0:ry1, rx0:rx1]
        border = np.concatenate([sg[0, :], sg[-1, :], sg[:, 0], sg[:, -1]], axis=0)
        bg = np.median(border, axis=0)
        s_dist = np.linalg.norm(sg - bg, axis=2)
        p_dist = np.linalg.norm(pg - bg, axis=2)
        fg_cands = s_dist[s_dist > 24.0]
        fg_ref = float(np.percentile(fg_cands, 90)) if fg_cands.size > 0 else 128.0
        thr = float(np.clip(fg_ref * 0.48, 32.0, 160.0))

        s_fg = s_dist > thr
        p_fg = p_dist > thr
        inter_m = np.logical_and(s_fg, p_fg)
        union = int(np.logical_or(s_fg, p_fg).sum())
        iou = int(inter_m.sum()) / union if union > 0 else 1.0
        s_area = int(s_fg.sum())
        p_area = int(p_fg.sum())
        area_ratio = p_area / s_area if s_area > 0 else (1.0 if p_area == 0 else 9.99)
        mae = float(np.abs(pg[inter_m] - sg[inter_m]).mean()) if inter_m.any() else float(np.abs(pg - sg).mean())

        if iou < 0.85 or area_ratio < 0.85 or area_ratio > 1.15 or mae > 20.0:
            issues.append(
                f"Traced group {label} (x={gx0:.0f}..{gx1:.0f}, y={gy0:.0f}..{gy1:.0f}): "
                f"IoU={iou:.2f}, AreaRatio={area_ratio:.2f}, MAE={mae:.1f}"
            )

    # Tier 2: Blurred coarse grid structural comparison across the whole trim canvas
    src_blur = np.array(src_ref.filter(ImageFilter.GaussianBlur(radius=2.5)), dtype=np.float32)
    pre_blur = np.array(pre_ref.filter(ImageFilter.GaussianBlur(radius=2.5)), dtype=np.float32)
    diff_blur = np.abs(pre_blur - src_blur).mean(axis=2)
    global_mae = float(diff_blur.mean())

    gx_cells = 4 if ref_w >= 400 else 2
    gy_cells = 4 if ref_h >= 400 else 2
    worst_mae = 0.0
    worst_cell = (1, 1)
    for r in range(gy_cells):
        cy0 = int(r * ref_h / gy_cells)
        cy1 = int((r + 1) * ref_h / gy_cells)
        for c in range(gx_cells):
            cx0 = int(c * ref_w / gx_cells)
            cx1 = int((c + 1) * ref_w / gx_cells)
            cell_mae = float(diff_blur[cy0:cy1, cx0:cx1].mean())
            if cell_mae > worst_mae:
                worst_mae = cell_mae
                worst_cell = (r + 1, c + 1)

    if global_mae > 14.0 or worst_mae > 22.0:
        issues.append(
            f"Coarse layout diff: GlobalMAE={global_mae:.1f}, "
            f"WorstTile=r{worst_cell[0]}_c{worst_cell[1]} ({gx_cells}x{gy_cells}) MAE={worst_mae:.1f}"
        )

    passed = len(issues) == 0
    if not passed or always_save_diff:
        trace_region.save_three_panel_diff(src_arr, pre_arr, diff_out)

    if passed:
        print(
            f"[Visual Diff PASS] GlobalMAE={global_mae:.1f} | WorstTileMAE={worst_mae:.1f} | "
            f"TracedGroups={len(traced_boxes)} verified"
        )
    else:
        print(f"[Visual Diff WARNING] Saved diff heatmap to {diff_out}")
        for item in issues:
            print(f"  - {item}")

    return {
        "passed": passed,
        "global_mae": global_mae,
        "worst_tile_mae": worst_mae,
        "issues": issues,
        "diff_path": diff_out if (not passed or always_save_diff) else None,
    }


def save_zoom_comparison(
    source_image_path: str,
    preview_img: Image.Image,
    bleed_vb: tuple[float, float, float, float],
    trim_vb: tuple[float, float, float, float],
    out_path: str,
    zoom_box: tuple[int, int, int, int] | None = None,
    zoom_factor: int = 3,
    fit_mode: str = "auto",
) -> dict[str, float | str]:
    """Save a 300% side-by-side (Original | Vector Render) zoom comparison for a target box or image center."""
    import numpy as np

    Image.MAX_IMAGE_PIXELS = None
    src_rgba = Image.open(source_image_path).convert("RGBA")
    bg_white = Image.new("RGBA", src_rgba.size, (255, 255, 255, 255))
    raw_src_rgb = Image.alpha_composite(bg_white, src_rgba).convert("RGB")

    raw_preview_trim = _crop_preview_to_trim(preview_img, bleed_vb, trim_vb)
    src_rgb, aligned_trim, _, _, _ = verify_print.align_aspect_pair(raw_src_rgb, raw_preview_trim, fit_mode=fit_mode)
    sw, sh = src_rgb.size
    preview_trim = aligned_trim.resize((sw, sh), Image.Resampling.LANCZOS)

    if zoom_box is not None:
        zx, zy, zw, zh = zoom_box
    else:
        zw = max(64, min(320, sw // 3))
        zh = max(64, min(320, sh // 3))
        zx = max(0, (sw - zw) // 2)
        zy = max(0, (sh - zh) // 2)

    x0 = max(0, min(sw - 1, zx))
    y0 = max(0, min(sh - 1, zy))
    x1 = max(x0 + 1, min(sw, zx + zw))
    y1 = max(y0 + 1, min(sh, zy + zh))

    s_crop = src_rgb.crop((x0, y0, x1, y1))
    p_crop = preview_trim.crop((x0, y0, x1, y1))
    s_arr = np.array(s_crop, dtype=np.float32)
    p_arr = np.array(p_crop, dtype=np.float32)
    mae = float(np.abs(p_arr - s_arr).mean())

    # Global SSIM proxy over the cropped region (zero extra dependency)
    mu_s, mu_p = float(s_arr.mean()), float(p_arr.mean())
    var_s = float(((s_arr - mu_s) ** 2).mean())
    var_p = float(((p_arr - mu_p) ** 2).mean())
    cov = float(((s_arr - mu_s) * (p_arr - mu_p)).mean())
    c1, c2 = (0.01 * 255.0) ** 2, (0.03 * 255.0) ** 2
    ssim = ((2.0 * mu_s * mu_p + c1) * (2.0 * cov + c2)) / ((mu_s**2 + mu_p**2 + c1) * (var_s + var_p + c2))

    cw, ch = s_crop.size
    up_w, up_h = cw * zoom_factor, ch * zoom_factor
    s_up = s_crop.resize((up_w, up_h), Image.Resampling.NEAREST)
    p_up = p_crop.resize((up_w, up_h), Image.Resampling.NEAREST)
    canvas = Image.new("RGB", (up_w * 2 + 6, up_h), (180, 180, 180))
    canvas.paste(s_up, (0, 0))
    canvas.paste(p_up, (up_w + 6, 0))
    out_parent = os.path.dirname(os.path.abspath(out_path))
    if out_parent:
        os.makedirs(out_parent, exist_ok=True)
    canvas.save(out_path)
    print(
        f"[Zoom Compare {zoom_factor * 100}%] Saved {out_path} | box=({x0},{y0},{x1 - x0},{y1 - y0}) | "
        f"SSIM={ssim:.3f} | MAE={mae:.1f}"
    )
    return {"path": out_path, "ssim": ssim, "mae": mae}


def render_preview(
    svg_path: str,
    stem: str,
    max_tile_px: int,
    trim_vb: tuple[float, float, float, float] | None = None,
    source_image: str | None = None,
    traced_boxes: list[tuple[str, float, float, float, float]] | None = None,
    diff_out: str | None = None,
    qr_manifest: str | None = None,
    zoom_box: tuple[int, int, int, int] | None = None,
    zoom_center: bool = False,
    protected_regions: list[dict[str, object]] | None = None,
    ignore_regions: list[tuple[int, int, int, int]] | None = None,
    fit_mode: str = "auto",
    audit_out: str | None = None,
) -> dict[str, object] | None:
    """Render SVG via resvg-py for tile clarity, slice adaptive 2D tiles, and verify QR parity and visual diff."""
    with open(svg_path, encoding="utf-8") as f:
        svg_str = f.read()

    vb_m = re.search(r'viewBox="([^"]+)"', svg_str)
    bleed_vb: tuple[float, float, float, float] | None = None
    if vb_m:
        parts = [float(v) for v in vb_m.group(1).split()]
        bleed_vb = (parts[0], parts[1], parts[2], parts[3])
        vw, vh = parts[2], parts[3]
        # Compute tile grid from pre-bleed trim size so bleed/crop margins never trigger an extra column/row split
        grid_w, grid_h = (trim_vb[2], trim_vb[3]) if trim_vb else (vw, vh)
        cols, rows = inspect_image.compute_tile_grid(grid_w, grid_h)
        # Scale render canvas so every tile has ~max_tile_px on its long edge (capped at 6144 px)
        target_w = min(6144, max(max_tile_px, cols * max_tile_px))
        target_h = int(round(target_w * vh / vw))
        if target_h > 6144:
            target_h = 6144
            target_w = max(1, int(round(target_h * vw / vh)))
        svg_norm = re.sub(r'(<svg[^>]*\bwidth=")[^"]+(")', rf"\g<1>{target_w}\g<2>", svg_str, count=1)
        svg_norm = re.sub(r'(<svg[^>]*\bheight=")[^"]+(")', rf"\g<1>{target_h}\g<2>", svg_norm, count=1)
        png_bytes = resvg_py.svg_to_bytes(svg_string=svg_norm, width=target_w, height=target_h)
    else:
        cols, rows = 1, 1
        png_bytes = resvg_py.svg_to_bytes(svg_string=svg_str, width=max_tile_px)

    preview_png = f"{stem}_preview.png"
    with open(preview_png, "wb") as f:
        f.write(bytes(png_bytes))
    print(f"[Preview] Rendered {preview_png} ({len(png_bytes)} bytes, grid={cols}x{rows})")

    # Slice into adaptive 2D whitespace-aligned tiles (1xN tall, Mx1 wide, NxN large square)
    img = Image.open(io.BytesIO(bytes(png_bytes)))
    out_dir = os.path.dirname(os.path.abspath(stem))
    base_name = os.path.basename(stem)
    tiles = inspect_image.slice_image_tiles(
        img,
        out_dir=out_dir,
        prefix=f"{base_name}_preview_tile",
        max_tile_px=max_tile_px,
        grid_override=(cols, rows),
    )
    if tiles:
        print(f"[Preview Tiles] Saved {len(tiles)} high-res tiles ({tiles[0]} .. {tiles[-1]})")

    qr_result: dict[str, object] | None = None
    qr_expected_ref = qr_manifest or source_image
    if qr_expected_ref:
        if bleed_vb and trim_vb:
            preview_target: Image.Image | str = _crop_preview_to_trim(img, bleed_vb, trim_vb)
            is_trimmed = True
        else:
            preview_target = preview_png
            is_trimmed = False
        qr_result = inspect_image.verify_qr_parity(preview_target, qr_expected_ref, actual_is_trimmed=is_trimmed)
        for line in inspect_image.format_qr_parity_report(qr_result):
            print(line)
    else:
        qr_list = inspect_image.detect_qr_codes_detailed(preview_png)
        if qr_list:
            for item in qr_list:
                bx, by, bw, bh = item["bbox"]  # type: ignore[misc]
                print(
                    f"[QR Verify PASS] QR[{item['index']}]: {item['payload']} | "
                    f"bbox=({bx},{by},{bw},{bh}) | method={item['method']}"
                )
        else:
            print("[QR Verify] No QR codes detected in preview.")

    verify_report: dict[str, object] | None = None
    if source_image and bleed_vb and trim_vb:
        verify_visual_diff(
            source_image_path=source_image,
            preview_img=img,
            bleed_vb=bleed_vb,
            trim_vb=trim_vb,
            traced_boxes=traced_boxes or [],
            diff_out=diff_out or f"{stem}_diff.png",
            always_save_diff=diff_out is not None,
            fit_mode=fit_mode,
        )
        preview_trim = _crop_preview_to_trim(img, bleed_vb, trim_vb)
        verify_report = verify_print.verify_rendered_pair(
            source_image=source_image,
            rendered_image=preview_trim,
            profile="svg",
            protected_regions=protected_regions,
            ignore_regions=ignore_regions,
            fit_mode=fit_mode,
            check_qr=False,
            audit_out=audit_out or f"{stem}_audit_sheet.png",
        )
        for line in verify_print.format_verification_report(verify_report):
            print(line)
        if zoom_box is not None or zoom_center:
            save_zoom_comparison(
                source_image_path=source_image,
                preview_img=img,
                bleed_vb=bleed_vb,
                trim_vb=trim_vb,
                out_path=f"{stem}_zoom_compare.png",
                zoom_box=zoom_box,
                fit_mode=fit_mode,
            )
    return verify_report if verify_report is not None else qr_result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Assemble fragment includes, check overlaps, outline text, add bleed/marks, and verify previews."
    )
    parser.add_argument("input_svg", help="Input reconstructed or skeleton SVG path")
    parser.add_argument("--out-prefix", default=None, help="Output filename prefix (defaults to input stem)")
    parser.add_argument(
        "--base-dir",
        default=None,
        help="Base directory for relative data-include paths (defaults to input SVG directory)",
    )
    parser.add_argument("--bleed-mm", type=float, default=3.0, help="Bleed width in mm (default: 3.0)")
    parser.add_argument("--crop-marks", dest="crop_marks", action="store_true", default=True)
    parser.add_argument("--no-crop-marks", dest="crop_marks", action="store_false")
    parser.add_argument("--dpi", type=float, default=300.0, help="Reference DPI if SVG lacks mm units")
    parser.add_argument(
        "--preset",
        default=None,
        help="Optional print paper preset (A0, A1, A2, A3, A4, A5, B1, B2, postcard, sticker-50/80/100)",
    )
    parser.add_argument("--target-width-mm", type=float, default=None, help="Optional target trim width in mm")
    parser.add_argument("--target-height-mm", type=float, default=None, help="Optional target trim height in mm")
    parser.add_argument(
        "--fit",
        choices=["auto", "contain", "cover"],
        default="auto",
        help="SVG aspect fit when target paper differs from viewBox (default: auto -> contain extends vector bg)",
    )
    parser.add_argument(
        "--tile-px", type=int, default=1536, help="Target long-edge px per preview tile (default: 1536)"
    )
    parser.add_argument(
        "--source-image", default=None, help="Optional original raster image path for visual/QR diff gate"
    )
    parser.add_argument(
        "--qr-manifest",
        default=None,
        help="Optional Step 1 inspect_image.py --json manifest for QR payload parity verification",
    )
    parser.add_argument("--diff-out", default=None, help="Optional explicit path for 3-panel visual diff PNG")
    parser.add_argument(
        "--protect-manifest",
        default=None,
        help="Optional JSON manifest of protected CIS/Logo regions recorded by trace_region.py",
    )
    parser.add_argument(
        "--protect-region",
        action="append",
        default=[],
        help="Explicit protected CIS/Logo box as x,y,w,h[:label] (repeatable)",
    )
    parser.add_argument(
        "--ignore-region",
        action="append",
        default=[],
        help="Explicit source-pixel exclusion box as x,y,w,h[:label] (e.g. removed AI watermark corner; repeatable)",
    )
    parser.add_argument(
        "--audit-out",
        default=None,
        help="Optional output path for 200-300%% side-by-side audit sheet PNG (default: <stem>_audit_sheet.png)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 2 if [Print Verify FAIL] is detected (default: warn and allow agent fix loop)",
    )
    parser.add_argument(
        "--zoom-box",
        default=None,
        help="Optional x,y,w,h box (in source px) to save a 300%% side-by-side zoom comparison PNG",
    )
    parser.add_argument(
        "--zoom-center",
        action="store_true",
        help="Save a 300%% side-by-side zoom comparison PNG centered on the artwork",
    )
    parser.add_argument("--cjk-font", default=None, help="Optional explicit CJK font path")
    parser.add_argument("--latin-font", default=None, help="Optional explicit Latin font path")
    parser.add_argument("--font-dir", default=None, help="Optional brand font directory for fallback text")
    parser.add_argument(
        "--font-style", choices=["sans", "serif"], default="sans", help="Fallback text style (sans/serif)"
    )
    parser.add_argument(
        "--cjk-variant",
        choices=["auto", "tc", "sc", "jp", "kr"],
        default="auto",
        help="Preferred CJK glyph variant: auto (detect), tc, sc, jp, or kr",
    )
    args = parser.parse_args()

    stem = args.out_prefix or re.sub(r"(_raw|_print)?\.svg$", "", args.input_svg)
    outlined_svg = f"{stem}_print.svg"
    bleed_svg = f"{stem}_print_bleed.svg"

    # 0. Automatically resolve data-include / INCLUDE directives and inline local <image> assets as Data URIs
    with open(args.input_svg, encoding="utf-8") as f:
        raw_svg = f.read()

    base_dir = os.path.abspath(args.base_dir) if args.base_dir else os.path.dirname(os.path.abspath(args.input_svg))
    assembled_svg = raw_svg
    if assemble_svg.has_includes(raw_svg):
        assembled_svg, frag_count = assemble_svg.assemble_svg_text(raw_svg, base_dir, inline_images=False)
        print(f"[Assemble] Inlined {frag_count} SVG fragment(s) ({len(assembled_svg.encode('utf-8'))} bytes)")
    if assemble_svg.has_local_images(assembled_svg):
        assembled_svg, img_count = assemble_svg.inline_local_images(assembled_svg, base_dir)
        print(f"[Image Embed] Inlined {img_count} local <image> asset(s) as base64 Data URI")

    # 1. Check traced-group vs <text> overlaps before outlining
    traced_boxes = extract_traced_group_boxes(assembled_svg)
    for warn in check_traced_text_overlaps(assembled_svg):
        print(warn)

    # 2. Outline any fallback <text> elements (brand font-dir + multi-script CJK coverage aware)
    cjk_reg, cjk_bold, latin_reg, latin_bold = outline_svg_text.resolve_fonts_for_svg(
        assembled_svg,
        args.cjk_font,
        args.latin_font,
        font_dir=args.font_dir,
        font_style=args.font_style,
        cjk_variant=args.cjk_variant,
    )
    script_fonts = (
        None
        if args.cjk_font
        else outline_svg_text.resolve_extra_script_fonts(
            assembled_svg,
            (cjk_reg, cjk_bold),
            font_dir=args.font_dir,
            font_style=args.font_style,
            cjk_variant=args.cjk_variant,
        )
    )

    if assembled_svg is raw_svg:
        outline_svg_text.outline_svg(
            args.input_svg, outlined_svg, cjk_reg, cjk_bold, latin_reg, latin_bold, script_fonts=script_fonts
        )
    else:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_assembled = os.path.join(tmp_dir, "assembled.svg")
            with open(tmp_assembled, "w", encoding="utf-8") as f:
                f.write(assembled_svg)
            outline_svg_text.outline_svg(
                tmp_assembled, outlined_svg, cjk_reg, cjk_bold, latin_reg, latin_bold, script_fonts=script_fonts
            )

    with open(outlined_svg, encoding="utf-8") as f:
        remaining = len(re.findall(r"<text\b", f.read()))
    if remaining:
        raise SystemExit(f"[Outline FAIL] {remaining} <text> element(s) remain in {outlined_svg}")
    print(f"[Outline PASS] 0 <text> elements remain in {outlined_svg}")

    # 3. Adapt optional target paper/mm aspect ratio and add bleed & corner crop marks
    trim_vb = add_bleed_and_marks(
        outlined_svg,
        bleed_svg,
        args.bleed_mm,
        args.crop_marks,
        args.dpi,
        target_width_mm=args.target_width_mm,
        target_height_mm=args.target_height_mm,
        preset=args.preset,
        fit_mode=args.fit,
    )

    # 4. Render full preview + adaptive 2D tiles, verify QR parity, and run unified visual/CIS verification
    parsed_zoom = inspect_image.parse_qr_region(args.zoom_box) if args.zoom_box else None
    protected = verify_print.load_protected_regions(args.protect_manifest, args.protect_region)
    ignored = [verify_print.parse_ignore_region_arg(spec) for spec in args.ignore_region]
    eff_fit = "contain" if args.fit == "auto" else args.fit
    vp_res = render_preview(
        bleed_svg,
        stem,
        args.tile_px,
        trim_vb=trim_vb,
        source_image=args.source_image,
        traced_boxes=traced_boxes,
        diff_out=args.diff_out,
        qr_manifest=args.qr_manifest,
        zoom_box=parsed_zoom,
        zoom_center=args.zoom_center,
        protected_regions=protected,
        ignore_regions=ignored,
        fit_mode=eff_fit,
        audit_out=args.audit_out,
    )
    if args.strict and vp_res is not None and not vp_res.get("passed", True):
        sys.exit(2)


if __name__ == "__main__":
    main()
