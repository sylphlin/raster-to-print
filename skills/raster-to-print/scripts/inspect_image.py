"""Inspect image dimensions, decode QR codes, and slice adaptive 2D tiles along whitespace gutters."""

import argparse
import math
import os
import cv2
import numpy as np
from PIL import Image

MODEL_TILE_PX = 1536
MAX_SOURCE_PER_TILE = 5600
SHORT_AXIS_TOLERANCE = 1.25  # Allow up to 7000 px on short edge of tall/wide layouts before splitting
MAX_TILE_ASPECT = 1.5
MAX_COLS = 4
MAX_ROWS = 6
GUTTER_ENERGY_THRESHOLD = 3.5  # Mean |dRGB| edge energy ceiling for a valid whitespace gutter


def compute_tile_grid(w: float, h: float) -> tuple[int, int]:
    """Compute (cols, rows) from model vision tile budget with short-axis protection for tall/wide layouts."""
    if w <= 1800 and h <= 1800 and max(w, h) / max(1.0, min(w, h)) <= MAX_TILE_ASPECT:
        return 1, 1

    aspect = h / max(1.0, w)
    w_limit = MAX_SOURCE_PER_TILE * SHORT_AXIS_TOLERANCE if aspect >= 1.5 else MAX_SOURCE_PER_TILE
    h_limit = MAX_SOURCE_PER_TILE * SHORT_AXIS_TOLERANCE if (1.0 / max(1e-6, aspect)) >= 1.5 else MAX_SOURCE_PER_TILE

    cols = max(1, math.ceil(w / w_limit), math.ceil(w / (h * MAX_TILE_ASPECT)))
    rows = max(1, math.ceil(h / h_limit), math.ceil(h / (w * MAX_TILE_ASPECT)))
    return min(cols, MAX_COLS), min(rows, MAX_ROWS)


def find_whitespace_cuts(
    img: Image.Image,
    n_parts: int,
    axis: int,
    search_ratio: float = 0.12,
) -> tuple[list[int], float]:
    """Find cut coordinates along axis (0=rows/Y, 1=cols/X) preferring whitespace gutters.

    Returns (cuts, max_cut_energy) where max_cut_energy is the highest edge energy across interior cuts.
    """
    full_dim = img.height if axis == 0 else img.width
    if n_parts <= 1:
        return [0, full_dim], 0.0

    thumb = img.convert("RGB")
    thumb.thumbnail((512, 512))
    arr = np.array(thumb, dtype=np.float32)
    th, tw = arr.shape[:2]

    gx = np.abs(np.diff(arr, axis=1, prepend=arr[:, :1, :])).mean(axis=2)
    gy = np.abs(np.diff(arr, axis=0, prepend=arr[:1, :, :])).mean(axis=2)
    energy_2d = gx + gy
    profile = energy_2d.mean(axis=1) if axis == 0 else energy_2d.mean(axis=0)
    t_dim = th if axis == 0 else tw

    cuts = [0]
    worst_energy = 0.0
    step = t_dim / n_parts
    radius = max(2, int(step * search_ratio))
    for k in range(1, n_parts):
        center = int(round(k * step))
        lo = max(1, center - radius)
        hi = min(t_dim - 1, center + radius)
        window = profile[lo : hi + 1]
        best_offset = int(np.argmin(window))
        best_t = lo + best_offset
        worst_energy = max(worst_energy, float(window[best_offset]))
        cuts.append(int(round(best_t * full_dim / t_dim)))
    cuts.append(full_dim)
    return cuts, worst_energy


def slice_image_tiles(
    img: Image.Image,
    out_dir: str,
    prefix: str = "tile",
    overlap_ratio: float = 0.08,
    max_tile_px: int = MODEL_TILE_PX,
    grid_override: tuple[int, int] | None = None,
) -> list[str]:
    """Slice an image into adaptive 2D whitespace-aligned tiles with gutter validation and overlap."""
    w, h = img.size
    cols, rows = grid_override if grid_override else compute_tile_grid(w, h)
    if cols == 1 and rows == 1:
        return []

    x_cuts, x_energy = find_whitespace_cuts(img, cols, axis=1)
    y_cuts, y_energy = find_whitespace_cuts(img, rows, axis=0)

    # Refuse splitting the short axis when no clean whitespace gutter exists (e.g. centered headlines)
    if cols > 1 and x_energy > GUTTER_ENERGY_THRESHOLD and h >= w:
        print(f"[Tiling] No clean vertical gutter (energy={x_energy:.2f} > {GUTTER_ENERGY_THRESHOLD}); keeping cols=1.")
        cols = 1
        x_cuts = [0, w]
        if rows < MAX_ROWS and h / max(1, w) >= 1.5:
            rows = min(MAX_ROWS, rows + 1)
            y_cuts, _ = find_whitespace_cuts(img, rows, axis=0)
    elif rows > 1 and y_energy > GUTTER_ENERGY_THRESHOLD and w > h:
        print(f"[Tiling] No clean horizontal gutter (energy={y_energy:.2f} > {GUTTER_ENERGY_THRESHOLD}); keeping rows=1.")
        rows = 1
        y_cuts = [0, h]
        if cols < MAX_COLS and w / max(1, h) >= 1.5:
            cols = min(MAX_COLS, cols + 1)
            x_cuts, _ = find_whitespace_cuts(img, cols, axis=1)

    if cols == 1 and rows == 1:
        return []

    os.makedirs(out_dir, exist_ok=True)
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
                print(f"Saved {len(tiles)} tiles to {crop_dir}")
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
