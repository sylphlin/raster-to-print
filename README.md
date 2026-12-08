# Raster to Print (`raster-to-print`)

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

---

## Why This Skill?

### The Problem

AI image generators can create polished posters, flyers, and infographics in seconds—but they only output flat raster images (`PNG` / `JPG`) with **no original vector design file** (`.ai` / `.psd`). The same problem happens whenever you only have an exported raster graphic on hand. Sending a flat raster image straight to commercial printing usually fails:

- **Auto-trace tools ruin details**: Small text becomes blurry blobs, company logos lose their exact proportions, and QR codes stop scanning.
- **Print shops reject raw exports**: Missing fonts break layouts, missing bleed causes white trim edges, and black text prints as muddy 4-color ink instead of sharp black.

### How `raster-to-print` Solves It

Give Antigravity your high-resolution image with `@file`. The plugin converts it into **two print-ready files** on both **Linux** and **macOS**:

1. **An editable vector SVG** (`<name>_print_bleed.svg`): All text is converted to shapes (zero font issues), logos and QR codes match the original image accurately, and full bleed with corner crop marks is ready for Adobe Illustrator.
2. **A press-ready CMYK PDF** (`<name>_print_cmyk.pdf`): Uses your regional print color standard with verified print-shop quality checks.

---

## Quick Start

### 1. Install the Antigravity Plugin

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

### 2. Run in Antigravity

> [!IMPORTANT]
> **Always reference your image using `@file` (for example, `@poster_highres.png`) or its local file path.** Do not paste or drag-and-drop large images directly into the chat input box—chat uploads automatically downscale large images, which makes small text and QR codes unreadable.

Running `/raster-to-print @poster_highres.png` automatically converts all text to curves, traces logos and QR codes accurately, checks for photographic content, adds `3 mm` bleed with crop marks, verifies visual/QR output, and exports a checked CMYK PDF.

### Configurable Options

| Setting | Default Value | Supported Options |
| :--- | :--- | :--- |
| **Output Formats** | `SVG + PDF` | `SVG + PDF`, `SVG`, `PDF` |
| **Full Bleed** | `3 mm` on all 4 sides | Any mm value (e.g., `0mm`, `3mm`, `5mm`, `10mm`) |
| **Corner Crop Marks** | `on` (`layer-crop-marks`, outside bleed) | `on`, `off` |
| **Print Region / ICC** | `auto` (locale-first: Asia `JapanColor`, EU `FOGRA39`, NA `GRACoL`) | `auto`, `asia`, `eu`, `na`, or custom `.icc` path |

### Common Scenarios

- **One-Line Quick Print (All Defaults)**:
  ```text
  /raster-to-print @poster_highres.png
  ```
- **Explicit Output Options**:
  ```text
  /raster-to-print Source: @poster_highres.png, Bleed: 3mm, Output: SVG + PDF
  ```
- **Outlined Print SVG Only (For Illustrator Editing)**:
  ```text
  /raster-to-print Source: @poster_highres.png, Output: SVG
  ```
- **Large-Format Banner (Custom Bleed, No Crop Marks)**:
  ```text
  /raster-to-print Source: @rollup_banner.png, Bleed: 10mm, Crop marks: off
  ```
- **European Print Standard (`Coated FOGRA39`)**:
  ```text
  /raster-to-print Source: @poster_highres.png, ICC: CoatedFOGRA39
  ```

---

## Technical Architecture & Engineering Challenges

```mermaid
flowchart TD
    classDef inputStyle fill:#2D3748,stroke:#4A5568,stroke-width:2px,color:#fff;
    classDef stage1Style fill:#2B6CB0,stroke:#2C5282,stroke-width:2px,color:#fff;
    classDef stage2Style fill:#319795,stroke:#285E61,stroke-width:2px,color:#fff;
    classDef stage3Style fill:#4C51BF,stroke:#3C366B,stroke-width:2px,color:#fff;
    classDef stage4Style fill:#6B46C1,stroke:#553C9A,stroke-width:2px,color:#fff;
    classDef outputStyle fill:#276749,stroke:#1C4532,stroke-width:2px,color:#fff;

    subgraph Inputs["Source Raster Graphic"]
        IN["High-Res Poster / AI-Generated Graphic<br/>(PNG / JPG)"]:::inputStyle
    end

    subgraph S1["Stage 1: Inspection, QR Decode & 2D Tiling (inspect_image.py)"]
        INS["Resolution Check, OpenCV QR Decode & Adaptive 2D Tiles<br/>(Whitespace-Aligned 1536 px Tiles for Tall / Wide / Square)"]:::stage1Style
    end

    subgraph S2["Stage 2: Vector Logo & QR Tracing (trace_region.py)"]
        LOGO["Brand Logos & Multi-Color Icons<br/>(Auto 2x/4x Supersampling + VTracer + Fidelity Gate)"]:::stage2Style
        QR["QR Code Modules<br/>(90-Degree Sharp Polygons)"]:::stage2Style
    end

    subgraph S3["Stage 3: Layered SVG & Unified Finalization (finalize_svg.py)"]
        LAY["Layered Vector Reconstruction<br/>(300 DPI mm Dimensions + Gradients + Cards)"]:::stage3Style
        FIN["One-Pass Overlap Check, Outlining, Bleed & Visual Diff Gate<br/>(FontTools 0-Text + 3 mm Bleed + 2-Tier Diff & QR Check)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["Stage 4: CMYK PDF/X-1a & Preflight (export_cmyk_pdf.py)"]
        CMYK["Ghostscript PDF/X-1a + pikepdf Preflight<br/>(PDF 1.3 + DeviceCMYK + 100% K + TrimBox/BleedBox)"]:::stage4Style
    end

    subgraph Deliverables["Final Print Deliverables"]
        OUT_SVG["Editable Print SVG<br/>(<name>_print_bleed.svg)"]:::outputStyle
        OUT_PDF["Press-Ready CMYK PDF/X-1a<br/>(<name>_print_cmyk.pdf)"]:::outputStyle
    end

    IN --> INS
    INS --> LOGO
    INS --> QR
    LOGO --> LAY
    QR --> LAY
    FIN --> OUT_SVG
    FIN --> CMYK
    CMYK --> OUT_PDF
```

### Real-World Challenges & How We Solved Them

1. **Tall Posters & Large Boards Become Blurry Thumbnails in Vision Models**
   - *Challenge*: Gemini 4 allocates a fixed `1,120`-token default budget per image. Feeding a tall `2:5` poster or an `8000×8000` board in one shot shrinks small text until errors become invisible; naive cuts or bleed-margin expansion slice centered headlines in half.
   - *Solution*: `inspect_image.py` and `finalize_svg.py` compute the adaptive 2D grid (`1×N`, `M×1`, or `N×N`, `1536 px` per tile) from pre-bleed trim dimensions with `1.25×` short-axis protection, validate whitespace gutter energy within `±12%` (refusing to split an axis with no clean gutter), and add an `8%` overlap buffer.

2. **Brand Logos Break with System Fonts, Bloat Thin Strokes, or Leave White Seams**
   - *Challenge*: Recreating logos with `<text>` alters brand typography; standard edge tracing leaves thin white seams between adjacent colors or distorts thin wordmarks on small crops.
   - *Solution*: Logos never use `<text>`. `trace_region.py` applies RGBA-aware 50% anti-aliasing thresholding, automatic `2×`/`4×` sub-pixel supersampling, and `vtracer` stacked spline clustering. It then renders the traced SVG back through `resvg-py` to verify pixel fidelity (`IoU`, `AreaRatio`, and `Color MAE`), auto-calibrates stroke weight once if needed, and outputs a 3-panel diff heatmap on failure. QR codes use sharp 90° polygons.

3. **Minimal Linux Containers Lack Multi-Script CJK Fonts (Causing Tofu Boxes or Wrong Weights)**
   - *Challenge*: Body text must be outlined from real font files for print sharpness, but slim Linux containers often lack CJK fonts—or match symbol fonts (such as `Symbola`) or pick Bold for Regular text.
   - *Solution*: `outline_svg_text.py` uses cross-platform `fonttools` + `uharfbuzz`, rejects symbol/emoji fonts, detects the SVG script (Simplified Chinese, Traditional Chinese, Japanese, or Korean), checks actual character `cmap` coverage (`>= 90%`), separates Regular from Bold weights, and caches the matching open-source Noto Sans CJK (`sc`/`tc`/`jp`/`kr`) in `~/.cache/raster-to-print/fonts/` when missing.

4. **Wide Trace Crops Cause Ghosted Text & Layout Shifts Go Unnoticed**
   - *Challenge*: If a traced icon box extends slightly into nearby copy, the same character gets traced and drawn again as outlined text; missing blocks or shifted logos are hard to spot in a compressed overview.
   - *Solution*: `finalize_svg.py` checks bounding-box overlaps between every `vtracer` group (including scaled transforms) and every `<text>` element before outlining. With `--source-image`, it runs a two-tier visual diff gate—Tier 1 strict pixel fidelity (`IoU`, `AreaRatio`, `MAE`) on every traced logo/QR region and Tier 2 coarse blurred layout checks—and outputs a 3-panel red diff heatmap (`<stem>_diff.png`) plus 2D preview tiles and QR verification *before* PDF export.

5. **SVG Has No CMYK, Black Prints as 4-Color Ink, and Linux Ghostscript Needs Strict PDF/X-1a Setup**
   - *Challenge*: Browser PDF exports stay RGB; naive ICC conversion turns black QR codes and small text into blurry 4-color rich black; Ghostscript 10.08+ `-dSAFER` blocks reading ICC directories or omits `/OutputIntents`; timezone-only region detection picks the wrong standard while traveling.
   - *Solution*: `export_cmyk_pdf.py` detects regional ICC profiles (including Debian `colord`), passes `--permit-file-read` to Ghostscript for PDF/X-1a (`PDF 1.3`, `DeviceCMYK`), normalizes rich black to pure `100% K`, writes `TrimBox`/`BleedBox` and missing `/GTS_PDFX` `/OutputIntents` via `pikepdf`, and runs zero-Java preflight checks (`OutputIntents`, `0` fonts, `0` RGB, `0` `/SMask`, TAC > 320%, hairlines < 0.25 pt). `--region auto` prioritizes OS locale over timezone and warns if they differ.

6. **Headless Servers Without Chrome & Photographic Content**
   - *Challenge*: Minimal Linux servers often lack Chrome/Chromium; full photographs should not be vectorized.
   - *Solution*: Preview rendering uses browser-free `resvg-py`, and PDF export falls back to `cairosvg` when Chrome is absent. Full photographic images are blocked upfront; mixed layouts with local portraits/product photos are never traced and prompt the user before embedding high-res crops.

---

## Prerequisites & Project Structure

- **[uv](https://docs.astral.sh/uv/)**: Loads all Python packages automatically on demand (no manual `pip install` or Rust required).
- **Google Chrome / Chromium** *(optional; `cairosvg` fallback for PDF, `resvg-py` for PNG previews)*.
- **Ghostscript + ICC Profiles** *(optional, required only for CMYK PDF/X-1a export)*:
  - **Linux (Debian/Ubuntu)**: `sudo apt-get install -y ghostscript icc-profiles`
  - **macOS**: `brew install ghostscript`

```text
raster-to-print/
├── plugin.json                  # Antigravity plugin manifest
├── assets/
│   └── logo.svg                 # Plugin vector icon
├── rules/
│   └── AGENTS.md                # Packaged client execution invariants
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill specification
│       └── scripts/
│           ├── inspect_image.py         # Resolution check, QR decode & adaptive 2D tiling
│           ├── trace_region.py          # Auto-supersampled VTracer logo tracing, fidelity gate & QR paths
│           ├── outline_svg_text.py      # Cross-platform text-to-path engine (FontTools + HarfBuzz)
│           ├── finalize_svg.py          # One-pass overlap check, outline, bleed, 2-tier visual diff & QR gate
│           └── export_cmyk_pdf.py       # Ghostscript CMYK PDF/X-1a export and pikepdf preflight
├── tests/
│   └── test_raster_to_print.py  # Offline unit tests for tiling, logo fidelity, CJK fonts, and CMYK PDF
├── LICENSE
└── README*.md
```

---

## License

This project is licensed under the [MIT License](LICENSE).
