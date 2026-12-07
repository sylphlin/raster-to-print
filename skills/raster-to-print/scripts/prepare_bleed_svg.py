"""Add print bleed and optional corner crop marks to an outlined SVG."""

import argparse
import re

MM_PER_INCH = 25.4


def parse_mm(value: str | None, fallback_px: float, dpi: float) -> float:
    """Parse an SVG length in mm or px into millimeters."""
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
) -> str:
    """Build 4-corner trim crop marks outside the bleed zone."""
    offset = bleed_px + 1.5 * px_per_mm
    length = 5.0 * px_per_mm
    stroke_w = max(0.8, 0.25 * px_per_mm * 0.352778)  # ~0.25pt

    lines = [
        # Top-Left
        (0, -offset, 0, -offset - length),
        (-offset, 0, -offset - length, 0),
        # Top-Right
        (trim_w, -offset, trim_w, -offset - length),
        (trim_w + offset, 0, trim_w + offset + length, 0),
        # Bottom-Left
        (0, trim_h + offset, 0, trim_h + offset + length),
        (-offset, trim_h, -offset - length, trim_h),
        # Bottom-Right
        (trim_w, trim_h + offset, trim_w, trim_h + offset + length),
        (trim_w + offset, trim_h, trim_w + offset + length, trim_h),
    ]
    segs = [
        f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}"/>'
        for x1, y1, x2, y2 in lines
    ]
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
) -> None:
    """Expand canvas for bleed, extend background rects, and add optional crop marks."""
    with open(input_svg, "r", encoding="utf-8") as f:
        svg = f.read()

    vb_match = re.search(r'viewBox="([^"]+)"', svg)
    if not vb_match:
        raise SystemExit("Input SVG must have a viewBox attribute.")
    vb_parts = [float(v) for v in vb_match.group(1).split()]
    vx, vy, vw, vh = vb_parts

    w_match = re.search(r'<svg[^>]*\bwidth="([^"]+)"', svg)
    h_match = re.search(r'<svg[^>]*\bheight="([^"]+)"', svg)
    trim_w_mm = parse_mm(w_match.group(1) if w_match else None, vw, dpi)
    trim_h_mm = parse_mm(h_match.group(1) if h_match else None, vh, dpi)

    px_per_mm_x = vw / trim_w_mm
    px_per_mm_y = vh / trim_h_mm
    px_per_mm = (px_per_mm_x + px_per_mm_y) / 2.0

    bleed_px = bleed_mm * px_per_mm
    margin_mm = (bleed_mm + 7.5) if crop_marks else bleed_mm
    margin_px = margin_mm * px_per_mm

    new_vx = vx - margin_px
    new_vy = vy - margin_px
    new_vw = vw + 2 * margin_px
    new_vh = vh + 2 * margin_px
    new_w_mm = trim_w_mm + 2 * margin_mm
    new_h_mm = trim_h_mm + 2 * margin_mm

    # Update root <svg> width, height, and viewBox
    svg = re.sub(
        r'(<svg[^>]*\bwidth=")[^"]+(")',
        rf"\g<1>{new_w_mm:.2f}mm\g<2>",
        svg,
        count=1,
    )
    svg = re.sub(
        r'(<svg[^>]*\bheight=")[^"]+(")',
        rf"\g<1>{new_h_mm:.2f}mm\g<2>",
        svg,
        count=1,
    )
    svg = re.sub(
        r'(<svg[^>]*\bviewBox=")[^"]+(")',
        rf"\g<1>{new_vx:.2f} {new_vy:.2f} {new_vw:.2f} {new_vh:.2f}\g<2>",
        svg,
        count=1,
    )

    # Extend full-canvas background rects to the bleed box
    bleed_x = vx - bleed_px
    bleed_y = vy - bleed_px
    bleed_w = vw + 2 * bleed_px
    bleed_h = vh + 2 * bleed_px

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
            return (
                f'<rect x="{bleed_x:.2f}" y="{bleed_y:.2f}" '
                f'width="{bleed_w:.2f}" height="{bleed_h:.2f}" {fill_attr}/>'
            )
        return tag

    svg = re.sub(r"<rect\b[^>]*/>", expand_bg_rect, svg)

    # Add corner crop marks outside BleedBox when enabled
    if crop_marks:
        marks_xml = build_crop_marks(vw, vh, bleed_px, px_per_mm)
        svg = svg.replace("</svg>", f"  {marks_xml}\n</svg>")

    with open(output_svg, "w", encoding="utf-8") as f:
        f.write(svg)

    print(
        f"Saved {output_svg} | Trim: {trim_w_mm:.2f}x{trim_h_mm:.2f}mm | "
        f"Bleed: {bleed_mm:.1f}mm | Canvas: {new_w_mm:.2f}x{new_h_mm:.2f}mm"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Add print bleed and crop marks to SVG.")
    parser.add_argument("input_svg", help="Input SVG path")
    parser.add_argument("output_svg", help="Output bleed SVG path")
    parser.add_argument("--bleed-mm", type=float, default=3.0, help="Bleed width in mm (default: 3.0)")
    parser.add_argument("--crop-marks", dest="crop_marks", action="store_true", default=True)
    parser.add_argument("--no-crop-marks", dest="crop_marks", action="store_false")
    parser.add_argument("--dpi", type=float, default=300.0, help="Reference DPI if SVG lacks mm units")
    args = parser.parse_args()

    add_bleed_and_marks(args.input_svg, args.output_svg, args.bleed_mm, args.crop_marks, args.dpi)


if __name__ == "__main__":
    main()
