# Raster to Print (`raster-to-print`)

> Convert high-resolution raster posters, flyers, and infographics (`PNG` / `JPG`) into Adobe Illustrator-ready, 100% outlined vector SVGs and press-ready CMYK PDF/X-1a files.

[![GitHub license](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/sylphlin/raster-to-print/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-brightgreen.svg)](https://www.python.org/)
[![VTracer](https://img.shields.io/badge/VTracer-Spline%20Tracing-orange.svg)](https://github.com/visioncortex/vtracer)
[![FontTools + HarfBuzz](https://img.shields.io/badge/FontTools-Text%20Outlining-purple.svg)](https://github.com/fonttools/fonttools)
[![PDF/X-1a](https://img.shields.io/badge/PDF%2FX--1a-DeviceCMYK-red.svg)](https://www.ghostscript.com/)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg)]()

[English (en)](README.md) | [繁體中文 (zh-TW)](README.zh-TW.md) | [简体中文 (zh-CN)](README.zh-CN.md) | [日本語 (ja)](README.ja.md) | [한국어 (ko)](README.ko.md)

<table>
  <tr>
    <td align="center" width="50%">
      <img src="assets/overview.png" alt="Raster PNG converted to outlined vector SVG and CMYK PDF with 3 mm bleed" />
      <br />
      <sub><b>Output Overview</b>: Pure vector paths, 3 mm bleed, corner crop marks, and CMYK</sub>
    </td>
    <td align="center" width="50%">
      <img src="assets/before-after.png" alt="Before and after zoomed detail comparison for typography, multi-color logo, and QR code" />
      <br />
      <sub><b>Zoomed Detail</b>: Crisp outlined type, seamless logos, and sharp 90° QR codes</sub>
    </td>
  </tr>
</table>

---

## Why `raster-to-print`?

AI image generators—and exported graphics where the original `.ai` / `.psd` source is lost—leave you with only a flat raster image (`PNG` / `JPG`). Sending raw rasters to commercial print shops or generic auto-trace tools leads to predictable failures:

| Pitfall Without `raster-to-print` | How `raster-to-print` Prevents It |
| :--- | :--- |
| **Missing fonts break layouts, or auto-trace turns copy into blobs** | Uses a Trace-First strategy (headlines & crisp text `>= 2.8 px` are traced directly to keep exact glyphs); micro-text falls back to multi-script CJK / `--font-dir` brand fonts and is **100% outlined** (zero remaining `<text>`) |
| **Brand logos distort or leave white hairline seams between colors** | Automatic flat/gradient background removal + `2×`/`4×` supersampling + `vtracer` stacked splines, verified automatically with `resvg-py` fidelity metrics |
| **QR code corners round off and fail to scan in print** | Rebuilt independently as **sharp 90° polygons** and verified scannable via OpenCV before export |
| **White trim edges from missing bleed, wrong physical dimensions** | Writes 300 DPI physical `mm` dimensions, extends full bleed on all 4 sides (default `3 mm`), and adds corner crop marks on a dedicated layer |
| **RGB rejections or fuzzy 4-color rich black on small black text** | Exports `DeviceCMYK` **PDF/X-1a** (Asia `JapanColor`, EU `FOGRA39`, NA `GRACoL`), normalizes black text & QR codes to single-channel **100% K pure black**, and runs `pikepdf` preflight |
| **Unnoticed ghosted text or ruined photographic prints** | Checks traced-vs-text overlaps before outlining, runs a two-tier visual diff heatmap gate, routes full photos/paintings/3D renders to **Direct Raster Prepress** (no vector distortion), and never auto-traces local photos |

On both **Linux** and **macOS**, one command produces two print-grade deliverables:
1. **`<name>_print_bleed.svg`**: 100% outlined pure-vector print file ready for fine-tuning in Adobe Illustrator.
2. **`<name>_print_cmyk.pdf`**: Commercial press-ready CMYK PDF/X-1a compliant with regional ICC standards.

---

## Quick Start

### 1. Install the Antigravity Plugin

```bash
agy plugin install https://github.com/sylphlin/raster-to-print
```

> [!NOTE]
> **Requirements**: Python 3.10+ and [uv](https://docs.astral.sh/uv/) (all Python dependencies load on demand—no manual `pip install` or Rust compiler required). Ghostscript and ICC profiles are only needed for CMYK PDF/X-1a export:
> - **macOS**: `brew install ghostscript`
> - **Linux (Debian/Ubuntu)**: `sudo apt-get install -y ghostscript icc-profiles`
> - **Browser (optional)**: Falls back automatically to `resvg-py` (previews) and `cairosvg` (PDF) when Chrome / Chromium is absent.

### 2. Run in Antigravity

> [!IMPORTANT]
> **Always reference your image using `@file` (for example, `@poster_highres.png`) or its local file path.** Do not paste or drag-and-drop large images directly into the chat box—chat uploads downscale images and make small text and QR codes unreadable.

```text
/raster-to-print @poster_highres.png
```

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
- **Large-Format Roll-up Banner (Custom 10 mm Bleed, No Crop Marks)**:
  ```text
  /raster-to-print Source: @rollup_banner.png, Bleed: 10mm, Crop marks: off
  ```
- **Explicit Regional Print Standard (Europe `Coated FOGRA39` / Asia `JapanColor`)**:
  ```text
  /raster-to-print Source: @poster_highres.png, ICC: CoatedFOGRA39
  ```

> [!TIP]
> By default, `auto` selects the print standard from your OS locale (`GRACoL` for `en_US`, `FOGRA39` for Europe, `JapanColor` for Asia). If your OS UI is set to `en_US` while printing in Europe or Asia, explicitly pass `Region: eu`, `Region: asia`, `ICC: CoatedFOGRA39`, or `ICC: JapanColor`.

---

## Supported Inputs & Guardrails

| Input Type | Status | Behavior |
| :--- | :--- | :--- |
| AI-generated event posters, flyers, infographics, one-pagers, tall roll-up banners (e.g., `2:5`) | ✅ Best | Full Trace-First vectorization, bleed/crop marks, and CMYK PDF/X-1a export |
| High-resolution exports missing `.ai` / `.psd` source files | ✅ Supported | Rebuilds editable layered SVG and press-ready PDF |
| Mixed layouts with local portraits or product photos | ✅ Hybrid | Keeps photo regions as untouched high-resolution embedded raster layers beneath pure-vector logos, text, and QR codes |
| Pure photorealistic photos, watercolor/oil/grainy illustrations, photorealistic 3D renders | ✅ Direct Raster | Skips vectorization and exports press-ready **CMYK PDF/X-1a** (with `3 mm` mirror-edge bleed, `100% K` crop marks, optional 300 DPI CMYK TIFF, and 300/150 DPI max size check) |
| Low-resolution or chat-compressed thumbnails | ❌ Blocked | Stops and prompts for `@file` or the local path to the high-resolution original |

*(Note: Ultra-thin micro-copy `stroke < 2.8 px` or blurred source text falls back to font outlining. If your layout uses rare commercial fonts, pass a custom font directory via `--font-dir` or fine-tune the delivered SVG in Illustrator.)*

---

## Pipeline Architecture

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

    subgraph S2["Stage 2: Trace-First Foreground & QR Extraction (trace_region.py)"]
        LOGO["Logos, Icons, Headlines & Crisp Text (stroke >= 2.8px)<br/>(Gradient Removal + 2x/4x Supersampling + VTracer + Fidelity Gate)"]:::stage2Style
        QR["QR Code Modules<br/>(90-Degree Sharp Polygons)"]:::stage2Style
    end

    subgraph S3["Stage 3: Layered SVG & Unified Finalization (finalize_svg.py)"]
        LAY["Layered Vector Reconstruction<br/>(300 DPI mm Dimensions + Gradients + Cards)"]:::stage3Style
        FIN["One-Pass Overlap Check, Outlining, Bleed & Visual Diff Gate<br/>(FontTools 0-Text + 3 mm Bleed + 2-Tier Diff & QR Check)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["Stage 4: CMYK PDF/X-1a & Preflight (export_cmyk_pdf.py)"]
        CMYK["Ghostscript PDF/X-1a + pikepdf Preflight / CMYK TIFF<br/>(Vector SVG or Direct Raster w/ 3 mm Mirror Bleed + TrimBox/BleedBox)"]:::stage4Style
    end

    subgraph Deliverables["Final Print Deliverables"]
        OUT_SVG["Editable Print SVG<br/>(<name>_print_bleed.svg)"]:::outputStyle
        OUT_PDF["Press-Ready CMYK PDF/X-1a<br/>(<name>_print_cmyk.pdf)"]:::outputStyle
    end

    IN --> INS
    INS --> LOGO
    INS --> QR
    INS -. "Photo / Painting / 3D" .-> CMYK
    LOGO --> LAY
    QR --> LAY
    FIN --> OUT_SVG
    FIN --> CMYK
    CMYK --> OUT_PDF
```

---

## Project Structure

```text
raster-to-print/
├── plugin.json                  # Antigravity plugin manifest
├── assets/
│   ├── logo.svg                 # Plugin vector icon
│   ├── overview.png             # Output overview preview
│   └── before-after.png         # Zoomed before/after detail comparison
├── rules/
│   └── AGENTS.md                # Packaged client execution invariants
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill specification
│       └── scripts/
│           ├── inspect_image.py         # Resolution check, QR decode & adaptive 2D tiling
│           ├── trace_region.py          # Trace-first gradient removal, stroke-width gate, VTracer & QR paths
│           ├── outline_svg_text.py      # Micro-text fallback engine (brand --font-dir, 4 weights, textLength)
│           ├── finalize_svg.py          # One-pass overlap check, outline, bleed, 2-tier visual diff & QR gate
│           └── export_cmyk_pdf.py       # CMYK PDF/X-1a (SVG & Direct Raster Prepress), CMYK TIFF & preflight
├── tests/
│   └── test_raster_to_print.py  # Offline unit tests for tiling, logo fidelity, CJK fonts, and CMYK PDF
├── LICENSE
└── README*.md
```

---

## License

This project is licensed under the [MIT License](LICENSE).
