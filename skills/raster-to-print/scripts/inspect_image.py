"""Inspect image dimensions, decode QR codes with multi-strategy fallback, and verify QR payload parity."""

import argparse
import contextlib
import json
import math
import os
import sys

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
GRADIENT_SOFT_THRESHOLD = 5.0  # 16-color quantization MAE threshold separating flat vs soft-shaded art
MM_PER_INCH = 25.4
MAX_PDF13_MM = 5080.0  # PDF 1.3 single-page limit (200 in / 14400 pt)

PRINT_PRESETS_MM: dict[str, tuple[float, float]] = {
    "a0": (841.0, 1189.0),
    "a1": (594.0, 841.0),
    "a2": (420.0, 594.0),
    "a3": (297.0, 420.0),
    "a4": (210.0, 297.0),
    "a5": (148.0, 210.0),
    "b1": (707.0, 1000.0),
    "b2": (500.0, 707.0),
    "postcard": (105.0, 148.0),
    "sticker-50": (50.0, 50.0),
    "sticker-80": (80.0, 80.0),
    "sticker-100": (100.0, 100.0),
}


def resolve_preset_mm(preset: str, src_w: float, src_h: float) -> tuple[float, float]:
    """Resolve a named print preset to (width_mm, height_mm), matching portrait/landscape orientation."""
    key = preset.strip().lower()
    if key not in PRINT_PRESETS_MM:
        raise ValueError(f"Unknown --preset '{preset}'. Valid: {', '.join(sorted(PRINT_PRESETS_MM))}")
    pw, ph = PRINT_PRESETS_MM[key]
    if pw != ph and src_w != src_h and (src_w > src_h) != (pw > ph):
        return ph, pw
    return pw, ph


def _get_zxing():
    """Return optional zxingcpp module when installed, else None."""
    try:
        import zxingcpp  # type: ignore[import-not-found]

        return zxingcpp
    except ImportError:
        return None


def compute_tile_grid(w: float, h: float) -> tuple[int, int]:
    """Compute (cols, rows) from model vision tile budget with short-axis protection for tall/wide layouts."""
    if w <= 1800 and h <= 1800:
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
    """Find cut coordinates along an axis preferring low-energy whitespace gutters.

    Args:
        img: Source PIL image to analyze.
        n_parts: Number of segments to divide the axis into.
        axis: Target axis to cut (0 for rows/Y, 1 for columns/X).
        search_ratio: Fractional search window around each nominal cut position.

    Returns:
        A tuple of (cuts, max_cut_energy), where cuts are pixel coordinates and
        max_cut_energy is the highest edge energy across interior cuts.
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
        print(
            f"[Tiling] No clean horizontal gutter (energy={y_energy:.2f} > {GUTTER_ENERGY_THRESHOLD}); keeping rows=1."
        )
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


def _to_bgr_array(image_or_path: str | Image.Image | np.ndarray) -> np.ndarray | None:
    """Load an image path, PIL Image, or numpy array into an OpenCV BGR uint8 array."""
    if isinstance(image_or_path, np.ndarray):
        if image_or_path.ndim == 2:
            return cv2.cvtColor(image_or_path, cv2.COLOR_GRAY2BGR)
        return image_or_path
    if isinstance(image_or_path, Image.Image):
        rgb = np.array(image_or_path.convert("RGB"), dtype=np.uint8)
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    cv_img = cv2.imread(image_or_path)
    if cv_img is not None:
        return cv_img
    try:
        Image.MAX_IMAGE_PIXELS = None
        with Image.open(image_or_path) as img:
            rgb = np.array(img.convert("RGB"), dtype=np.uint8)
            return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except OSError:
        return None


def _points_to_bbox(
    pts: np.ndarray | None,
    offset_x: int,
    offset_y: int,
    scale: float,
    pad: int,
    img_w: int,
    img_h: int,
    fallback_bbox: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    """Map detector corner points back into original image coordinates (x, y, w, h)."""
    if pts is None:
        return fallback_bbox
    arr = np.asarray(pts, dtype=np.float32).reshape(-1, 2)
    if arr.size < 4:
        return fallback_bbox
    xs = (arr[:, 0] - pad) / scale + offset_x
    ys = (arr[:, 1] - pad) / scale + offset_y
    x0 = max(0, min(img_w - 1, int(round(float(xs.min())))))
    y0 = max(0, min(img_h - 1, int(round(float(ys.min())))))
    x1 = max(x0 + 1, min(img_w, int(round(float(xs.max())))))
    y1 = max(y0 + 1, min(img_h, int(round(float(ys.max())))))
    return (x0, y0, x1 - x0, y1 - y0)


def _decode_single_pass(
    img_arr: np.ndarray,
    offset_x: int,
    offset_y: int,
    scale: float,
    pad: int,
    img_w: int,
    img_h: int,
    fallback_bbox: tuple[int, int, int, int],
    method_suffix: str,
    zxing_mod=None,
) -> list[dict[str, object]]:
    """Run preferred zxing-cpp decoder first and fall back to OpenCV QRCodeDetector."""
    found: list[dict[str, object]] = []

    if zxing_mod is not None:
        z_input = cv2.cvtColor(img_arr, cv2.COLOR_BGR2RGB) if img_arr.ndim == 3 else img_arr
        try:
            results = zxing_mod.read_barcodes(
                z_input,
                formats=zxing_mod.BarcodeFormat.QRCode,
                try_rotate=True,
                try_downscale=True,
                try_invert=True,
            )
        except Exception:
            results = []
        for res in results:
            text = getattr(res, "text", "") or ""
            if not text:
                continue
            pos = getattr(res, "position", None)
            pts = None
            if pos is not None:
                pts = np.array(
                    [
                        [pos.top_left.x, pos.top_left.y],
                        [pos.top_right.x, pos.top_right.y],
                        [pos.bottom_right.x, pos.bottom_right.y],
                        [pos.bottom_left.x, pos.bottom_left.y],
                    ],
                    dtype=np.float32,
                )
            bbox = _points_to_bbox(pts, offset_x, offset_y, scale, pad, img_w, img_h, fallback_bbox)
            entry: dict[str, object] = {
                "payload": text,
                "bbox": list(bbox),
                "method": f"zxing_{method_suffix}",
            }
            ec_val = getattr(res, "ec_level", "") or ""
            raw_extra = getattr(res, "extra", None)
            extra_dict: dict[str, object] = {}
            if isinstance(raw_extra, dict):
                extra_dict = raw_extra
            elif isinstance(raw_extra, str) and raw_extra.strip().startswith("{"):
                try:
                    parsed = json.loads(raw_extra)
                    if isinstance(parsed, dict):
                        extra_dict = parsed
                except Exception:
                    pass
            if not ec_val and extra_dict.get("ECLevel"):
                ec_val = str(extra_dict["ECLevel"])
            if ec_val:
                entry["ec_level"] = str(ec_val).upper()
            if extra_dict.get("Version") is not None:
                with contextlib.suppress(ValueError):
                    entry["version"] = int(str(extra_dict["Version"]))
            if extra_dict.get("DataMask") is not None:
                with contextlib.suppress(TypeError, ValueError):
                    entry["data_mask"] = int(extra_dict["DataMask"])  # type: ignore[arg-type]
            found.append(entry)
        if found:
            return found

    detector = cv2.QRCodeDetector()
    try:
        ok, decoded, points, _ = detector.detectAndDecodeMulti(img_arr)
    except cv2.error:
        ok, decoded, points = False, None, None
    if ok and decoded:
        for idx, text in enumerate(decoded):
            if not text:
                continue
            pts = points[idx] if points is not None and idx < len(points) else None
            bbox = _points_to_bbox(pts, offset_x, offset_y, scale, pad, img_w, img_h, fallback_bbox)
            found.append({"payload": text, "bbox": list(bbox), "method": f"opencv_{method_suffix}"})
        if found:
            return found

    try:
        text, pts, _ = detector.detectAndDecode(img_arr)
    except cv2.error:
        text, pts = "", None
    if text:
        bbox = _points_to_bbox(pts, offset_x, offset_y, scale, pad, img_w, img_h, fallback_bbox)
        found.append({"payload": text, "bbox": list(bbox), "method": f"opencv_{method_suffix}"})
    return found


def _decode_crop_with_enhancements(
    crop_bgr: np.ndarray,
    offset_x: int,
    offset_y: int,
    img_w: int,
    img_h: int,
    tag: str,
    zxing_mod=None,
) -> list[dict[str, object]]:
    """Decode QR codes inside a crop using multi-scale upscaling, quiet-zone padding, and contrast enhancement."""
    ch, cw = crop_bgr.shape[:2]
    if cw < 16 or ch < 16:
        return []
    fallback_bbox = (offset_x, offset_y, cw, ch)

    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(gray)
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    scales = [1, 2, 3] if min(cw, ch) <= 420 else [1, 2]
    for scale in scales:
        pad = max(12, int(round(min(cw, ch) * scale * 0.12)))
        variants: list[tuple[str, np.ndarray]] = []

        if scale == 1:
            variants.append((f"{tag}_1x", crop_bgr))
            variants.append((f"{tag}_1x_clahe", clahe))
        else:
            interp_cubic = cv2.INTER_CUBIC
            up_bgr = cv2.resize(crop_bgr, (cw * scale, ch * scale), interpolation=interp_cubic)
            variants.append((f"{tag}_{scale}x", up_bgr))
            if min(cw, ch) <= 220:
                up_near = cv2.resize(crop_bgr, (cw * scale, ch * scale), interpolation=cv2.INTER_NEAREST)
                variants.append((f"{tag}_{scale}x_near", up_near))
            up_clahe = cv2.resize(clahe, (cw * scale, ch * scale), interpolation=interp_cubic)
            variants.append((f"{tag}_{scale}x_clahe", up_clahe))
            up_otsu = cv2.resize(otsu, (cw * scale, ch * scale), interpolation=cv2.INTER_NEAREST)
            variants.append((f"{tag}_{scale}x_otsu", up_otsu))

        for v_tag, v_img in variants:
            # Pad with white quiet zone so tight QR crops decode cleanly in OpenCV and zxing-cpp
            border_val = (255, 255, 255) if v_img.ndim == 3 else 255
            padded = cv2.copyMakeBorder(v_img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=border_val)
            res = _decode_single_pass(
                padded, offset_x, offset_y, float(scale), pad, img_w, img_h, fallback_bbox, v_tag, zxing_mod
            )
            if res:
                return res
            # Retry inverted for light-on-dark QR codes when OpenCV fallback is active
            if zxing_mod is None and v_img.ndim == 2:
                inv = cv2.bitwise_not(v_img)
                padded_inv = cv2.copyMakeBorder(inv, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255)
                res_inv = _decode_single_pass(
                    padded_inv,
                    offset_x,
                    offset_y,
                    float(scale),
                    pad,
                    img_w,
                    img_h,
                    fallback_bbox,
                    f"{v_tag}_inv",
                    None,
                )
                if res_inv:
                    return res_inv
    return []


def _find_candidate_qr_boxes(bgr: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Locate square-ish high-contrast candidate boxes (bright quiet-zone cards and dark/high-edge blocks)."""
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    min_dim = min(w, h)
    min_box = max(32, int(min_dim * 0.04))
    max_box = int(min_dim * 0.65)

    masks: list[np.ndarray] = []
    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    masks.append(otsu)
    masks.append(cv2.bitwise_not(otsu))
    # Bright white quiet-zone boxes on dark posters
    _, bright = cv2.threshold(gray, 195, 255, cv2.THRESH_BINARY)
    masks.append(bright)
    adapt = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 5)
    masks.append(adapt)

    edges = cv2.Canny(gray, 60, 180)
    raw_boxes: list[tuple[float, int, int, int, int]] = []
    for mask in masks:
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in contours:
            bx, by, bw, bh = cv2.boundingRect(cnt)
            if bw < min_box or bh < min_box or bw > max_box or bh > max_box:
                continue
            aspect = bw / float(bh)
            if aspect < 0.68 or aspect > 1.48:
                continue
            # Score by squareness and internal high-frequency edge density (typical of QR modules)
            edge_density = float(edges[by : by + bh, bx : bx + bw].mean()) / 255.0
            if edge_density < 0.04:
                continue
            square_score = 1.0 - abs(1.0 - aspect)
            score = edge_density * 2.0 + square_score * 0.5
            raw_boxes.append((score, bx, by, bw, bh))

    raw_boxes.sort(key=lambda item: item[0], reverse=True)
    selected: list[tuple[int, int, int, int]] = []
    for _score, bx, by, bw, bh in raw_boxes:
        pad_x = max(8, int(round(bw * 0.16)))
        pad_y = max(8, int(round(bh * 0.16)))
        x0 = max(0, bx - pad_x)
        y0 = max(0, by - pad_y)
        x1 = min(w, bx + bw + pad_x)
        y1 = min(h, by + bh + pad_y)
        cand = (x0, y0, x1 - x0, y1 - y0)
        # Skip near-duplicate candidate boxes
        duplicate = False
        for sx, sy, sw, sh in selected:
            ix0, iy0 = max(x0, sx), max(y0, sy)
            ix1, iy1 = min(x1, sx + sw), min(y1, sy + sh)
            inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
            union = cand[2] * cand[3] + sw * sh - inter
            if union > 0 and (inter / union) > 0.65:
                duplicate = True
                break
        if not duplicate:
            selected.append(cand)
        if len(selected) >= 12:
            break
    return selected


def _deduplicate_qr_results(items: list[dict[str, object]]) -> list[dict[str, object]]:
    """Deduplicate decoded QR detections by identical payload and overlapping/nearby bounding boxes."""
    unique: list[dict[str, object]] = []
    for item in items:
        payload = str(item["payload"])
        x, y, w, h = [int(v) for v in item["bbox"]]  # type: ignore[index]
        cx, cy = x + w / 2.0, y + h / 2.0
        merged = False
        for idx, existing in enumerate(unique):
            if existing["payload"] != payload:
                continue
            ex, ey, ew, eh = [int(v) for v in existing["bbox"]]  # type: ignore[index]
            ecx, ecy = ex + ew / 2.0, ey + eh / 2.0
            dist = math.hypot(cx - ecx, cy - ecy)
            if dist <= max(w, h, ew, eh) * 0.65:
                # Keep the tighter (smaller area) bbox as the more accurate localization
                if w * h < ew * eh:
                    unique[idx] = item
                merged = True
                break
        if not merged:
            unique.append(item)
    out: list[dict[str, object]] = []
    for idx, it in enumerate(unique):
        rec: dict[str, object] = {
            "index": idx,
            "payload": str(it["payload"]),
            "bbox": [int(v) for v in it["bbox"]],  # type: ignore[index]
            "method": str(it["method"]),
        }
        for opt_k in ("ec_level", "version", "data_mask"):
            if opt_k in it and it[opt_k] is not None:
                rec[opt_k] = it[opt_k]
        out.append(rec)
    return out


def parse_qr_region(region_str: str) -> tuple[int, int, int, int]:
    """Parse 'x,y,w,h' into an integer tuple."""
    parts = [p.strip() for p in region_str.split(",")]
    if len(parts) != 4:
        raise ValueError(f"Expected --qr-region x,y,w,h, got: {region_str}")
    x, y, w, h = (int(v) for v in parts)
    if w <= 0 or h <= 0:
        raise ValueError(f"QR region width and height must be positive, got: {region_str}")
    return x, y, w, h


def detect_qr_codes_detailed(
    image_or_path: str | Image.Image | np.ndarray,
    qr_region: tuple[int, int, int, int] | None = None,
    prefer_zxing: bool = True,
) -> list[dict[str, object]]:
    """Detect and decode QR codes using zxing-cpp (preferred) or OpenCV with multi-strategy fallback."""
    bgr = _to_bgr_array(image_or_path)
    if bgr is None:
        return []
    h, w = bgr.shape[:2]
    zxing_mod = _get_zxing() if prefer_zxing else None

    if qr_region is not None:
        rx, ry, rw, rh = qr_region
        x0 = max(0, min(w - 1, rx))
        y0 = max(0, min(h - 1, ry))
        x1 = max(x0 + 1, min(w, rx + rw))
        y1 = max(y0 + 1, min(h, ry + rh))
        hits = _decode_crop_with_enhancements(bgr[y0:y1, x0:x1], x0, y0, w, h, "region", zxing_mod)
        return _deduplicate_qr_results(hits)

    # Stage 1: Full-image fast pass
    hits = _decode_single_pass(bgr, 0, 0, 1.0, 0, w, h, (0, 0, w, h), "full", zxing_mod)
    if hits:
        return _deduplicate_qr_results(hits)

    # Stage 2A: High-contrast square candidate boxes (catches small QR cards on dark/complex posters)
    all_hits: list[dict[str, object]] = []
    for bx, by, bw, bh in _find_candidate_qr_boxes(bgr):
        res = _decode_crop_with_enhancements(bgr[by : by + bh, bx : bx + bw], bx, by, w, h, "crop", zxing_mod)
        if res:
            all_hits.extend(res)
    if all_hits:
        return _deduplicate_qr_results(all_hits)

    # Stage 2B: Corner quadrants and bottom strip fallback
    qw, qh = max(1, int(round(w * 0.45))), max(1, int(round(h * 0.45)))
    quadrants = [
        (w - qw, h - qh, qw, qh),  # bottom-right (most common)
        (0, h - qh, qw, qh),  # bottom-left
        (w - qw, 0, qw, qh),  # top-right
        (0, 0, qw, qh),  # top-left
        (int(round(w * 0.25)), h - qh, int(round(w * 0.50)), qh),  # bottom-center
    ]
    for qx, qy, cw, ch in quadrants:
        x0, y0 = max(0, qx), max(0, qy)
        x1, y1 = min(w, x0 + cw), min(h, y0 + ch)
        res = _decode_crop_with_enhancements(bgr[y0:y1, x0:x1], x0, y0, w, h, "quad", zxing_mod)
        if res:
            all_hits.extend(res)
    return _deduplicate_qr_results(all_hits)


def decode_qr_codes(image_path: str) -> list[str]:
    """Return all decoded QR payloads found in an image (backward-compatible helper)."""
    return [str(item["payload"]) for item in detect_qr_codes_detailed(image_path)]


def load_expected_qr_manifest(source_or_json: str) -> dict[str, object]:
    """Load ground-truth QR payloads and source dimensions from a JSON manifest or raster source image."""
    if source_or_json.lower().endswith(".json"):
        with open(source_or_json, encoding="utf-8") as f:
            data = json.load(f)
        return {
            "width": int(data.get("width", 0)),
            "height": int(data.get("height", 0)),
            "qr_codes": list(data.get("qr_codes", [])),
        }

    bgr = _to_bgr_array(source_or_json)
    if bgr is None:
        raise SystemExit(f"[QR Parity FAIL] Could not load source image: {source_or_json}")
    sh, sw = bgr.shape[:2]
    return {
        "width": sw,
        "height": sh,
        "qr_codes": detect_qr_codes_detailed(bgr),
    }


def verify_qr_parity(
    actual_image_or_path: str | Image.Image | np.ndarray,
    expected_source_or_json: str | dict[str, object],
    actual_is_trimmed: bool = False,
) -> dict[str, object]:
    """Verify that every QR code from the source image decodes to the exact same payload in the rendered preview."""
    expected_meta = (
        expected_source_or_json
        if isinstance(expected_source_or_json, dict)
        else load_expected_qr_manifest(expected_source_or_json)
    )
    expected_qrs: list[dict[str, object]] = list(expected_meta.get("qr_codes", []))  # type: ignore[arg-type]
    src_w = int(expected_meta.get("width", 0))
    src_h = int(expected_meta.get("height", 0))

    actual_bgr = _to_bgr_array(actual_image_or_path)
    if actual_bgr is None:
        raise SystemExit(f"[QR Parity FAIL] Could not load rendered preview image: {actual_image_or_path}")
    ah, aw = actual_bgr.shape[:2]
    zxing_mod = _get_zxing()

    if not expected_qrs:
        actual_full = detect_qr_codes_detailed(actual_bgr)
        return {
            "status": "no_source_qr",
            "passed": True,
            "expected": [],
            "actual": actual_full,
            "matched": [],
            "mismatched": [],
            "missing": [],
        }

    # First probe localized regions mapped proportionally from source QR bounding boxes
    localized_hits: list[dict[str, object]] = []
    per_expected_hits: dict[int, list[dict[str, object]]] = {}
    pad_ratio = 0.28 if actual_is_trimmed else 0.55

    for idx, exp in enumerate(expected_qrs):
        bbox = exp.get("bbox")
        if not bbox or src_w <= 0 or src_h <= 0:
            continue
        ex, ey, ew, eh = [float(v) for v in bbox]  # type: ignore[union-attr]
        mx = ex / src_w * aw
        my = ey / src_h * ah
        mw = ew / src_w * aw
        mh = eh / src_h * ah
        pad_x = max(16.0, mw * pad_ratio)
        pad_y = max(16.0, mh * pad_ratio)
        x0 = max(0, int(round(mx - pad_x)))
        y0 = max(0, int(round(my - pad_y)))
        x1 = min(aw, int(round(mx + mw + pad_x)))
        y1 = min(ah, int(round(my + mh + pad_y)))
        if x1 - x0 < 16 or y1 - y0 < 16:
            continue
        crop_hits = _decode_crop_with_enhancements(actual_bgr[y0:y1, x0:x1], x0, y0, aw, ah, "mapped", zxing_mod)
        per_expected_hits[idx] = crop_hits
        localized_hits.extend(crop_hits)

    # Supplement with full-image multi-strategy scan if any expected payload was not found locally
    found_payloads = {str(h["payload"]) for h in localized_hits}
    all_expected_found = all(str(e["payload"]) in found_payloads for e in expected_qrs)
    if not all_expected_found:
        localized_hits.extend(detect_qr_codes_detailed(actual_bgr))

    actual_qrs = _deduplicate_qr_results(localized_hits)
    remaining_actual = [str(a["payload"]) for a in actual_qrs]

    matched: list[str] = []
    mismatched: list[tuple[str, str]] = []
    missing: list[str] = []

    for idx, exp in enumerate(expected_qrs):
        exp_payload = str(exp["payload"])
        if exp_payload in remaining_actual:
            remaining_actual.remove(exp_payload)
            matched.append(exp_payload)
            continue
        # Check whether the mapped region decoded to a corrupted/different string
        local_wrong = [str(h["payload"]) for h in per_expected_hits.get(idx, []) if str(h["payload"]) != exp_payload]
        if local_wrong:
            mismatched.append((exp_payload, local_wrong[0]))
        elif remaining_actual:
            mismatched.append((exp_payload, remaining_actual.pop(0)))
        else:
            missing.append(exp_payload)

    passed = (len(missing) == 0) and (len(mismatched) == 0)
    return {
        "status": "pass" if passed else "fail",
        "passed": passed,
        "expected": expected_qrs,
        "actual": actual_qrs,
        "matched": matched,
        "mismatched": mismatched,
        "missing": missing,
    }


def format_qr_parity_report(result: dict[str, object]) -> list[str]:
    """Format human-readable diagnostic lines for a QR parity verification result."""
    status = str(result["status"])
    expected: list[dict[str, object]] = list(result["expected"])  # type: ignore[arg-type]
    actual: list[dict[str, object]] = list(result["actual"])  # type: ignore[arg-type]
    matched: list[str] = list(result["matched"])  # type: ignore[arg-type]
    mismatched: list[tuple[str, str]] = list(result["mismatched"])  # type: ignore[arg-type]
    missing: list[str] = list(result["missing"])  # type: ignore[arg-type]

    if status == "no_source_qr":
        if actual:
            return [
                f"[QR Verify PASS] Source had no QR; preview decoded {len(actual)} QR(s): "
                + ", ".join(str(a["payload"]) for a in actual)
            ]
        return ["[QR Verify] No QR codes detected in source or preview."]

    if result["passed"]:
        summary = ", ".join(matched)
        return [f"[QR Parity PASS] QR parity verified ({len(matched)}/{len(expected)} matched): {summary}"]

    lines = [f"[QR Parity FAIL] Verified {len(matched)}/{len(expected)} source QR payload(s):"]
    for exp_p, got_p in mismatched:
        lines.append(f"  - MISMATCH | expected: {exp_p!r} | decoded: {got_p!r}")
    for miss_p in missing:
        lines.append(f"  - MISSING/UNREADABLE | expected: {miss_p!r}")
    lines.append(
        "  -> Fix: trace colored/branded QR codes with `--mode vtracer --sharp` (or monochrome QR codes with "
        "`--mode dark --sharp --tolerance 0.1`), keep quiet-zone contrast high, and avoid smoothing."
    )
    return lines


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


def analyze_image_surface(img: Image.Image) -> tuple[str, float]:
    """Classify background type and measure 16-color quantization gradient score (MAE).

    Args:
        img: Source PIL image.

    Returns:
        A tuple of (bg_type, gradient_score), where bg_type is 'solid-white',
        'solid-color', or 'full-bleed', and higher gradient_score indicates continuous
        soft shading or photographic gradients.
    """
    rgba = img.convert("RGBA")
    bg_white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    rgb_img = Image.alpha_composite(bg_white, rgba).convert("RGB")
    rgb_img.thumbnail((512, 512), Image.Resampling.LANCZOS)
    arr = np.array(rgb_img, dtype=np.float32)

    border = np.concatenate([arr[0, :], arr[-1, :], arr[:, 0], arr[:, -1]], axis=0)
    med = np.median(border, axis=0)
    std_max = float(np.std(border, axis=0).max())
    bg_type = ("solid-white" if float(med.min()) >= 245.0 else "solid-color") if std_max < 8.0 else "full-bleed"

    quant = rgb_img.quantize(colors=16, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).convert("RGB")
    q_arr = np.array(quant, dtype=np.float32)
    diff = np.abs(arr - q_arr).mean(axis=2)

    # Exclude 1-2 px high-gradient anti-aliased edges so crisp flat logos do not score as soft-shaded art
    gx = np.abs(np.diff(arr, axis=1, prepend=arr[:, :1, :])).mean(axis=2)
    gy = np.abs(np.diff(arr, axis=0, prepend=arr[:1, :, :])).mean(axis=2)
    smooth_interior = (gx + gy) < 12.0

    if bg_type != "full-bleed":
        fg_mask = np.linalg.norm(arr - med, axis=2) > 12.0
        eval_mask = fg_mask & smooth_interior
        if int(eval_mask.sum()) >= 32:
            score = float(diff[eval_mask].mean())
        elif fg_mask.any():
            score = float(diff[fg_mask].mean())
        else:
            score = float(diff.mean())
    else:
        score = float(diff[smooth_interior].mean()) if int(smooth_interior.sum()) >= 32 else float(diff.mean())
    return bg_type, round(score, 2)


def compute_print_budget(
    w: int,
    h: int,
    target_width_mm: float | None = None,
    target_height_mm: float | None = None,
    preset: str | None = None,
    bleed_mm: float = 3.0,
    target_dpi: str = "auto",
) -> dict[str, object]:
    """Compute viewing-distance DPI, bleed-inclusive required pixels, upscale tier, and PDF scale guard."""
    native_w = round(w / 300.0 * MM_PER_INCH, 1)
    native_h = round(h / 300.0 * MM_PER_INCH, 1)

    tw = target_width_mm
    th = target_height_mm
    if preset:
        pw, ph = resolve_preset_mm(preset, float(w), float(h))
        tw = tw if tw is not None else pw
        th = th if th is not None else ph

    if tw is None and th is None:
        return {
            "size_specified": False,
            "native_300dpi_mm": [native_w, native_h],
            "target_mm": None,
            "target_dpi": None,
            "effective_dpi": None,
            "required_px": None,
            "upscale_tier": None,
            "aspect_ratio_mismatch": False,
            "pdf_scale_factor": 1.0,
        }

    if tw is not None and th is None:
        th = tw * (h / max(1.0, float(w)))
    elif th is not None and tw is None:
        tw = th * (w / max(1.0, float(h)))
    assert tw is not None and th is not None

    src_ar = w / max(1.0, float(h))
    tgt_ar = tw / max(1e-6, th)
    aspect_mismatch = abs(src_ar - tgt_ar) / max(src_ar, tgt_ar) > 0.02

    dpi_val = select_viewing_distance_dpi(max(tw, th)) if target_dpi.strip().lower() == "auto" else float(target_dpi)
    bled_w_mm = tw + 2.0 * bleed_mm
    bled_h_mm = th + 2.0 * bleed_mm
    eff_dpi = round(min(w / (bled_w_mm / MM_PER_INCH), h / (bled_h_mm / MM_PER_INCH)), 1)
    req_w = math.ceil(bled_w_mm / MM_PER_INCH * dpi_val)
    req_h = math.ceil(bled_h_mm / MM_PER_INCH * dpi_val)
    req_long = max(req_w, req_h)
    src_long = max(w, h)

    if src_long >= req_long and eff_dpi >= dpi_val * 0.98:
        tier = "none"
    elif req_long <= 2048:
        tier = "2k"
    elif req_long <= 4096:
        tier = "4k"
    elif req_long <= 8192:
        tier = "8k"
    else:
        tier = "8k+local-sr"

    # Account for bleed + crop mark margins against PDF 1.3 5080 mm ceiling
    canvas_long_mm = max(tw, th) + 2.0 * (bleed_mm + 7.5)
    scale_factor = 1.0
    if canvas_long_mm > MAX_PDF13_MM:
        for cand in (0.5, 0.2, 0.1, 0.05, 0.02, 0.01):
            if canvas_long_mm * cand <= MAX_PDF13_MM:
                scale_factor = cand
                break
        else:
            scale_factor = round(MAX_PDF13_MM / canvas_long_mm, 4)

    return {
        "size_specified": True,
        "native_300dpi_mm": [native_w, native_h],
        "target_mm": [round(tw, 1), round(th, 1)],
        "target_dpi": dpi_val,
        "effective_dpi": eff_dpi,
        "required_px": [req_w, req_h],
        "upscale_tier": tier,
        "aspect_ratio_mismatch": aspect_mismatch,
        "pdf_scale_factor": scale_factor,
    }


def inspect(
    image_path: str,
    crop_dir: str | None,
    qr_region: tuple[int, int, int, int] | None = None,
    json_out: str | None = None,
    target_width_mm: float | None = None,
    target_height_mm: float | None = None,
    preset: str | None = None,
    bleed_mm: float = 3.0,
    target_dpi: str = "auto",
) -> dict[str, object]:
    """Print image dimensions, surface triage, print budget, QR payloads, and optionally save tiles/JSON."""
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(image_path) as img:
        w, h = img.size
        img_fmt = img.format or os.path.splitext(image_path)[1].lstrip(".").upper()
        cols, rows = compute_tile_grid(w, h)
        bg_type, gradient_score = analyze_image_surface(img)
        print(f"Dimensions: {w} x {h} ({img_fmt}) | Recommended tile grid: {cols}x{rows}")
        if crop_dir:
            tiles = slice_image_tiles(img, crop_dir, prefix="tile")
            if tiles:
                print(f"Saved {len(tiles)} tiles to {crop_dir}")
            else:
                print("Single-view size is already crisp; no tiling needed.")

    qr_list = detect_qr_codes_detailed(image_path, qr_region=qr_region)
    has_qr = len(qr_list) > 0
    if qr_list:
        for item in qr_list:
            bx, by, bw, bh = item["bbox"]  # type: ignore[misc]
            meta_bits = []
            if item.get("version") is not None:
                meta_bits.append(f"V{item['version']}")
            if item.get("ec_level"):
                meta_bits.append(f"EC={item['ec_level']}")
            if item.get("data_mask") is not None:
                meta_bits.append(f"mask={item['data_mask']}")
            meta_str = f" | {' '.join(meta_bits)}" if meta_bits else ""
            print(
                f"QR[{item['index']}]: {item['payload']} | bbox=({bx},{by},{bw},{bh}){meta_str} | "
                f"method={item['method']}"
            )
    else:
        print("QR: none detected")

    if has_qr:
        recommended_track = "track-a-vector"
    elif gradient_score >= GRADIENT_SOFT_THRESHOLD:
        recommended_track = "track-b-raster"
    else:
        recommended_track = "track-a-vector"

    budget = compute_print_budget(
        w,
        h,
        target_width_mm=target_width_mm,
        target_height_mm=target_height_mm,
        preset=preset,
        bleed_mm=bleed_mm,
        target_dpi=target_dpi,
    )
    nat_w, nat_h = budget["native_300dpi_mm"]  # type: ignore[misc]
    print(
        f"Surface: bg={bg_type} | gradient_score={gradient_score:.2f} | "
        f"native_300dpi={nat_w:.1f}x{nat_h:.1f}mm | recommended_track={recommended_track}"
    )
    if budget["size_specified"]:
        tw, th = budget["target_mm"]  # type: ignore[misc]
        rw, rh = budget["required_px"]  # type: ignore[misc]
        print(
            f"Print Budget: target={tw:.1f}x{th:.1f}mm (+{bleed_mm:.1f}mm bleed) | "
            f"target_dpi={budget['target_dpi']:.0f} | effective_dpi={budget['effective_dpi']:.1f} | "
            f"required_px={rw}x{rh} | upscale_tier={budget['upscale_tier']} | "
            f"aspect_mismatch={budget['aspect_ratio_mismatch']} | pdf_scale={budget['pdf_scale_factor']}"
        )

    manifest = {
        "image": os.path.abspath(image_path),
        "width": w,
        "height": h,
        "format": img_fmt,
        "recommended_tile_grid": [cols, rows],
        "decoder": "zxing-cpp" if _get_zxing() is not None else "opencv",
        "has_qr": has_qr,
        "qr_codes": qr_list,
        "bg_type": bg_type,
        "gradient_score": gradient_score,
        "recommended_track": recommended_track,
        **budget,
    }
    if json_out:
        out_parent = os.path.dirname(os.path.abspath(json_out))
        if out_parent:
            os.makedirs(out_parent, exist_ok=True)
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        print(f"Saved inspection manifest: {json_out}")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect raster image, decode QR codes, and verify QR parity.")
    parser.add_argument("--image", required=True, help="Path to source or rendered preview image")
    parser.add_argument("--crop-dir", default=None, help="Optional directory to save adaptive 2D tiles")
    parser.add_argument("--qr-region", default=None, help="Optional target QR region as x,y,w,h")
    parser.add_argument("--json", dest="json_out", default=None, help="Optional path to save inspection JSON manifest")
    parser.add_argument("--target-width-mm", type=float, default=None, help="Optional target trim width in mm")
    parser.add_argument("--target-height-mm", type=float, default=None, help="Optional target trim height in mm")
    parser.add_argument(
        "--preset",
        choices=sorted(PRINT_PRESETS_MM.keys()),
        default=None,
        help="Optional print size preset (e.g. a4, a3, sticker-50, sticker-80, sticker-100)",
    )
    parser.add_argument("--bleed-mm", type=float, default=3.0, help="Bleed width in mm for pixel budget (default: 3.0)")
    parser.add_argument(
        "--target-dpi",
        default="auto",
        help="Target DPI ('auto' for viewing-distance standard, or numeric e.g. 300/250/150)",
    )
    parser.add_argument(
        "--verify-qr-against",
        default=None,
        help="Verify QR payloads in --image match a source image or saved inspection JSON manifest",
    )
    args = parser.parse_args()

    qr_region = parse_qr_region(args.qr_region) if args.qr_region else None
    if args.verify_qr_against:
        res = verify_qr_parity(args.image, args.verify_qr_against, actual_is_trimmed=False)
        for line in format_qr_parity_report(res):
            print(line)
        if not res["passed"]:
            sys.exit(2)
        return

    inspect(
        args.image,
        args.crop_dir,
        qr_region=qr_region,
        json_out=args.json_out,
        target_width_mm=args.target_width_mm,
        target_height_mm=args.target_height_mm,
        preset=args.preset,
        bleed_mm=args.bleed_mm,
        target_dpi=args.target_dpi,
    )


if __name__ == "__main__":
    main()
