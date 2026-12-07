"""Trace a solid-color or dark region from a raster image into a vector SVG path."""

import argparse
import re
import numpy as np
from PIL import Image
from skimage import measure


def build_mask(arr: np.ndarray, mode: str) -> np.ndarray:
    """Create a binary foreground mask from an RGB array."""
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    if mode == "dark":
        gray = 0.299 * r + 0.587 * g + 0.114 * b
        return (gray < 110).astype(np.float32)
    if mode == "blue-cyan":
        return ((b - r) > 50).astype(np.float32)
    # Default: non-white foreground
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


def is_photographic(crop: Image.Image) -> tuple[bool, float]:
    """Return (True, flat_ratio) if a region looks continuous-tone / photographic."""
    thumb = crop.convert("RGB")
    thumb.thumbnail((256, 256))
    arr = np.array(thumb, dtype=np.int16)
    dx = np.max(np.abs(arr[:, 1:, :] - arr[:, :-1, :]), axis=2)
    dy = np.max(np.abs(arr[1:, :, :] - arr[:-1, :, :]), axis=2)
    flat_ratio = float((np.mean(dx <= 4) + np.mean(dy <= 4)) / 2.0)
    return flat_ratio < 0.35, flat_ratio


def trace_vtracer(
    crop: Image.Image,
    offset_x: int,
    offset_y: int,
    max_colors: int,
    force_trace: bool = False,
) -> str:
    """Trace a logo using vtracer stacked spline clustering with transparent background."""
    is_photo, flat_ratio = is_photographic(crop)
    if is_photo and not force_trace:
        raise SystemExit(
            f"[Blocked] Region appears photographic / continuous-tone (flat-region ratio: {flat_ratio:.1%} < 35%). "
            "Do not vectorize photos; embed the high-res raster crop after user confirmation or pass --force-trace."
        )
    import vtracer

    arr = np.array(crop.convert("RGB"), dtype=np.float32)
    border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]], axis=0)
    bg_rgb = np.median(border, axis=0)
    fg_mask = np.linalg.norm(arr - bg_rgb, axis=2) > 32.0

    rgba = np.zeros((arr.shape[0], arr.shape[1], 4), dtype=np.uint8)
    rgba[:, :, :3] = arr.astype(np.uint8)
    rgba[:, :, 3] = np.where(fg_mask, 255, 0).astype(np.uint8)

    cfg = vtracer.Config(
        clustering="color-cluster",
        hierarchical="stacked",
        mode="spline",
        filter_speckle=4,
        color_precision=6,
        layer_difference=16,
        corner_threshold=60,
        max_colors=max_colors,
    )
    svg_str = vtracer.convert_pixels(rgba.tobytes(), crop.width, crop.height, cfg)
    paths = re.findall(r"<path\b[^>]*/>", svg_str)
    if not paths:
        return ""
    inner = "\n    ".join(paths)
    return f'<g transform="translate({offset_x},{offset_y})">\n    {inner}\n  </g>'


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
    force_trace: bool = False,
) -> str:
    """Extract contours from the cropped region and format as SVG <path> elements."""
    Image.MAX_IMAGE_PIXELS = None
    img = Image.open(image_path).convert("RGB")
    crop = img.crop((x, y, x + w, y + h))
    if mode == "vtracer":
        return trace_vtracer(crop, x, y, max_colors, force_trace)
    arr = np.array(crop, dtype=np.float32)
    mask = build_mask(arr, mode)
    return trace_contours_to_svg(mask, x, y, fill, tolerance, smooth)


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
    parser.add_argument("--colors", type=int, default=8, help="Max quantized colors for multicolor mode")
    parser.add_argument("--tolerance", type=float, default=0.5, help="Polygon simplification tolerance")
    parser.add_argument("--smooth", action="store_true", help="Use quadratic Bezier smoothing")
    parser.add_argument("--force-trace", action="store_true", help="Override photographic region guard")
    args = parser.parse_args()

    print(
        trace_region(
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
            args.force_trace,
        )
    )


if __name__ == "__main__":
    main()
