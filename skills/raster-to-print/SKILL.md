---
name: raster-to-print
description: Convert high-resolution raster posters, infographics, or marketing graphics (PNG/JPG) into print-ready, 100% outlined vector SVG files and CMYK PDF/X-1a files with traced logos, scannable vector QR codes, physical mm dimensions, and zero remaining text elements. Don't use for generating new artwork from scratch, general photo retouching, web UI icon design, or extracting text from PDFs.
---

# Raster to Print (`raster-to-print`)

Convert a high-resolution raster poster, flyer, or infographic into a print-ready outlined SVG (with bleed and crop marks) and a press-ready CMYK PDF/X-1a file. Works on **Linux and macOS** (on Windows, run inside **WSL2**).

## Non-Negotiable Execution Rules

1. **Read-Only Bundled Scripts**: Resolve `<SKILL_DIR>` to the directory containing this `SKILL.md` file. Treat all files under `<SKILL_DIR>` (especially `<SKILL_DIR>/scripts/*.py`) as strictly read-only black-box CLI executables. NEVER read them to patch them, and NEVER edit or overwrite any plugin file during task execution. If a script fails or emits a warning, adjust your CLI arguments, crop coordinates, or the generated SVG in the user's working directory instead, or report the error to the user.
2. **Source Resolution & Photo Guard**: Always run `inspect_image.py` first. If the image was downscaled by a chat upload (blurry small text or unreadable QR code), stop immediately and ask for `@file` or the local path to the high-resolution original. NEVER vectorize pure photographs, paintings, or photorealistic 3D renders, and NEVER trace local photo regions with `vtracer`.
3. **CIS / Logo, QR & End-to-End Verification Gate**: NEVER use `<text>` for brand logos, CIS lockups (icon + wordmark + sub-brand), or custom letterforms, and NEVER blindly regenerate a generic QR code to replace a branded/logo QR code. Record traced CIS/Logo boxes via `--protect-manifest`, run `finalize_svg.py --source-image <original> --protect-manifest <json>`, and pass `--source-image <original>` to `export_cmyk_pdf.py` to verify the final CMYK PDF TrimBox proof end-to-end. Inspect `<stem>_audit_sheet.png` (and `preview_tile_r*_c*.png` / `<stem>_diff.png`) and resolve every `[Logo Fidelity FAIL]`, `[Overlap WARNING]`, `[Visual Diff WARNING]`, `[QR Parity FAIL]`, or `[Print Verify FAIL]` before delivering.

## Prerequisites

- Python 3.10+ and `uv` (all Python packages load on demand via `uv run --with ...`)
- System CJK/Latin fonts (auto-downloads open-source Noto Sans CJK cache if absent on minimal Linux)
- Ghostscript (`gs`) + CMYK ICC profiles *(required only for CMYK PDF/X-1a export)*; headless Chrome/Chromium or `cairosvg` fallback

## Workflow (5 Steps)

### Step 1: Inspect Resolution, Surface Triage, Decode QR Codes & Assess Content

Run `scripts/inspect_image.py` to check dimensions, classify `bg_type` and `gradient_score` (flat graphic vs. soft-shaded illustration/photo), decode QR codes with multi-strategy fallback (`zxing-cpp` preferred, OpenCV fallback) and bounding boxes, compute viewing-distance print pixel budgets (when `--preset` or `--target-width-mm`/`--target-height-mm` is given), save a ground-truth JSON manifest (`--json`), and slice adaptive 2D whitespace-aligned tiles (`1xN` tall, `Mx1` wide, `NxN` large square, resized to `1536 px` per tile):

```bash
uv run --with pillow --with numpy --with opencv-python-headless --with zxing-cpp \
  python3 <SKILL_DIR>/scripts/inspect_image.py \
  --image /path/to/original.png --crop-dir /tmp/svg_tiles --json /tmp/source_inspect.json
```

- **Downscaled Upload Guard**: If the image was downscaled by a chat upload (blurry small text or unreadable QR code), stop and ask the user for `@file` or the local path to the high-resolution original.
- **Target Print Size & Regional ICC Check (Ask Once Before Converting)**:
  - If the user did not specify a physical print size (across Track A, B, or C), ask **once** before generating files: offer the native 300 DPI size (`native_300dpi_mm`), standard paper presets (`A0`/`A1`/`A2`/`A3`/`A4`/`A5`/`B1`/`B2` — automatically oriented to portrait/landscape — or `50–100 mm` stickers/cards), or custom mm.
  - If source and target aspect ratios differ by `> 2%` (e.g. `3:4` AI poster to `A1` `1:√2`), confirm the fit strategy: Track A/C SVG defaults to `--fit contain` (extends native vector background/gradient with zero cropping via `finalize_svg.py --preset A1`), while Track B `--fit auto` defaults to `cover` for `full-bleed` photos (~2.9% trim per side, no white bars) and `contain` for solid backgrounds; if the artwork is predominantly CJK on an `en_US` system locale, confirm whether to use `--region asia`.
- **3-Track Content Routing (Visual Judgment + Surface Triage)**:
  - **Track A — Vector Graphic / Poster / Infographic / Flat Logo**: Proceed through Steps 2–5 (Trace-First vector SVG + CMYK PDF/X-1a).
  - **Track B — Pure Photograph / Soft-Shaded 2.5D Mascot or Illustration / Watercolor / Oil Painting / 3D Render / Flattened Photo Posters with Text Overlaid Directly on Complex Portraits or Glow Effects**: Do **NOT** trace or vectorize (and do not force Track C hybrid text overlay when flattened text sits directly on complex clothing folds, portraits, glowing particles, or drop shadows where erasing/overwriting causes ghosting). Briefly explain that continuous-tone artwork prints best as direct raster prepress, and jump straight to **Step 5 (Direct Raster Prepress)** via `upscale_image.py` (if low-res) + `export_cmyk_pdf.py --source-image <original>` (ask whether a `--die-cut-mm` contour is needed for stickers/standees).
    - **Viewing-Distance DPI & Local Zero-Hallucination Upscaling**: Near-view (`<= 350 mm`) uses `300 DPI`, medium (`350–700 mm`) `250 DPI`, large banners (`700–1500 mm`) `150 DPI`, backdrops (`1500–3000 mm`) `100 DPI`, and billboards (`> 3000 mm`) `72 DPI`. Whenever `inspect_image.py` reports `upscale_tier != none` (source pixels below the bleed-inclusive viewing-distance target), run `scripts/upscale_image.py` locally (`realesrgan-ncnn-vulkan` or `onnxruntime` Real-ESRGAN `anime_6B`/`x4plus` with feathered tiling, or offline deterministic Lanczos fallback; zero API keys, zero generative drift, and automatic QR guardrail) before `export_cmyk_pdf.py`. If very small text sits on a low-res flattened photo poster, proactively note the physical sharpness limit.
  - **Track C — Mixed Layout (Spatially Separated Photo/Portrait + Crisp Logo/Text/QR on Clean Solid/Gradient Zones)**: NEVER trace photographic regions with `vtracer`. Run `inspect_image.py` with the target physical mm first; if `upscale_tier != none`, upscale **ONLY** the cropped non-QR photo sub-region with `upscale_image.py`, then **pre-composite it onto its exact target background color/gradient as an opaque RGB PNG (no alpha channel)** before embedding into the SVG skeleton, while tracing/outlining crisp logos, headlines, and QR codes on top, and exporting unified CMYK PDF/X-1a.

### Step 2: Trace-First Foreground Extraction (Logos, Typography & QR Codes)

Use an **Optical 3-Tier Strategy** to minimize font dependency and preserve exact brand typography, kerning, and line spacing:

1. **Backgrounds, Smooth Gradients & Pure Geometric UI Icons**:
   - Reconstruct solid backgrounds, cards, and smooth gradients as native SVG `<rect>` / `<linearGradient>` elements in Step 3 so gradients print without banding and extend cleanly into `3 mm` bleed.
   - For small monochrome **pure geometric UI icons** (~60–120 px wireframe icons, arrows, dot grids, geometric stars/locks/printers/terminals), do NOT run multi-color `vtracer` on anti-aliased bitmaps; rebuild them cleanly in Step 3 using native SVG geometric primitives (`<path>`, `<rect>`, `<circle>`, `<polygon>`) for single-color sharp corners and zero stacked gray halos.
2. **Trace-First Foreground (Default for Brand CIS / Logos, Custom Marks & QR Codes)**:
   - Trace **all** irregular brand logos, CIS lockups, partner marks (e.g. Octocat), and custom display letterforms directly with `scripts/trace_region.py --mode vtracer --out /tmp/traces/<name>.svgfrag` (use `--colors 2` or `--mode dark` for crisp monochrome/two-tone marks to automatically strip border speckles and background fill blobs; use `--colors 8` for multi-color logos). Uses border flood-fill `--bg-mode floodfill` by default on flat backgrounds, automatic gradient plane removal, and `2×`/`4×` supersampling or explicit `--upscale`; writes path geometry straight to disk with a compact 1-line summary and optionally records `--protect-manifest`.
   - Leave 40–60 px margin around bounding boxes so ascenders (`b`, `d`, `h`, `l`) and descenders (`g`, `p`, `q`, `y`) are never clipped.
   - Keep the traced fragment whenever `stderr` reports `[Logo Fidelity PASS]` and `stroke >= 2.8px` (zero font dependency).
   - **QR Codes (Structure-Aware Vector Reconstruction + Branded Logo Preservation)**:
     - **Default for All Standard & Branded QR Codes (Square, Rounded, Circular Dots, Brand Colors, or Center Logo)**: Run `trace_region.py --mode qr-reconstruct --out /tmp/traces/qr.svgfrag` (pass `--with zxing-cpp` and `--with opencv-python-headless`). It decodes exact `payload`, `ec_level`, `version`, and `data_mask` via `zxing-cpp`, detects module geometry (`square` zero-seam orthogonal `H`/`V` grid union in pure `#000000` or brand color, `rounded`, or mathematical circular `dot`; override with `--qr-style`), detects finder eye style and color, automatically carves out and `vtracer`-traces **only** any center brand logo while keeping surrounding QR modules razor-sharp, and self-verifies via `resvg-py` + `zxing-cpp`.
     - **Artistic / AI-Illusion QR Fallback**: If outer modules do not match a standard matrix (`outer_acc < 0.78`), `--mode qr-reconstruct` automatically falls back to `--mode vtracer --sharp --colors 8` so artistic QR designs are never overwritten.
3. **Font Outlining Fallback (Standard Sans/Gothic Large-Format Headlines, Micro/Blurry Text)**:
   - Use `<text>` in Step 3 (outlined mathematically via `FontTools` in Step 4 with `textLength` locking original line widths) when `trace_region.py` emits `[Traceability WARN]` (`stroke < 2.8px`) or `[Logo Fidelity FAIL]`, when tiny source text is blurred or AI-glitched, **or** when clean standard sans-serif/Gothic headlines on large-format posters (`>= A2`) produce gray anti-aliased halo borders under `vtracer`. NEVER use `<text>` for brand logos or CIS wordmarks.

```bash
uv run --with pillow --with numpy --with scikit-image --with vtracer --with resvg-py --with opencv-python-headless \
  python3 <SKILL_DIR>/scripts/trace_region.py \
  --image /path/to/original.png --x 1500 --y 280 --w 1300 --h 240 \
  --mode vtracer --colors 8 --id brand-cis-lockup \
  --out /tmp/traces/brand_cis.svgfrag --protect-manifest /tmp/protected_regions.json
```

### Step 3: Build the Compact Skeleton SVG (`poster_raw.svg`)

1. Set `viewBox="0 0 <W> <H>"` in the original source pixel coordinate space (with `width_mm = W / 300 * 25.4`, `height_mm = H / 300 * 25.4`); do NOT hand-calculate A0/A1 aspect extensions in `poster_raw.svg` — pass `--preset A1` (or `--target-width-mm`/`--target-height-mm` and `--fit contain|cover`) to `finalize_svg.py` in Step 4 so it extends the `viewBox`, background rects, and crop marks automatically without breaking traced fragment coordinates.
2. **PDF/X-1a Zero-Transparency & Self-Contained Image Rule**: NEVER use `opacity`, `fill-opacity`, `stroke-opacity` (`< 1.0`), `rgba(..., a < 1)`, `<mask>`, or alpha-channel RGBA `<image>` in an SVG intended for CMYK PDF/X-1a export (Ghostscript transparency flattening can rasterize the entire vector page into a single giant bitmap). Pre-blend subtle grid lines or cards into opaque hex colors, pre-composite any Track C embedded raster art onto its background as an **opaque RGB PNG**, and use native vector `<clipPath>` for hard clipping. Local `<image href="..."/>` paths are automatically converted into embedded `data:image/...;base64,...` Data URIs by `assemble_svg.py`, `finalize_svg.py`, and `export_cmyk_pdf.py` (preventing Chromium from silently dropping external image files and failing loudly if a referenced file is missing); never ship a final SVG relying on local `/tmp/...` links.
3. Group elements into named `<g id="layer-...">` layers (`layer-background`, `layer-header`, `layer-hero`, `layer-cards`, `layer-footer`, `layer-qr-code`).
4. Keep `poster_raw.svg` compact and editable (typically 5–15 KB): reference every Step 2 fragment via `<g id="layer-hero" data-include="traces/hero.svgfrag"/>` (or `<!-- INCLUDE: traces/qr.svgfrag -->`) over native SVG solid/gradient backgrounds instead of pasting large `<path>` blobs inline. Keep transforms on the traced fragment itself; use the outer `<g data-include>` for `id` and `clip-path`. *(If you need an intermediate assembled SVG outside Step 4, run `python3 <SKILL_DIR>/scripts/assemble_svg.py poster_raw.svg assembled.svg`.)*
5. For `<text>` elements, match font weight (`300`/`400`/`500`/`700`), set `textLength` to lock exact original line widths, and optionally set `lang="zh-TW"` / `lang="ja"` / `lang="ko"` (or pass `--cjk-variant tc|sc|jp|kr` in Step 4). `outline_svg_text.py` automatically performs per-run multi-script `cmap` fallback (TC/SC/JA/KO/Latin/symbols) and fails loudly on any missing `.notdef` glyph (split into separate `<text>` or `<tspan>` tags if you need independent per-language widths).

### Step 4: Finalize SVG & Visual / QR Parity Gate (`finalize_svg.py`)

Run `scripts/finalize_svg.py` with `--source-image` (plus optional `--preset A1` / `--target-width-mm` / `--target-height-mm` / `--fit contain|cover` and `--qr-manifest /tmp/source_inspect.json`). It leaves `poster_raw.svg` untouched (non-destructive workflow for fast QA edits), automatically resolves all `data-include` / `INCLUDE` directives in memory, checks traced-group vs. text overlaps, outlines any fallback `<text>` elements (`0` `<text>` remaining; pass `--font-dir` for brand fonts, `--font-style sans|serif`, and `--cjk-variant tc|sc|jp|kr`), adapts target paper aspect ratio (extending native vector backgrounds with zero crop by default), extends full-bleed background (`--bleed-mm 3`), adds corner crop marks (`--crop-marks` default), renders a browser-free `resvg-py` preview PNG plus adaptive 2D tiles (`<stem>_preview_tile_r*_c*.png`), runs aspect-aligned two-tier visual diff verification, and enforces **automated QR payload parity verification** against the source image:

```bash
uv run --with fonttools --with uharfbuzz --with resvg-py --with pillow --with numpy --with opencv-python-headless --with zxing-cpp \
  python3 <SKILL_DIR>/scripts/finalize_svg.py \
  /path/to/poster_raw.svg --source-image /path/to/original.png \
  --qr-manifest /tmp/source_inspect.json --protect-manifest /tmp/protected_regions.json \
  --bleed-mm 3 --crop-marks
```

- **Act on `[Overlap WARNING]`, `[Visual Diff WARNING]`, `[QR Parity FAIL]`, and `[Print Verify FAIL]`**: `finalize_svg.py` runs native-resolution CIS/Logo verification (IoU, Edge F1, P95 boundary shift, SSIM, interior-core P95Color on sharp vector reconstructions, brand-color retention), fine-grid worst-patch checks, and anti-omission cluster detection, saving `<stem>_audit_sheet.png` (200–300% side-by-side contact sheet of all protected CIS regions plus Top-3 worst hotspots) alongside preview tiles and `<stem>_diff.png`. Pass `--cjk-variant tc|sc|jp|kr` if needed, or `--ignore-region x,y,w,h` to explicitly exclude an intentionally removed AI watermark corner. When crisp vector icons or outlined headlines intentionally replace blurry raster edges, verify `EdgeF1`, `P95Shift`, zero missing glyphs, and `<stem>_audit_sheet.png` visually; resolve every real defect and confirm `[QR Parity PASS]` before Step 5.
- **Inspect High-Res 2D Preview Tiles**: Whenever `<stem>_preview_tile_r*_c*.png` files are generated (tall posters, wide banners, or large square boards), ALWAYS inspect the tiles (not just the compressed full overview) to confirm zero ghosted/double-drawn glyphs, zero text overlap, accurate logos, intact center QR logos, and valid `[QR Parity PASS]`. Fix any issues in Steps 2–3 before exporting PDF.

### Step 5: Export CMYK PDF/X-1a & Preflight (`export_cmyk_pdf.py`)

For **Track A/C (Vector / Hybrid SVG)**, run `export_cmyk_pdf.py` with `--source-image` (and `--protect-manifest`) after Step 4 passes so the final CMYK PDF/X-1a is also rasterized at `TrimBox` via Ghostscript and verified end-to-end against the original source (`<stem>_audit_sheet.png`):

```bash
uv run --with pikepdf --with pillow --with numpy --with opencv-python-headless --with zxing-cpp \
  python3 <SKILL_DIR>/scripts/export_cmyk_pdf.py \
  /path/to/poster_print_bleed.svg \
  /path/to/poster_print_cmyk.pdf \
  --bleed-mm 3 --crop-marks --region auto \
  --source-image /path/to/original.png --protect-manifest /tmp/protected_regions.json
```

For **Track B (Direct Raster Prepress — Photos, Soft-Shaded Illustrations, Watercolors, Oil Paintings, 3D Renders)**, if Step 1 shows `upscale_tier != none` for the target print size, first upscale locally with `upscale_image.py` (no API key required; skips automatically with zero drift if resolution is already sufficient, preserves RGBA transparency, and blocks images containing QR codes):

```bash
uv run --with pillow --with numpy --with opencv-python-headless --with onnxruntime \
  python3 <SKILL_DIR>/scripts/upscale_image.py \
  --input /path/to/artwork_lowres.png --output /tmp/artwork_master.png \
  --target-width-mm 210 --target-height-mm 297 --bleed-mm 3 --target-dpi auto
```

Then pass the high-resolution (or upscaled) raster image directly to `export_cmyk_pdf.py` (no Chrome/SVG needed; supports `--preset A0..A5`, `--target-width-mm`, `--target-height-mm`, `--fit auto|contain|cover` where `auto` uses `cover` for full-bleed photos and `contain` for solid backgrounds, `--bleed-mode auto|mirror|solid|crop`, optional smooth vector `--die-cut-mm 2.0` + `--linked-svg` for stickers/standees, automatic `--scale` downscaling above the PDF 1.3 `5080 mm` ceiling, cross-aspect-aligned TrimBox verification, and optional `--cmyk-tiff` or `.tif` output when Ghostscript is absent):

```bash
uv run --with pikepdf --with pillow --with numpy --with opencv-python-headless --with zxing-cpp \
  python3 <SKILL_DIR>/scripts/export_cmyk_pdf.py \
  /path/to/artwork_highres.png \
  /path/to/artwork_print_cmyk.pdf \
  --bleed-mm 3 --bleed-mode auto --crop-marks --region auto \
  --source-image /path/to/artwork_highres.png
```

- `--region auto` uses OS locale first (so traveling users keep their home standard: Asia `JapanColor`, EU `FOGRA39`, NA `GRACoL`), warns if locale and timezone differ, and emits `[ICC Fallback WARN]` whenever the requested regional ICC is missing and falls back to another regional ICC or Ghostscript built-in `default_cmyk.icc`. Override with `--region asia|eu|na` or `--icc-profile`.
- `export_cmyk_pdf.py` pre-scans input SVGs for transparency hazards (`[Transparency WARN]`), disables Ghostscript lossy JPEG re-compression/downsampling (`FlateEncode`), writes `TrimBox`/`BleedBox`, PDF/X-1a `OutputIntents` and `DocInfo`, normalizes black vector text and QR codes to single-channel `100% K` pure black, and runs automated `pikepdf` preflight (verifying PDF 1.3, `OutputIntents`, 0 fonts, 0 `DeviceRGB`, 0 `SMask`, and **vector path retention** for SVG inputs so accidentally rasterized pages fail loudly). Pass `--ignore-region x,y,w,h` when excluding an intentionally removed watermark corner during TrimBox verification.
- Deliver `<stem>_print_bleed.svg` + `<stem>_print_cmyk.pdf` for Vector/Hybrid layouts, or `<stem>_print_cmyk.pdf` (plus optional CMYK TIFF and 300/150 DPI print-size report) for Direct Raster Prepress.
