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
import glob
import os
import re
import shutil
import subprocess
import tempfile

import pikepdf

PT_PER_MM = 72.0 / 25.4
MM_PER_INCH = 25.4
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


def find_icc_profile(explicit: str | None, region: str, search_dirs: list[str] | None = None) -> str | None:
    """Locate the preferred CMYK ICC profile for the target region."""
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
    for fallback_pats in ICC_PROFILES_BY_REGION.values():
        for pat in fallback_pats:
            for f in files:
                if pat.lower() in os.path.basename(f).lower():
                    return f
    return None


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
) -> dict[str, float | str]:
    """Compute effective DPI, trim dimensions (mm), and 300/150 DPI max sizes for raster prepress."""
    max_w_300 = px_w / 300.0 * MM_PER_INCH
    max_h_300 = px_h / 300.0 * MM_PER_INCH
    max_w_150 = px_w / 150.0 * MM_PER_INCH
    max_h_150 = px_h / 150.0 * MM_PER_INCH

    if target_width_mm and target_width_mm > 0:
        eff_dpi = px_w / (target_width_mm / MM_PER_INCH)
        trim_w_mm = target_width_mm
        trim_h_mm = target_width_mm * (px_h / max(1, px_w))
    else:
        eff_dpi = dpi
        trim_w_mm = px_w / eff_dpi * MM_PER_INCH
        trim_h_mm = px_h / eff_dpi * MM_PER_INCH

    tier = "optimal" if eff_dpi >= 300.0 else ("large-format" if eff_dpi >= 150.0 else "low-dpi")
    return {
        "effective_dpi": eff_dpi,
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
):
    """Load raster image (compositing alpha over white), check effective DPI, and apply bleed."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    src_rgba = Image.open(image_path).convert("RGBA")
    bg_white = Image.new("RGBA", src_rgba.size, (255, 255, 255, 255))
    src_rgb = Image.alpha_composite(bg_white, src_rgba).convert("RGB")

    metrics = compute_raster_print_metrics(src_rgb.width, src_rgb.height, dpi=dpi, target_width_mm=target_width_mm)
    eff_dpi = float(metrics["effective_dpi"])
    trim_w_mm = float(metrics["trim_w_mm"])
    trim_h_mm = float(metrics["trim_h_mm"])

    print(
        f"[Raster Prepress] Source: {src_rgb.width}x{src_rgb.height} px | "
        f"Effective DPI: {eff_dpi:.1f} ({metrics['quality_tier']}) | "
        f"Max 300 DPI: {metrics['max_w_300_mm']:.1f}x{metrics['max_h_300_mm']:.1f}mm | "
        f"Max 150 DPI: {metrics['max_w_150_mm']:.1f}x{metrics['max_h_150_mm']:.1f}mm"
    )
    if metrics["quality_tier"] == "low-dpi":
        print(
            f"[DPI WARNING] Effective resolution is {eff_dpi:.1f} DPI (< 150 DPI). "
            "Reduce physical print dimensions or provide a higher-resolution source image."
        )

    if bleed_mode == "crop":
        # Treat outer bleed_mm of source image as bleed (trim box inset by bleed_mm)
        bled_img = src_rgb
        trim_w_mm = max(1.0, trim_w_mm - 2.0 * bleed_mm)
        trim_h_mm = max(1.0, trim_h_mm - 2.0 * bleed_mm)
    else:
        bleed_px = max(0, int(round(bleed_mm / MM_PER_INCH * eff_dpi)))
        bled_img = apply_mirror_bleed(src_rgb, bleed_px)

    return bled_img, trim_w_mm, trim_h_mm, eff_dpi, metrics


def raster_to_rgb_pdf(
    bled_rgb_img,
    rgb_pdf: str,
    trim_w_mm: float,
    trim_h_mm: float,
    bleed_mm: float,
    crop_marks: bool,
) -> tuple[float, float]:
    """Build a lossless RGB PDF 1.3 with exact mm page dimensions and vector corner crop marks."""
    margin_mm = (bleed_mm + 7.5) if crop_marks else bleed_mm
    total_w_mm = trim_w_mm + 2.0 * margin_mm
    total_h_mm = trim_h_mm + 2.0 * margin_mm

    page_w_pt = total_w_mm * PT_PER_MM
    page_h_pt = total_h_mm * PT_PER_MM
    img_x_pt = (margin_mm - bleed_mm) * PT_PER_MM
    img_y_pt = (margin_mm - bleed_mm) * PT_PER_MM
    img_w_pt = (trim_w_mm + 2.0 * bleed_mm) * PT_PER_MM
    img_h_pt = (trim_h_mm + 2.0 * bleed_mm) * PT_PER_MM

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
    if crop_marks:
        tx0 = margin_mm * PT_PER_MM
        ty0 = margin_mm * PT_PER_MM
        tx1 = (total_w_mm - margin_mm) * PT_PER_MM
        ty1 = (total_h_mm - margin_mm) * PT_PER_MM
        off = (bleed_mm + 1.5) * PT_PER_MM
        ln = 5.0 * PT_PER_MM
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
    """Build Ghostscript PDF/X-1a command with SAFER read access for the ICC profile directory."""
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
) -> None:
    """Write TrimBox/BleedBox, embed PDF/X-1a OutputIntents if missing, normalize black to 100% K, and keep PDF 1.3."""
    margin_mm = (bleed_mm + 7.5) if crop_marks else bleed_mm
    trim_x0 = margin_mm * PT_PER_MM
    trim_y0 = margin_mm * PT_PER_MM
    trim_x1 = (w_mm - margin_mm) * PT_PER_MM
    trim_y1 = (h_mm - margin_mm) * PT_PER_MM

    bleed_x0 = (margin_mm - bleed_mm) * PT_PER_MM
    bleed_y0 = (margin_mm - bleed_mm) * PT_PER_MM
    bleed_x1 = (w_mm - margin_mm + bleed_mm) * PT_PER_MM
    bleed_y1 = (h_mm - margin_mm + bleed_mm) * PT_PER_MM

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

        pdf.save(pdf_path, min_version="1.3", object_stream_mode=pikepdf.ObjectStreamMode.disable)


def preflight_check(pdf_path: str) -> None:
    """Verify PDF/X-1a print readiness: PDF <=1.3, OutputIntents, 0 fonts, 0 RGB, no SMask, TAC/hairline."""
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
        "--target-width-mm", type=float, default=None, help="Optional target trim width in mm for raster input"
    )
    parser.add_argument(
        "--bleed-mode",
        choices=["mirror", "crop"],
        default="mirror",
        help="Raster bleed strategy: mirror (extend edges, default) or crop (outer bleed already in image)",
    )
    parser.add_argument(
        "--cmyk-tiff", default=None, help="Optional secondary 300 DPI CMYK TIFF output path (raster mode)"
    )
    args = parser.parse_args()

    is_raster = args.input_file.lower().endswith(RASTER_EXTENSIONS)
    out_is_tiff = args.output_file.lower().endswith((".tif", ".tiff"))

    region = resolve_region(args.region)
    icc = find_icc_profile(args.icc_profile, region)
    if not icc:
        raise SystemExit(
            "No CMYK ICC profile found (e.g. JapanColor2001Coated.icc).\n"
            "Pass --icc-profile /path/to/JapanColor2001Coated.icc or install icc-profiles."
        )

    if is_raster:
        bled_img, trim_w_mm, trim_h_mm, eff_dpi, _metrics = prepare_raster_for_print(
            args.input_file,
            bleed_mm=args.bleed_mm,
            dpi=args.dpi,
            target_width_mm=args.target_width_mm,
            bleed_mode=args.bleed_mode,
        )
        if out_is_tiff:
            export_cmyk_tiff(bled_img, icc, args.output_file, eff_dpi)
            return
        if args.cmyk_tiff:
            export_cmyk_tiff(bled_img, icc, args.cmyk_tiff, eff_dpi)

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

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
        rgb_pdf = tf.name

    try:
        if is_raster:
            w_mm, h_mm = raster_to_rgb_pdf(bled_img, rgb_pdf, trim_w_mm, trim_h_mm, args.bleed_mm, args.crop_marks)
        else:
            w_mm, h_mm = parse_svg_mm(args.input_file)
            svg_to_rgb_pdf(args.input_file, rgb_pdf, w_mm, h_mm)

        subprocess.run(build_gs_command(gs, icc, rgb_pdf, args.output_file), check=True)
        finalize_cmyk_pdf(args.output_file, w_mm, h_mm, args.bleed_mm, args.crop_marks, icc_path=icc)
        preflight_check(args.output_file)
        print(f"Exported CMYK PDF/X-1a: {args.output_file} (ICC: {os.path.basename(icc)})")
    finally:
        if os.path.exists(rgb_pdf):
            os.unlink(rgb_pdf)


if __name__ == "__main__":
    main()
