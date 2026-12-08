---
name: raster-to-print
description: Convert high-resolution raster posters, infographics, or marketing graphics (PNG/JPG) into print-ready, 100% outlined vector SVG files and CMYK PDF/X-1a files with traced logos, scannable vector QR codes, physical mm dimensions, and zero remaining text elements.
---

# Raster to Print (`raster-to-print`)

Convert a high-resolution raster poster, flyer, or infographic into a print-ready outlined SVG (with bleed and crop marks) and a press-ready CMYK PDF/X-1a file. Works on **Linux and macOS**.

## Prerequisites

- Python 3.10+ and `uv` (all Python packages load on demand via `uv run --with ...`)
- System CJK/Latin fonts (auto-downloads open-source Noto Sans CJK cache if absent on minimal Linux)
- Ghostscript (`gs`) + CMYK ICC profiles *(required only for CMYK PDF/X-1a export)*; headless Chrome/Chromium or `cairosvg` fallback

## Workflow (5 Steps)

### Step 1: Inspect Resolution, Decode QR Codes & Visually Assess Content

Run `scripts/inspect_image.py` to check dimensions, decode QR codes, and save adaptive 2D whitespace-aligned tiles (`1xN` tall, `Mx1` wide, `NxN` large square, resized to `1536 px` per tile for Gemini 4's `1,120`-token image budget):

```bash
uv run --with pillow --with numpy --with opencv-python-headless \
  python3 ~/.gemini/config/plugins/raster-to-print/skills/raster-to-print/scripts/inspect_image.py \
  --image /path/to/original.png --crop-dir /tmp/svg_tiles
```

- **Downscaled Upload Guard**: If the image was downscaled by a chat upload (blurry small text or unreadable QR code), stop and ask the user for `@file` or the local path to the high-resolution original.
- **Photographic Content Guard (Visual Judgment)**:
  - **Full photographic poster / continuous-tone photo**: Stop immediately and inform the user that photographic images are not suitable for raster-to-vector print conversion.
  - **Mixed layout (vector layout with local portrait or product photo)**: NEVER trace local photos with `vtracer`. Inform the user and ask whether to embed the high-resolution raster crop (noting effective DPI at print size) or abort/replace it.

### Step 2: Trace Custom Logos and QR Codes (Never Use Fonts for Logos)

- **Strict Rule**: NEVER recreate any company logo, partner wordmark, or brand badge using `<text>` or system fonts. Embed client-supplied vector files when available, or trace directly from the high-resolution source using `scripts/trace_region.py`.
- Leave 40–60 px margin around bounding boxes so ascenders (`b`, `d`, `h`, `l`) and descenders (`g`, `p`, `q`, `y`) are never clipped.
- Use `--mode vtracer --colors 8` for single-color or multi-color logos (automatic 50% contrast thresholding, 2×/4× sub-pixel supersampling, stacked splines, and `resvg-py` mathematical fidelity verification).
- Use `--mode dark` (straight polygons, no `--smooth`) for QR code modules so corners stay 90° crisp.
- Check `[Logo Fidelity PASS|FAIL]` on `stderr` (stdout remains pure `<g>` SVG markup). Resolve any `[Logo Fidelity FAIL]` before proceeding (inspect the saved 3-panel diff image when needed).

```bash
uv run --with pillow --with numpy --with scikit-image --with vtracer --with resvg-py \
  python3 ~/.gemini/config/plugins/raster-to-print/skills/raster-to-print/scripts/trace_region.py \
  --image /path/to/original.png --x 1500 --y 280 --w 1300 --h 240 --mode vtracer --colors 8
```

### Step 3: Build the Layered Vector SVG

1. Set `viewBox="0 0 <W> <H>"` and 300 DPI physical dimensions (`width_mm = W / 300 * 25.4`, `height_mm = H / 300 * 25.4`).
2. Group elements into named `<g id="layer-...">` layers (`layer-background`, `layer-header`, `layer-hero`, `layer-cards`, `layer-footer`, `layer-qr-code`).
3. Keep multi-color headlines in a single `<text>` with `<tspan>` children so glyphs never overlap.

### Step 4: Finalize SVG & Visual / QR Gate (`finalize_svg.py`)

Run `scripts/finalize_svg.py` with `--source-image` to check traced-group vs. text bounding-box overlaps, outline all text (`0` `<text>` remaining), extend full-bleed background (`--bleed-mm 3`), add corner crop marks (`--crop-marks` default), render a browser-free `resvg-py` preview PNG plus adaptive 2D whitespace-aligned tiles (`<stem>_preview_tile_r*_c*.png`), run two-tier visual diff verification against the source image, and verify QR code decoding in a single pass:

```bash
uv run --with fonttools --with uharfbuzz --with resvg-py --with pillow --with numpy --with opencv-python-headless \
  python3 ~/.gemini/config/plugins/raster-to-print/skills/raster-to-print/scripts/finalize_svg.py \
  /path/to/poster_raw.svg --source-image /path/to/original.png --bleed-mm 3 --crop-marks
```

- **Act on `[Overlap WARNING]` and `[Visual Diff WARNING]`**: If `finalize_svg.py` reports a traced-vs-text overlap or a `[Visual Diff WARNING]` (check the generated `<stem>_diff.png` red diff heatmap), fix the crop/transform or layout in Steps 2–3 and re-run before exporting PDF.
- **Inspect High-Res 2D Preview Tiles**: Whenever `<stem>_preview_tile_r*_c*.png` files are generated (tall posters, wide banners, or large square boards), ALWAYS inspect the tiles (not just the compressed full overview) to confirm zero ghosted/double-drawn glyphs, zero text overlap, accurate logos, and valid `[QR Verify PASS]`. Fix any issues in Steps 2–3 before exporting PDF.

### Step 5: Export CMYK PDF/X-1a & Preflight (`export_cmyk_pdf.py`)

Only after Step 4 passes visual and QR verification, export the CMYK PDF/X-1a file (`PDF 1.3`, `100% K` pure-black normalization, `TrimBox`/`BleedBox`, and `pikepdf` preflight):

```bash
uv run --with pikepdf \
  python3 ~/.gemini/config/plugins/raster-to-print/skills/raster-to-print/scripts/export_cmyk_pdf.py \
  /path/to/poster_print_bleed.svg \
  /path/to/poster_print_cmyk.pdf \
  --bleed-mm 3 --crop-marks --region auto
```

- `--region auto` uses OS locale first (so traveling users keep their home standard: Asia `JapanColor`, EU `FOGRA39`, NA `GRACoL`) and warns if locale and timezone differ. Override with `--region asia|eu|na` or `--icc-profile`.
- Deliver both `<stem>_print_bleed.svg` (for Illustrator edits) and `<stem>_print_cmyk.pdf` (for press production).
