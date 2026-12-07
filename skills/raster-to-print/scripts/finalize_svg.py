"""Finalize a raw reconstructed SVG in one pass: outline text, add bleed/crop marks, and render preview."""

import argparse
import os
import re
import sys
import resvg_py

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import inspect_image  # noqa: E402
import outline_svg_text  # noqa: E402

MM_PER_INCH = 25.4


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


def render_preview(svg_path: str, preview_png: str, width: int) -> None:
    """Render SVG to PNG via resvg-py and verify any QR codes on the rendered image."""
    with open(svg_path, encoding="utf-8") as f:
        svg_str = f.read()

    vb_m = re.search(r'viewBox="([^"]+)"', svg_str)
    if vb_m:
        parts = [float(v) for v in vb_m.group(1).split()]
        vw, vh = parts[2], parts[3]
        target_h = max(1, int(round(width * vh / vw)))
        svg_norm = re.sub(r'(<svg[^>]*\bwidth=")[^"]+(")', rf"\g<1>{width}\g<2>", svg_str, count=1)
        svg_norm = re.sub(r'(<svg[^>]*\bheight=")[^"]+(")', rf"\g<1>{target_h}\g<2>", svg_norm, count=1)
        png_bytes = resvg_py.svg_to_bytes(svg_string=svg_norm, width=width, height=target_h)
    else:
        png_bytes = resvg_py.svg_to_bytes(svg_string=svg_str, width=width)

    with open(preview_png, "wb") as f:
        f.write(bytes(png_bytes))
    print(f"[Preview] Rendered {preview_png} ({len(png_bytes)} bytes)")

    qr_list = inspect_image.decode_qr_codes(preview_png)
    if qr_list:
        for idx, text in enumerate(qr_list):
            print(f"[QR Verify PASS] QR[{idx}]: {text}")
    else:
        print("[QR Verify] No QR codes detected in preview.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Outline SVG text, add bleed/crop marks, and render preview.")
    parser.add_argument("input_svg", help="Input reconstructed SVG path")
    parser.add_argument("--out-prefix", default=None, help="Output filename prefix (defaults to input stem)")
    parser.add_argument("--bleed-mm", type=float, default=3.0, help="Bleed width in mm (default: 3.0)")
    parser.add_argument("--crop-marks", dest="crop_marks", action="store_true", default=True)
    parser.add_argument("--no-crop-marks", dest="crop_marks", action="store_false")
    parser.add_argument("--dpi", type=float, default=300.0, help="Reference DPI if SVG lacks mm units")
    parser.add_argument("--preview-width", type=int, default=1200, help="Preview PNG width in px")
    parser.add_argument("--cjk-font", default=None, help="Optional explicit CJK font path")
    parser.add_argument("--latin-font", default=None, help="Optional explicit Latin font path")
    args = parser.parse_args()

    stem = args.out_prefix or re.sub(r"(_raw|_print)?\.svg$", "", args.input_svg)
    outlined_svg = f"{stem}_print.svg"
    bleed_svg = f"{stem}_print_bleed.svg"
    preview_png = f"{stem}_preview.png"

    # 1. Outline all <text> elements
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

    # 2. Add bleed & corner crop marks
    add_bleed_and_marks(outlined_svg, bleed_svg, args.bleed_mm, args.crop_marks, args.dpi)

    # 3. Render preview PNG and verify QR codes
    render_preview(bleed_svg, preview_png, args.preview_width)


if __name__ == "__main__":
    main()
