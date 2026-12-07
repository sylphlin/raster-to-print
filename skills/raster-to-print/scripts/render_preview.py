"""Render an SVG file to a preview PNG using resvg-py (cross-platform, no browser needed)."""

import argparse
import re
import resvg_py


def main() -> None:
    parser = argparse.ArgumentParser(description="Render SVG to PNG via resvg-py.")
    parser.add_argument("input_svg", help="Input SVG file path")
    parser.add_argument("output_png", help="Output PNG file path")
    parser.add_argument("--width", type=int, default=1200, help="Target preview width in px (default: 1200)")
    args = parser.parse_args()

    with open(args.input_svg, "r", encoding="utf-8") as f:
        svg_str = f.read()

    vb_m = re.search(r'viewBox="([^"]+)"', svg_str)
    if vb_m:
        parts = [float(v) for v in vb_m.group(1).split()]
        vw, vh = parts[2], parts[3]
        target_h = max(1, int(round(args.width * vh / vw)))
        svg_norm = re.sub(
            r'(<svg[^>]*\bwidth=")[^"]+(")',
            rf"\g<1>{args.width}\g<2>",
            svg_str,
            count=1,
        )
        svg_norm = re.sub(
            r'(<svg[^>]*\bheight=")[^"]+(")',
            rf"\g<1>{target_h}\g<2>",
            svg_norm,
            count=1,
        )
        png_bytes = resvg_py.svg_to_bytes(svg_string=svg_norm, width=args.width, height=target_h)
    else:
        png_bytes = resvg_py.svg_to_bytes(svg_string=svg_str, width=args.width)

    with open(args.output_png, "wb") as f:
        f.write(bytes(png_bytes))
    print(f"Rendered preview: {args.output_png} ({len(png_bytes)} bytes)")


if __name__ == "__main__":
    main()
