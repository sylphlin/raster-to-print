"""Finalize a raw reconstructed SVG in one pass: overlap check, outline text, bleed/marks, and band previews."""

import argparse
import io
import os
import re
import sys
import resvg_py
from PIL import Image

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import inspect_image  # noqa: E402
import outline_svg_text  # noqa: E402

MM_PER_INCH = 25.4
_PATH_TOKEN_RE = re.compile(r"[MmLlHhVvCcQqZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")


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


def check_traced_text_overlaps(svg: str) -> list[str]:
    """Detect if any vtracer <g transform='translate(tx,ty)'> group overlaps a <text> element."""
    traced_boxes: list[tuple[str, float, float, float, float]] = []
    for gm in re.finditer(r'<g\s+transform="translate\(([-+]?\d*\.?\d+),\s*([-+]?\d*\.?\d+)\)">([\s\S]*?)</g>', svg):
        tx, ty, inner = float(gm.group(1)), float(gm.group(2)), gm.group(3)
        bxs: list[tuple[float, float, float, float]] = []
        for pm in re.finditer(r'\bd="([^"]+)"', inner):
            bb = _svg_path_bbox(pm.group(1))
            if bb:
                bxs.append((tx + bb[0], ty + bb[1], tx + bb[2], ty + bb[3]))
        if bxs:
            traced_boxes.append((
                f"translate({tx:.0f},{ty:.0f})",
                min(b[0] for b in bxs),
                min(b[1] for b in bxs),
                max(b[2] for b in bxs),
                max(b[3] for b in bxs),
            ))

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


def build_crop_marks(trim_w: float, trim_h: float, bleed_px: float, px_per_mm: float) -> str:
    """Build 4-corner trim crop marks outside the bleed zone."""
    offset = bleed_px + 1.5 * px_per_mm
    length = 5.0 * px_per_mm
    stroke_w = max(0.8, 0.25 * px_per_mm * 0.352778)
    lines = [
        (0, -offset, 0, -offset - length),
        (-offset, 0, -offset - length, 0),
        (trim_w, -offset, trim_w, -offset - length),
        (trim_w + offset, 0, trim_w + offset + length, 0),
        (0, trim_h + offset, 0, trim_h + offset + length),
        (-offset, trim_h, -offset - length, trim_h),
        (trim_w, trim_h + offset, trim_w, trim_h + offset + length),
        (trim_w + offset, trim_h, trim_w + offset + length, trim_h),
    ]
    segs = [f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"/>' for x1, y1, x2, y2 in lines]
    return (
        f'<g id="layer-crop-marks" stroke="#000000" stroke-width="{stroke_w:.2f}" '
        f'stroke-linecap="square">\n    ' + "\n    ".join(segs) + "\n  </g>"
    )


def add_bleed_and_marks(input_svg: str, output_svg: str, bleed_mm: float, crop_marks: bool, dpi: float) -> None:
    """Expand canvas for bleed, extend full-canvas background rects, and add optional crop marks."""
    with open(input_svg, encoding="utf-8") as f:
        svg = f.read()

    vb_match = re.search(r'viewBox="([^"]+)"', svg)
    if not vb_match:
        raise SystemExit("Input SVG must have a viewBox attribute.")
    vx, vy, vw, vh = (float(v) for v in vb_match.group(1).split())

    w_match = re.search(r'<svg[^>]*\bwidth="([^"]+)"', svg)
    h_match = re.search(r'<svg[^>]*\bheight="([^"]+)"', svg)
    trim_w_mm = parse_mm(w_match.group(1) if w_match else None, vw, dpi)
    trim_h_mm = parse_mm(h_match.group(1) if h_match else None, vh, dpi)
    px_per_mm = (vw / trim_w_mm + vh / trim_h_mm) / 2.0

    bleed_px = bleed_mm * px_per_mm
    margin_mm = (bleed_mm + 7.5) if crop_marks else bleed_mm
    margin_px = margin_mm * px_per_mm

    new_vx, new_vy = vx - margin_px, vy - margin_px
    new_vw, new_vh = vw + 2 * margin_px, vh + 2 * margin_px
    new_w_mm, new_h_mm = trim_w_mm + 2 * margin_mm, trim_h_mm + 2 * margin_mm

    svg = re.sub(r'(<svg[^>]*\bwidth=")[^"]+(")', rf"\g<1>{new_w_mm:.2f}mm\g<2>", svg, count=1)
    svg = re.sub(r'(<svg[^>]*\bheight=")[^"]+(")', rf"\g<1>{new_h_mm:.2f}mm\g<2>", svg, count=1)
    svg = re.sub(r'(<svg[^>]*\bviewBox=")[^"]+(")', rf"\g<1>{new_vx:.2f} {new_vy:.2f} {new_vw:.2f} {new_vh:.2f}\g<2>", svg, count=1)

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
        is_full_w = w_val == "100%" or w_val in (str(int(vw)), str(vw))
        is_full_h = h_val == "100%" or h_val in (str(int(vh)), str(vh))
        if is_full_w and is_full_h and abs(x_val - vx) < 1e-3 and abs(y_val - vy) < 1e-3:
            fill_m = re.search(r'\bfill="([^"]+)"', tag)
            fill_attr = f'fill="{fill_m.group(1)}"' if fill_m else ""
            return f'<rect x="{bleed_x:.2f}" y="{bleed_y:.2f}" width="{bleed_w:.2f}" height="{bleed_h:.2f}" {fill_attr}/>'
        return tag

    svg = re.sub(r"<rect\b[^>]*/>", expand_bg_rect, svg)
    if crop_marks:
        marks_xml = build_crop_marks(vw, vh, bleed_px, px_per_mm)
        svg = svg.replace("</svg>", f"  {marks_xml}\n</svg>")

    with open(output_svg, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"[Bleed] {output_svg} | Trim: {trim_w_mm:.2f}x{trim_h_mm:.2f}mm | Bleed: {bleed_mm:.1f}mm")


def render_preview(svg_path: str, stem: str, max_tile_px: int) -> None:
    """Render SVG via resvg-py scaled for full tile clarity, slice adaptive 2D tiles, and verify QR."""
    with open(svg_path, encoding="utf-8") as f:
        svg_str = f.read()

    vb_m = re.search(r'viewBox="([^"]+)"', svg_str)
    if vb_m:
        parts = [float(v) for v in vb_m.group(1).split()]
        vw, vh = parts[2], parts[3]
        cols, rows = inspect_image.compute_tile_grid(vw, vh)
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

    qr_list = inspect_image.decode_qr_codes(preview_png)
    if qr_list:
        for idx, text in enumerate(qr_list):
            print(f"[QR Verify PASS] QR[{idx}]: {text}")
    else:
        print("[QR Verify] No QR codes detected in preview.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Check overlaps, outline text, add bleed/marks, and render previews.")
    parser.add_argument("input_svg", help="Input reconstructed SVG path")
    parser.add_argument("--out-prefix", default=None, help="Output filename prefix (defaults to input stem)")
    parser.add_argument("--bleed-mm", type=float, default=3.0, help="Bleed width in mm (default: 3.0)")
    parser.add_argument("--crop-marks", dest="crop_marks", action="store_true", default=True)
    parser.add_argument("--no-crop-marks", dest="crop_marks", action="store_false")
    parser.add_argument("--dpi", type=float, default=300.0, help="Reference DPI if SVG lacks mm units")
    parser.add_argument("--tile-px", type=int, default=1536, help="Target long-edge px per preview tile (default: 1536)")
    parser.add_argument("--cjk-font", default=None, help="Optional explicit CJK font path")
    parser.add_argument("--latin-font", default=None, help="Optional explicit Latin font path")
    args = parser.parse_args()

    stem = args.out_prefix or re.sub(r"(_raw|_print)?\.svg$", "", args.input_svg)
    outlined_svg = f"{stem}_print.svg"
    bleed_svg = f"{stem}_print_bleed.svg"

    # 1. Check traced-group vs <text> overlaps before outlining
    with open(args.input_svg, encoding="utf-8") as f:
        raw_svg = f.read()
    for warn in check_traced_text_overlaps(raw_svg):
        print(warn)

    # 2. Outline all <text> elements
    candidates = [] if (args.cjk_font and args.latin_font) else outline_svg_text.collect_font_files()
    cjk_reg = args.cjk_font or outline_svg_text.find_system_font(candidates, outline_svg_text.PREFERRED_CJK_PATTERNS, require_cjk=True)
    cjk_bold = args.cjk_font or outline_svg_text.find_system_font(candidates, outline_svg_text.PREFERRED_CJK_BOLD_PATTERNS, require_cjk=True) or cjk_reg
    if not cjk_reg:
        cjk_reg, cjk_bold = outline_svg_text.ensure_cached_noto_cjk()
    latin_reg = args.latin_font or outline_svg_text.find_system_font(candidates, outline_svg_text.PREFERRED_LATIN_PATTERNS) or cjk_reg
    latin_bold = args.latin_font or outline_svg_text.find_system_font(candidates, outline_svg_text.PREFERRED_LATIN_BOLD_PATTERNS) or latin_reg
    if not cjk_reg:
        raise SystemExit("No CJK font found. Install fonts-noto-cjk or pass --cjk-font.")

    outline_svg_text.outline_svg(args.input_svg, outlined_svg, cjk_reg, cjk_bold, latin_reg, latin_bold)
    with open(outlined_svg, encoding="utf-8") as f:
        remaining = len(re.findall(r"<text\b", f.read()))
    if remaining:
        raise SystemExit(f"[Outline FAIL] {remaining} <text> element(s) remain in {outlined_svg}")
    print(f"[Outline PASS] 0 <text> elements remain in {outlined_svg}")

    # 3. Add bleed & corner crop marks
    add_bleed_and_marks(outlined_svg, bleed_svg, args.bleed_mm, args.crop_marks, args.dpi)

    # 4. Render full preview + adaptive 2D whitespace-aligned tiles and verify QR codes
    render_preview(bleed_svg, stem, args.tile_px)


if __name__ == "__main__":
    main()
