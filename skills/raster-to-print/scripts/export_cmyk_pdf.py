"""Export an outlined SVG or high-res raster graphic to print-ready CMYK PDF/X-1a (and optional CMYK TIFF).

Cross-platform (Linux & macOS):
- Vector / Hybrid (.svg): renders SVG -> vector RGB PDF via headless Chrome/Chromium (or cairosvg),
  then converts RGB PDF -> CMYK PDF/X-1a via Ghostscript with regional CMYK ICC profile.
- Direct Raster Prepress (.png/.jpg/.webp/.tif for photos, watercolors, oil paintings, 3D renders):
  checks effective DPI, applies 3 mm mirror-edge bleed (zero cropping), embeds lossless raster +
  pure-black vector crop marks into RGB PDF via pikepdf, converts to CMYK PDF/X-1a via Ghostscript,
  and optionally exports a 300 DPI lossless CMYK TIFF with embedded ICC via Pillow ImageCms.
- Finalizes exact TrimBox/BleedBox, /OutputIntents, pure 100% K vector black, and pikepdf preflight.
"""

import argparse
import contextlib
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

import pikepdf

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

PT_PER_MM = 72.0 / 25.4
MM_PER_INCH = 25.4
MAX_PDF13_MM = 5080.0  # PDF 1.3 page ceiling: 200 in = 14400 pt
RASTER_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff")

CHROME_CANDIDATES = [
    "google-chrome",
    "chromium",
    "chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]

ICC_SEARCH_DIRS = [
    "/usr/share/color/icc",
    "/usr/local/share/color/icc",
    os.path.expanduser("~/.local/share/icc"),
    "/System/Library/ColorSync/Profiles",
    "/Library/ColorSync/Profiles",
]

GHOSTSCRIPT_ICC_GLOBS = [
    "/opt/homebrew/Cellar/ghostscript/*/share/ghostscript/iccprofiles/default_cmyk.icc",
    "/opt/homebrew/share/ghostscript/*/iccprofiles/default_cmyk.icc",
    "/usr/local/Cellar/ghostscript/*/share/ghostscript/iccprofiles/default_cmyk.icc",
    "/usr/local/share/ghostscript/*/iccprofiles/default_cmyk.icc",
    "/usr/share/ghostscript/*/iccprofiles/default_cmyk.icc",
]

ICC_PROFILES_BY_REGION = {
    "asia": ["JapanColor2011Coated", "JapanColor2001Coated"],
    "eu": ["PSOcoated_v3", "CoatedFOGRA39", "FOGRA39L_coated", "ISOCoatedv2"],
    "na": ["GRACoL2006_Coated1v2", "GRACoL2013", "GRACoL_TR006_coated", "USWebCoatedSWOP", "SWOP_TR003_coated_3"],
}


def detect_locale_region() -> str | None:
    """Infer print region from OS locale (stable even when traveling)."""
    loc = (os.environ.get("LC_ALL") or os.environ.get("LANG") or "").lower()
    if any(k in loc for k in ("zh_", "ja_", "ko_", "vi_", "th_")):
        return "asia"
    if any(k in loc for k in ("de_", "fr_", "es_", "it_", "nl_", "pl_", "en_gb", "sv_", "pt_pt")):
        return "eu"
    if any(k in loc for k in ("en_us", "en_ca", "fr_ca", "es_mx")):
        return "na"
    return None


def detect_timezone_region() -> str | None:
    """Infer print region from system timezone (used only as fallback/conflict check)."""
    tz = os.environ.get("TZ", "")
    if not tz and os.path.islink("/etc/localtime"):
        tz = os.path.realpath("/etc/localtime")
    tz_low = tz.lower()
    if "asia/" in tz_low:
        return "asia"
    if "europe/" in tz_low:
        return "eu"
    if "america/" in tz_low:
        return "na"
    return None


def resolve_region(explicit_region: str) -> str:
    """Select print region: explicit > locale > timezone > asia, warning on travel mismatch."""
    if explicit_region != "auto":
        print(f"[Region] Using explicit region: {explicit_region}")
        return explicit_region

    loc_reg = detect_locale_region()
    tz_reg = detect_timezone_region()
    if loc_reg and tz_reg and loc_reg != tz_reg:
        print(
            f"[Region Notice] Locale ({loc_reg}) differs from timezone ({tz_reg}); "
            f"using {loc_reg}. Pass --region {tz_reg} if printing locally."
        )
        return loc_reg
    selected = loc_reg or tz_reg or "asia"
    source = "locale" if loc_reg else ("timezone" if tz_reg else "default")
    print(f"[Region] Auto-selected {selected} (source: {source})")
    return selected


def find_chrome() -> str | None:
    for c in CHROME_CANDIDATES:
        found = shutil.which(c) or (c if os.path.exists(c) else None)
        if found:
            return found
    return None


def find_icc_profile(
    explicit: str | None,
    region: str,
    search_dirs: list[str] | None = None,
    gs_icc_globs: list[str] | None = None,
) -> str | None:
    """Locate the preferred CMYK ICC profile, falling back to Ghostscript built-in default_cmyk.icc."""
    if explicit:
        return explicit if os.path.exists(explicit) else None
    files: list[str] = []
    for d in search_dirs if search_dirs is not None else ICC_SEARCH_DIRS:
        if os.path.isdir(d):
            files.extend(glob.glob(os.path.join(d, "**", "*.icc"), recursive=True))
            files.extend(glob.glob(os.path.join(d, "**", "*.icm"), recursive=True))
    files.sort()
    patterns = ICC_PROFILES_BY_REGION.get(region, ICC_PROFILES_BY_REGION["asia"])
    for pat in patterns:
        for f in files:
            if pat.lower() in os.path.basename(f).lower():
                return f
    # Fall back across all regions if the preferred regional profile is missing locally
    for fb_region, fallback_pats in ICC_PROFILES_BY_REGION.items():
        if fb_region == region:
            continue
        for pat in fallback_pats:
            for f in files:
                if pat.lower() in os.path.basename(f).lower():
                    print(
                        f"[ICC Fallback WARN] Requested region '{region}' ICC ({', '.join(patterns)}) not found; "
                        f"using {os.path.basename(f)} ({fb_region}). "
                        "Pass --icc-profile <path> if your print shop mandates a specific ICC.",
                        file=sys.stderr,
                    )
                    return f
    # Final fallback: Ghostscript built-in default_cmyk.icc (avoids macOS/Linux fresh-install failures)
    globs_to_check = gs_icc_globs if gs_icc_globs is not None else GHOSTSCRIPT_ICC_GLOBS
    for pattern in globs_to_check:
        matches = sorted(glob.glob(pattern))
        if matches:
            print(
                f"[ICC Fallback WARN] Requested region '{region}' ICC not found; "
                f"using Ghostscript built-in profile: {matches[-1]} "
                "(pass --icc-profile if your print shop mandates a specific regional ICC).",
                file=sys.stderr,
            )
            return matches[-1]
    return None


def select_viewing_distance_dpi(long_edge_mm: float) -> float:
    """Return industry viewing-distance target DPI from final trim long edge in mm."""
    if long_edge_mm <= 350.0:
        return 300.0
    if long_edge_mm <= 700.0:
        return 250.0
    if long_edge_mm <= 1500.0:
        return 150.0
    if long_edge_mm <= 3000.0:
        return 100.0
    return 72.0


def parse_scale_factor(scale_spec: str, total_w_mm: float, total_h_mm: float) -> float:
    """Parse --scale ('auto', '1:10', or float) and auto-scale when exceeding PDF 1.3 5080 mm limit."""
    spec = scale_spec.strip().lower()
    if spec != "auto":
        if ":" in spec:
            num_s, den_s = spec.split(":", 1)
            val = float(num_s) / float(den_s)
        else:
            val = float(spec)
        if val <= 0.0 or val > 1.0:
            raise SystemExit(f"Invalid --scale value '{scale_spec}': expected ratio in (0, 1] (e.g. 1:10).")
        return val

    max_edge = max(total_w_mm, total_h_mm)
    if max_edge <= MAX_PDF13_MM:
        return 1.0
    for candidate in (0.5, 0.2, 0.1, 0.05, 0.02, 0.01):
        if max_edge * candidate <= MAX_PDF13_MM:
            return candidate
    return MAX_PDF13_MM / max_edge


def resolve_scaled_output_path(output_path: str, scale_factor: float) -> str:
    """Append _scale1toN suffix to output PDF filename when scaled down below 1:1."""
    if scale_factor >= 0.9999:
        return output_path
    base = os.path.basename(output_path)
    if "_scale" in base.lower():
        return output_path
    inv = round(1.0 / scale_factor)
    tag = f"_scale1to{inv}" if abs(scale_factor * inv - 1.0) < 1e-3 else f"_scale{scale_factor:.3f}"
    root, ext = os.path.splitext(output_path)
    return f"{root}{tag}{ext}"


def detect_border_bg(rgb_img) -> tuple[str, tuple[int, int, int]]:
    """Classify image border as solid-white, solid-color, or full-bleed and return median RGB."""
    import numpy as np

    arr = np.array(rgb_img.convert("RGB"), dtype=np.float32)
    border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]], axis=0)
    med = np.median(border, axis=0)
    std_max = float(np.std(border, axis=0).max())
    rgb_tuple = (int(round(med[0])), int(round(med[1])), int(round(med[2])))
    if std_max < 8.0:
        if min(rgb_tuple) >= 245:
            return "solid-white", (255, 255, 255)
        return "solid-color", rgb_tuple
    return "full-bleed", rgb_tuple


def fit_raster_to_aspect(
    rgb_img,
    target_w_mm: float,
    target_h_mm: float,
    fit_mode: str,
    fill_rgb: tuple[int, int, int] = (255, 255, 255),
):
    """Adapt raster canvas to target aspect ratio via contain (pad) or cover (center-crop) without stretching."""
    from PIL import Image

    src_w, src_h = rgb_img.size
    src_ar = src_w / max(1.0, float(src_h))
    tgt_ar = target_w_mm / max(1e-6, target_h_mm)
    if abs(src_ar - tgt_ar) / max(src_ar, tgt_ar) <= 0.02:
        return rgb_img.convert("RGB")

    if fit_mode == "cover":
        if src_ar > tgt_ar:
            new_w = max(1, int(round(src_h * tgt_ar)))
            left = (src_w - new_w) // 2
            return rgb_img.convert("RGB").crop((left, 0, left + new_w, src_h))
        new_h = max(1, int(round(src_w / tgt_ar)))
        top = (src_h - new_h) // 2
        return rgb_img.convert("RGB").crop((0, top, src_w, top + new_h))

    # Default 'contain': preserve entire image proportionally centered on background fill
    if src_ar > tgt_ar:
        canvas_w = src_w
        canvas_h = max(src_h, int(round(src_w / tgt_ar)))
    else:
        canvas_h = src_h
        canvas_w = max(src_w, int(round(src_h * tgt_ar)))
    canvas = Image.new("RGB", (canvas_w, canvas_h), fill_rgb)
    canvas.paste(rgb_img.convert("RGB"), ((canvas_w - src_w) // 2, (canvas_h - src_h) // 2))
    return canvas


def apply_solid_bleed(rgb_img, bleed_px: int, fill_rgb: tuple[int, int, int]):
    """Pad image edges outward by bleed_px with a solid background color."""
    from PIL import Image

    if bleed_px <= 0:
        return rgb_img.convert("RGB")
    w, h = rgb_img.size
    canvas = Image.new("RGB", (w + 2 * bleed_px, h + 2 * bleed_px), fill_rgb)
    canvas.paste(rgb_img.convert("RGB"), (bleed_px, bleed_px))
    return canvas


def _smooth_closed_curve(pts_mm, sigma: float = 2.0):
    """Apply periodic 1D Gaussian smoothing to a closed 2D point loop."""
    import numpy as np

    n = len(pts_mm)
    if n < 6:
        return pts_mm
    radius = max(2, int(round(3.0 * sigma)))
    offsets = np.arange(-radius, radius + 1, dtype=np.float32)
    kernel = np.exp(-0.5 * (offsets / sigma) ** 2)
    kernel /= kernel.sum()
    padded = np.concatenate([pts_mm[-radius:], pts_mm, pts_mm[:radius]], axis=0)
    out = np.zeros_like(pts_mm)
    for axis in range(2):
        out[:, axis] = np.convolve(padded[:, axis], kernel, mode="valid")
    return out


def _resample_closed_polygon(pts_mm, num_samples: int):
    """Uniformly resample a closed 2D polygon along its arc length."""
    import numpy as np

    closed = np.vstack([pts_mm, pts_mm[0:1]])
    diffs = np.diff(closed, axis=0)
    seg_lens = np.hypot(diffs[:, 0], diffs[:, 1])
    total = float(seg_lens.sum())
    if total <= 1e-6:
        return pts_mm
    cum = np.concatenate([[0.0], np.cumsum(seg_lens)])
    targets = np.linspace(0.0, total, num_samples, endpoint=False)
    out = np.zeros((num_samples, 2), dtype=np.float32)
    out[:, 0] = np.interp(targets, cum, closed[:, 0])
    out[:, 1] = np.interp(targets, cum, closed[:, 1])
    return out


def _closed_catmull_rom_beziers(pts_mm) -> list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]]:
    """Convert a closed smooth point loop into cubic Bezier segments (c1, c2, p_end)."""
    n = len(pts_mm)
    segs: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]] = []
    for i in range(n):
        p_prev = pts_mm[(i - 1) % n]
        p0 = pts_mm[i]
        p1 = pts_mm[(i + 1) % n]
        p_next = pts_mm[(i + 2) % n]
        c1 = (float(p0[0] + (p1[0] - p_prev[0]) / 6.0), float(p0[1] + (p1[1] - p_prev[1]) / 6.0))
        c2 = (float(p1[0] - (p_next[0] - p0[0]) / 6.0), float(p1[1] - (p_next[1] - p0[1]) / 6.0))
        segs.append((c1, c2, (float(p1[0]), float(p1[1]))))
    return segs


def generate_diecut_beziers(
    trim_rgba_img,
    trim_w_mm: float,
    trim_h_mm: float,
    die_cut_mm: float,
    eff_dpi: float,
) -> list[tuple[tuple[float, float], list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]]]]:
    """Build smooth closed cubic Bezier die-cut contour loops in trim-mm coordinates (origin top-left).

    Args:
        trim_rgba_img: Pre-bleed trim PIL image.
        trim_w_mm: Trim canvas width in mm.
        trim_h_mm: Trim canvas height in mm.
        die_cut_mm: Outward die-cut offset distance in mm.
        eff_dpi: Effective raster DPI of trim_rgba_img.

    Returns:
        List of (start_pt_mm, bezier_segments) loops suitable for both SVG and PDF vector paths.
    """
    import numpy as np
    import trace_region

    fg_mask, _bg, _thr, _is_trans, _is_grad = trace_region.extract_bg_and_mask(
        trim_rgba_img.convert("RGBA"), bg_mode="floodfill", bg_threshold=8.0
    )
    if not fg_mask.any():
        return []

    h, w = fg_mask.shape
    offset_px = max(2, int(round(die_cut_mm / MM_PER_INCH * eff_dpi)))
    pad = offset_px + 8
    padded_fg = np.pad(fg_mask, pad, mode="constant", constant_values=False)

    try:
        from scipy import ndimage

        dist_out = ndimage.distance_transform_edt(~padded_fg)
    except ImportError:
        import cv2

        dist_out = cv2.distanceTransform((~padded_fg).astype(np.uint8), cv2.DIST_L2, 5)

    expanded = (dist_out <= float(offset_px)).astype(np.uint8)
    raw_contours: list[np.ndarray] = []
    try:
        import cv2

        cnts, _ = cv2.findContours(expanded, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        for cnt in cnts:
            if len(cnt) >= 12:
                raw_contours.append(cnt.reshape(-1, 2).astype(np.float32))
    except ImportError:
        from skimage import measure

        for cnt in measure.find_contours(expanded.astype(np.float32), 0.5):
            if len(cnt) >= 12:
                raw_contours.append(cnt[:, ::-1].astype(np.float32))

    if not raw_contours:
        return []

    # Sort contours by polygon area and keep the primary contour plus significant islands (>= 2%)
    def _poly_area(pts: np.ndarray) -> float:
        x_c, y_c = pts[:, 0], pts[:, 1]
        return 0.5 * abs(float(np.dot(x_c, np.roll(y_c, -1)) - np.dot(y_c, np.roll(x_c, -1))))

    scored = sorted(((c, _poly_area(c)) for c in raw_contours), key=lambda item: item[1], reverse=True)
    max_area = scored[0][1]
    loops: list[
        tuple[tuple[float, float], list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]]]
    ] = []

    for cnt, area in scored:
        if area < max_area * 0.02:
            continue
        pts_mm = np.empty_like(cnt)
        pts_mm[:, 0] = (cnt[:, 0] - pad) / max(1.0, float(w)) * trim_w_mm
        pts_mm[:, 1] = (cnt[:, 1] - pad) / max(1.0, float(h)) * trim_h_mm
        perim_mm = float(np.hypot(*np.diff(np.vstack([pts_mm, pts_mm[0:1]]), axis=0).T).sum())
        n_samples = max(48, min(180, int(round(perim_mm * 1.2))))
        uniform = _resample_closed_polygon(pts_mm, n_samples)
        smooth = _smooth_closed_curve(uniform, sigma=2.0)
        beziers = _closed_catmull_rom_beziers(smooth)
        start_pt = (float(smooth[0, 0]), float(smooth[0, 1]))
        loops.append((start_pt, beziers))
    return loops


def emit_linked_bleed_svg(
    svg_path: str,
    linked_png_path: str,
    trim_w_mm: float,
    trim_h_mm: float,
    bleed_mm: float,
    crop_marks: bool,
    diecut_loops=None,
) -> None:
    """Write a lightweight Illustrator-ready SVG referencing the high-res PNG externally plus vector die-cut/marks."""
    margin_mm = (bleed_mm + 7.5) if crop_marks else bleed_mm
    total_w_mm = trim_w_mm + 2.0 * margin_mm
    total_h_mm = trim_h_mm + 2.0 * margin_mm
    rel_href = os.path.relpath(os.path.abspath(linked_png_path), os.path.dirname(os.path.abspath(svg_path)))

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w_mm:.2f}mm" height="{total_h_mm:.2f}mm" '
        f'viewBox="{-margin_mm:.2f} {-margin_mm:.2f} {total_w_mm:.2f} {total_h_mm:.2f}">',
        '  <g id="layer-artwork">',
        f'    <image href="{rel_href}" x="{-bleed_mm:.2f}" y="{-bleed_mm:.2f}" '
        f'width="{trim_w_mm + 2 * bleed_mm:.2f}" height="{trim_h_mm + 2 * bleed_mm:.2f}" '
        'preserveAspectRatio="none"/>',
        "  </g>",
    ]

    if diecut_loops:
        path_cmds: list[str] = []
        for start_pt, segs in diecut_loops:
            d = [f"M{start_pt[0]:.3f},{start_pt[1]:.3f}"]
            for c1, c2, p_end in segs:
                d.append(f"C{c1[0]:.3f},{c1[1]:.3f} {c2[0]:.3f},{c2[1]:.3f} {p_end[0]:.3f},{p_end[1]:.3f}")
            d.append("Z")
            path_cmds.append(" ".join(d))
        lines.append('  <g id="layer-diecut" fill="none" stroke="#EC008C" stroke-width="0.088">')
        lines.append(f'    <path d="{" ".join(path_cmds)}"/>')
        lines.append("  </g>")

    if crop_marks:
        off = bleed_mm + 1.5
        ln = 5.0
        mark_segs = [
            (0.0, -off, 0.0, -off - ln),
            (-off, 0.0, -off - ln, 0.0),
            (trim_w_mm, -off, trim_w_mm, -off - ln),
            (trim_w_mm + off, 0.0, trim_w_mm + off + ln, 0.0),
            (0.0, trim_h_mm + off, 0.0, trim_h_mm + off + ln),
            (-off, trim_h_mm, -off - ln, trim_h_mm),
            (trim_w_mm, trim_h_mm + off, trim_w_mm, trim_h_mm + off + ln),
            (trim_w_mm + off, trim_h_mm, trim_w_mm + off + ln, trim_h_mm),
        ]
        lines.append('  <g id="layer-crop-marks" stroke="#000000" stroke-width="0.09" stroke-linecap="square">')
        for x1, y1, x2, y2 in mark_segs:
            lines.append(f'    <line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"/>')
        lines.append("  </g>")

    lines.append("</svg>\n")
    with open(svg_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"[Linked SVG] Wrote {svg_path} (links {rel_href})")


def parse_svg_mm(svg_path: str) -> tuple[float, float]:
    with open(svg_path, encoding="utf-8") as f:
        head = f.read(4096)
    w_m = re.search(r'<svg[^>]*\bwidth="([0-9.]+)mm"', head)
    h_m = re.search(r'<svg[^>]*\bheight="([0-9.]+)mm"', head)
    if not w_m or not h_m:
        raise SystemExit("SVG root must specify width and height in mm (run finalize_svg.py first).")
    return float(w_m.group(1)), float(h_m.group(1))


def compute_raster_print_metrics(
    px_w: int,
    px_h: int,
    dpi: float = 300.0,
    target_width_mm: float | None = None,
    target_height_mm: float | None = None,
) -> dict[str, float | str]:
    """Compute effective DPI, trim dimensions (mm), and 300/150 DPI max sizes for raster prepress."""
    max_w_300 = px_w / 300.0 * MM_PER_INCH
    max_h_300 = px_h / 300.0 * MM_PER_INCH
    max_w_150 = px_w / 150.0 * MM_PER_INCH
    max_h_150 = px_h / 150.0 * MM_PER_INCH

    if target_width_mm and target_width_mm > 0 and target_height_mm and target_height_mm > 0:
        trim_w_mm = target_width_mm
        trim_h_mm = target_height_mm
        eff_dpi = min(px_w / (trim_w_mm / MM_PER_INCH), px_h / (trim_h_mm / MM_PER_INCH))
    elif target_width_mm and target_width_mm > 0:
        eff_dpi = px_w / (target_width_mm / MM_PER_INCH)
        trim_w_mm = target_width_mm
        trim_h_mm = target_width_mm * (px_h / max(1, px_w))
    elif target_height_mm and target_height_mm > 0:
        eff_dpi = px_h / (target_height_mm / MM_PER_INCH)
        trim_h_mm = target_height_mm
        trim_w_mm = target_height_mm * (px_w / max(1, px_h))
    else:
        eff_dpi = dpi
        trim_w_mm = px_w / eff_dpi * MM_PER_INCH
        trim_h_mm = px_h / eff_dpi * MM_PER_INCH

    recommended_dpi = select_viewing_distance_dpi(max(trim_w_mm, trim_h_mm))
    tier = "optimal" if eff_dpi >= recommended_dpi else ("large-format" if eff_dpi >= 150.0 else "low-dpi")
    return {
        "effective_dpi": eff_dpi,
        "recommended_dpi": recommended_dpi,
        "trim_w_mm": trim_w_mm,
        "trim_h_mm": trim_h_mm,
        "max_w_300_mm": max_w_300,
        "max_h_300_mm": max_h_300,
        "max_w_150_mm": max_w_150,
        "max_h_150_mm": max_h_150,
        "quality_tier": tier,
    }


def apply_mirror_bleed(rgb_img, bleed_px: int):
    """Extend image edges outward by bleed_px using seamless mirror reflection (zero cropping)."""
    import numpy as np
    from PIL import Image

    if bleed_px <= 0:
        return rgb_img.convert("RGB")
    arr = np.array(rgb_img.convert("RGB"), dtype=np.uint8)
    pad_mode = "reflect" if bleed_px < min(arr.shape[0], arr.shape[1]) else "edge"
    padded = np.pad(arr, ((bleed_px, bleed_px), (bleed_px, bleed_px), (0, 0)), mode=pad_mode)
    return Image.fromarray(padded, mode="RGB")


def prepare_raster_for_print(
    image_path: str,
    bleed_mm: float,
    dpi: float = 300.0,
    target_width_mm: float | None = None,
    bleed_mode: str = "mirror",
    target_height_mm: float | None = None,
    fit_mode: str = "auto",
    preset: str | None = None,
):
    """Load raster image, adapt aspect ratio without stretching, check effective DPI, and apply bleed."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    src_rgba = Image.open(image_path).convert("RGBA")
    bg_white = Image.new("RGBA", src_rgba.size, (255, 255, 255, 255))
    src_rgb = Image.alpha_composite(bg_white, src_rgba).convert("RGB")

    if preset:
        import inspect_image

        pw, ph = inspect_image.resolve_preset_mm(preset, float(src_rgb.width), float(src_rgb.height))
        target_width_mm = target_width_mm if target_width_mm is not None else pw
        target_height_mm = target_height_mm if target_height_mm is not None else ph

    bg_type, bg_rgb = detect_border_bg(src_rgb)
    resolved_fit = ("cover" if bg_type == "full-bleed" else "contain") if fit_mode == "auto" else fit_mode
    if target_width_mm and target_width_mm > 0 and target_height_mm and target_height_mm > 0:
        src_ar = src_rgb.width / max(1.0, float(src_rgb.height))
        tgt_ar = target_width_mm / max(1e-6, target_height_mm)
        ar_diff = abs(src_ar - tgt_ar) / max(src_ar, tgt_ar)
        if ar_diff > 0.02:
            alt_flag = "--fit contain" if resolved_fit == "cover" else "--fit cover"
            print(
                f"[Fit] Aspect ratio differs by {ar_diff * 100:.1f}% (bg={bg_type}); "
                f"using {resolved_fit} (pass {alt_flag} to override)."
            )
        fill_rgb = bg_rgb if bg_type != "full-bleed" else (255, 255, 255)
        src_rgb = fit_raster_to_aspect(
            src_rgb, target_width_mm, target_height_mm, fit_mode=resolved_fit, fill_rgb=fill_rgb
        )

    metrics = compute_raster_print_metrics(
        src_rgb.width,
        src_rgb.height,
        dpi=dpi,
        target_width_mm=target_width_mm,
        target_height_mm=target_height_mm,
    )
    eff_dpi = float(metrics["effective_dpi"])
    rec_dpi = float(metrics["recommended_dpi"])
    trim_w_mm = float(metrics["trim_w_mm"])
    trim_h_mm = float(metrics["trim_h_mm"])

    print(
        f"[Raster Prepress] Source: {src_rgb.width}x{src_rgb.height} px | bg={bg_type} | "
        f"Effective DPI: {eff_dpi:.1f} (viewing-distance target: {rec_dpi:.0f} DPI, {metrics['quality_tier']}) | "
        f"Trim: {trim_w_mm:.1f}x{trim_h_mm:.1f}mm | "
        f"Max 300 DPI: {metrics['max_w_300_mm']:.1f}x{metrics['max_h_300_mm']:.1f}mm"
    )
    if eff_dpi < min(150.0, rec_dpi):
        print(
            f"[DPI WARNING] Effective resolution is {eff_dpi:.1f} DPI (< {min(150.0, rec_dpi):.0f} DPI). "
            "Reduce physical print dimensions or provide a higher-resolution source image."
        )

    if bleed_mode == "crop":
        # Treat outer bleed_mm of source image as bleed (trim box inset by bleed_mm)
        bled_img = src_rgb
        trim_w_mm = max(1.0, trim_w_mm - 2.0 * bleed_mm)
        trim_h_mm = max(1.0, trim_h_mm - 2.0 * bleed_mm)
    else:
        bleed_px = max(0, int(round(bleed_mm / MM_PER_INCH * eff_dpi)))
        use_solid = bleed_mode == "solid" or (bleed_mode == "auto" and bg_type != "full-bleed")
        bled_img = apply_solid_bleed(src_rgb, bleed_px, bg_rgb) if use_solid else apply_mirror_bleed(src_rgb, bleed_px)

    metrics["bg_type"] = bg_type
    metrics["resolved_fit"] = resolved_fit
    metrics["trim_img"] = src_rgb
    return bled_img, trim_w_mm, trim_h_mm, eff_dpi, metrics


def raster_to_rgb_pdf(
    bled_rgb_img,
    rgb_pdf: str,
    trim_w_mm: float,
    trim_h_mm: float,
    bleed_mm: float,
    crop_marks: bool,
    diecut_loops=None,
    scale_factor: float = 1.0,
) -> tuple[float, float]:
    """Build a lossless RGB PDF 1.3 with exact mm page dimensions, vector crop marks, and optional die-cut paths."""
    margin_mm = (bleed_mm + 7.5) if crop_marks else bleed_mm
    total_w_mm = (trim_w_mm + 2.0 * margin_mm) * scale_factor
    total_h_mm = (trim_h_mm + 2.0 * margin_mm) * scale_factor
    s_margin = margin_mm * scale_factor
    s_bleed = bleed_mm * scale_factor
    s_trim_w = trim_w_mm * scale_factor
    s_trim_h = trim_h_mm * scale_factor

    page_w_pt = total_w_mm * PT_PER_MM
    page_h_pt = total_h_mm * PT_PER_MM
    img_x_pt = (s_margin - s_bleed) * PT_PER_MM
    img_y_pt = (s_margin - s_bleed) * PT_PER_MM
    img_w_pt = (s_trim_w + 2.0 * s_bleed) * PT_PER_MM
    img_h_pt = (s_trim_h + 2.0 * s_bleed) * PT_PER_MM

    rgb_clean = bled_rgb_img.convert("RGB")
    pdf = pikepdf.Pdf.new()
    page = pdf.add_blank_page(page_size=(page_w_pt, page_h_pt))

    im_stream = pdf.make_stream(rgb_clean.tobytes())
    im_stream["/Type"] = pikepdf.Name("/XObject")
    im_stream["/Subtype"] = pikepdf.Name("/Image")
    im_stream["/Width"] = rgb_clean.width
    im_stream["/Height"] = rgb_clean.height
    im_stream["/ColorSpace"] = pikepdf.Name("/DeviceRGB")
    im_stream["/BitsPerComponent"] = 8

    page["/Resources"] = pikepdf.Dictionary({"/XObject": pikepdf.Dictionary({"/Im0": im_stream})})

    cmds = [f"q {img_w_pt:.4f} 0 0 {img_h_pt:.4f} {img_x_pt:.4f} {img_y_pt:.4f} cm /Im0 Do Q"]
    if diecut_loops:
        # Pure CMYK 100% Magenta (0 1 0 0 K, 0.25 pt) vector die-cut path for cutting plotters
        cmds.append("q 0 1 0 0 K 0.25 w 1 j 1 J")
        for start_pt, segs in diecut_loops:
            sx = (s_margin + start_pt[0] * scale_factor) * PT_PER_MM
            sy = (total_h_mm - s_margin - start_pt[1] * scale_factor) * PT_PER_MM
            cmds.append(f"{sx:.2f} {sy:.2f} m")
            for c1, c2, p_end in segs:
                x1 = (s_margin + c1[0] * scale_factor) * PT_PER_MM
                y1 = (total_h_mm - s_margin - c1[1] * scale_factor) * PT_PER_MM
                x2 = (s_margin + c2[0] * scale_factor) * PT_PER_MM
                y2 = (total_h_mm - s_margin - c2[1] * scale_factor) * PT_PER_MM
                x3 = (s_margin + p_end[0] * scale_factor) * PT_PER_MM
                y3 = (total_h_mm - s_margin - p_end[1] * scale_factor) * PT_PER_MM
                cmds.append(f"{x1:.2f} {y1:.2f} {x2:.2f} {y2:.2f} {x3:.2f} {y3:.2f} c")
            cmds.append("h S")
        cmds.append("Q")

    if crop_marks:
        tx0 = s_margin * PT_PER_MM
        ty0 = s_margin * PT_PER_MM
        tx1 = (total_w_mm - s_margin) * PT_PER_MM
        ty1 = (total_h_mm - s_margin) * PT_PER_MM
        off = (s_bleed + 1.5 * scale_factor) * PT_PER_MM
        ln = 5.0 * scale_factor * PT_PER_MM
        lines = [
            (tx0, ty0 - off, tx0, ty0 - off - ln),
            (tx0 - off, ty0, tx0 - off - ln, ty0),
            (tx1, ty0 - off, tx1, ty0 - off - ln),
            (tx1 + off, ty0, tx1 + off + ln, ty0),
            (tx0, ty1 + off, tx0, ty1 + off + ln),
            (tx0 - off, ty1, tx0 - off - ln, ty1),
            (tx1, ty1 + off, tx1, ty1 + off + ln),
            (tx1 + off, ty1, tx1 + off + ln, ty1),
        ]
        cmds.append("q 0 0 0 1 K 0.35 w 2 J")
        for x1, y1, x2, y2 in lines:
            cmds.append(f"{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S")
        cmds.append("Q")

    page.Contents = pdf.make_stream(("\n".join(cmds) + "\n").encode("ascii"))
    pdf.save(rgb_pdf, min_version="1.3", object_stream_mode=pikepdf.ObjectStreamMode.disable)
    return total_w_mm, total_h_mm


def export_cmyk_tiff(bled_rgb_img, icc_path: str, output_tiff: str, eff_dpi: float) -> None:
    """Convert an RGB raster image to lossless CMYK TIFF with embedded ICC via Pillow ImageCms."""
    from PIL import ImageCms

    srgb_prof = ImageCms.createProfile("sRGB")
    cmyk_prof = ImageCms.getOpenProfile(icc_path)
    cmyk_img = ImageCms.profileToProfile(
        bled_rgb_img.convert("RGB"),
        srgb_prof,
        cmyk_prof,
        renderingIntent=ImageCms.Intent.PERCEPTUAL,
        outputMode="CMYK",
    )
    with open(icc_path, "rb") as f:
        icc_bytes = f.read()
    cmyk_img.save(
        output_tiff,
        format="TIFF",
        compression="tiff_lzw",
        dpi=(eff_dpi, eff_dpi),
        icc_profile=icc_bytes,
    )
    print(f"Exported CMYK TIFF: {output_tiff} ({eff_dpi:.1f} DPI, ICC: {os.path.basename(icc_path)})")


def svg_to_rgb_pdf(svg_path: str, rgb_pdf: str, w_mm: float, h_mm: float) -> None:
    """Render an SVG file to an RGB PDF using headless Chrome/Chromium or cairosvg fallback."""
    chrome = find_chrome()
    if not chrome:
        try:
            import cairosvg

            cairosvg.svg2pdf(url=svg_path, write_to=rgb_pdf)
            print("[Renderer] Used cairosvg fallback (no Chrome/Chromium found).")
            return
        except ImportError as exc:
            raise SystemExit(
                "Neither Chrome/Chromium nor cairosvg is available. Install chromium or run with --with cairosvg."
            ) from exc

    abs_svg = os.path.abspath(svg_path)
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tf:
        tf.write(
            f"""<!DOCTYPE html>
<html>
<head>
<style>
  @page {{ size: {w_mm:.2f}mm {h_mm:.2f}mm; margin: 0; }}
  html, body {{ margin: 0; padding: 0; width: {w_mm:.2f}mm; height: {h_mm:.2f}mm; overflow: hidden; }}
  img {{ width: {w_mm:.2f}mm; height: {h_mm:.2f}mm; display: block; }}
</style>
</head>
<body><img src="file://{abs_svg}"/></body>
</html>"""
        )
        html_path = tf.name

    try:
        subprocess.run(
            [
                chrome,
                "--headless",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--print-to-pdf={rgb_pdf}",
                f"file://{html_path}",
            ],
            check=True,
        )
    finally:
        os.unlink(html_path)


_CMYK_BLACK_RE = re.compile(rb"([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+(k|K)\b")
_LINE_WIDTH_RE = re.compile(rb"([0-9.]+)\s+w\b")


def _normalize_cmyk_stream(stream_bytes: bytes) -> bytes:
    """Convert rich-black CMYK vector operators to pure 100% K (leaves raster /XObject shadows intact)."""

    def repl(m: re.Match[bytes]) -> bytes:
        c, m_val, y, k = float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
        op = m.group(5)
        if k >= 0.80 and c >= 0.55 and m_val >= 0.55 and y >= 0.55 and abs(c - m_val) < 0.25 and abs(m_val - y) < 0.25:
            return b"0 0 0 1 " + op
        return m.group(0)

    return _CMYK_BLACK_RE.sub(repl, stream_bytes)


def build_gs_command(gs: str, icc: str, rgb_pdf: str, output_pdf: str) -> list[str]:
    """Build lossless Ghostscript PDF/X-1a command with SAFER read access for the ICC profile directory."""
    icc_dir = os.path.dirname(os.path.abspath(icc))
    return [
        gs,
        "-dSAFER",
        f"--permit-file-read={icc_dir}/",
        "-dBATCH",
        "-dNOPAUSE",
        "-dPDFX=true",
        "-dPDFACompatibilityPolicy=1",
        "-dCompatibilityLevel=1.3",
        "-dOverrideICC=true",
        "-dAutoFilterColorImages=false",
        "-dColorImageFilter=/FlateEncode",
        "-dDownsampleColorImages=false",
        "-dAutoFilterGrayImages=false",
        "-dGrayImageFilter=/FlateEncode",
        "-dDownsampleGrayImages=false",
        "-sDEVICE=pdfwrite",
        "-sColorConversionStrategy=CMYK",
        "-dProcessColorModel=/DeviceCMYK",
        f"-sOutputICCProfile={icc}",
        f"-sOutputFile={output_pdf}",
        rgb_pdf,
    ]


def finalize_cmyk_pdf(
    pdf_path: str,
    w_mm: float,
    h_mm: float,
    bleed_mm: float,
    crop_marks: bool,
    icc_path: str | None = None,
    scale_factor: float = 1.0,
) -> None:
    """Write TrimBox/BleedBox, PDF/X-1a OutputIntents and DocInfo, normalize black to 100% K, and keep PDF 1.3."""
    s_bleed = bleed_mm * scale_factor
    margin_mm = (bleed_mm + 7.5) * scale_factor if crop_marks else s_bleed
    trim_x0 = margin_mm * PT_PER_MM
    trim_y0 = margin_mm * PT_PER_MM
    trim_x1 = (w_mm - margin_mm) * PT_PER_MM
    trim_y1 = (h_mm - margin_mm) * PT_PER_MM

    bleed_x0 = (margin_mm - s_bleed) * PT_PER_MM
    bleed_y0 = (margin_mm - s_bleed) * PT_PER_MM
    bleed_x1 = (w_mm - margin_mm + s_bleed) * PT_PER_MM
    bleed_y1 = (h_mm - margin_mm + s_bleed) * PT_PER_MM

    with pikepdf.open(pdf_path, allow_overwriting_input=True) as pdf:
        for page in pdf.pages:
            page.TrimBox = [trim_x0, trim_y0, trim_x1, trim_y1]
            page.BleedBox = [bleed_x0, bleed_y0, bleed_x1, bleed_y1]
            contents = page.get("/Contents")
            if contents is not None:
                streams = contents if isinstance(contents, pikepdf.Array) else [contents]
                for s in streams:
                    raw = s.read_bytes()
                    fixed = _normalize_cmyk_stream(raw)
                    if fixed != raw:
                        s.write(fixed)

        if (
            icc_path
            and os.path.exists(icc_path)
            and ("/OutputIntents" not in pdf.Root or len(pdf.Root["/OutputIntents"]) == 0)
        ):
            with open(icc_path, "rb") as icc_f:
                icc_bytes = icc_f.read()
            icc_name = os.path.splitext(os.path.basename(icc_path))[0]
            icc_stream = pdf.make_stream(icc_bytes)
            icc_stream["/N"] = 4
            icc_stream["/Alternate"] = pikepdf.Name("/DeviceCMYK")
            intent = pikepdf.Dictionary(
                {
                    "/Type": pikepdf.Name("/OutputIntent"),
                    "/S": pikepdf.Name("/GTS_PDFX"),
                    "/OutputConditionIdentifier": pikepdf.String(icc_name),
                    "/Info": pikepdf.String(icc_name),
                    "/DestOutputProfile": icc_stream,
                }
            )
            pdf.Root["/OutputIntents"] = pikepdf.Array([pdf.make_indirect(intent)])

        if "/GTS_PDFXVersion" not in pdf.docinfo:
            pdf.docinfo["/GTS_PDFXVersion"] = "PDF/X-1:2001"
        if "/GTS_PDFXConformance" not in pdf.docinfo:
            pdf.docinfo["/GTS_PDFXConformance"] = "PDF/X-1a:2001"
        if "/Trapped" not in pdf.docinfo:
            pdf.docinfo["/Trapped"] = pikepdf.Name("/False")

        pdf.save(pdf_path, min_version="1.3", object_stream_mode=pikepdf.ObjectStreamMode.disable)


def check_svg_transparency(svg_path: str) -> list[str]:
    """Scan an SVG for PDF/X-1a transparency hazards (opacity < 1, rgba, <mask>, or RGBA <image>)."""
    import base64
    import io

    with open(svg_path, encoding="utf-8") as f:
        svg_text = f.read()

    warnings: list[str] = []
    op_hits = 0
    for m in re.finditer(r'(?:fill-opacity|stroke-opacity|\bopacity)\s*=\s*"([^"]+)"', svg_text):
        try:
            if float(m.group(1).strip()) < 0.999:
                op_hits += 1
        except ValueError:
            pass
    for m in re.finditer(r"(?:fill-opacity|stroke-opacity|\bopacity)\s*:\s*([0-9.]+)", svg_text):
        try:
            if float(m.group(1)) < 0.999:
                op_hits += 1
        except ValueError:
            pass
    if op_hits:
        warnings.append(
            f"SVG contains {op_hits} opacity attribute(s) < 1.0 (use pre-blended opaque hex colors for PDF/X-1a)."
        )

    rgba_hits = 0
    for m in re.finditer(r"rgba\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*([0-9.]+)\s*\)", svg_text):
        try:
            if float(m.group(1)) < 0.999:
                rgba_hits += 1
        except ValueError:
            pass
    if rgba_hits:
        warnings.append(f"SVG contains {rgba_hits} semi-transparent rgba(...) color(s).")

    if re.search(r"<mask\b", svg_text):
        warnings.append("SVG contains a <mask> element (use vector <clipPath> or pre-composited RGB PNG instead).")

    svg_dir = os.path.dirname(os.path.abspath(svg_path))
    alpha_images = 0
    try:
        from PIL import Image

        for m in re.finditer(r"<image\b[^>]*>", svg_text):
            tag = m.group(0)
            href_m = re.search(r'(?:xlink:)?href="([^"]+)"', tag)
            if not href_m:
                continue
            href = href_m.group(1).strip()
            try:
                if href.startswith("data:image/") and ";base64," in href:
                    raw = base64.b64decode(href.split(";base64,", 1)[1])
                    im = Image.open(io.BytesIO(raw))
                elif not href.startswith(("http://", "https://", "data:")):
                    img_path = href if os.path.isabs(href) else os.path.join(svg_dir, href)
                    if not os.path.isfile(img_path):
                        continue
                    im = Image.open(img_path)
                else:
                    continue
                if "A" in im.getbands() and im.getchannel("A").getextrema()[0] < 255:
                    alpha_images += 1
            except Exception:
                continue
    except ImportError:
        pass
    if alpha_images:
        warnings.append(
            f"SVG embeds {alpha_images} RGBA <image> element(s) with alpha transparency "
            "(pre-composite onto opaque RGB PNG before PDF/X-1a export)."
        )
    return warnings


def _inspect_page_vector_retention(page: pikepdf.Page, raw_stream: bytes) -> tuple[int, int, int]:
    """Return (image_xobject_count, total_stream_bytes, vector_path_op_count) across page and Form XObjects."""
    res = page.get("/Resources", pikepdf.Dictionary())
    xobjs = res.get("/XObject", pikepdf.Dictionary())
    image_count = 0
    streams: list[bytes] = [raw_stream]

    for xo_val in xobjs.values():
        if not isinstance(xo_val, pikepdf.Stream):
            continue
        subtype = str(xo_val.get("/Subtype", ""))
        if subtype == "/Image":
            image_count += 1
        elif subtype == "/Form":
            with contextlib.suppress(Exception):
                streams.append(xo_val.read_bytes())
            sub_res = xo_val.get("/Resources", pikepdf.Dictionary())
            sub_xobjs = sub_res.get("/XObject", pikepdf.Dictionary())
            for sub_val in sub_xobjs.values():
                if isinstance(sub_val, pikepdf.Stream) and str(sub_val.get("/Subtype", "")) == "/Image":
                    image_count += 1

    combined = b"\n".join(streams)
    vector_ops = len(re.findall(rb"(?:^|[\s\]])(?:m|l|c|v|y)(?:$|[\s\[/])", combined))
    return image_count, len(combined), vector_ops


def preflight_check(pdf_path: str, expect_vector: bool = False) -> None:
    """Verify PDF/X-1a print readiness: PDF <=1.3, OutputIntents, 0 fonts, 0 RGB, no SMask, vector retention."""
    issues: list[str] = []
    warnings: list[str] = []
    with pikepdf.open(pdf_path) as pdf:
        if float(pdf.pdf_version) > 1.3:
            issues.append(f"PDF version is {pdf.pdf_version} (PDF/X-1a requires <= 1.3)")
        if "/OutputIntents" not in pdf.Root or len(pdf.Root["/OutputIntents"]) == 0:
            issues.append("Root: missing /OutputIntents (embedded CMYK ICC profile)")
        for idx, page in enumerate(pdf.pages, start=1):
            if "/TrimBox" not in page:
                issues.append(f"Page {idx}: missing /TrimBox")
            if "/BleedBox" not in page:
                issues.append(f"Page {idx}: missing /BleedBox")
            res = page.get("/Resources", pikepdf.Dictionary())
            if "/Font" in res and len(res["/Font"]) > 0:
                issues.append(f"Page {idx}: found {len(res['/Font'])} un-outlined font(s)")
            ext_gs = res.get("/ExtGState", pikepdf.Dictionary())
            for gs_name, gs_val in ext_gs.items():
                if isinstance(gs_val, pikepdf.Dictionary) and "/SMask" in gs_val and str(gs_val["/SMask"]) != "/None":
                    issues.append(f"Page {idx}: unflattened transparency /SMask in {gs_name}")
            cs_dict = res.get("/ColorSpace", pikepdf.Dictionary())
            for cs_name, cs_val in cs_dict.items():
                cs_str = str(cs_val)
                if "DeviceRGB" in cs_str or "CalRGB" in cs_str:
                    issues.append(f"Page {idx}: RGB color space {cs_name} ({cs_str})")
            xobjs = res.get("/XObject", pikepdf.Dictionary())
            for xo_name, xo_val in xobjs.items():
                if isinstance(xo_val, pikepdf.Stream) and str(xo_val.get("/Subtype", "")) == "/Image":
                    xo_cs = str(xo_val.get("/ColorSpace", ""))
                    if "DeviceRGB" in xo_cs or "CalRGB" in xo_cs:
                        issues.append(f"Page {idx}: RGB image XObject {xo_name} ({xo_cs})")
            contents = page.get("/Contents")
            if contents is None:
                raw_stream = b""
            else:
                streams = contents if isinstance(contents, pikepdf.Array) else [contents]
                raw_stream = b"".join(s.read_bytes() for s in streams)
            if b"DeviceRGB" in raw_stream or b" rg\n" in raw_stream or b" RG\n" in raw_stream:
                issues.append(f"Page {idx}: DeviceRGB operator found in content stream")
            if expect_vector:
                img_cnt, stream_bytes, vec_ops = _inspect_page_vector_retention(page, raw_stream)
                if img_cnt >= 1 and stream_bytes < 1024 and vec_ops <= 24:
                    issues.append(
                        f"Page {idx}: Vector SVG was rasterized during PDF/X-1a export "
                        f"({stream_bytes} B content stream, {vec_ops} vector ops, {img_cnt} /Image XObject(s); "
                        "likely caused by opacity or RGBA transparency). Remove opacity/alpha channels and retry."
                    )
            # Lightweight vector TAC (>320%) and hairline (<0.25pt) warnings
            max_tac = max(
                (
                    float(m.group(1)) + float(m.group(2)) + float(m.group(3)) + float(m.group(4))
                    for m in _CMYK_BLACK_RE.finditer(raw_stream)
                ),
                default=0.0,
            )
            if max_tac > 3.20:
                warnings.append(f"Page {idx}: vector TAC reaches {max_tac * 100:.0f}% (> 320%)")
            min_lw = min(
                (float(m.group(1)) for m in _LINE_WIDTH_RE.finditer(raw_stream) if float(m.group(1)) > 0),
                default=1.0,
            )
            if min_lw < 0.25:
                warnings.append(f"Page {idx}: hairline stroke {min_lw:.2f} pt (< 0.25 pt)")

    if issues:
        raise SystemExit("[Preflight FAIL]\n- " + "\n- ".join(issues))
    for w in warnings:
        print(f"[Preflight WARN] {w}")
    print("[Preflight PASS] PDF 1.3, OutputIntents, 0 fonts, 0 DeviceRGB, 0 SMask, 100% K, TrimBox/BleedBox verified.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export an outlined SVG or high-res raster image to print-ready CMYK PDF/X-1a (or CMYK TIFF)."
    )
    parser.add_argument("input_file", help="Input bleed SVG or raster image (.png/.jpg/.webp/.tif)")
    parser.add_argument("output_file", help="Output CMYK PDF (.pdf) or CMYK TIFF (.tif/.tiff) path")
    parser.add_argument("--bleed-mm", type=float, default=3.0, help="Bleed width in mm (default: 3.0)")
    parser.add_argument("--crop-marks", dest="crop_marks", action="store_true", default=True)
    parser.add_argument("--no-crop-marks", dest="crop_marks", action="store_false")
    parser.add_argument(
        "--region",
        choices=["auto", "asia", "eu", "na"],
        default="auto",
        help="Print standard region: auto (locale-first), asia, eu, or na",
    )
    parser.add_argument("--icc-profile", default=None, help="Explicit path to CMYK ICC profile")
    parser.add_argument(
        "--dpi", type=float, default=300.0, help="Raster print DPI when input is an image (default: 300)"
    )
    parser.add_argument(
        "--preset",
        default=None,
        help="Optional print paper preset for raster input (A0..A5, B1, B2, postcard, sticker-50/80/100)",
    )
    parser.add_argument(
        "--target-width-mm", type=float, default=None, help="Optional target trim width in mm for raster input"
    )
    parser.add_argument(
        "--target-height-mm", type=float, default=None, help="Optional target trim height in mm for raster input"
    )
    parser.add_argument(
        "--fit",
        choices=["auto", "contain", "cover"],
        default="auto",
        help="Aspect-ratio fit (default: auto -> cover for full-bleed photos, contain for solid backgrounds)",
    )
    parser.add_argument(
        "--bleed-mode",
        choices=["auto", "mirror", "solid", "crop"],
        default="auto",
        help="Raster bleed strategy: auto (solid for flat bg, mirror for full-bleed), mirror, solid, or crop",
    )
    parser.add_argument(
        "--die-cut-mm",
        type=float,
        default=None,
        help="Optional outward vector die-cut contour offset in mm (e.g. 2.0 for stickers/standees)",
    )
    parser.add_argument(
        "--linked-svg",
        default=None,
        help="Optional lightweight Illustrator SVG path linking the bleed PNG plus vector die-cut/crop marks",
    )
    parser.add_argument(
        "--scale",
        default="auto",
        help="PDF scale factor ('auto', '1:10', or float <= 1.0); auto-scales when exceeding PDF 1.3 5080 mm ceiling",
    )
    parser.add_argument(
        "--cmyk-tiff", default=None, help="Optional secondary 300 DPI CMYK TIFF output path (raster mode)"
    )
    parser.add_argument(
        "--source-image",
        default=None,
        help="Optional original source raster image to verify the final CMYK PDF TrimBox proof end-to-end",
    )
    parser.add_argument(
        "--protect-manifest",
        default=None,
        help="Optional JSON manifest of protected CIS/Logo regions for final CMYK PDF verification",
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
        help="Optional output path for final CMYK PDF visual audit contact sheet PNG",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 2 if final CMYK PDF visual verification fails (default: warn for agent fix loop)",
    )
    args = parser.parse_args()

    is_raster = args.input_file.lower().endswith(RASTER_EXTENSIONS)
    out_is_tiff = args.output_file.lower().endswith((".tif", ".tiff"))

    region = resolve_region(args.region)
    icc = find_icc_profile(args.icc_profile, region)
    if not icc:
        raise SystemExit(
            "No CMYK ICC profile found (e.g. JapanColor2001Coated.icc).\n"
            "Pass --icc-profile /path/to/JapanColor2001Coated.icc or install icc-profiles / ghostscript."
        )

    diecut_loops = None
    scale_factor = 1.0
    final_output = args.output_file
    verify_fit = args.fit

    if is_raster:
        bled_img, trim_w_mm, trim_h_mm, eff_dpi, metrics = prepare_raster_for_print(
            args.input_file,
            bleed_mm=args.bleed_mm,
            dpi=args.dpi,
            target_width_mm=args.target_width_mm,
            bleed_mode=args.bleed_mode,
            target_height_mm=args.target_height_mm,
            fit_mode=args.fit,
            preset=args.preset,
        )
        verify_fit = str(metrics.get("resolved_fit", args.fit))
        if args.die_cut_mm and args.die_cut_mm > 0:
            trim_img = metrics["trim_img"]
            diecut_loops = generate_diecut_beziers(trim_img, trim_w_mm, trim_h_mm, args.die_cut_mm, eff_dpi)
            print(f"[Die-Cut] Generated {len(diecut_loops)} smooth vector loop(s) at +{args.die_cut_mm:.1f} mm offset")

        if args.linked_svg:
            linked_png = os.path.splitext(args.linked_svg)[0] + "_bleed.png"
            bled_img.save(linked_png, format="PNG")
            emit_linked_bleed_svg(
                args.linked_svg,
                linked_png,
                trim_w_mm,
                trim_h_mm,
                args.bleed_mm,
                args.crop_marks,
                diecut_loops=diecut_loops,
            )

        if out_is_tiff:
            export_cmyk_tiff(bled_img, icc, args.output_file, eff_dpi)
            return
        if args.cmyk_tiff:
            export_cmyk_tiff(bled_img, icc, args.cmyk_tiff, eff_dpi)

        margin_mm = (args.bleed_mm + 7.5) if args.crop_marks else args.bleed_mm
        raw_total_w = trim_w_mm + 2.0 * margin_mm
        raw_total_h = trim_h_mm + 2.0 * margin_mm
        scale_factor = parse_scale_factor(args.scale, raw_total_w, raw_total_h)
        if scale_factor < 0.9999:
            final_output = resolve_scaled_output_path(args.output_file, scale_factor)
            print(
                f"[Scale Mode] Canvas {raw_total_w:.1f}x{raw_total_h:.1f}mm exceeds PDF 1.3 "
                f"({MAX_PDF13_MM:.0f}mm); exporting at scale {scale_factor:g} -> {final_output}"
            )

    gs = shutil.which("gs")
    if not gs:
        hint = ""
        if is_raster:
            hint = "\nTip: Pass a .tif output path (e.g. poster_cmyk.tif) to export a CMYK TIFF without Ghostscript."
        raise SystemExit(
            "Ghostscript (gs) is required for CMYK PDF/X-1a conversion.\n"
            "Install on macOS: brew install ghostscript\n"
            "Install on Ubuntu/Debian: sudo apt-get install -y ghostscript icc-profiles" + hint
        )

    with tempfile.TemporaryDirectory() as tmp_dir:
        rgb_pdf = os.path.join(tmp_dir, "input_rgb.pdf")
        # Copy ICC to a whitespace-free temp path so Ghostscript -dSAFER reads macOS ColorSync profiles cleanly
        safe_icc = os.path.join(tmp_dir, "profile.icc")
        shutil.copy2(icc, safe_icc)

        if is_raster:
            w_mm, h_mm = raster_to_rgb_pdf(
                bled_img,
                rgb_pdf,
                trim_w_mm,
                trim_h_mm,
                args.bleed_mm,
                args.crop_marks,
                diecut_loops=diecut_loops,
                scale_factor=scale_factor,
            )
        else:
            import assemble_svg

            svg_for_pdf = args.input_file
            with open(args.input_file, encoding="utf-8") as sf:
                raw_svg_text = sf.read()
            if assemble_svg.has_local_images(raw_svg_text):
                inlined_svg_text, img_cnt = assemble_svg.inline_local_images(
                    raw_svg_text, os.path.dirname(os.path.abspath(args.input_file))
                )
                svg_for_pdf = os.path.join(tmp_dir, "inlined_input.svg")
                with open(svg_for_pdf, "w", encoding="utf-8") as out_sf:
                    out_sf.write(inlined_svg_text)
                print(
                    f"[Image Embed] Inlined {img_cnt} local <image> asset(s) into temp SVG for Chromium PDF rendering"
                )
            for warn in check_svg_transparency(svg_for_pdf):
                print(f"[Transparency WARN] {warn}", file=sys.stderr)
            w_mm, h_mm = parse_svg_mm(svg_for_pdf)
            svg_to_rgb_pdf(svg_for_pdf, rgb_pdf, w_mm, h_mm)

        subprocess.run(build_gs_command(gs, safe_icc, rgb_pdf, final_output), check=True)
        finalize_cmyk_pdf(
            final_output,
            w_mm,
            h_mm,
            args.bleed_mm,
            args.crop_marks,
            icc_path=icc,
            scale_factor=scale_factor,
        )
        preflight_check(final_output, expect_vector=not is_raster)
        print(f"Exported CMYK PDF/X-1a: {final_output} (ICC: {os.path.basename(icc)})")

        if args.source_image:
            import verify_print

            audit_path = args.audit_out or (os.path.splitext(final_output)[0] + "_audit_sheet.png")
            vp_res = verify_print.verify_print_deliverable(
                source_path=args.source_image,
                deliverable_path=final_output,
                profile="cmyk-pdf",
                protect_manifest=args.protect_manifest,
                protect_regions=args.protect_region,
                ignore_diecut=bool(args.die_cut_mm and args.die_cut_mm > 0),
                ignore_regions=args.ignore_region,
                fit_mode=verify_fit,
                audit_out=audit_path,
            )
            for line in verify_print.format_verification_report(vp_res):
                print(line)
            if args.strict and not vp_res["passed"]:
                sys.exit(2)


if __name__ == "__main__":
    main()
