# raster-to-print

Convert high-resolution raster posters, flyers, and infographics into print-ready vector files. This skill produces two outputs:

1. An outlined vector SVG with full-bleed background and corner crop marks for Adobe Illustrator.
2. A CMYK PDF/X-1a file with `TrimBox`, `BleedBox`, and automated preflight checks for press production.

All scripts run on Linux and macOS.

## Requirements

- Python 3.10 or later
- [uv](https://docs.astral.sh/uv/) (loads Python dependencies automatically on demand)
- System fonts for text outlining (for example, `Noto Sans CJK SC` on Linux or `PingFang SC` on macOS)
- Google Chrome or Chromium (for SVG-to-PDF rendering and visual checks)
- Ghostscript (`gs`) and CMYK ICC profiles (required only for CMYK PDF/X-1a export):
  - **Linux (Debian/Ubuntu)**: `sudo apt-get install -y ghostscript icc-profiles`
  - **macOS**: `brew install ghostscript`

## Installation

Clone this repository into your global skills directory:

```bash
git clone https://github.com/sylphlin/raster-to-print.git ~/.gemini/config/skills/raster-to-print
```

## Quick Start

### 1. Inspect the Source Image and Decode QR Codes

Check pixel dimensions, generate horizontal band crops, and decode QR code payloads:

```bash
uv run --with pillow --with opencv-python-headless \
  python3 scripts/inspect_image.py --image /path/to/poster.png --crop-dir /tmp/crops
```

### 2. Trace Logos and QR Codes

Trace logos and custom graphics directly from the high-resolution image. Do not replace logos with system fonts.

- **Logos and multi-color icons** (`vtracer` stacked spline mode):

```bash
uv run --with pillow --with numpy --with scikit-image --with vtracer \
  python3 scripts/trace_region.py \
  --image /path/to/poster.png \
  --x 1500 --y 280 --w 1300 --h 240 \
  --mode vtracer --colors 8
```

- **QR codes** (sharp 90-degree polygon mode):

```bash
uv run --with pillow --with numpy --with scikit-image \
  python3 scripts/trace_region.py \
  --image /path/to/poster.png \
  --x 3960 --y 11650 --w 945 --h 945 \
  --mode dark --fill "#111111" --tolerance 0.8
```

### 3. Outline All Text Elements

Convert every `<text>` element in your reconstructed SVG into pure Bezier `<path>` curves:

```bash
uv run --with fonttools --with uharfbuzz \
  python3 scripts/outline_svg_text.py output_print.svg
```

### 4. Add Print Bleed and Corner Crop Marks

Extend background rectangles into the bleed area (default: `3 mm`) and add corner crop marks (enabled by default):

```bash
python3 scripts/prepare_bleed_svg.py \
  output_print.svg \
  output_print_bleed.svg \
  --bleed-mm 3 --crop-marks
```

Use `--no-crop-marks` to omit crop marks.

### 5. Export CMYK PDF/X-1a and Run Preflight Check

Convert the bleed SVG to PDF/X-1a (PDF 1.3, DeviceCMYK) and verify zero fonts, zero RGB objects, and valid `TrimBox` / `BleedBox` entries:

```bash
uv run --with pikepdf \
  python3 scripts/export_cmyk_pdf.py \
  output_print_bleed.svg \
  output_print_cmyk.pdf \
  --bleed-mm 3 --crop-marks
```

Pass `--icc-profile /path/to/profile.icc` to override the default Asia profile (`JapanColor2001Coated`).

## Repository Structure

```text
raster-to-print/
├── LICENSE
├── README.md
├── SKILL.md
└── scripts/
    ├── export_cmyk_pdf.py
    ├── inspect_image.py
    ├── outline_svg_text.py
    ├── prepare_bleed_svg.py
    └── trace_region.py
```

## License

See [LICENSE](./LICENSE).
