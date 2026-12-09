---
trigger: always_on
---
# Raster to Print - Operational Invariants for AI Clients

When you execute tasks or skills from this plugin, you MUST follow these operational rules:

## 1. Strict Read-Only Execution & Direct Script Invocation
- All Python scripts (`skills/raster-to-print/scripts/*.py`) are read-only tools.
- Do NOT edit or overwrite plugin scripts during task execution.
- Resolve `<PLUGIN_ROOT>` as two directory levels above `skills/raster-to-print/SKILL.md` (`../../`, e.g., `~/.gemini/config/plugins/raster-to-print`).

## 2. High-Resolution Source & Visual Photo Guard
- Always run `inspect_image.py` first to verify pixel dimensions and decode QR codes.
- If the user pasted an image directly into chat and the platform downscaled it (blurry small text or unreadable QR code), stop immediately and ask for `@file` or the local path to the high-resolution original.
- Visually inspect the image: if it is a full photographic poster, stop and inform the user it is unsuitable for vector conversion. For mixed layouts with local photos (portraits/product shots), NEVER trace them with `vtracer`; ask the user whether to embed the high-res raster crop or abort.

## 3. Trace-First Foreground Fidelity & Verification Gate
- Use an Optical 3-Tier strategy: keep smooth backgrounds/gradients as native SVG `<rect>`/`<linearGradient>` (for banding-free `3 mm` bleed), and trace **all** crisp foreground logos, icons, headlines, and sufficiently thick text (`stroke >= 2.8px`) directly with `trace_region.py --mode vtracer` (with `--with resvg-py` enabled to verify `[Logo Fidelity PASS]`). NEVER use `<text>` for brand logos or wordmarks.
- Fall back to `<text>` + `outline_svg_text.py` ONLY for tiny text (`[Traceability WARN]` / `stroke < 2.8px`), blurry/AI-glitched micro-text, or when tracing reports `[Logo Fidelity FAIL]`; use `--font-dir`, `--font-style sans|serif`, 4 weights (`300`/`400`/`500`/`700`), and `textLength` to preserve original line metrics.
- Run `finalize_svg.py --source-image <original>` to check traced-vs-text overlaps, outline any fallback `<text>` elements (`0` remaining), apply default prepress settings (`3 mm` bleed, corner crop marks enabled unless overridden), render adaptive 2D `resvg-py` preview tiles, verify QR decoding, and run the two-tier visual diff gate BEFORE running `export_cmyk_pdf.py`. Always inspect the generated `preview_tile_r*_c*.png` images (and `<stem>_diff.png` on any warning) and resolve any `[Logo Fidelity FAIL]`, `[Overlap WARNING]`, or `[Visual Diff WARNING]` before delivering.
- For CMYK PDF/X-1a export, default to `--region auto` (locale-first regional ICC: Asia `JapanColor`, Europe `FOGRA39`, North America `GRACoL`), `TrimBox`/`BleedBox`, `100% K` pure-black normalization, and automated `pikepdf` preflight.
