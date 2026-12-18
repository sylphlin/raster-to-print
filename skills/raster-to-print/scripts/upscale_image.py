"""Local, zero-API-key super-resolution upscaler for low-resolution print artwork.

Supports three local deterministic backends with automatic fallback:
1. ncnn: local `realesrgan-ncnn-vulkan` CLI (Metal/Vulkan hardware acceleration) if installed.
2. onnx: lightweight `onnxruntime` tiled inference (Real-ESRGAN anime/photo/general ONNX, no PyTorch).
3. deterministic: JPEG de-blocking + Lanczos resampling + edge-aware unsharp mask (fully offline).

Always enforces a QR Code guardrail so posters containing QR codes stay on the vector track.
"""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

import cv2
import numpy as np
from PIL import Image, ImageFilter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import inspect_image  # noqa: E402

MM_PER_INCH = 25.4
DEFAULT_CACHE_DIR = os.path.join(os.path.expanduser("~"), ".cache", "raster-to-print", "models")

ONNX_MODEL_CATALOG: dict[str, dict[str, str]] = {
    "anime": {
        "filename": "RealESRGAN_x4plus_anime_6B.onnx",
        "url": "https://huggingface.co/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/RealESRGAN_x4plus_anime_6B.onnx",
        "ncnn_name": "realesrgan-x4plus-anime",
    },
    "photo": {
        "filename": "RealESRGAN_x4plus.onnx",
        "url": "https://huggingface.co/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/RealESRGAN_x4plus.onnx",
        "ncnn_name": "realesrgan-x4plus",
    },
    "general": {
        "filename": "realesr-general-x4v3.onnx",
        "url": "https://huggingface.co/julienkay/Real-ESRGAN-onnx/resolve/main/onnx/realesr-general-x4v3.onnx",
        "ncnn_name": "realesr-animevideov3",
    },
}


def compute_target_pixels(
    src_w: int,
    src_h: int,
    target_width_mm: float | None = None,
    target_height_mm: float | None = None,
    preset: str | None = None,
    bleed_mm: float = 3.0,
    target_dpi: str = "auto",
    explicit_scale: float | None = None,
    max_long_edge: int = 16384,
) -> dict[str, object]:
    """Compute required output pixel dimensions from print size/DPI or explicit scale factor.

    Args:
        src_w: Source image width in pixels.
        src_h: Source image height in pixels.
        target_width_mm: Optional target trim width in mm.
        target_height_mm: Optional target trim height in mm.
        preset: Optional print size preset name (e.g. a4, sticker-80).
        bleed_mm: Bleed width on each side in mm.
        target_dpi: Target DPI ('auto' for viewing-distance standard, or numeric string).
        explicit_scale: Optional direct scale multiplier (overrides mm/DPI calculation).
        max_long_edge: Hard cap on output long edge in pixels to prevent OOM.

    Returns:
        A dict containing req_w, req_h, scale_needed, needs_upscale, target_dpi, and target_mm.
    """
    if explicit_scale is not None:
        if explicit_scale <= 0:
            raise ValueError(f"--scale must be positive, got {explicit_scale}")
        req_w = max(1, int(round(src_w * explicit_scale)))
        req_h = max(1, int(round(src_h * explicit_scale)))
        scale_needed = explicit_scale
        dpi_val: float | None = None
        target_mm = None
    else:
        budget = inspect_image.compute_print_budget(
            src_w,
            src_h,
            target_width_mm=target_width_mm,
            target_height_mm=target_height_mm,
            preset=preset,
            bleed_mm=bleed_mm,
            target_dpi=target_dpi,
        )
        if not budget["size_specified"]:
            raise ValueError("Provide --target-width-mm/--target-height-mm, --preset, or --scale.")
        # Preserve source aspect ratio while ensuring both axes meet or exceed bleed-inclusive pixel demand
        raw_req_w, raw_req_h = budget["required_px"]  # type: ignore[misc]
        scale_needed = max(raw_req_w / max(1, src_w), raw_req_h / max(1, src_h))
        req_w = max(src_w, int(math.ceil(src_w * scale_needed)))
        req_h = max(src_h, int(math.ceil(src_h * scale_needed)))
        dpi_val = float(budget["target_dpi"])  # type: ignore[arg-type]
        target_mm = budget["target_mm"]

    long_edge = max(req_w, req_h)
    capped = False
    if long_edge > max_long_edge:
        cap_ratio = max_long_edge / float(long_edge)
        req_w = max(1, int(round(req_w * cap_ratio)))
        req_h = max(1, int(round(req_h * cap_ratio)))
        scale_needed = max(req_w / max(1, src_w), req_h / max(1, src_h))
        capped = True

    needs_upscale = scale_needed > 1.02
    if not needs_upscale:
        req_w, req_h = src_w, src_h
        scale_needed = 1.0

    return {
        "req_w": req_w,
        "req_h": req_h,
        "scale_needed": round(scale_needed, 4),
        "needs_upscale": needs_upscale,
        "target_dpi": dpi_val,
        "target_mm": target_mm,
        "capped": capped,
    }


def select_model_style(img: Image.Image, requested_style: str) -> str:
    """Pick 'anime' (illustration/mascot) or 'photo' automatically from surface characteristics."""
    if requested_style != "auto":
        return requested_style
    bg_type, gradient_score = inspect_image.analyze_image_surface(img)
    # Solid-background mascots/illustrations or crisp graphics benefit from anime_6B sharp line preservation
    if bg_type != "full-bleed" or gradient_score < 9.0:
        return "anime"
    return "photo"


def deblock_jpeg_rgb(rgb_img: Image.Image) -> Image.Image:
    """Apply gentle edge-preserving JPEG de-blocking without softening crisp edges."""
    arr = np.array(rgb_img.convert("RGB"), dtype=np.uint8)
    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    # Light bilateral filter removes 8x8 JPEG mosquito noise while keeping sharp line edges intact
    cleaned = cv2.bilateralFilter(bgr, d=5, sigmaColor=14, sigmaSpace=14)
    return Image.fromarray(cv2.cvtColor(cleaned, cv2.COLOR_BGR2RGB), mode="RGB")


def upscale_deterministic_rgb(rgb_img: Image.Image, out_w: int, out_h: int, deblock: bool = False) -> Image.Image:
    """Deterministic offline upscaler: optional light de-blocking + Lanczos + edge-aware unsharp mask."""
    work = deblock_jpeg_rgb(rgb_img) if deblock else rgb_img.convert("RGB")
    if (work.width, work.height) == (out_w, out_h):
        return work
    resized = work.resize((out_w, out_h), Image.Resampling.LANCZOS)
    # Mild unsharp mask restores crisp print edges without halo ringing
    return resized.filter(ImageFilter.UnsharpMask(radius=1.0, percent=85, threshold=3))


def resolve_onnx_model_path(
    style: str,
    explicit_path: str | None = None,
    cache_dir: str = DEFAULT_CACHE_DIR,
    allow_download: bool = True,
) -> str | None:
    """Resolve an explicit, cached, or freshly downloaded open-source ONNX super-resolution model."""
    if explicit_path:
        if not os.path.isfile(explicit_path):
            raise SystemExit(f"[Upscale FAIL] Specified --model-path does not exist: {explicit_path}")
        return explicit_path

    entry = ONNX_MODEL_CATALOG.get(style, ONNX_MODEL_CATALOG["anime"])
    cached = os.path.join(cache_dir, entry["filename"])
    if os.path.isfile(cached) and os.path.getsize(cached) > 1024:
        return cached
    if not allow_download:
        return None

    os.makedirs(cache_dir, exist_ok=True)
    tmp_path = f"{cached}.part"
    url = entry["url"]
    print(f"[ONNX Model] Downloading {entry['filename']} to {cached} ...")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "raster-to-print/2.0"})
        with urllib.request.urlopen(req, timeout=60) as resp, open(tmp_path, "wb") as out_f:
            shutil.copyfileobj(resp, out_f)
        if os.path.getsize(tmp_path) < 1024:
            os.unlink(tmp_path)
            return None
        os.replace(tmp_path, cached)
        return cached
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        print(f"[Upscale WARN] Could not download {entry['filename']} ({exc}); falling back.")
        return None


def _build_feather_weight(h: int, w: int, ov_top: int, ov_bottom: int, ov_left: int, ov_right: int) -> np.ndarray:
    """Build a 2D linear feathering weight map for seamless tiled blending."""
    wy = np.ones(h, dtype=np.float32)
    wx = np.ones(w, dtype=np.float32)
    if ov_top > 0:
        wy[:ov_top] = np.linspace(0.0, 1.0, ov_top, endpoint=False, dtype=np.float32)
    if ov_bottom > 0:
        wy[h - ov_bottom :] = np.linspace(1.0, 0.0, ov_bottom, endpoint=False, dtype=np.float32)
    if ov_left > 0:
        wx[:ov_left] = np.linspace(0.0, 1.0, ov_left, endpoint=False, dtype=np.float32)
    if ov_right > 0:
        wx[w - ov_right :] = np.linspace(1.0, 0.0, ov_right, endpoint=False, dtype=np.float32)
    # Keep tiny epsilon so corner sums never divide by zero
    return np.maximum(wy[:, None] * wx[None, :], 1e-4)


def run_tiled_sr_callable(
    rgb_arr: np.ndarray,
    infer_tile_fn,
    model_scale: int,
    tile_size: int = 256,
    tile_overlap: int = 32,
    fixed_hw: tuple[int, int] | None = None,
) -> np.ndarray:
    """Run any tile-level RGB SR callable seamlessly across an image with feathered overlap blending.

    Args:
        rgb_arr: Input uint8 RGB numpy array (H, W, 3).
        infer_tile_fn: Callable taking uint8 RGB tile (th, tw, 3) and returning uint8 RGB (th*s, tw*s, 3).
        model_scale: Integer upscale multiplier produced by infer_tile_fn (e.g. 2 or 4).
        tile_size: Tile side length in input pixels when using dynamic input shapes.
        tile_overlap: Overlap margin between adjacent tiles in input pixels.
        fixed_hw: Optional fixed (height, width) required by static-shape ONNX models.

    Returns:
        Seamlessly blended uint8 RGB array of shape (H * model_scale, W * model_scale, 3).
    """
    h, w = rgb_arr.shape[:2]
    t_h, t_w = fixed_hw if fixed_hw else (min(tile_size, h), min(tile_size, w))
    ov_y = min(tile_overlap, max(0, t_h // 4)) if h > t_h else 0
    ov_x = min(tile_overlap, max(0, t_w // 4)) if w > t_w else 0
    step_y = max(1, t_h - ov_y)
    step_x = max(1, t_w - ov_x)

    out_h, out_w = h * model_scale, w * model_scale
    accum = np.zeros((out_h, out_w, 3), dtype=np.float32)
    weights = np.zeros((out_h, out_w, 1), dtype=np.float32)

    ys = list(range(0, max(1, h - t_h + 1), step_y))
    if ys[-1] + t_h < h:
        ys.append(max(0, h - t_h))
    xs = list(range(0, max(1, w - t_w + 1), step_x))
    if xs[-1] + t_w < w:
        xs.append(max(0, w - t_w))

    for y0 in ys:
        y1 = min(h, y0 + t_h)
        for x0 in xs:
            x1 = min(w, x0 + t_w)
            tile = rgb_arr[y0:y1, x0:x1]
            cur_h, cur_w = tile.shape[:2]
            pad_b = (t_h - cur_h) if fixed_hw and cur_h < t_h else 0
            pad_r = (t_w - cur_w) if fixed_hw and cur_w < t_w else 0
            tile_in = (
                np.pad(tile, ((0, pad_b), (0, pad_r), (0, 0)), mode="reflect") if (pad_b > 0 or pad_r > 0) else tile
            )

            sr_tile = infer_tile_fn(tile_in)
            if pad_b > 0 or pad_r > 0:
                sr_tile = sr_tile[: cur_h * model_scale, : cur_w * model_scale]

            sh, sw = sr_tile.shape[:2]
            w_tile = _build_feather_weight(
                sh,
                sw,
                ov_top=(ov_y * model_scale) if y0 > 0 else 0,
                ov_bottom=(ov_y * model_scale) if y1 < h else 0,
                ov_left=(ov_x * model_scale) if x0 > 0 else 0,
                ov_right=(ov_x * model_scale) if x1 < w else 0,
            )[:, :, None]

            oy0, ox0 = y0 * model_scale, x0 * model_scale
            accum[oy0 : oy0 + sh, ox0 : ox0 + sw] += sr_tile.astype(np.float32) * w_tile
            weights[oy0 : oy0 + sh, ox0 : ox0 + sw] += w_tile

    blended = np.rint(np.clip(accum / np.maximum(weights, 1e-4), 0.0, 255.0))
    return blended.astype(np.uint8)


def _upscale_onnx_pass(
    rgb_img: Image.Image,
    model_path: str,
    tile_size: int = 256,
    tile_overlap: int = 32,
) -> Image.Image:
    """Execute one tiled ONNX Runtime super-resolution pass (auto-adapts dynamic/static shape and fp16/fp32)."""
    import onnxruntime as ort  # type: ignore[import-not-found]

    available = ort.get_available_providers()
    preferred = [
        p for p in ("CoreMLExecutionProvider", "CUDAExecutionProvider", "CPUExecutionProvider") if p in available
    ]
    session = ort.InferenceSession(model_path, providers=preferred or ["CPUExecutionProvider"])
    inp = session.get_inputs()[0]
    out_name = session.get_outputs()[0].name
    in_name = inp.name
    use_fp16 = "float16" in str(inp.type).lower()
    dtype = np.float16 if use_fp16 else np.float32

    shape = inp.shape
    fixed_hw: tuple[int, int] | None = None
    if len(shape) == 4 and isinstance(shape[2], int) and isinstance(shape[3], int):
        fixed_hw = (int(shape[2]), int(shape[3]))

    # Probe exact model scale factor (e.g. 2x or 4x) with a tiny dummy tile
    probe_h, probe_w = fixed_hw if fixed_hw else (16, 16)
    probe_tensor = np.zeros((1, 3, probe_h, probe_w), dtype=dtype)
    probe_out = session.run([out_name], {in_name: probe_tensor})[0]
    model_scale = max(1, int(round(probe_out.shape[2] / probe_h)))

    def infer_tile(tile_rgb: np.ndarray) -> np.ndarray:
        x = (tile_rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)[np.newaxis, :, :, :].astype(dtype)
        y = session.run([out_name], {in_name: x})[0]
        y_hwc = np.squeeze(y, axis=0).astype(np.float32).transpose(1, 2, 0)
        return np.rint(np.clip(y_hwc * 255.0, 0.0, 255.0)).astype(np.uint8)

    rgb_arr = np.array(rgb_img.convert("RGB"), dtype=np.uint8)
    out_arr = run_tiled_sr_callable(
        rgb_arr,
        infer_tile,
        model_scale=model_scale,
        tile_size=tile_size,
        tile_overlap=tile_overlap,
        fixed_hw=fixed_hw,
    )
    return Image.fromarray(out_arr, mode="RGB")


def _upscale_ncnn_pass(rgb_img: Image.Image, ncnn_bin: str, style: str, tile_size: int = 256) -> Image.Image:
    """Execute one local realesrgan-ncnn-vulkan CLI pass."""
    model_name = ONNX_MODEL_CATALOG.get(style, ONNX_MODEL_CATALOG["anime"])["ncnn_name"]
    with tempfile.TemporaryDirectory() as tmp:
        in_png = os.path.join(tmp, "in.png")
        out_png = os.path.join(tmp, "out.png")
        rgb_img.convert("RGB").save(in_png, format="PNG")
        cmd = [ncnn_bin, "-i", in_png, "-o", out_png, "-n", model_name, "-t", str(tile_size), "-f", "png"]
        subprocess.run(cmd, check=True, capture_output=True)
        with Image.open(out_png) as out_im:
            return out_im.convert("RGB").copy()


def verify_upscale_fidelity(src_rgb: Image.Image, out_rgb: Image.Image) -> dict[str, float]:
    """Downscale upscaled result back to source resolution and compute SSIM and RGB MAE."""
    back = out_rgb.convert("RGB").resize(src_rgb.size, Image.Resampling.LANCZOS)
    s_arr = np.array(src_rgb.convert("RGB"), dtype=np.float32)
    b_arr = np.array(back, dtype=np.float32)
    mae = float(np.abs(b_arr - s_arr).mean())

    mu_s, mu_b = float(s_arr.mean()), float(b_arr.mean())
    var_s = float(((s_arr - mu_s) ** 2).mean())
    var_b = float(((b_arr - mu_b) ** 2).mean())
    cov = float(((s_arr - mu_s) * (b_arr - mu_b)).mean())
    c1, c2 = (0.01 * 255.0) ** 2, (0.03 * 255.0) ** 2
    ssim = ((2.0 * mu_s * mu_b + c1) * (2.0 * cov + c2)) / ((mu_s**2 + mu_b**2 + c1) * (var_s + var_b + c2))
    return {"ssim": round(ssim, 4), "mae": round(mae, 2)}


def upscale_image(
    input_path: str,
    output_path: str,
    target_width_mm: float | None = None,
    target_height_mm: float | None = None,
    preset: str | None = None,
    bleed_mm: float = 3.0,
    target_dpi: str = "auto",
    explicit_scale: float | None = None,
    backend: str = "auto",
    model_style: str = "auto",
    model_path: str | None = None,
    allow_download: bool = True,
    deblock: bool | None = None,
    tile_size: int = 256,
    tile_overlap: int = 32,
    max_long_edge: int = 16384,
    force_unsafe_qr: bool = False,
    json_out: str | None = None,
) -> dict[str, object]:
    """Upscale a low-resolution print image using local zero-API super-resolution backends.

    Args:
        input_path: Path to source raster image.
        output_path: Destination lossless PNG path.
        target_width_mm: Optional target trim width in mm.
        target_height_mm: Optional target trim height in mm.
        preset: Optional print size preset (e.g. a4, sticker-80).
        bleed_mm: Bleed margin per side in mm.
        target_dpi: Viewing-distance 'auto' or explicit numeric DPI string.
        explicit_scale: Optional direct scale factor overriding mm/DPI calculation.
        backend: Execution backend ('auto', 'ncnn', 'onnx', or 'deterministic').
        model_style: Model style ('auto', 'anime', 'photo', or 'general').
        model_path: Optional explicit local .onnx model path.
        allow_download: Whether to download cached ONNX weights if missing locally.
        deblock: Optional explicit JPEG de-blocking toggle (defaults to True for JPEG inputs).
        tile_size: Tile size in input pixels for tiled SR inference.
        tile_overlap: Overlap pixels between adjacent tiles for seamless feathering.
        max_long_edge: Hard cap on output long edge pixels.
        force_unsafe_qr: Bypass the QR code safety guardrail if True.
        json_out: Optional path to write structured upscaling report JSON.

    Returns:
        Structured report dict with backend used, dimensions, and downscale fidelity metrics.
    """
    if not force_unsafe_qr:
        qr_hits = inspect_image.detect_qr_codes_detailed(input_path)
        if qr_hits:
            payloads = ", ".join(str(q["payload"]) for q in qr_hits)
            raise SystemExit(
                f"[QR Guardrail BLOCK] Detected {len(qr_hits)} QR code(s) in {input_path} ({payloads}).\n"
                "Do not raster-upscale posters containing QR codes; keep QR codes pure vector via Track A/C, "
                "or crop only the non-QR illustration sub-region before upscaling."
            )

    Image.MAX_IMAGE_PIXELS = None
    with Image.open(input_path) as raw_im:
        src_rgba = raw_im.convert("RGBA")
        is_jpeg = (raw_im.format or "").upper() in ("JPEG", "JPG") or input_path.lower().endswith((".jpg", ".jpeg"))

    src_w, src_h = src_rgba.size
    alpha_band = src_rgba.getchannel("A")
    has_transparency = alpha_band.getextrema()[0] < 255
    if has_transparency:
        # Extrapolate local edge colors into fully transparent pixels to prevent dark/white fringe halos
        alpha_arr = np.array(alpha_band, dtype=np.uint8)
        rgb_arr = np.array(src_rgba.convert("RGB"), dtype=np.uint8)
        inpainted = cv2.inpaint(
            cv2.cvtColor(rgb_arr, cv2.COLOR_RGB2BGR), (alpha_arr == 0).astype(np.uint8), 3, cv2.INPAINT_TELEA
        )
        src_rgb = Image.fromarray(cv2.cvtColor(inpainted, cv2.COLOR_BGR2RGB), mode="RGB")
    else:
        src_rgb = src_rgba.convert("RGB")

    plan = compute_target_pixels(
        src_w,
        src_h,
        target_width_mm=target_width_mm,
        target_height_mm=target_height_mm,
        preset=preset,
        bleed_mm=bleed_mm,
        target_dpi=target_dpi,
        explicit_scale=explicit_scale,
        max_long_edge=max_long_edge,
    )
    req_w = int(plan["req_w"])  # type: ignore[arg-type]
    req_h = int(plan["req_h"])  # type: ignore[arg-type]
    needs_upscale = bool(plan["needs_upscale"])
    use_deblock = is_jpeg if deblock is None else deblock
    resolved_style = select_model_style(src_rgb, model_style)

    used_backend = "passthrough"
    out_rgb = src_rgb

    if not needs_upscale:
        if use_deblock:
            out_rgb = deblock_jpeg_rgb(src_rgb)
            used_backend = "passthrough-deblock"
        print(
            f"[Upscale Skip] Source {src_w}x{src_h} px already satisfies target resolution "
            f"(zero drift, backend={used_backend})."
        )
    else:
        work_rgb = deblock_jpeg_rgb(src_rgb) if use_deblock else src_rgb
        ncnn_bin = shutil.which("realesrgan-ncnn-vulkan")

        ort_available = False
        if backend in ("auto", "onnx"):
            try:
                import onnxruntime  # noqa: F401

                ort_available = True
            except ImportError:
                ort_available = False

        if backend == "ncnn" and not ncnn_bin:
            raise SystemExit("[Upscale FAIL] --backend ncnn requested, but 'realesrgan-ncnn-vulkan' not found on PATH.")
        if backend == "onnx" and not ort_available:
            raise SystemExit("[Upscale FAIL] --backend onnx requested, but 'onnxruntime' is not installed.")

        # Select active super-resolution engine
        if backend == "ncnn" or (backend == "auto" and ncnn_bin and not model_path):
            assert ncnn_bin is not None
            cur = work_rgb
            while cur.width < req_w or cur.height < req_h:
                cur = _upscale_ncnn_pass(cur, ncnn_bin, resolved_style, tile_size=tile_size)
                if cur.width >= max_long_edge or cur.height >= max_long_edge:
                    break
            out_rgb = cur.resize((req_w, req_h), Image.Resampling.LANCZOS) if cur.size != (req_w, req_h) else cur
            used_backend = f"ncnn:{resolved_style}"
        elif backend == "onnx" or (backend == "auto" and ort_available):
            resolved_onnx = resolve_onnx_model_path(
                resolved_style, explicit_path=model_path, allow_download=allow_download
            )
            if resolved_onnx:
                cur = work_rgb
                while cur.width < req_w or cur.height < req_h:
                    cur = _upscale_onnx_pass(cur, resolved_onnx, tile_size=tile_size, tile_overlap=tile_overlap)
                    if cur.width >= max_long_edge or cur.height >= max_long_edge:
                        break
                out_rgb = cur.resize((req_w, req_h), Image.Resampling.LANCZOS) if cur.size != (req_w, req_h) else cur
                used_backend = f"onnx:{os.path.basename(resolved_onnx)}"
            else:
                print("[Upscale Fallback] No ONNX model available locally; using deterministic Lanczos + sharpen.")
                out_rgb = upscale_deterministic_rgb(work_rgb, req_w, req_h, deblock=False)
                used_backend = "deterministic"
        else:
            if backend == "auto":
                print("[Upscale Fallback] onnxruntime / ncnn unavailable; using deterministic Lanczos + sharpen.")
            out_rgb = upscale_deterministic_rgb(work_rgb, req_w, req_h, deblock=False)
            used_backend = "deterministic"

    # Re-attach upscaled alpha channel cleanly when source had transparency
    if has_transparency:
        up_alpha = alpha_band.resize(out_rgb.size, Image.Resampling.LANCZOS)
        out_final = out_rgb.convert("RGBA")
        out_final.putalpha(up_alpha)
    else:
        out_final = out_rgb

    out_parent = os.path.dirname(os.path.abspath(output_path))
    if out_parent:
        os.makedirs(out_parent, exist_ok=True)
    out_final.save(output_path, format="PNG")

    fidelity = verify_upscale_fidelity(src_rgb, out_rgb)
    print(
        f"[Upscale PASS] {src_w}x{src_h} -> {out_final.width}x{out_final.height} px | "
        f"backend={used_backend} | SSIM={fidelity['ssim']:.4f} | MAE={fidelity['mae']:.2f} | saved={output_path}"
    )

    report: dict[str, object] = {
        "input": os.path.abspath(input_path),
        "output": os.path.abspath(output_path),
        "source_px": [src_w, src_h],
        "output_px": [out_final.width, out_final.height],
        "has_transparency": has_transparency,
        "backend": used_backend,
        "model_style": resolved_style,
        "fidelity": fidelity,
        **plan,
    }
    if json_out:
        j_parent = os.path.dirname(os.path.abspath(json_out))
        if j_parent:
            os.makedirs(j_parent, exist_ok=True)
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Upscale low-resolution print artwork locally (Real-ESRGAN ncnn/ONNX or deterministic Lanczos)."
    )
    parser.add_argument("--input", required=True, help="Input raster image path")
    parser.add_argument("--output", required=True, help="Output lossless PNG path")
    parser.add_argument("--target-width-mm", type=float, default=None, help="Target trim width in mm")
    parser.add_argument("--target-height-mm", type=float, default=None, help="Target trim height in mm")
    parser.add_argument(
        "--preset",
        choices=sorted(inspect_image.PRINT_PRESETS_MM.keys()),
        default=None,
        help="Target print preset (e.g. a4, a3, sticker-80)",
    )
    parser.add_argument("--bleed-mm", type=float, default=3.0, help="Bleed width per side in mm (default: 3.0)")
    parser.add_argument("--target-dpi", default="auto", help="Target DPI ('auto' or numeric, default: auto)")
    parser.add_argument("--scale", type=float, default=None, help="Explicit scale factor (overrides mm/DPI budget)")
    parser.add_argument(
        "--backend",
        choices=["auto", "ncnn", "onnx", "deterministic"],
        default="auto",
        help="Local upscaling engine (default: auto)",
    )
    parser.add_argument(
        "--model-style",
        choices=["auto", "anime", "photo", "general"],
        default="auto",
        help="SR model style: auto, anime (illustrations/mascots), photo, or general",
    )
    parser.add_argument("--model-path", default=None, help="Optional explicit local .onnx model file")
    parser.add_argument("--no-download", action="store_true", help="Disable automatic ONNX model download")
    parser.add_argument(
        "--deblock", dest="deblock", action="store_true", default=None, help="Force light JPEG de-block"
    )
    parser.add_argument("--no-deblock", dest="deblock", action="store_false", help="Disable JPEG de-blocking")
    parser.add_argument("--tile-size", type=int, default=256, help="Tile size in input px for ONNX/ncnn (default: 256)")
    parser.add_argument("--tile-overlap", type=int, default=32, help="Tile overlap in input px (default: 32)")
    parser.add_argument("--max-long-edge", type=int, default=16384, help="Safety pixel cap on long edge")
    parser.add_argument("--force-unsafe-qr", action="store_true", help="Bypass QR code guardrail (not recommended)")
    parser.add_argument("--json", dest="json_out", default=None, help="Optional JSON report output path")
    args = parser.parse_args()

    upscale_image(
        input_path=args.input,
        output_path=args.output,
        target_width_mm=args.target_width_mm,
        target_height_mm=args.target_height_mm,
        preset=args.preset,
        bleed_mm=args.bleed_mm,
        target_dpi=args.target_dpi,
        explicit_scale=args.scale,
        backend=args.backend,
        model_style=args.model_style,
        model_path=args.model_path,
        allow_download=not args.no_download,
        deblock=args.deblock,
        tile_size=args.tile_size,
        tile_overlap=args.tile_overlap,
        max_long_edge=args.max_long_edge,
        force_unsafe_qr=args.force_unsafe_qr,
        json_out=args.json_out,
    )


if __name__ == "__main__":
    main()
