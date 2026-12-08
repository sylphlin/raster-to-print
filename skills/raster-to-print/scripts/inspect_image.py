"""Inspect image dimensions, decode QR codes, and slice adaptive 2D tiles along whitespace gutters."""

import argparse
import math
import os
import cv2
import numpy as np
from PIL import Image

MODEL_TILE_PX = 1536
MAX_SOURCE_PER_TILE = 5600
MAX_TILE_ASPECT = 1.5
MAX_COLS = 4
MAX_ROWS = 6


def compute_tile_grid(w: float, h: float) -> tuple[int, int]:
    """Compute (cols, rows) from model vision tile budget and aspect-ratio bounds."""
    if w <= 1800 and h <= 1800 and max(w, h) / max(1.0, min(w, h)) <= MAX_TILE_ASPECT:
        return 1, 1
    cols = max(1, math.ceil(w / MAX_SOURCE_PER_TILE), math.ceil(w / (h * MAX_TILE_ASPECT)))
    rows = max(1, math.ceil(h / MAX_SOURCE_PER_TILE), math.ceil(h / (w * MAX_TILE_ASPECT)))
    return min(cols, MAX_COLS), min(rows, MAX_ROWS)


def find_whitespace_cuts(img: Image.Image, n_parts: int, axis: int, search_ratio: float = 0.12) -> list[int]:
    """Find n_parts - 1 cut coordinates along axis (0=rows/Y, 1=cols/X) preferring flat whitespace gutters."""
    full_dim = img.height if axis == 0 else img.width
    if n_parts <= 1:
        return [0, full_dim]

    thumb = img.convert("RGB")
    thumb.thumbnail((512, 512))
    arr = np.array(thumb, dtype=np.float32)
    th, tw = arr.shape[:2]

    # Measure edge energy along each row (axis=0) or column (axis=1)
    gx = np.abs(np.diff(arr, axis=1, prepend=arr[:, :1, :])).mean(axis=2)
    gy = np.abs(np.diff(arr, axis=0, prepend=arr[:1, :, :])).mean(axis=2)
    energy_2d = gx + gy
    profile = energy_2d.mean(axis=1) if axis == 0 else energy_2d.mean(axis=0)
    t_dim = th if axis == 0 else tw

    cuts = [0]
    step = t_dim / n_parts
    radius = max(2, int(step * search_ratio))
    for k in range(1, n_parts):
        center = int(round(k * step))
        lo = max(1, center - radius)
        hi = min(t_dim - 1, center + radius)
        best_t = lo + int(np.argmin(profile[lo : hi + 1]))
        cuts.append(int(round(best_t * full_dim / t_dim)))
    cuts.append(full_dim)
    return cuts


def slice_image_tiles(
    img: Image.Image,
    out_dir: str,
    prefix: str = "tile",
    overlap_ratio: float = 0.08,
    max_tile_px: int = MODEL_TILE_PX,
    grid_override: tuple[int, int] | None = None,
) -> list[str]:
    """Slice an image into adaptive 2D whitespace-aligned tiles with overlap, resized to model budget."""
    w, h = img.size
    cols, rows = grid_override if grid_override else compute_tile_grid(w, h)
    if cols == 1 and rows == 1:
        return []

    os.makedirs(out_dir, exist_ok=True)
    x_cuts = find_whitespace_cuts(img, cols, axis=1)
    y_cuts = find_whitespace_cuts(img, rows, axis=0)
    ov_x = int((w / cols) * overlap_ratio) if cols > 1 else 0
    ov_y = int((h / rows) * overlap_ratio) if rows > 1 else 0

    saved: list[str] = []
    for r in range(rows):
        y0 = max(0, y_cuts[r] - (ov_y if r > 0 else 0))
        y1 = min(h, y_cuts[r + 1] + (ov_y if r < rows - 1 else 0))
        for c in range(cols):
            x0 = max(0, x_cuts[c] - (ov_x if c > 0 else 0))
            x1 = min(w, x_cuts[c + 1] + (ov_x if c < cols - 1 else 0))
            tile = img.crop((x0, y0, x1, y1))
            tile.thumbnail((max_tile_px, max_tile_px))
            path = os.path.join(out_dir, f"{prefix}_r{r + 1}_c{c + 1}.png")
            tile.save(path)
            saved.append(path)
    return saved


def decode_qr_codes(image_path: str) -> list[str]:
    """Return all decoded QR payloads found in an image."""
    cv_img = cv2.imread(image_path)
    if cv_img is None:
        return []
    detector = cv2.QRCodeDetector()
    ok, decoded, _points, _ = detector.detectAndDecodeMulti(cv_img)
    if ok and decoded:
        return [t for t in decoded if t]
    text, _pts, _ = detector.detectAndDecode(cv_img)
    return [text] if text else []


def inspect(image_path: str, crop_dir: str | None) -> None:
    """Print image dimensions, QR payloads, and optionally save adaptive 2D tiles."""
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(image_path) as img:
        w, h = img.size
        cols, rows = compute_tile_grid(w, h)
        print(f"Dimensions: {w} x {h} ({img.format}) | Recommended tile grid: {cols}x{rows}")
        if crop_dir:
            tiles = slice_image_tiles(img, crop_dir, prefix="tile")
            if tiles:
                print(f"Saved {len(tiles)} tiles ({cols}x{rows}) to {crop_dir}")
            else:
                print("Single-view size is already crisp; no tiling needed.")

    qr_list = decode_qr_codes(image_path)
    if qr_list:
        for idx, text in enumerate(qr_list):
            print(f"QR[{idx}]: {text}")
    else:
        print("QR: none detected")


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect raster image, decode QR codes, and slice 2D tiles.")
    parser.add_argument("--image", required=True, help="Path to source image")
    parser.add_argument("--crop-dir", default=None, help="Optional directory to save adaptive 2D tiles")
    args = parser.parse_args()
    inspect(args.image, args.crop_dir)


if __name__ == "__main__":
    main()
