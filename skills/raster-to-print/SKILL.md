---
name: raster-to-print
description: Convert high-resolution raster posters, infographics, or marketing graphics (PNG/JPG) into print-ready, 100% outlined vector SVG files with traced logos, scannable vector QR codes, physical mm dimensions, and zero remaining text elements.
---

# Raster to Print-Ready Vector SVG

Convert a high-resolution raster image (poster, flyer, infographic, or banner) into a clean, layered, print-ready SVG where all text, logos, icons, and QR codes are pure vector `<path>` elements. Works on **Linux and macOS**.

## Prerequisites

- Python 3 or `uv` (all Python dependencies are loaded on demand via `uv run --with ...`)
- System fonts for outlining (for example, `Noto Sans CJK SC` / `Source Han Sans` on Linux, or `PingFang SC` / `Hiragino Sans GB` on macOS)
- `resvg-py` (for fast, browser-free SVG-to-PNG visual verification)
- Headless Chromium / Google Chrome (or `cairosvg` fallback) and Ghostscript (`gs`) for CMYK PDF/X-1a export

## Workflow

### Step 1: Verify Source Resolution & Decode QR Codes

Run `scripts/inspect_image.py` to check pixel dimensions, save readable band crops, and decode any QR codes (cross-platform via `pillow` and `opencv-python-headless`):

```bash
uv run --with pillow --with numpy --with opencv-python-headless \
  python3 ~/.gemini/config/plugins/raster-to-print/skills/raster-to-print/scripts/inspect_image.py \
  --image /path/to/original.png --crop-dir /tmp/svg_crops
```

- Chat platforms often downscale uploaded images (for example, to ~400 px width). If the image is too small to read body text or decode QR codes clearly, stop and ask the user for the local file path to the original high-resolution image.
- If `inspect_image.py` outputs `[Suitability WARNING]` (full photographic / continuous-tone image), stop immediately and inform the user that photographic images are not suitable for raster-to-vector print conversion.
- If the overall layout is vector-friendly (`Vector Suitability: OK`) but contains local photographic regions (such as speaker portraits or product photos), do NOT trace those regions with `vtracer` (`trace_region.py` will block them). Ask the user whether to embed the high-resolution cropped photo(s) as raster `<image>` layers (noting their effective DPI at print size) or abort/replace them.

### Step 2: Inspect Crops

View the generated band crops to record every heading, body paragraph, color hex value, gradient direction, icon shape, and QR code payload.

### Step 3: Trace Custom Logos and QR Codes (Mandatory — Never Use Fonts for Logos)

- **Strict Rule**: NEVER recreate any company logo, partner wordmark, or brand badge with `<text>` tags or system fonts. Every logo must either be embedded from a client-supplied vector file (`.svg`/`.ai`) or traced directly from the high-resolution raster image using `scripts/trace_region.py`.
- Always leave at least 40–60 px of margin around the bounding box so tall ascenders (`b`, `d`, `h`, `l`) and descenders (`g`, `p`, `q`, `y`) are not clipped.
- Use `--mode vtracer` (`uv run --with pillow --with numpy --with scikit-image --with vtracer`) for single-color or multi-color logos and icons (uses stacked spline curves to eliminate gaps between adjacent colors).
- Use `--mode dark` (straight polygon segments, no `--smooth`) for QR code modules so corners stay 90° crisp.

Example:

```bash
uv run --with pillow --with numpy --with scikit-image --with vtracer \
  python3 ~/.gemini/config/plugins/raster-to-print/skills/raster-to-print/scripts/trace_region.py \
  --image /path/to/original.png \
  --x 1500 --y 280 --w 1300 --h 240 \
  --mode vtracer --colors 8
```

### Step 4: Build the Layered Vector SVG

1. Set `viewBox="0 0 <W> <H>"` to match the source pixel dimensions.
2. Set physical print dimensions on `<svg>` using 300 DPI equivalent millimeters:
   - `width_mm = W / 300 * 25.4`
   - `height_mm = H / 300 * 25.4`
3. Organize elements into named `<g id="layer-...">` groups (background, header, hero, cards, icons, footer, qr-code) for easy editing in Adobe Illustrator or Inkscape.
4. Reconstruct backgrounds, radial glows, gradients, drop shadows, cards, arrows, and illustrations as clean SVG primitives.
5. Keep multi-color or gradient headlines in a single `<text>` with `<tspan>` children so characters never overlap.

### Step 5: Outline All Text to Vector Paths

Convert every `<text>` element to pure Bezier `<path>` geometry using `scripts/outline_svg_text.py` (`fonttools` + `uharfbuzz`, cross-platform on Linux and macOS) so the SVG opens identically on any computer or print RIP without font installation:

```bash
uv run --with fonttools --with uharfbuzz \
  python3 ~/.gemini/config/plugins/raster-to-print/skills/raster-to-print/scripts/outline_svg_text.py \
  /path/to/output_print.svg
```

Verify that zero `<text` tags remain:

```bash
grep -c "<text" /path/to/output_print.svg || true
```

### Step 6: Add Print Bleed and Corner Crop Marks

Add full-bleed background extension (default `3 mm`, adjustable via `--bleed-mm`) and corner trim crop marks (enabled by default, disable with `--no-crop-marks`) to produce the Illustrator-editable print SVG:

```bash
python3 ~/.gemini/config/plugins/raster-to-print/skills/raster-to-print/scripts/prepare_bleed_svg.py \
  /path/to/output_print.svg \
  /path/to/output_print_bleed.svg \
  --bleed-mm 3 --crop-marks
```

### Step 7: Render Preview and Verify Before PDF Export (Quality Gate)

1. Render the bleed SVG to PNG using `scripts/render_preview.py` (`resvg-py`, cross-platform with no browser needed):

```bash
uv run --with resvg-py \
  python3 ~/.gemini/config/plugins/raster-to-print/skills/raster-to-print/scripts/render_preview.py \
  /path/to/output_print_bleed.svg /tmp/preview.png --width 1200
```

2. Inspect the rendered PNG visually to confirm there is no text overlap, clipped ascenders, missing glyphs, or misplaced crop marks.
3. Run `scripts/inspect_image.py --image /tmp/preview.png` to confirm all QR codes still scan to the exact original payload. Fix any issues in Steps 4–6 before proceeding.

### Step 8: Export Print-Ready CMYK PDF/X-1a (Optional, Requires Ghostscript)

Only after Step 7 passes, convert the verified bleed SVG to a **CMYK PDF/X-1a** file with `TrimBox` and `BleedBox` metadata. By default (`--region auto`), `export_cmyk_pdf.py` selects the regional ICC profile using OS locale first (so traveling users keep their home print standard) and warns if locale and timezone conflict; pass `--region asia|eu|na` or `--icc-profile` to override:

```bash
uv run --with pikepdf \
  python3 ~/.gemini/config/plugins/raster-to-print/skills/raster-to-print/scripts/export_cmyk_pdf.py \
  /path/to/output_print_bleed.svg \
  /path/to/output_print_cmyk.pdf \
  --bleed-mm 3 --crop-marks --region auto
```

## Print-Shop Handoff Notes

- Deliver **both** the bleed + outlined `.svg` (for lossless edits in Adobe Illustrator) and the CMYK PDF/X-1a `.pdf` (for direct press production).
- If Ghostscript (`gs`) is not installed on the current machine, install `ghostscript` + `icc-profiles` (Linux) or `brew install ghostscript` (macOS), or open the bleed `.svg` in Illustrator and save as CMYK PDF/X-1a.
