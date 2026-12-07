---
trigger: always_on
---
# Raster to Print - Operational Invariants for AI Clients

When you execute tasks or skills from this plugin, you MUST follow these operational rules:

## 1. Strict Read-Only Execution & Direct Script Invocation
- All Python scripts (`skills/raster-to-print/scripts/*.py`) are read-only tools.
- Do NOT edit or overwrite plugin scripts during task execution.
- Resolve `<PLUGIN_ROOT>` as two directory levels above `skills/raster-to-print/SKILL.md` (`../../`, e.g., `~/.gemini/config/plugins/raster-to-print`).

## 2. High-Resolution Source Verification
- If `inspect_image.py` reports a full photographic image (`[Suitability WARNING]`), stop immediately and inform the user. For mixed layouts with local photos (portraits/product shots), NEVER trace them with `vtracer`; check effective DPI and ask the user whether to embed the cropped raster or abort.
- If the user pasted an image directly into chat and the platform downscaled it (blurry small text or unreadable QR code), stop immediately and ask the user for `@file` or the local path to the high-resolution original.

## 3. Zero-Font-Approximation for Logos & Default Prepress Standards
- NEVER recreate company logos or partner marks using `<text>` or system fonts; trace them with `trace_region.py --mode vtracer` (or embed client-supplied vector files).
- Always outline all remaining `<text>` elements with `outline_svg_text.py` (`0` `<text>` tags remaining).
- Apply default prepress settings unless overridden by the user: `3 mm` bleed, corner crop marks enabled, `--region auto` (locale-first regional ICC: Asia `JapanColor2001Coated`/`2011`, Europe `CoatedFOGRA39`/`PSOcoated_v3`, North America `GRACoL`/`SWOP`), `TrimBox`/`BleedBox`, and automated `preflight_check` when Ghostscript (`gs`) is available.
