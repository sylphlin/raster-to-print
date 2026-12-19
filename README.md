# Raster to Print (`raster-to-print`)

> Convert high-resolution raster posters, flyers, and infographics (`PNG` / `JPG`) into Adobe Illustrator-ready, 100% outlined vector SVGs and press-ready CMYK PDF/X-1a files.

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
| **Brand logos distort, punch out white highlights, or leave seams** | Border flood-fill and gradient background removal (preserving interior white highlights and pale cream edges) + `2×`/`4×` supersampling + `vtracer` stacked splines, verified with `resvg-py` fidelity metrics |
| **QR code corners round off, brand logos get lost, or codes fail to scan** | Traces plain and branded/logo QR codes as **sharp 90° polygons** (`--sharp`, preserving center logos and colors) and verifies exact source-vs-preview payload parity via `zxing-cpp` (OpenCV fallback) |
| **White trim edges from missing bleed, wrong dimensions, or missing die-cut** | Writes physical `mm` dimensions (with `--fit contain|cover`, viewing-distance DPI, and `> 5080 mm` auto-scaling), extends full bleed (`3 mm` default), adds corner crop marks, and generates optional smooth vector `--die-cut-mm` contours for stickers/standees |
| **RGB rejections, lossy PDF re-compression, or 4-color rich black text** | Exports lossless `FlateEncode` `DeviceCMYK` **PDF/X-1a** (Asia `JapanColor`, EU `FOGRA39`, NA `GRACoL`, plus Ghostscript `default_cmyk.icc` fallback), normalizes black text & QR codes to **100% K pure black**, and runs `pikepdf` preflight |
| **Subtle logo/CIS mutations, mascot eye/line drift, omitted text, or PDF render bugs** | Runs end-to-end `verify_print.py` across SVG and **final Ghostscript TrimBox CMYK PDF proof** (native-res CIS lockups, fine-grid worst-patch SSIM/Edge F1, P95 boundary shift, brand-palette retention, anti-omission clusters, and 200–300% `_audit_sheet.png`) |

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
> - **Windows**: Supported via **WSL2** (using the Linux instructions above).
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
| Pure photos, soft-shaded 2.5D illustrations, watercolor/oil/grainy art, 3D renders | ✅ Direct Raster | Skips vectorization; when source pixels are below target print DPI, upscales locally with zero-API Real-ESRGAN (`ncnn` / `onnxruntime`, Lanczos fallback) via `upscale_image.py`, then exports lossless **CMYK PDF/X-1a** (smart solid/mirror bleed, `--fit contain|cover`, optional `--die-cut-mm` contour, `> 5080 mm` auto-scale, optional CMYK TIFF) |
| Low-resolution or chat-compressed thumbnails | ❌ Blocked | Stops and prompts for `@file` or the local path to the high-resolution original |

*(Note: Ultra-thin micro-copy `stroke < 2.8 px` or blurred source text falls back to font outlining. If your layout uses rare commercial fonts, pass a custom font directory via `--font-dir` or fine-tune the delivered SVG in Illustrator.)*

---

## How `raster-to-print` Compares to Gemini Nano Banana 3 Native SVG

### Which One Should I Use?

- **Use Gemini Nano Banana 3**: For **0-to-1 creative exploration**, generating brand-new artwork, or producing lightweight vector graphics for screens and slide decks.
- **Use `raster-to-print`**: When you **already have finished raster artwork** and need faithful shape and layout preservation, an Illustrator-ready pure outlined vector SVG, or a press-ready CMYK PDF/X-1a.

### Key Differences

Converting an existing raster poster to SVG directly with Nano Banana 3 often runs into embedded downscaled raster patches (non-pure vector), logo distortion or text substitution, typeface drift, single-turn output token limits on dense layouts, un-outlined text, and missing commercial prepress specs:

| Dimension | Gemini Nano Banana 3 (Native SVG / 8K) | `raster-to-print` |
| :--- | :--- | :--- |
| **Best Stage** | **0-to-1 creative generation**: Designing new concepts from scratch or creating lightweight vectors for web and slides | **Productionizing existing artwork**: Converting finished raster graphics (AI outputs or lost source files) into print-grade vectors and press files |
| **Vector Purity (PNG to SVG)** | **Hybrid raster patches (pseudo-vector)**: When converting an existing PNG to SVG, complex icons, illustrations, or QR codes are heavily downscaled into base64 PNG `<image>` embeds masked via `<clipPath>` (often duplicated across elements, inflating file size), yielding a vector shell with downscaled raster cutouts | **100% pure vector paths**: Logos, icons, headlines, and sharp 90° QR codes in graphic layouts are converted entirely into real vector `<path>` elements with **0 embedded raster `<image>` tags** (only mixed layouts with real photographs intentionally preserve original-resolution photo layers), keeping files clean with no duplicated raster patches |
| **Logo & Type Fidelity** | **Logos distort or turn into live text**: Single-turn path regeneration can warp complex or custom logos, and brand wordmarks may be replaced with generic `<text>`.<br>**Typeface drift**: Rendering depends on font files; even with custom font support, you often lack the original designer's font files (or AI-generated lettering has no matching font), causing visible style mismatches | **Pixel-accurate logo tracing**: Trace-First strategy traces brand logos and wordmarks straight from source pixels with re-render fidelity checks to preserve exact geometry.<br>**Faithful lettering without original fonts**: Crisp text (`>= 2.8 px`) is traced directly to preserve exact letterforms and kerning; only ultra-thin micro-text falls back to font reconstruction |
| **Complex Posters & Large Formats** | **Bounded by single-turn output tokens**: Model output is capped per turn (currently 65k output tokens), so dense multi-element posters cannot be emitted entirely as pure vector and risk truncation, missing copy, or fallback to raster patches.<br>**Bounded large-format resolution**: Embedded downscaled raster patches pixelate when enlarged; pure raster output is also capped (currently 8K; at 3:4 `7,008 × 9,344 px`, that is roughly `59 × 79 cm` at 300 DPI, just shy of A1, and `119 × 158 cm` at 150 DPI, near 2A0, which still falls short for 3 to 6 m stage backdrops or outdoor signage) | **No single-turn token ceiling**: `trace_region.py --out` writes heavy vector fragments directly to disk, while the agent authors a compact skeleton SVG (`data-include`) that `finalize_svg.py` / `assemble_svg.py` stitches locally with zero LLM token bloat.<br>**No theoretical print size limit**: Pure vector paths have no physical dimension ceiling, scaling losslessly to A0, multi-meter stage backdrops, or oversized outdoor prints |
| **Commercial Prepress Specs** | **Un-outlined text cannot go straight to press**: Native SVG keeps live `<text>` and cloud font references (such as `@import` Google Fonts), causing missing-font reflow in offline Illustrator or print RIPs.<br>**No physical layout specs**: Digital RGB only, without physical `mm` dimensions, full bleed, or corner crop marks.<br>**No CMYK packaging or preflight**: No regional print ICC profiles, `100% K` black normalization, PDF/X-1a export, or automated preflight checks | **100% outlined text paths**: Every traced or reconstructed character is converted to vector paths (`0` remaining `<text>` elements), eliminating font reflow at the printer.<br>**Built-in physical & bleed specs**: Writes 300 DPI physical `mm` dimensions, full bleed (`3 mm` default), and corner crop marks on a dedicated layer.<br>**Full CMYK packaging & preflight**: Exports regional-standard (`JapanColor` / `FOGRA39` / `GRACoL`) CMYK PDF/X-1a with pure `100% K` text and QR normalization and automated `pikepdf` preflight |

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

    subgraph S1["Stage 1: Inspection, Multi-Strategy QR Decode & 2D Tiling (inspect_image.py)"]
        INS["Resolution Check, zxing-cpp/OpenCV QR Decode + JSON Manifest & Adaptive 2D Tiles<br/>(Whitespace-Aligned 1536 px Tiles + Multi-Scale QR Detection)"]:::stage1Style
    end

    subgraph S2["Stage 2: Trace-First Foreground & Branded QR Extraction (trace_region.py)"]
        LOGO["Logos, Icons, Headlines & Crisp Text (stroke >= 2.8px)<br/>(Gradient Removal + 2x/4x Supersampling + VTracer --out + Fidelity Gate)"]:::stage2Style
        QR["Plain & Branded/Logo QR Codes<br/>(--sharp 90-Degree Polygons + Preserved Center Logos -> .svgfrag)"]:::stage2Style
    end

    subgraph S3["Stage 3: Compact Skeleton SVG & Unified Finalization (assemble_svg.py / finalize_svg.py)"]
        LAY["Compact Editable Skeleton SVG<br/>(300 DPI mm Dimensions + Gradients + data-include Fragments)"]:::stage3Style
        FIN["One-Pass Auto-Assemble, Overlap Check, Outlining, Bleed, Diff & QR Parity Gate<br/>(FontTools 0-Text + 3 mm Bleed + 2-Tier Diff + Exact QR Parity Check)"]:::stage3Style
        LAY --> FIN
    end

    subgraph S4["Stage 4: Local SR Upscale, CMYK PDF/X-1a & Press-Proof Audit (upscale_image.py / export_cmyk_pdf.py / verify_print.py)"]
        CMYK["Local Real-ESRGAN ONNX/ncnn Upscale (if Low-Res) + Lossless PDF/X-1a + Final TrimBox Press-Proof Audit<br/>(Smart Bleed, Die-Cut, >5080 mm Auto-Scale + CIS/Mascot Edge/Shift/Omission Audit Sheet)"]:::stage4Style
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
├── skills/
│   └── raster-to-print/
│       ├── SKILL.md             # Agent Skill specification
│       └── scripts/
│           ├── inspect_image.py         # Resolution/surface triage, viewing-distance DPI, QR decode/parity & 2D tiling
│           ├── trace_region.py          # Flood-fill/gradient removal, VTracer, structure-aware QR vectorizer (--mode qr-reconstruct)
│           ├── assemble_svg.py          # Zero-token local SVG fragment assembler + automatic local <image> Data URI inliner
│           ├── outline_svg_text.py      # Multi-script cmap fallback outliner (--cjk-variant, --font-dir, .notdef gate, -o)
│           ├── finalize_svg.py          # Auto-assemble, outline, --preset A0..A5 aspect fit, bleed, audit sheet & QR parity
│           ├── upscale_image.py         # Local zero-API super-resolution (ncnn/ONNX Real-ESRGAN, tiled, QR guardrail)
│           ├── verify_print.py          # End-to-end CIS/mascot/PDF TrimBox verifier (cross-aspect align, --ignore-region)
│           └── export_cmyk_pdf.py       # Lossless CMYK PDF/X-1a (--preset, --fit auto, vector preflight, ICC warn, die-cut)
├── tests/
│   └── test_raster_to_print.py  # Offline unit tests for tiling, flood-fill, assembly, QR, SR, die-cut, verify & PDF
└── README*.md
```
