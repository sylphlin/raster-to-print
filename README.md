# Raster to Print (`raster-to-print`)

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

---

## Overview

**Raster to Print (`raster-to-print`)** is an Antigravity Agent Skill that converts high-resolution raster posters, flyers, and infographics (`PNG` / `JPG`) into print-ready vector files. It combines **VTracer** stacked-spline logo tracing, sharp polygon QR code preservation, cross-platform **FontTools + HarfBuzz** text outlining (zero `<text>` tags remaining), configurable **print bleed & corner crop marks**, and **Ghostscript + pikepdf** CMYK PDF/X-1a export with automated preflight checks.

Each run produces both an **Illustrator-editable outlined SVG** (with 3 mm bleed) and a **press-ready CMYK PDF/X-1a** file, running identically on **Linux** and **macOS**.

---

## Pipeline Architecture & Core Capabilities

```mermaid
flowchart TD
    classDef inputStyle fill:#2D3748,stroke:#4A5568,stroke-width:2px,color:#fff;
    classDef stage1Style fill:#2B6CB0,stroke:#2C5282,stroke-width:2px,color:#fff;
    classDef stage2Style fill:#319795,stroke:#285E61,stroke-width:2px,color:#fff;
    classDef stage3Style fill:#4C51BF,stroke:#3C366B,stroke-width:2px,color:#fff;
    classDef stage4Style fill:#6B46C1,stroke:#553C9A,stroke-width:2px,color:#fff;
    classDef outputStyle fill:#276749,stroke:#1C4532,stroke-width:2px,color:#fff;

    subgraph Inputs["Source Raster Graphic"]
        IN["High-Resolution Poster / Flyer<br/>(PNG / JPG)"]:::inputStyle
    end

    subgraph S1["Stage 1: Inspection & QR Decode (inspect_image.py)"]
        INS["Resolution Check & Band Cropping<br/>(Verify Legibility + OpenCV QR Decode)"]:::stage1Style
    end

    subgraph S2["Stage 2: Vector Logo & QR Tracing (trace_region.py)"]
        LOGO["Brand Logos & Multi-Color Icons<br/>(VTracer Stacked Splines — Zero Gaps)"]:::stage2Style
        QR["QR Code Modules<br/>(90-Degree Sharp Polygons)"]:::stage2Style
    end

    subgraph S3["Stage 3: Layered SVG & Text Outlining (outline_svg_text.py)"]
        LAY["Layered Vector Reconstruction<br/>(300 DPI mm Dimensions + Gradients + Cards)"]:::stage3Style
        OUTL["Cross-Platform Text Outlining<br/>(FontTools + HarfBuzz — Zero Fonts Required)"]:::stage3Style
        LAY --> OUTL
    end

    subgraph S4["Stage 4: Prepress Bleed & CMYK PDF/X-1a (prepare_bleed_svg.py / export_cmyk_pdf.py)"]
        BLEED["Full-Bleed Extension & Crop Marks<br/>(Default 3 mm Bleed + Corner Trim Marks)"]:::stage4Style
        CMYK["Ghostscript PDF/X-1a + pikepdf Preflight<br/>(DeviceCMYK + TrimBox/BleedBox + 0 RGB Check)"]:::stage4Style
        BLEED --> CMYK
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
    OUTL --> BLEED
    BLEED --> OUT_SVG
    CMYK --> OUT_PDF
```

1. **Resolution & QR Guard (`inspect_image.py`)**: Checks source pixel dimensions, generates readable band crops, and decodes QR codes with OpenCV. If a chat platform downscaled the image, the agent stops and requests the original high-resolution file path.
2. **Zero-Font-Approximation Logo Policy (`trace_region.py`)**: Never recreates company logos or partner marks with system fonts. Uses `vtracer` stacked spline clustering for logos (eliminating seams between adjacent colors) and crisp straight polygons for QR code modules.
3. **Cross-Platform Text Outlining (`outline_svg_text.py`)**: Converts every `<text>` and `<tspan>` element into Bezier `<path>` curves using `fonttools` + `uharfbuzz`, so the SVG opens identically on any OS or print RIP without font installation.
4. **Configurable Bleed & Crop Marks (`prepare_bleed_svg.py`)**: Extends background fills into the bleed area (default `3 mm`, adjustable) and adds optional corner trim marks outside the bleed zone.
5. **CMYK PDF/X-1a & Automated Preflight (`export_cmyk_pdf.py`)**: Converts to PDF 1.3 `DeviceCMYK` using Ghostscript and an ICC profile (with `cairosvg` fallback if Chrome is absent), normalizes rich-black to pure `100% K`, writes `TrimBox` and `BleedBox` via `pikepdf`, and verifies `OutputIntents`, `0` fonts, `0` RGB operators, and `0` unflattened `/SMask` transparencies.
6. **Browser-Free Preview Rendering (`render_preview.py`)**: Renders the final bleed SVG to PNG via `resvg-py` (no Chrome required) for visual and QR code verification.

---

## Project Structure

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
│           ├── inspect_image.py         # Resolution check, band crops, and OpenCV QR decode
│           ├── trace_region.py          # VTracer logo tracing and sharp QR module tracing
│           ├── outline_svg_text.py      # Cross-platform text-to-path outlining (FontTools + HarfBuzz)
│           ├── prepare_bleed_svg.py     # Print bleed extension and corner crop marks
│           ├── export_cmyk_pdf.py       # Ghostscript CMYK PDF/X-1a export and pikepdf preflight
│           └── render_preview.py        # Browser-free SVG-to-PNG preview via resvg-py
├── LICENSE
├── README.md
├── README.zh-TW.md
├── README.zh-CN.md
├── README.ja.md
└── README.ko.md
```

---

## Installation

### 1. Install the Antigravity Plugin

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

### 2. Prerequisites

- **[uv](https://docs.astral.sh/uv/)** (Python dependencies are loaded automatically on demand—no manual `pip install` or Rust compiler required).
- **Google Chrome / Chromium** *(optional; `cairosvg` is used as a fallback for PDF export, and `resvg-py` handles PNG previews without a browser)*.
- **Ghostscript + ICC Profiles** *(optional, required only for CMYK PDF/X-1a export)*:
  - **Linux (Debian/Ubuntu)**: `sudo apt-get install -y ghostscript icc-profiles`
  - **macOS**: `brew install ghostscript`

---

## Antigravity Usage & Prompt Scenarios

> [!IMPORTANT]
> **Always reference your image using `@file` (for example, `@poster_highres.png`) or its local file path.** Do not paste or drag-and-drop large images directly into the chat input box—chat uploads automatically downscale high-resolution images, which degrades small text and QR codes.

Operate **`raster-to-print`** directly through natural language prompts or `/raster-to-print` in Antigravity. Text outlining, accurate logo/QR tracing, `3 mm` bleed, corner crop marks, and Asia CMYK PDF/X-1a (`Japan Color 2001 Coated` with `TrimBox`/`BleedBox`) are all **enabled by default**—you only need to specify overrides when your print job requires different settings.

## Default Settings

Running `/raster-to-print @poster_highres.png` without extra flags uses the following defaults:

| Setting | Default Value | Supported Options |
| :--- | :--- | :--- |
| **Output Formats** | `SVG + PDF` (Outlined Bleed SVG + CMYK PDF/X-1a) | `SVG + PDF`, `SVG`, `PDF` |
| **Text Outlining** | Enabled (`0` `<text>` elements remaining) | Always on |
| **Logo & QR Tracing** | `vtracer` stacked splines for logos; sharp 90° polygons for QR | Always on (`--force-trace` for edge cases) |
| **Photographic Guard** | Block full photos; ask before embedding local photos (never vectorized) | Automatic detection + user confirmation |
| **Full Bleed** | `3 mm` on all 4 sides | Any mm value (e.g., `0mm`, `3mm`, `5mm`, `10mm`) |
| **Corner Crop Marks** | Enabled (`layer-crop-marks`, outside bleed) | `on`, `off` |
| **Print Region / ICC** | `auto` (locale-first: Asia `JapanColor`, EU `FOGRA39`, NA `GRACoL`) | `auto`, `asia`, `eu`, `na`, or custom `.icc` path |
| **PDF Page Boxes** | `TrimBox` + `BleedBox` written automatically | Always on |
| **PDF Preflight** | Enabled (PDF 1.3, `OutputIntents`, 0 fonts, 0 RGB, 0 `/SMask`, `100% K`, TAC & hairline checks) | Always on |

### Scenario 1: One-Line Quick Print (All Defaults)

```text
/raster-to-print @poster_highres.png
```

### Scenario 2: Explicit Print Options

```text
/raster-to-print Source: @poster_highres.png, Bleed: 3mm, Output: SVG + PDF
```

### Scenario 3: Outlined Print SVG Only (For Illustrator Editing)

```text
/raster-to-print Source: @poster_highres.png, Output: SVG
```

### Scenario 4: Large-Format Banner (Custom Bleed & No Crop Marks)

```text
/raster-to-print Source: @rollup_banner.png, Bleed: 10mm, Crop marks: off
```

### Scenario 5: European Print Standard (`Coated FOGRA39`)

```text
/raster-to-print Source: @poster_highres.png, ICC: CoatedFOGRA39
```

---

## Generated Deliverables

For an input graphic `poster.png`, the skill outputs:

1. **`poster_print.svg`**: Clean, layered vector SVG at 300 DPI physical `mm` dimensions with 100% outlined text (`0` `<text>` elements).
2. **`poster_print_bleed.svg`**: Print-ready SVG with extended full-bleed background and corner trim crop marks for Adobe Illustrator.
3. **`poster_print_cmyk.pdf`**: Press-ready CMYK PDF/X-1a (`PDF 1.3`, `DeviceCMYK`, `TrimBox`, `BleedBox`, verified by automated preflight).

---

## License

This project is licensed under the [MIT License](LICENSE).
