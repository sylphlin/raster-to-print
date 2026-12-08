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

    subgraph S3["Stage 3: Layered SVG & Unified Finalization (finalize_svg.py)"]
        LAY["Layered Vector Reconstruction<br/>(300 DPI mm Dimensions + Gradients + Cards)"]:::stage3Style
        FIN["One-Pass Outlining, Bleed & Preview Gate<br/>(FontTools 0-Text + 3 mm Bleed + resvg-py QR Check)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["Stage 4: CMYK PDF/X-1a & Preflight (export_cmyk_pdf.py)"]
        CMYK["Ghostscript PDF/X-1a + pikepdf Preflight<br/>(DeviceCMYK + 100% K + TrimBox/BleedBox + 0 RGB)"]:::stage4Style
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

1. **Resolution, QR & Adaptive 2D Tiling (`inspect_image.py`)**: Checks source pixel dimensions, decodes QR codes with OpenCV, and slices tall (`1×N`), wide (`M×1`), or large square (`N×N`) graphics along whitespace gutters with overlap (`1536 px` per tile, tuned for Gemini 4's `1,120`-token image budget). If a chat platform downscaled the image or the image is photographic, the agent stops and informs the user.
2. **Zero-Font-Approximation Logo Policy (`trace_region.py`)**: Never recreates company logos or partner marks with system fonts. Uses `vtracer` stacked spline clustering for logos (eliminating seams between adjacent colors) and crisp 90° polygons for QR code modules.
3. **One-Pass Overlap Check, Outlining, Bleed & Adaptive 2D Tile Gate (`finalize_svg.py` + `outline_svg_text.py`)**: Checks traced-group vs. `<text>` bounding-box overlaps (reporting exact pixel overlap to auto-fix tight crops), outlines every `<text>` element via `fonttools` + `uharfbuzz` (auto-caching Noto Sans CJK on minimal Linux), extends full-bleed background (`3 mm` default) with corner crop marks, renders full + whitespace-aligned 2D tile previews via `resvg-py`, and verifies QR decoding before PDF export.
4. **CMYK PDF/X-1a & Automated Preflight (`export_cmyk_pdf.py`)**: Converts to PDF 1.3 `DeviceCMYK` using Ghostscript and a locale-first regional ICC profile (with `cairosvg` fallback if Chrome is absent), normalizes rich-black to pure `100% K`, writes `TrimBox`/`BleedBox` via `pikepdf`, and verifies `OutputIntents`, `0` fonts, `0` RGB, `0` `/SMask`, TAC, and hairlines.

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
│           ├── outline_svg_text.py      # Cross-platform text-to-path engine (FontTools + HarfBuzz)
│           ├── finalize_svg.py          # One-pass outline, bleed, crop marks & resvg-py QR gate
│           └── export_cmyk_pdf.py       # Ghostscript CMYK PDF/X-1a export and pikepdf preflight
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

Running `/raster-to-print @poster_highres.png` automatically outlines all text (`0` `<text>` tags), traces logos via `vtracer`, preserves QR codes, guards against photographic content, and writes `TrimBox`/`BleedBox` with PDF 1.3 preflight checks. The configurable options below can be overridden in your prompt:

| Setting | Default Value | Supported Options |
| :--- | :--- | :--- |
| **Output Formats** | `SVG + PDF` (Outlined Bleed SVG + CMYK PDF/X-1a) | `SVG + PDF`, `SVG`, `PDF` |
| **Full Bleed** | `3 mm` on all 4 sides | Any mm value (e.g., `0mm`, `3mm`, `5mm`, `10mm`) |
| **Corner Crop Marks** | `on` (`layer-crop-marks`, outside bleed) | `on`, `off` |
| **Print Region / ICC** | `auto` (locale-first: Asia `JapanColor`, EU `FOGRA39`, NA `GRACoL`) | `auto`, `asia`, `eu`, `na`, or custom `.icc` path |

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
