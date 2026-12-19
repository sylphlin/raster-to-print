"""Offline unit tests for raster-to-print scripts."""

import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import cv2
import numpy as np
import pikepdf
import resvg_py
from PIL import Image, ImageDraw, ImageFilter

SCRIPTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "skills", "raster-to-print", "scripts"))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import assemble_svg  # noqa: E402
import export_cmyk_pdf  # noqa: E402
import finalize_svg  # noqa: E402
import inspect_image  # noqa: E402
import outline_svg_text  # noqa: E402
import trace_region  # noqa: E402
import upscale_image  # noqa: E402
import verify_print  # noqa: E402


class TestAdaptiveTiling(unittest.TestCase):
    """Verify tile grid math and gutter energy validation prevent text splitting."""

    def test_tall_poster_and_bleed_width_stay_single_column(self) -> None:
        # 5417x13543 poster and its bleed-expanded 5665x13791 canvas both keep cols=1
        self.assertEqual(inspect_image.compute_tile_grid(5417, 13543), (1, 3))
        self.assertEqual(inspect_image.compute_tile_grid(5665, 13791), (1, 3))

    def test_small_wide_badge_stays_single_tile(self) -> None:
        # A 1295x292 badge fits inside the single-tile budget and must never be sliced into 3x1
        self.assertEqual(inspect_image.compute_tile_grid(1295, 292), (1, 1))
        self.assertEqual(inspect_image.compute_tile_grid(1800, 200), (1, 1))

    def test_wide_banner_keeps_single_row(self) -> None:
        cols, rows = inspect_image.compute_tile_grid(12000, 3000)
        self.assertEqual(rows, 1)
        self.assertGreaterEqual(cols, 3)

    def test_large_square_splits_in_2d(self) -> None:
        self.assertEqual(inspect_image.compute_tile_grid(8000, 8000), (2, 2))

    def test_gutter_validation_refuses_vertical_split_through_centered_text(self) -> None:
        # Build a tall image with full-width centered black text bars and horizontal whitespace gutters
        img = Image.new("RGB", (600, 1500), "white")
        draw = ImageDraw.Draw(img)
        for band_y in (120, 620, 1120):
            for offset in range(0, 260, 24):
                # Dense alternating vertical strokes across the center to simulate text glyphs
                for x in range(100, 500, 10):
                    draw.rectangle((x, band_y + offset, x + 5, band_y + offset + 12), fill="black")

        _x_cuts, x_energy = inspect_image.find_whitespace_cuts(img, n_parts=2, axis=1)
        _y_cuts, y_energy = inspect_image.find_whitespace_cuts(img, n_parts=3, axis=0)
        self.assertGreater(x_energy, inspect_image.GUTTER_ENERGY_THRESHOLD)
        self.assertLessEqual(y_energy, inspect_image.GUTTER_ENERGY_THRESHOLD)

        with tempfile.TemporaryDirectory() as tmp:
            tiles = inspect_image.slice_image_tiles(img, out_dir=tmp, prefix="poster", grid_override=(2, 3))
            self.assertTrue(tiles)
            # Refusal keeps cols=1, so no _c2.png tile exists
            for path in tiles:
                self.assertNotIn("_c2.png", os.path.basename(path))

    def test_add_bleed_and_marks_returns_pre_bleed_trim_viewbox(self) -> None:
        sample_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="458.64mm" height="1146.64mm" '
            'viewBox="0 0 5417 13543"><rect x="0" y="0" width="5417" height="13543" fill="#ffffff"/></svg>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            in_svg = os.path.join(tmp, "in.svg")
            out_svg = os.path.join(tmp, "out.svg")
            with open(in_svg, "w", encoding="utf-8") as f:
                f.write(sample_svg)
            vx, vy, trim_vw, trim_vh = finalize_svg.add_bleed_and_marks(in_svg, out_svg, 3.0, True, 300.0)
            self.assertAlmostEqual(vx, 0.0)
            self.assertAlmostEqual(vy, 0.0)
            self.assertAlmostEqual(trim_vw, 5417.0)
            self.assertAlmostEqual(trim_vh, 13543.0)


class TestLogoFidelityAndSupersampling(unittest.TestCase):
    """Verify adaptive 50% contrast thresholding, auto-supersampling, and visual diff gates."""

    def _render_svg_to_image(self, svg: str, w: int, h: int) -> Image.Image:
        png_bytes = resvg_py.svg_to_bytes(svg_string=svg, width=w, height=h)
        return Image.open(io.BytesIO(bytes(png_bytes))).convert("RGBA")

    def test_thin_antialiased_gray_wordmark_preserves_stroke_width(self) -> None:
        # Render a crisp anti-aliased #5f6368 thin-stroke geometric wordmark (55px tall, 5px strokes) on white
        w, h = 360, 100
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff"/>'
            '<g fill="none" stroke="#5f6368" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">'
            '<circle cx="60" cy="50" r="24"/>'
            '<path d="M110,74 L110,26 L138,74 L138,26"/>'
            '<path d="M168,26 L168,74 M168,50 L196,50 M168,26 L198,26 M168,74 L198,74"/>'
            '<circle cx="242" cy="50" r="24"/>'
            '<path d="M292,26 L292,74 L322,74"/>'
            "</g></svg>"
        )
        crop = self._render_svg_to_image(svg, w, h)

        # Ensure opaque-white RGBA PNG does not invert the background into foreground
        fg_mask, _bg_rgb, _thr, is_trans, is_grad = trace_region.extract_bg_and_mask(crop)
        self.assertFalse(is_trans)
        self.assertFalse(is_grad)
        self.assertLess(float(fg_mask.mean()), 0.25)

        stderr_buf = io.StringIO()
        with contextlib.redirect_stderr(stderr_buf):
            traced_g = trace_region.trace_vtracer(crop, offset_x=20, offset_y=10, max_colors=4)

        self.assertTrue(traced_g.startswith('<g transform="translate(20,10) scale(0.2500)">'))
        self.assertIn("[Logo Fidelity PASS]", stderr_buf.getvalue())

        _mask, bg_rgb, thr, is_trans, is_grad = trace_region.extract_bg_and_mask(crop)
        metrics = trace_region.verify_trace_fidelity(crop, traced_g, 20, 10, bg_rgb, thr, is_trans, is_grad)
        self.assertIsNotNone(metrics)
        assert metrics is not None
        self.assertGreaterEqual(float(metrics["iou"]), 0.90)
        self.assertGreaterEqual(float(metrics["area_ratio"]), 0.92)
        self.assertLessEqual(float(metrics["area_ratio"]), 1.08)

    def test_gradient_background_text_extraction_and_thin_stroke_warning(self) -> None:
        # 1. White geometric shapes/text over a strong diagonal blue gradient
        w, h = 360, 120
        grad_svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            '<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0%" stop-color="#0b1f4b"/><stop offset="100%" stop-color="#3b82f6"/>'
            "</linearGradient></defs>"
            f'<rect x="0" y="0" width="{w}" height="{h}" fill="url(#bg)"/>'
            '<g fill="none" stroke="#ffffff" stroke-width="8" stroke-linecap="round">'
            '<circle cx="70" cy="60" r="28"/>'
            '<path d="M130,88 L130,32 L170,88 L170,32"/>'
            '<path d="M210,32 L210,88 M210,60 L250,60 M210,32 L255,32 M210,88 L255,88"/>'
            '<circle cx="305" cy="60" r="28"/>'
            "</g></svg>"
        )
        grad_crop = self._render_svg_to_image(grad_svg, w, h)
        _fg, bg_rgb, thr, is_trans, is_grad = trace_region.extract_bg_and_mask(grad_crop)
        self.assertFalse(is_trans)
        self.assertTrue(is_grad)

        stderr_buf = io.StringIO()
        with contextlib.redirect_stderr(stderr_buf):
            traced_g = trace_region.trace_vtracer(grad_crop, offset_x=0, offset_y=0, max_colors=4)
        self.assertIn("[Logo Fidelity PASS]", stderr_buf.getvalue())
        self.assertIn("bg=grad", stderr_buf.getvalue())
        self.assertNotIn("[Traceability WARN]", stderr_buf.getvalue())

        metrics = trace_region.verify_trace_fidelity(grad_crop, traced_g, 0, 0, bg_rgb, thr, is_trans, is_grad)
        self.assertIsNotNone(metrics)
        assert metrics is not None
        self.assertGreaterEqual(float(metrics["iou"]), 0.90)

        # 2. Ultra-thin 1.5px strokes trigger [Traceability WARN] (< 2.8px)
        thin_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="220" height="60" viewBox="0 0 220 60">'
            '<rect x="0" y="0" width="220" height="60" fill="#ffffff"/>'
            '<g fill="none" stroke="#222222" stroke-width="1.5">'
            '<circle cx="40" cy="30" r="14"/><path d="M75,44 L75,16 L95,44 L95,16"/>'
            '<path d="M115,16 L115,44 M115,30 L135,30 M115,16 L138,16 M115,44 L138,44"/>'
            "</g></svg>"
        )
        thin_crop = self._render_svg_to_image(thin_svg, 220, 60)
        thin_err = io.StringIO()
        with contextlib.redirect_stderr(thin_err):
            trace_region.trace_vtracer(thin_crop, offset_x=0, offset_y=0, max_colors=4)
        self.assertIn("[Traceability WARN]", thin_err.getvalue())

    def test_transparent_rgba_logo_and_pastel_preservation(self) -> None:
        # Transparent background logo uses alpha mask cleanly
        w, h = 200, 120
        trans_svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            '<circle cx="70" cy="60" r="32" fill="#4285f4"/>'
            '<rect x="115" y="28" width="54" height="64" rx="10" fill="#34a853"/>'
            "</svg>"
        )
        trans_crop = self._render_svg_to_image(trans_svg, w, h)
        fg_mask, _bg, _thr, is_trans, _is_grad = trace_region.extract_bg_and_mask(trans_crop)
        self.assertTrue(is_trans)
        self.assertGreater(float(fg_mask.mean()), 0.10)

        # Opaque white logo with both dark navy and light pastel cyan preserves both shapes
        pastel_svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff"/>'
            '<rect x="20" y="25" width="60" height="70" fill="#1a237e"/>'
            '<rect x="110" y="25" width="60" height="70" fill="#aecbfa"/>'
            "</svg>"
        )
        pastel_crop = self._render_svg_to_image(pastel_svg, w, h)
        p_mask, _p_bg, _p_thr, p_trans, _p_grad = trace_region.extract_bg_and_mask(pastel_crop)
        self.assertFalse(p_trans)
        # Center pixel of the light pastel cyan box (x=140, y=60) must remain foreground
        self.assertTrue(bool(p_mask[60, 140]))

    def test_corrupted_svg_triggers_fidelity_fail_and_visual_diff_warning(self) -> None:
        w, h = 240, 120
        orig_svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff"/>'
            '<rect x="30" y="45" width="180" height="30" fill="#333333"/>'
            "</svg>"
        )
        orig_img = self._render_svg_to_image(orig_svg, w, h)
        _mask, bg_rgb, thr, is_trans, is_grad = trace_region.extract_bg_and_mask(orig_img)

        # Deliberately corrupted trace: huge gray box covering almost the whole canvas
        bad_g = '<g transform="translate(0,0)"><path d="M5,5 L235,5 L235,115 L5,115 Z" fill="#555555"/></g>'
        metrics = trace_region.verify_trace_fidelity(orig_img, bad_g, 0, 0, bg_rgb, thr, is_trans, is_grad)
        self.assertIsNotNone(metrics)
        assert metrics is not None
        self.assertFalse(bool(metrics["passed"]))
        self.assertGreater(float(metrics["area_ratio"]), 2.0)

        # Also verify finalize_svg.verify_visual_diff catches the regression and writes diff PNG
        with tempfile.TemporaryDirectory() as tmp:
            src_path = os.path.join(tmp, "src.png")
            diff_path = os.path.join(tmp, "out_diff.png")
            orig_img.convert("RGB").save(src_path)

            bad_preview = self._render_svg_to_image(
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
                f'<rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff"/>{bad_g}</svg>',
                w,
                h,
            )
            traced_boxes = finalize_svg.extract_traced_group_boxes(bad_g)
            res = finalize_svg.verify_visual_diff(
                source_image_path=src_path,
                preview_img=bad_preview,
                bleed_vb=(0.0, 0.0, float(w), float(h)),
                trim_vb=(0.0, 0.0, float(w), float(h)),
                traced_boxes=traced_boxes,
                diff_out=diff_path,
            )
            self.assertFalse(bool(res["passed"]))
            self.assertTrue(os.path.exists(diff_path))

    def test_scale_aware_traced_text_overlap_and_pure_stdout_contract(self) -> None:
        # Supersampled <g transform="translate(100,100) scale(0.2500)"> with path 0..400 maps to 100..200
        svg_with_overlap = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 500 500">'
            '<g transform="translate(100,100) scale(0.2500)"><path d="M0,0 L400,0 L400,400 L0,400 Z" fill="#000"/></g>'
            '<text x="150" y="160" font-size="40">Hello</text>'
            "</svg>"
        )
        warnings = finalize_svg.check_traced_text_overlaps(svg_with_overlap)
        self.assertEqual(len(warnings), 1)
        self.assertIn("scale(0.2500)", warnings[0])

        # Verify trace_region CLI prints pure <g> XML to stdout and diagnostics to stderr
        with tempfile.TemporaryDirectory() as tmp:
            img_path = os.path.join(tmp, "badge.png")
            img = Image.new("RGB", (160, 80), "white")
            draw = ImageDraw.Draw(img)
            draw.rectangle((20, 20, 140, 60), fill="#1a73e8")
            img.save(img_path)

            stdout_buf = io.StringIO()
            stderr_buf = io.StringIO()
            argv = [
                "trace_region.py",
                "--image",
                img_path,
                "--x",
                "0",
                "--y",
                "0",
                "--w",
                "160",
                "--h",
                "80",
                "--mode",
                "vtracer",
            ]
            with (
                mock.patch.object(sys, "argv", argv),
                contextlib.redirect_stdout(stdout_buf),
                contextlib.redirect_stderr(stderr_buf),
            ):
                trace_region.main()
            out_xml = stdout_buf.getvalue().strip()
            self.assertTrue(out_xml.startswith("<g "))
            self.assertTrue(out_xml.endswith("</g>"))
            self.assertNotIn("[Logo Fidelity", out_xml)
            self.assertIn("[Logo Fidelity", stderr_buf.getvalue())


class TestMultiScriptCJKFontResolution(unittest.TestCase):
    """Verify multi-script CJK detection, symbol font rejection, and Regular/Bold distinction."""

    def test_rejects_symbol_and_emoji_fonts(self) -> None:
        self.assertTrue(outline_svg_text.is_non_text_font("/usr/share/fonts/Symbola_hint.ttf"))
        self.assertTrue(outline_svg_text.is_non_text_font("/usr/share/fonts/NotoColorEmoji.ttf"))
        self.assertFalse(outline_svg_text.is_non_text_font("/usr/share/fonts/NotoSansCJKsc-Regular.otf"))

    def test_detect_cjk_scripts(self) -> None:
        sc_cps = outline_svg_text.extract_non_ascii_chars("<svg><text>数据驱动增长与开发</text></svg>")
        tc_cps = outline_svg_text.extract_non_ascii_chars("<svg><text>臺灣數據驅動成長與開發</text></svg>")
        ja_cps = outline_svg_text.extract_non_ascii_chars("<svg><text>日本の印刷デザイン案内</text></svg>")
        ko_cps = outline_svg_text.extract_non_ascii_chars("<svg><text>인쇄용 포스터 벡터 변환</text></svg>")

        self.assertEqual(outline_svg_text.detect_cjk_script(sc_cps), "sc")
        self.assertEqual(outline_svg_text.detect_cjk_script(tc_cps), "tc")
        self.assertEqual(outline_svg_text.detect_cjk_script(ja_cps), "ja")
        self.assertEqual(outline_svg_text.detect_cjk_script(ko_cps), "ko")

    def test_distinguishes_noto_regular_and_bold_and_skips_symbola(self) -> None:
        candidates = [
            "/usr/share/fonts/Symbola_hint.ttf",
            "/cache/NotoSansCJKsc-Bold.otf",
            "/cache/NotoSansCJKsc-Regular.otf",
            "/usr/share/fonts/Roboto-Bold.ttf",
            "/usr/share/fonts/Roboto-Regular.ttf",
        ]
        svg = "<svg><text>构筑核心护城河</text></svg>"

        def fake_coverage(path: str, _codepoints: set[int]) -> float:
            if outline_svg_text.is_non_text_font(path):
                return 0.0
            return 1.0 if "NotoSansCJKsc" in path else 0.0

        with mock.patch.object(outline_svg_text, "font_coverage_ratio", side_effect=fake_coverage):
            cjk_reg, cjk_bold, latin_reg, latin_bold = outline_svg_text.resolve_fonts_for_svg(
                svg, candidates=candidates
            )
        self.assertEqual(cjk_reg, "/cache/NotoSansCJKsc-Regular.otf")
        self.assertEqual(cjk_bold, "/cache/NotoSansCJKsc-Bold.otf")
        self.assertEqual(latin_reg, "/usr/share/fonts/Roboto-Regular.ttf")
        self.assertEqual(latin_bold, "/usr/share/fonts/Roboto-Bold.ttf")

    def test_pure_latin_svg_does_not_require_cjk_font(self) -> None:
        candidates = ["/usr/share/fonts/Roboto-Regular.ttf", "/usr/share/fonts/Roboto-Bold.ttf"]
        svg = "<svg><text>Hello Print World 2026</text></svg>"
        with mock.patch.object(outline_svg_text, "font_coverage_ratio", return_value=0.0):
            cjk_reg, cjk_bold, latin_reg, latin_bold = outline_svg_text.resolve_fonts_for_svg(
                svg, candidates=candidates
            )
        self.assertEqual(cjk_reg, "/usr/share/fonts/Roboto-Regular.ttf")
        self.assertEqual(cjk_bold, "/usr/share/fonts/Roboto-Bold.ttf")
        self.assertEqual(latin_reg, "/usr/share/fonts/Roboto-Regular.ttf")
        self.assertEqual(latin_bold, "/usr/share/fonts/Roboto-Bold.ttf")

    def test_brand_font_dir_and_serif_style_and_weights(self) -> None:
        self.assertEqual(outline_svg_text.parse_weight("light"), 300)
        self.assertEqual(outline_svg_text.parse_weight("medium"), 500)
        self.assertEqual(outline_svg_text.parse_weight("bold"), 700)
        self.assertIn("NotoSerifCJKtc-Regular", outline_svg_text.get_cjk_patterns("tc", bold=False, style="serif"))

        with tempfile.TemporaryDirectory() as tmp:
            brand_reg = os.path.join(tmp, "AcmeBrand-Regular.otf")
            brand_bold = os.path.join(tmp, "AcmeBrand-Bold.otf")
            for p in (brand_reg, brand_bold):
                with open(p, "wb") as f:
                    f.write(b"FAKEFONT")

            sys_candidates = ["/usr/share/fonts/Roboto-Regular.ttf", "/usr/share/fonts/Roboto-Bold.ttf"]
            svg = "<svg><text>Acme Print Test</text></svg>"
            with mock.patch.object(outline_svg_text, "font_coverage_ratio", return_value=0.0):
                _cr, _cb, latin_reg, latin_bold = outline_svg_text.resolve_fonts_for_svg(
                    svg, candidates=sys_candidates, font_dir=tmp
                )
            self.assertEqual(latin_reg, brand_reg)
            self.assertEqual(latin_bold, brand_bold)

    def test_text_length_calibrates_outlined_line_width(self) -> None:
        # Use any real system font available locally to verify textLength widens the outlined path cleanly
        candidates = outline_svg_text.collect_font_files()
        latin = outline_svg_text.find_system_font(candidates, outline_svg_text.PREFERRED_LATIN_PATTERNS)
        if not latin:
            self.skipTest("No local Latin font available")

        svg_natural = '<svg viewBox="0 0 800 120"><text x="40" y="80" font-size="40">PRINT TEST</text></svg>'
        svg_stretched = (
            '<svg viewBox="0 0 800 120"><text x="40" y="80" font-size="40" textLength="320">PRINT TEST</text></svg>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            p1_in, p1_out = os.path.join(tmp, "n.svg"), os.path.join(tmp, "n_out.svg")
            p2_in, p2_out = os.path.join(tmp, "s.svg"), os.path.join(tmp, "s_out.svg")
            with open(p1_in, "w", encoding="utf-8") as f:
                f.write(svg_natural)
            with open(p2_in, "w", encoding="utf-8") as f:
                f.write(svg_stretched)
            with contextlib.redirect_stdout(io.StringIO()):
                outline_svg_text.outline_svg(p1_in, p1_out, latin, latin, latin, latin)
                outline_svg_text.outline_svg(p2_in, p2_out, latin, latin, latin, latin)
            with open(p1_out, encoding="utf-8") as f:
                d1 = f.read()
            with open(p2_out, encoding="utf-8") as f:
                d2 = f.read()

        m1 = finalize_svg._svg_path_bbox(d1.split('d="')[1].split('"')[0])
        m2 = finalize_svg._svg_path_bbox(d2.split('d="')[1].split('"')[0])
        self.assertIsNotNone(m1)
        self.assertIsNotNone(m2)
        assert m1 is not None and m2 is not None
        w1 = m1[2] - m1[0]
        w2 = m2[2] - m2[0]
        self.assertGreater(w2, w1 + 30.0)


class TestCMYKPdfLinuxFixes(unittest.TestCase):
    """Verify Debian colord ICC discovery, Ghostscript SAFER flag, and OutputIntents embedding."""

    def test_finds_debian_colord_icc_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            colord_dir = os.path.join(tmp, "colord")
            os.makedirs(colord_dir)
            eu_icc = os.path.join(colord_dir, "FOGRA39L_coated.icc")
            na_icc = os.path.join(colord_dir, "GRACoL_TR006_coated.icc")
            for p in (eu_icc, na_icc):
                with open(p, "wb") as f:
                    f.write(b"FAKEICC")

            self.assertEqual(export_cmyk_pdf.find_icc_profile(None, "eu", search_dirs=[tmp]), eu_icc)
            self.assertEqual(export_cmyk_pdf.find_icc_profile(None, "na", search_dirs=[tmp]), na_icc)

    def test_gs_command_includes_permit_file_read_for_icc_dir(self) -> None:
        cmd = export_cmyk_pdf.build_gs_command(
            "/usr/bin/gs",
            "/usr/share/color/icc/colord/FOGRA39L_coated.icc",
            "/tmp/in.pdf",
            "/tmp/out.pdf",
        )
        self.assertIn("-dSAFER", cmd)
        self.assertIn("--permit-file-read=/usr/share/color/icc/colord/", cmd)

    def test_finalize_embeds_output_intent_and_passes_preflight(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = os.path.join(tmp, "sample.pdf")
            icc_path = os.path.join(tmp, "FOGRA39L_coated.icc")
            with open(icc_path, "wb") as f:
                f.write(b"\x00" * 128)

            # Create a minimal CMYK PDF 1.3 with rich black that lacks /OutputIntents
            pdf = pikepdf.Pdf.new()
            page = pdf.add_blank_page(page_size=(300, 400))
            page.Contents = pdf.make_stream(b"0.75 0.68 0.67 0.90 k 10 10 100 100 re f\n")
            pdf.save(pdf_path, min_version="1.3", object_stream_mode=pikepdf.ObjectStreamMode.disable)

            export_cmyk_pdf.finalize_cmyk_pdf(
                pdf_path, w_mm=105.83, h_mm=141.11, bleed_mm=3.0, crop_marks=True, icc_path=icc_path
            )
            # Preflight must pass with embedded /OutputIntents, PDF 1.3, TrimBox/BleedBox, 0 fonts, 0 RGB
            export_cmyk_pdf.preflight_check(pdf_path)

            with pikepdf.open(pdf_path) as verified:
                self.assertIn("/OutputIntents", verified.Root)
                intent = verified.Root["/OutputIntents"][0]
                self.assertEqual(str(intent["/S"]), "/GTS_PDFX")
                self.assertEqual(int(intent["/DestOutputProfile"]["/N"]), 4)
                stream_bytes = verified.pages[0].Contents.read_bytes()
                self.assertIn(b"0 0 0 1 k", stream_bytes)

    def test_raster_prepress_dpi_mirror_bleed_pdf_and_cmyk_tiff(self) -> None:
        # 1. Effective DPI tiers (optimal / large-format / low-dpi)
        m_opt = export_cmyk_pdf.compute_raster_print_metrics(3000, 4000, dpi=300.0)
        self.assertEqual(m_opt["quality_tier"], "optimal")
        self.assertAlmostEqual(float(m_opt["trim_w_mm"]), 254.0, places=1)

        m_large = export_cmyk_pdf.compute_raster_print_metrics(2000, 3000, target_width_mm=297.0)
        self.assertEqual(m_large["quality_tier"], "large-format")
        self.assertGreaterEqual(float(m_large["effective_dpi"]), 150.0)

        m_low = export_cmyk_pdf.compute_raster_print_metrics(1000, 1500, target_width_mm=400.0)
        self.assertEqual(m_low["quality_tier"], "low-dpi")
        self.assertLess(float(m_low["effective_dpi"]), 150.0)

        # 2. Mirror bleed keeps original interior 100% untouched and reflects edges cleanly
        src = Image.new("RGB", (60, 40), (20, 40, 80))
        draw = ImageDraw.Draw(src)
        draw.rectangle((0, 0, 5, 39), fill=(220, 30, 30))
        bled = export_cmyk_pdf.apply_mirror_bleed(src, bleed_px=10)
        self.assertEqual(bled.size, (80, 60))
        # Original interior sits untouched at (10..70, 10..50)
        self.assertEqual(bled.getpixel((10, 20)), (220, 30, 30))
        # Mirrored left bleed reflects the red border rather than inserting white
        self.assertEqual(bled.getpixel((8, 20)), (220, 30, 30))

        # 3. Direct raster_to_rgb_pdf builds PDF 1.3 with vector crop marks and fails RGB preflight until CMYK
        with tempfile.TemporaryDirectory() as tmp:
            rgb_pdf = os.path.join(tmp, "raster_rgb.pdf")
            w_mm, h_mm = export_cmyk_pdf.raster_to_rgb_pdf(
                bled, rgb_pdf, trim_w_mm=100.0, trim_h_mm=80.0, bleed_mm=3.0, crop_marks=True
            )
            self.assertAlmostEqual(w_mm, 121.0, places=1)
            self.assertAlmostEqual(h_mm, 101.0, places=1)
            with pikepdf.open(rgb_pdf) as doc:
                self.assertEqual(str(doc.pdf_version), "1.3")
                raw = doc.pages[0].Contents.read_bytes()
                self.assertIn(b"0 0 0 1 K 0.35 w", raw)
                self.assertIn(b"/Im0 Do", raw)
            # Preflight must reject an unconverted RGB XObject image
            with self.assertRaises(SystemExit) as ctx:
                export_cmyk_pdf.preflight_check(rgb_pdf)
            self.assertIn("RGB image XObject", str(ctx.exception))

            # 4. Real CMYK TIFF export when a local CMYK ICC profile exists on macOS/Linux
            local_cmyk_icc = export_cmyk_pdf.find_icc_profile(None, "asia")
            if not local_cmyk_icc and os.path.exists("/System/Library/ColorSync/Profiles/Generic CMYK Profile.icc"):
                local_cmyk_icc = "/System/Library/ColorSync/Profiles/Generic CMYK Profile.icc"
            if local_cmyk_icc:
                out_tif = os.path.join(tmp, "out_cmyk.tif")
                export_cmyk_pdf.export_cmyk_tiff(bled, local_cmyk_icc, out_tif, eff_dpi=300.0)
                with Image.open(out_tif) as verified_tif:
                    self.assertEqual(verified_tif.mode, "CMYK")
                    self.assertTrue(verified_tif.info.get("icc_profile"))


class TestTokenEfficientAssembly(unittest.TestCase):
    """Verify trace_region --out/--id/--sharp, assemble_svg.py, outline -o, and finalize_svg auto-assembly."""

    def test_trace_region_out_id_and_sharp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = os.path.join(tmp, "icon.png")
            frag_path = os.path.join(tmp, "traces", "hero.svgfrag")
            img = Image.new("RGB", (180, 120), "white")
            draw = ImageDraw.Draw(img)
            draw.rectangle((20, 20, 80, 100), fill="#1a73e8")
            draw.rectangle((100, 20, 160, 100), fill="#ea4335")
            img.save(img_path)

            stdout_buf = io.StringIO()
            stderr_buf = io.StringIO()
            argv = [
                "trace_region.py",
                "--image",
                img_path,
                "--x",
                "0",
                "--y",
                "0",
                "--w",
                "180",
                "--h",
                "120",
                "--mode",
                "vtracer",
                "--colors",
                "4",
                "--sharp",
                "--id",
                "layer-hero-badge",
                "--out",
                frag_path,
            ]
            with (
                mock.patch.object(sys, "argv", argv),
                contextlib.redirect_stdout(stdout_buf),
                contextlib.redirect_stderr(stderr_buf),
            ):
                trace_region.main()

            summary = stdout_buf.getvalue().strip()
            self.assertLess(len(summary), 220)
            self.assertIn("Saved SVG fragment:", summary)
            self.assertIn("mode=vtracer", summary)
            self.assertIn("bbox=(0,0,180,120)", summary)
            self.assertTrue(os.path.isfile(frag_path))

            with open(frag_path, encoding="utf-8") as f:
                frag = f.read()
            self.assertIn('id="layer-hero-badge"', frag)
            self.assertIn('transform="translate(0,0)', frag)
            # Polygon (--sharp) mode should not emit cubic Bezier curves inside paths
            self.assertNotIn(" C ", frag)

            # Verify finalize_svg still detects traced group boxes when id="..." precedes transform="..."
            boxes = finalize_svg.extract_traced_group_boxes(f"<svg>{frag}</svg>")
            self.assertEqual(len(boxes), 1)

    def test_assemble_svg_directives_and_error_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            traces_dir = os.path.join(tmp, "traces")
            os.makedirs(traces_dir)
            frag_a = os.path.join(traces_dir, "hero.svgfrag")
            frag_b = os.path.join(traces_dir, "qr.svgfrag")
            with open(frag_a, "w", encoding="utf-8") as f:
                f.write('<g transform="translate(10,20)"><path d="M0,0 L40,0 L40,40 L0,40 Z" fill="#1a73e8"/></g>')
            with open(frag_b, "w", encoding="utf-8") as f:
                f.write('<path d="M80,80 L100,80 L100,100 L80,100 Z" fill="#000000"/>')

            layout_svg = os.path.join(tmp, "layout.svg")
            out_svg = os.path.join(tmp, "assembled.svg")
            with open(layout_svg, "w", encoding="utf-8") as f:
                f.write(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 200 200">\n'
                    '  <g id="layer-hero" opacity="0.9" data-include="traces/hero.svgfrag"/>\n'
                    "  <!-- INCLUDE: traces/qr.svgfrag -->\n"
                    "</svg>\n"
                )

            count, byte_count = assemble_svg.assemble_svg_file(layout_svg, out_svg)
            self.assertEqual(count, 2)
            self.assertGreater(byte_count, 100)
            with open(out_svg, encoding="utf-8") as f:
                assembled = f.read()
            self.assertNotIn("data-include", assembled)
            self.assertNotIn("INCLUDE:", assembled)
            self.assertIn('<g id="layer-hero" opacity="0.9">', assembled)
            self.assertIn('fill="#1a73e8"', assembled)
            self.assertIn('fill="#000000"', assembled)

            # Missing fragment must fail fast
            bad_layout = '<svg xmlns="http://www.w3.org/2000/svg"><g data-include="traces/missing.svgfrag"/></svg>'
            with self.assertRaises(SystemExit) as ctx_miss:
                assemble_svg.assemble_svg_text(bad_layout, tmp)
            self.assertIn("not found", str(ctx_miss.exception))

            # Malformed XML must fail fast
            broken_frag = os.path.join(traces_dir, "broken.svgfrag")
            with open(broken_frag, "w", encoding="utf-8") as f:
                f.write("<g><path d='M0,0'")
            broken_layout = '<svg xmlns="http://www.w3.org/2000/svg"><g data-include="traces/broken.svgfrag"/></svg>'
            with self.assertRaises(SystemExit) as ctx_xml:
                assemble_svg.assemble_svg_text(broken_layout, tmp)
            self.assertIn("not well-formed XML", str(ctx_xml.exception))

    def test_outline_svg_text_dash_o_alias_and_conflict(self) -> None:
        candidates = outline_svg_text.collect_font_files()
        latin = outline_svg_text.find_system_font(candidates, outline_svg_text.PREFERRED_LATIN_PATTERNS)
        if not latin:
            self.skipTest("No local Latin font available")

        with tempfile.TemporaryDirectory() as tmp:
            in_svg = os.path.join(tmp, "editable.svg")
            out_svg = os.path.join(tmp, "outlined.svg")
            raw = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 100">'
                '<text x="20" y="60" font-size="32">Hello</text></svg>'
            )
            with open(in_svg, "w", encoding="utf-8") as f:
                f.write(raw)

            argv = ["outline_svg_text.py", in_svg, "-o", out_svg, "--latin-font", latin, "--cjk-font", latin]
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
                outline_svg_text.main()

            with open(in_svg, encoding="utf-8") as f:
                self.assertIn("<text ", f.read())
            with open(out_svg, encoding="utf-8") as f:
                out_content = f.read()
                self.assertNotIn("<text", out_content)
                self.assertIn("<path ", out_content)

            # Passing both positional output_svg and -o must raise argparse error
            conflict_argv = ["outline_svg_text.py", in_svg, out_svg, "-o", out_svg]
            with mock.patch.object(sys, "argv", conflict_argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    outline_svg_text.main()
                self.assertEqual(ctx.exception.code, 2)


class TestQRDetectionAndParityGate(unittest.TestCase):
    """Verify small-QR multi-strategy detection, branded logo QR preservation, and parity gate."""

    def _make_qr_image(self, payload: str, target_px: int, with_center_logo: bool = False) -> Image.Image:
        params = cv2.QRCodeEncoder_Params()
        params.correction_level = cv2.QRCODE_ENCODER_CORRECT_LEVEL_H
        enc = cv2.QRCodeEncoder.create(params)
        matrix = enc.encode(payload)
        # Add 4-module white quiet zone
        padded = cv2.copyMakeBorder(matrix, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
        scaled = cv2.resize(padded, (target_px, target_px), interpolation=cv2.INTER_NEAREST)
        rgb = cv2.cvtColor(scaled, cv2.COLOR_GRAY2RGB)
        img = Image.fromarray(rgb, mode="RGB")
        if with_center_logo:
            draw = ImageDraw.Draw(img)
            # Draw a crisp 20% center brand badge (red outer square + blue inner circle) within EC-H tolerance
            cx, cy = target_px // 2, target_px // 2
            half = max(6, int(target_px * 0.10))
            draw.rectangle((cx - half - 2, cy - half - 2, cx + half + 2, cy + half + 2), fill="#ffffff")
            draw.rectangle((cx - half, cy - half, cx + half, cy + half), fill="#ea4335")
            inner = max(3, half // 2)
            draw.ellipse((cx - inner, cy - inner, cx + inner, cy + inner), fill="#1a73e8")
        return img

    def test_small_qr_on_dark_poster_detected_without_manual_crop_and_json_manifest(self) -> None:
        payload = "https://github.com/sylphlin/raster-to-print"
        poster = Image.new("RGB", (768, 1024), (16, 22, 38))
        draw = ImageDraw.Draw(poster)
        draw.rectangle((40, 40, 728, 180), fill=(30, 58, 138))
        draw.rectangle((40, 220, 728, 780), fill=(24, 34, 58))
        # Embed a small 84x84 px QR card in the bottom-right corner
        qr_img = self._make_qr_image(payload, target_px=84, with_center_logo=False)
        poster.paste(qr_img, (630, 890))

        with tempfile.TemporaryDirectory() as tmp:
            poster_path = os.path.join(tmp, "dark_poster.png")
            json_path = os.path.join(tmp, "inspect.json")
            poster.save(poster_path)

            # Test OpenCV fallback path directly so this passes even without zxing-cpp installed
            opencv_hits = inspect_image.detect_qr_codes_detailed(poster_path, prefer_zxing=False)
            self.assertTrue(opencv_hits)
            self.assertEqual(opencv_hits[0]["payload"], payload)

            # Test CLI inspection + JSON manifest export
            stdout_buf = io.StringIO()
            with contextlib.redirect_stdout(stdout_buf):
                manifest = inspect_image.inspect(poster_path, crop_dir=None, json_out=json_path)
            self.assertEqual(manifest["width"], 768)
            self.assertEqual(manifest["height"], 1024)
            self.assertTrue(os.path.isfile(json_path))
            with open(json_path, encoding="utf-8") as f:
                loaded = json.load(f)
            self.assertEqual(loaded["qr_codes"][0]["payload"], payload)
            self.assertIn("bbox=(", stdout_buf.getvalue())

    def test_branded_qr_traced_sharp_preserves_logo_and_passes_finalize_parity_gate(self) -> None:
        payload = "https://example.com/branded-poster?ref=print"
        w, h = 480, 480
        src = Image.new("RGB", (w, h), (18, 24, 38))
        qr_x, qr_y, qr_size = 240, 240, 180
        branded_qr = self._make_qr_image(payload, target_px=qr_size, with_center_logo=True)
        src.paste(branded_qr, (qr_x, qr_y))

        with tempfile.TemporaryDirectory() as tmp:
            src_path = os.path.join(tmp, "source_branded.png")
            qr_frag = os.path.join(tmp, "traces", "qr.svgfrag")
            layout_svg = os.path.join(tmp, "poster_raw.svg")
            src.save(src_path)

            # Trace the branded QR using --mode vtracer --sharp --out
            traced_qr = trace_region.trace_region(
                src_path,
                qr_x - 4,
                qr_y - 4,
                qr_size + 8,
                qr_size + 8,
                mode="vtracer",
                fill="#111111",
                tolerance=0.5,
                smooth=False,
                max_colors=8,
                sharp=True,
                group_id="traced-branded-qr",
            )
            trace_region.write_fragment_file(qr_frag, traced_qr)

            # Write a compact skeleton layout SVG with data-include
            with open(layout_svg, "w", encoding="utf-8") as f:
                f.write(
                    f'<svg xmlns="http://www.w3.org/2000/svg" width="40.64mm" height="40.64mm" viewBox="0 0 {w} {h}">\n'
                    f'  <rect x="0" y="0" width="{w}" height="{h}" fill="#121826"/>\n'
                    f'  <rect x="{qr_x}" y="{qr_y}" width="{qr_size}" height="{qr_size}" fill="#ffffff"/>\n'
                    '  <g id="layer-qr-code" data-include="traces/qr.svgfrag"/>\n'
                    "</svg>\n"
                )

            # Run finalize_svg end-to-end (auto-assemble, bleed/marks, preview, and QR parity)
            stdout_buf = io.StringIO()
            argv = [
                "finalize_svg.py",
                layout_svg,
                "--source-image",
                src_path,
                "--bleed-mm",
                "3",
                "--crop-marks",
            ]
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(stdout_buf):
                finalize_svg.main()

            out_log = stdout_buf.getvalue()
            self.assertIn("[Assemble] Inlined 1 SVG fragment(s)", out_log)
            self.assertIn("[QR Parity PASS]", out_log)
            self.assertIn(payload, out_log)

            # Editable layout_svg must remain untouched with its data-include directive
            with open(layout_svg, encoding="utf-8") as f:
                self.assertIn('data-include="traces/qr.svgfrag"', f.read())

            # Verify center brand logo colors (red/blue) survived vector tracing in the rendered preview
            preview_path = os.path.join(tmp, "poster_preview.png")
            self.assertTrue(os.path.isfile(preview_path))
            with Image.open(preview_path) as pre_img:
                pre_arr = np.array(pre_img.convert("RGB"))
            has_red = bool(((pre_arr[:, :, 0] > 180) & (pre_arr[:, :, 1] < 100) & (pre_arr[:, :, 2] < 100)).any())
            has_blue = bool(((pre_arr[:, :, 2] > 180) & (pre_arr[:, :, 0] < 90)).any())
            self.assertTrue(has_red, "Expected red center brand logo to be preserved in vector output")
            self.assertTrue(has_blue, "Expected blue center brand logo to be preserved in vector output")

            # Standalone --verify-qr-against PASS (exit 0)
            verify_out = io.StringIO()
            with (
                mock.patch.object(
                    sys, "argv", ["inspect_image.py", "--image", preview_path, "--verify-qr-against", src_path]
                ),
                contextlib.redirect_stdout(verify_out),
            ):
                inspect_image.main()
            self.assertIn("[QR Parity PASS]", verify_out.getvalue())

            # Standalone --verify-qr-against FAIL (exit 2) when QR is missing/blank
            blank_path = os.path.join(tmp, "blank_preview.png")
            Image.new("RGB", (w, h), (18, 24, 38)).save(blank_path)
            fail_out = io.StringIO()
            with (
                mock.patch.object(
                    sys, "argv", ["inspect_image.py", "--image", blank_path, "--verify-qr-against", src_path]
                ),
                contextlib.redirect_stdout(fail_out),
            ):
                with self.assertRaises(SystemExit) as ctx_fail:
                    inspect_image.main()
                self.assertEqual(ctx_fail.exception.code, 2)
            self.assertIn("[QR Parity FAIL]", fail_out.getvalue())
            self.assertIn("MISSING/UNREADABLE", fail_out.getvalue())

            # Standalone --verify-qr-against FAIL (exit 2) when QR decodes to wrong URL
            wrong_path = os.path.join(tmp, "wrong_preview.png")
            wrong_img = Image.new("RGB", (w, h), (18, 24, 38))
            wrong_img.paste(self._make_qr_image("https://example.com/wrong-url", target_px=qr_size), (qr_x, qr_y))
            wrong_img.save(wrong_path)
            mismatch_out = io.StringIO()
            with (
                mock.patch.object(
                    sys, "argv", ["inspect_image.py", "--image", wrong_path, "--verify-qr-against", src_path]
                ),
                contextlib.redirect_stdout(mismatch_out),
            ):
                with self.assertRaises(SystemExit) as ctx_mis:
                    inspect_image.main()
                self.assertEqual(ctx_mis.exception.code, 2)
            self.assertIn("[QR Parity FAIL]", mismatch_out.getvalue())
            self.assertIn("MISMATCH", mismatch_out.getvalue())

            # finalize_svg prints [QR Parity FAIL] and still completes preview generation so Agent can fix
            missing_qr_svg = os.path.join(tmp, "missing_qr_raw.svg")
            with open(missing_qr_svg, "w", encoding="utf-8") as f:
                f.write(
                    f'<svg xmlns="http://www.w3.org/2000/svg" width="40.64mm" height="40.64mm" viewBox="0 0 {w} {h}">\n'
                    f'  <rect x="0" y="0" width="{w}" height="{h}" fill="#121826"/>\n'
                    "</svg>\n"
                )
            fail_fin_out = io.StringIO()
            with (
                mock.patch.object(
                    sys,
                    "argv",
                    ["finalize_svg.py", missing_qr_svg, "--source-image", src_path, "--bleed-mm", "3", "--crop-marks"],
                ),
                contextlib.redirect_stdout(fail_fin_out),
            ):
                finalize_svg.main()
            self.assertIn("[QR Parity FAIL]", fail_fin_out.getvalue())
            self.assertTrue(os.path.isfile(os.path.join(tmp, "missing_qr_preview.png")))


class TestLocalPrepressUpgrades(unittest.TestCase):
    """Verify local prepress upgrades: flood-fill bg, lossless GS/ICC fallback, fit/scale/die-cut, triage, and zoom."""

    def test_floodfill_preserves_pale_cream_edge_interior_white_and_upscale(self) -> None:
        # Build a 240x240 white-bg mascot with pale cream outer body (#faf5ea, dist ~22 < 32),
        # dark outline, and pure-white interior eye (#ffffff)
        w, h = 240, 240
        img = Image.new("RGBA", (w, h), (255, 255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.ellipse((40, 40, 200, 200), fill=(250, 245, 234, 255))
        draw.ellipse((80, 80, 160, 160), fill=(35, 35, 45, 255))
        draw.ellipse((100, 100, 140, 140), fill=(255, 255, 255, 255))

        fg_mask, _bg_rgb, _thr, is_trans, is_grad = trace_region.extract_bg_and_mask(
            img, bg_mode="floodfill", bg_threshold=8.0
        )
        self.assertFalse(is_trans)
        self.assertFalse(is_grad)
        # Exterior white corners must be background
        self.assertFalse(bool(fg_mask[5, 5]))
        # Pale cream outer body (x=60, y=120) must be preserved
        self.assertTrue(bool(fg_mask[120, 60]))
        # Interior pure-white highlight/eye (x=120, y=120) must NOT be punched out
        self.assertTrue(bool(fg_mask[120, 120]))

        # Explicit --upscale 2 wraps paths in scale(0.5000)
        traced = trace_region.trace_vtracer(img, offset_x=10, offset_y=20, max_colors=6, upscale=2)
        self.assertIn('transform="translate(10,20) scale(0.5000)"', traced)

    def test_export_cmyk_pdf_gs_fallback_lossless_flags_and_pdfx_docinfo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_gs_icc = os.path.join(tmp, "default_cmyk.icc")
            with open(fake_gs_icc, "wb") as f:
                f.write(b"\x00" * 128)

            found = export_cmyk_pdf.find_icc_profile(None, "asia", search_dirs=[], gs_icc_globs=[fake_gs_icc])
            self.assertEqual(found, fake_gs_icc)

            cmd = export_cmyk_pdf.build_gs_command("/usr/bin/gs", fake_gs_icc, "/tmp/in.pdf", "/tmp/out.pdf")
            self.assertIn("-dAutoFilterColorImages=false", cmd)
            self.assertIn("-dColorImageFilter=/FlateEncode", cmd)
            self.assertIn("-dDownsampleColorImages=false", cmd)
            self.assertIn("-dSAFER", cmd)

            # Verify finalize_cmyk_pdf writes PDF/X-1a DocInfo alongside OutputIntents
            pdf_path = os.path.join(tmp, "docinfo.pdf")
            pdf = pikepdf.Pdf.new()
            page = pdf.add_blank_page(page_size=(300, 400))
            page.Contents = pdf.make_stream(b"0 0 0 1 k 10 10 50 50 re f\n")
            pdf.save(pdf_path, min_version="1.3", object_stream_mode=pikepdf.ObjectStreamMode.disable)
            export_cmyk_pdf.finalize_cmyk_pdf(pdf_path, 105.83, 141.11, 3.0, True, icc_path=fake_gs_icc)
            export_cmyk_pdf.preflight_check(pdf_path)
            with pikepdf.open(pdf_path) as verified:
                self.assertEqual(str(verified.docinfo["/GTS_PDFXVersion"]), "PDF/X-1:2001")
                self.assertEqual(str(verified.docinfo["/GTS_PDFXConformance"]), "PDF/X-1a:2001")
                self.assertEqual(str(verified.docinfo["/Trapped"]), "/False")

    def test_aspect_ratio_fit_auto_scale_and_diecut_bezier(self) -> None:
        # 1. Aspect-ratio guard: 1:1 square into A4 (210x297 mm) without stretching
        sq = Image.new("RGB", (200, 200), (255, 255, 255))
        draw = ImageDraw.Draw(sq)
        draw.ellipse((40, 40, 160, 160), fill=(26, 115, 232))

        contained = export_cmyk_pdf.fit_raster_to_aspect(sq, 210.0, 297.0, fit_mode="contain")
        self.assertAlmostEqual(contained.width / contained.height, 210.0 / 297.0, places=2)
        self.assertEqual(contained.width, 200)
        self.assertGreater(contained.height, 270)

        covered = export_cmyk_pdf.fit_raster_to_aspect(sq, 210.0, 297.0, fit_mode="cover")
        self.assertAlmostEqual(covered.width / covered.height, 210.0 / 297.0, places=2)
        self.assertEqual(covered.height, 200)
        self.assertLess(covered.width, 150)

        # 2. PDF 1.3 >5080 mm auto-scaling and filename tagging
        sf = export_cmyk_pdf.parse_scale_factor("auto", 6000.0, 2000.0)
        self.assertEqual(sf, 0.5)
        self.assertLessEqual(6000.0 * sf, export_cmyk_pdf.MAX_PDF13_MM)
        self.assertEqual(
            export_cmyk_pdf.resolve_scaled_output_path("/tmp/billboard.pdf", 0.1),
            "/tmp/billboard_scale1to10.pdf",
        )

        # 3. Pure-vector smooth die-cut contour in PDF + lightweight linked SVG
        loops = export_cmyk_pdf.generate_diecut_beziers(
            sq, trim_w_mm=80.0, trim_h_mm=80.0, die_cut_mm=2.0, eff_dpi=150.0
        )
        self.assertEqual(len(loops), 1)
        self.assertGreaterEqual(len(loops[0][1]), 48)

        with tempfile.TemporaryDirectory() as tmp:
            rgb_pdf = os.path.join(tmp, "sticker_rgb.pdf")
            linked_png = os.path.join(tmp, "sticker_bleed.png")
            linked_svg = os.path.join(tmp, "sticker_bleed.svg")
            sq.save(linked_png)

            w_mm, h_mm = export_cmyk_pdf.raster_to_rgb_pdf(
                sq,
                rgb_pdf,
                trim_w_mm=80.0,
                trim_h_mm=80.0,
                bleed_mm=3.0,
                crop_marks=True,
                diecut_loops=loops,
                scale_factor=1.0,
            )
            self.assertAlmostEqual(w_mm, 101.0, places=1)
            self.assertAlmostEqual(h_mm, 101.0, places=1)
            with pikepdf.open(rgb_pdf) as doc:
                raw_stream = doc.pages[0].Contents.read_bytes()
                self.assertIn(b"0 1 0 0 K 0.25 w", raw_stream)
                self.assertIn(b" c\n", raw_stream)

            export_cmyk_pdf.emit_linked_bleed_svg(
                linked_svg, linked_png, 80.0, 80.0, 3.0, crop_marks=True, diecut_loops=loops
            )
            with open(linked_svg, encoding="utf-8") as f:
                svg_text = f.read()
            self.assertIn('id="layer-diecut"', svg_text)
            self.assertIn('href="sticker_bleed.png"', svg_text)
            self.assertNotIn("base64", svg_text)

    def test_inspect_surface_triage_viewing_distance_dpi_and_zoom_compare(self) -> None:
        # 1. Flat 4-color logo on white vs smooth continuous-gradient art
        flat_img = Image.new("RGB", (256, 256), (255, 255, 255))
        draw = ImageDraw.Draw(flat_img)
        draw.rectangle((30, 30, 120, 120), fill=(26, 115, 232))
        draw.rectangle((130, 30, 220, 120), fill=(234, 67, 53))
        draw.rectangle((30, 130, 220, 220), fill=(52, 168, 83))
        bg_flat, score_flat = inspect_image.analyze_image_surface(flat_img)
        self.assertEqual(bg_flat, "solid-white")
        self.assertLess(score_flat, inspect_image.GRADIENT_SOFT_THRESHOLD)

        # Full-bleed continuous RGB gradient (simulates soft-shaded / photo artwork)
        yy, xx = np.mgrid[0:256, 0:256].astype(np.float32)
        grad_arr = np.stack(
            [
                xx,
                yy,
                255.0 - 0.5 * (xx + yy),
            ],
            axis=2,
        )
        grad_img = Image.fromarray(np.clip(grad_arr, 0, 255).astype(np.uint8), mode="RGB")
        bg_grad, score_grad = inspect_image.analyze_image_surface(grad_img)
        self.assertEqual(bg_grad, "full-bleed")
        self.assertGreaterEqual(score_grad, inspect_image.GRADIENT_SOFT_THRESHOLD)

        # 2. Viewing-distance DPI & pixel budget tiers (none / 2k / 4k / 8k / 8k+local-sr + >5080 mm scale)
        b_none = inspect_image.compute_print_budget(1024, 1024, target_width_mm=50.0, target_height_mm=50.0)
        self.assertEqual(b_none["upscale_tier"], "none")
        self.assertFalse(bool(b_none["aspect_ratio_mismatch"]))

        b_4k = inspect_image.compute_print_budget(1024, 1024, preset="a4")
        self.assertEqual(b_4k["target_dpi"], 300.0)
        self.assertEqual(b_4k["upscale_tier"], "4k")
        self.assertTrue(bool(b_4k["aspect_ratio_mismatch"]))

        b_8k = inspect_image.compute_print_budget(1024, 1024, target_width_mm=600.0, target_height_mm=600.0)
        self.assertEqual(b_8k["target_dpi"], 250.0)
        self.assertEqual(b_8k["upscale_tier"], "8k")

        b_billboard = inspect_image.compute_print_budget(2048, 1024, target_width_mm=6000.0, target_height_mm=3000.0)
        self.assertEqual(b_billboard["target_dpi"], 72.0)
        self.assertLess(float(b_billboard["pdf_scale_factor"]), 1.0)

        # 3. 300% zoom side-by-side comparison in finalize_svg
        with tempfile.TemporaryDirectory() as tmp:
            src_path = os.path.join(tmp, "flat.png")
            zoom_path = os.path.join(tmp, "zoom.png")
            flat_img.save(src_path)
            res = finalize_svg.save_zoom_comparison(
                source_image_path=src_path,
                preview_img=flat_img,
                bleed_vb=(0.0, 0.0, 256.0, 256.0),
                trim_vb=(0.0, 0.0, 256.0, 256.0),
                out_path=zoom_path,
                zoom_box=(64, 64, 80, 80),
            )
            self.assertTrue(os.path.isfile(zoom_path))
            self.assertGreater(float(res["ssim"]), 0.99)
            self.assertLess(float(res["mae"]), 0.5)


class TestLocalUpscaleImage(unittest.TestCase):
    """Verify local zero-API upscaler: passthrough, QR guardrail, seamless tiling, RGBA alpha, and ONNX path."""

    def test_passthrough_when_resolution_is_sufficient_and_qr_guardrail_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. 1024x1024 image for 50x50mm (+3mm bleed -> ~662px @ 300 DPI) skips upscaling (zero drift)
            src_path = os.path.join(tmp, "highres.png")
            out_path = os.path.join(tmp, "out.png")
            img = Image.new("RGB", (1024, 1024), (245, 240, 230))
            draw = ImageDraw.Draw(img)
            draw.ellipse((200, 200, 824, 824), fill=(26, 115, 232))
            img.save(src_path)

            rep = upscale_image.upscale_image(
                src_path,
                out_path,
                target_width_mm=50.0,
                target_height_mm=50.0,
                bleed_mm=3.0,
                backend="auto",
                allow_download=False,
            )
            self.assertFalse(bool(rep["needs_upscale"]))
            self.assertEqual(rep["backend"], "passthrough")
            self.assertEqual(rep["output_px"], [1024, 1024])
            self.assertGreaterEqual(float(rep["fidelity"]["ssim"]), 0.999)  # type: ignore[index]

            # 2. Poster containing a QR code must be blocked by the QR guardrail
            qr_path = os.path.join(tmp, "with_qr.png")
            enc = cv2.QRCodeEncoder.create()
            mat = cv2.copyMakeBorder(
                enc.encode("https://example.com/guard"), 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255
            )
            qr_rgb = cv2.cvtColor(cv2.resize(mat, (160, 160), interpolation=cv2.INTER_NEAREST), cv2.COLOR_GRAY2RGB)
            Image.fromarray(qr_rgb, mode="RGB").save(qr_path)

            with self.assertRaises(SystemExit) as ctx:
                upscale_image.upscale_image(qr_path, out_path, explicit_scale=2.0, backend="deterministic")
            self.assertIn("QR Guardrail BLOCK", str(ctx.exception))

    def test_seamless_tiled_sr_dynamic_and_fixed_shapes_have_zero_seams(self) -> None:
        # Smooth 150x170 RGB gradient tested with 64x64 tiles and 16px overlap
        yy, xx = np.mgrid[0:150, 0:170].astype(np.float32)
        grad = np.stack([xx * 1.4, yy * 1.5, 200.0 - 0.5 * xx], axis=2)
        src_arr = np.clip(grad, 0, 255).astype(np.uint8)

        def mock_2x_bilinear(tile: np.ndarray) -> np.ndarray:
            return cv2.resize(tile, (tile.shape[1] * 2, tile.shape[0] * 2), interpolation=cv2.INTER_LINEAR)

        out_dyn = upscale_image.run_tiled_sr_callable(
            src_arr, mock_2x_bilinear, model_scale=2, tile_size=64, tile_overlap=16
        )
        out_fix = upscale_image.run_tiled_sr_callable(
            src_arr, mock_2x_bilinear, model_scale=2, tile_size=64, tile_overlap=16, fixed_hw=(64, 64)
        )
        self.assertEqual(out_dyn.shape, (300, 340, 3))
        self.assertEqual(out_fix.shape, (300, 340, 3))

        ref = cv2.resize(src_arr, (340, 300), interpolation=cv2.INTER_LINEAR)
        self.assertLess(float(np.abs(out_dyn.astype(np.float32) - ref.astype(np.float32)).mean()), 1.0)
        self.assertLess(float(np.abs(out_fix.astype(np.float32) - ref.astype(np.float32)).mean()), 1.0)

    def test_rgba_transparency_preservation_fallback_and_mocked_onnx_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Transparent RGBA mascot upscaled offline via deterministic fallback
            rgba_path = os.path.join(tmp, "mascot_rgba.png")
            out_path = os.path.join(tmp, "mascot_4k.png")
            rep_json = os.path.join(tmp, "report.json")
            im = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
            draw = ImageDraw.Draw(im)
            draw.ellipse((24, 24, 104, 104), fill=(250, 245, 234, 255))
            draw.ellipse((48, 48, 80, 80), fill=(30, 60, 120, 255))
            im.save(rgba_path)

            rep = upscale_image.upscale_image(
                rgba_path,
                out_path,
                target_width_mm=40.0,
                target_height_mm=40.0,
                bleed_mm=3.0,
                backend="auto",
                allow_download=False,
                json_out=rep_json,
            )
            self.assertTrue(bool(rep["needs_upscale"]))
            self.assertEqual(rep["model_style"], "anime")
            self.assertTrue(os.path.isfile(rep_json))
            with Image.open(out_path) as out_im:
                self.assertEqual(out_im.mode, "RGBA")
                self.assertGreaterEqual(out_im.width, 540)
                # Transparent corner stays transparent; opaque center stays opaque
                self.assertEqual(out_im.getpixel((2, 2))[3], 0)
                self.assertEqual(out_im.getpixel((out_im.width // 2, out_im.height // 2))[3], 255)
            self.assertGreater(float(rep["fidelity"]["ssim"]), 0.97)  # type: ignore[index]

            # 2. Verify _upscale_onnx_pass auto-detects fp16, dynamic/fixed shape, and 2x scale
            class _FakeInput:
                name = "input"
                type = "tensor(float16)"
                shape = [1, 3, "h", "w"]

            class _FakeOutput:
                name = "output"

            class _FakeSession:
                def __init__(self, _path, providers=None):
                    self.providers = providers

                def get_inputs(self):
                    return [_FakeInput()]

                def get_outputs(self):
                    return [_FakeOutput()]

                def run(self, _outs, feed):
                    arr = feed["input"]
                    # Repeat 2x along H and W in NCHW layout
                    up = np.repeat(np.repeat(arr, 2, axis=2), 2, axis=3)
                    return [up]

            fake_ort = mock.MagicMock()
            fake_ort.get_available_providers.return_value = ["CPUExecutionProvider"]
            fake_ort.InferenceSession.side_effect = _FakeSession
            with mock.patch.dict(sys.modules, {"onnxruntime": fake_ort}):
                rgb_small = Image.new("RGB", (60, 40), (200, 120, 60))
                up_onnx = upscale_image._upscale_onnx_pass(rgb_small, "/tmp/fake.onnx", tile_size=32, tile_overlap=8)
                self.assertEqual(up_onnx.size, (120, 80))
                self.assertEqual(up_onnx.getpixel((60, 40)), (200, 120, 60))


class TestUnifiedPrintVerification(unittest.TestCase):
    """Verify end-to-end print verification: CIS lockups, mascot eye/line drift, omissions, and CMYK PDF proof."""

    def _draw_cis_lockup(self, slash_slanted: bool = True, icon_color: tuple[int, int, int] = (217, 119, 87)):
        img = Image.new("RGB", (400, 400), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        # Top starburst icon in brand terracotta orange
        cx, cy = 200, 110
        for ang_deg in range(0, 360, 36):
            rad = np.deg2rad(ang_deg)
            x2 = cx + int(round(48 * np.cos(rad)))
            y2 = cy + int(round(48 * np.sin(rad)))
            draw.line((cx, cy, x2, y2), fill=icon_color, width=8)
        draw.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), fill=icon_color)
        # Primary wordmark geometric strokes
        draw.rectangle((60, 200, 340, 245), fill=(24, 24, 24))
        draw.rectangle((85, 212, 315, 233), fill=(255, 255, 255))
        # Sub-brand lockup featuring signature slanted '\' vs corrupted straight 'I'
        draw.rectangle((100, 290, 230, 326), fill=(24, 24, 24))
        if slash_slanted:
            draw.line((252, 290, 272, 326), fill=(24, 24, 24), width=8)
        else:
            draw.line((262, 290, 262, 326), fill=(24, 24, 24), width=8)
        draw.rectangle((286, 290, 312, 326), fill=(24, 24, 24))
        return img

    def test_cis_slash_mutation_and_brand_color_drop_caught_by_protected_gate(self) -> None:
        src = self._draw_cis_lockup(slash_slanted=True, icon_color=(217, 119, 87))
        mutated_slash = self._draw_cis_lockup(slash_slanted=False, icon_color=(217, 119, 87))
        crushed_color = self._draw_cis_lockup(slash_slanted=True, icon_color=(20, 20, 20))
        cis_region = [{"id": "cis-lockup", "bbox": [40, 40, 320, 310]}]

        with tempfile.TemporaryDirectory() as tmp:
            audit_ok = os.path.join(tmp, "ok_audit.png")
            res_ok = verify_print.verify_rendered_pair(
                src, src, profile="svg", protected_regions=cis_region, check_qr=False, audit_out=audit_ok
            )
            self.assertTrue(bool(res_ok["passed"]))
            self.assertTrue(os.path.isfile(audit_ok))

            # Single glyph mutation ('\' -> 'I') inside sub-brand lockup must FAIL
            res_slash = verify_print.verify_rendered_pair(
                src, mutated_slash, profile="svg", protected_regions=cis_region, check_qr=False
            )
            self.assertFalse(bool(res_slash["passed"]))

            # Brand orange crushed to flat black must FAIL even under cmyk-pdf gamut profile
            res_color = verify_print.verify_rendered_pair(
                src, crushed_color, profile="cmyk-pdf", protected_regions=cis_region, check_qr=False
            )
            self.assertFalse(bool(res_color["passed"]))
            self.assertTrue(any("color" in iss or "P95Color" in iss for iss in res_color["issues"]))  # type: ignore[union-attr]

    def test_mascot_eye_drift_omission_and_diecut_ignore_without_manual_regions(self) -> None:
        def _draw_mascot(left_eye_r: int = 18, include_badge: bool = True, draw_diecut: bool = False):
            im = Image.new("RGB", (512, 512), (255, 255, 255))
            d = ImageDraw.Draw(im)
            # Cream mascot head + glasses + two eyes
            d.ellipse((110, 110, 402, 402), fill=(250, 240, 224), outline=(210, 195, 175), width=4)
            d.ellipse((150, 210, 240, 300), outline=(50, 35, 30), width=5)
            d.ellipse((272, 210, 362, 300), outline=(50, 35, 30), width=5)
            d.ellipse((195 - left_eye_r, 255 - left_eye_r, 195 + left_eye_r, 255 + left_eye_r), fill=(40, 25, 20))
            d.ellipse((317 - 18, 255 - 18, 317 + 18, 255 + 18), fill=(40, 25, 20))
            d.ellipse((190, 245, 200, 255), fill=(255, 255, 255))
            d.ellipse((312, 245, 322, 255), fill=(255, 255, 255))
            if include_badge:
                d.rectangle((420, 440, 480, 480), fill=(26, 115, 232))
            if draw_diecut:
                d.ellipse((92, 92, 420, 420), outline=(236, 0, 140), width=2)
            return im

        src = _draw_mascot(left_eye_r=18, include_badge=True, draw_diecut=False)
        eye_drifted = _draw_mascot(left_eye_r=27, include_badge=True, draw_diecut=False)
        missing_badge = _draw_mascot(left_eye_r=18, include_badge=False, draw_diecut=False)
        with_diecut = _draw_mascot(left_eye_r=18, include_badge=True, draw_diecut=True)

        # 1. Left eye enlarged -> caught automatically with ZERO manual protected regions
        res_eye = verify_print.verify_rendered_pair(src, eye_drifted, profile="raster", check_qr=False)
        self.assertFalse(bool(res_eye["passed"]))

        # 2. Missing small badge -> caught by anti-omission cluster detector
        res_omit = verify_print.verify_rendered_pair(src, missing_badge, profile="svg", check_qr=False)
        self.assertFalse(bool(res_omit["passed"]))
        self.assertGreaterEqual(len(res_omit["fine_grid"]["omissions"]), 1)  # type: ignore[index]

        # 3. Intentional outer magenta die-cut contour ignored cleanly when ignore_diecut=True
        res_die = verify_print.verify_rendered_pair(
            src, with_diecut, profile="cmyk-pdf", ignore_diecut=True, check_qr=False
        )
        self.assertTrue(bool(res_die["passed"]))

    def test_trace_protect_manifest_finalize_audit_and_cmyk_pdf_proof(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_path = os.path.join(tmp, "badge_src.png")
            frag_path = os.path.join(tmp, "traces", "brand.svgfrag")
            manifest_path = os.path.join(tmp, "protected.json")
            layout_svg = os.path.join(tmp, "poster_raw.svg")

            img = Image.new("RGB", (320, 200), (255, 255, 255))
            draw = ImageDraw.Draw(img)
            draw.rectangle((40, 40, 140, 140), fill=(26, 115, 232))
            draw.ellipse((170, 40, 270, 140), fill=(234, 67, 53))
            img.save(src_path)

            # 1. trace_region records protected region automatically into manifest
            argv_trace = [
                "trace_region.py",
                "--image",
                src_path,
                "--x",
                "30",
                "--y",
                "30",
                "--w",
                "250",
                "--h",
                "120",
                "--mode",
                "vtracer",
                "--colors",
                "4",
                "--id",
                "brand-lockup",
                "--out",
                frag_path,
                "--protect-manifest",
                manifest_path,
            ]
            with (
                mock.patch.object(sys, "argv", argv_trace),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                trace_region.main()
            self.assertTrue(os.path.isfile(manifest_path))
            loaded = verify_print.load_protected_regions(manifest_path)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["id"], "brand-lockup")

            # 2. finalize_svg verifies protected regions and emits <stem>_audit_sheet.png
            with open(layout_svg, "w", encoding="utf-8") as f:
                f.write(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="27.09mm" height="16.93mm" viewBox="0 0 320 200">\n'
                    '  <rect x="0" y="0" width="320" height="200" fill="#ffffff"/>\n'
                    '  <g id="layer-brand" data-include="traces/brand.svgfrag"/>\n'
                    "</svg>\n"
                )
            fin_out = io.StringIO()
            argv_fin = [
                "finalize_svg.py",
                layout_svg,
                "--source-image",
                src_path,
                "--protect-manifest",
                manifest_path,
            ]
            with mock.patch.object(sys, "argv", argv_fin), contextlib.redirect_stdout(fin_out):
                finalize_svg.main()
            self.assertIn("[Print Verify PASS]", fin_out.getvalue())
            self.assertTrue(os.path.isfile(os.path.join(tmp, "poster_audit_sheet.png")))

            # 3. Real Ghostscript TrimBox proof verification on CMYK PDF when gs is available
            if shutil.which("gs"):
                rgb_pdf = os.path.join(tmp, "raster_rgb.pdf")
                bled = export_cmyk_pdf.apply_solid_bleed(img, bleed_px=35, fill_rgb=(255, 255, 255))
                w_mm, h_mm = export_cmyk_pdf.raster_to_rgb_pdf(
                    bled, rgb_pdf, trim_w_mm=27.09, trim_h_mm=16.93, bleed_mm=3.0, crop_marks=True
                )
                export_cmyk_pdf.finalize_cmyk_pdf(rgb_pdf, w_mm, h_mm, bleed_mm=3.0, crop_marks=True)
                pdf_audit = os.path.join(tmp, "pdf_audit.png")
                pdf_res = verify_print.verify_print_deliverable(
                    source_path=src_path,
                    deliverable_path=rgb_pdf,
                    profile="cmyk-pdf",
                    protect_manifest=manifest_path,
                    audit_out=pdf_audit,
                )
                self.assertTrue(bool(pdf_res["passed"]), f"Unexpected PDF verify issues: {pdf_res['issues']}")
                self.assertTrue(os.path.isfile(pdf_audit))


class TestPrepressHardeningAndMultiscript(unittest.TestCase):
    """Verify PDF vector preflight, multi-script cmap fallback, ICC warnings, speckle filter, and P95Color."""

    def test_svg_transparency_precheck_and_vector_retention_preflight_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            alpha_png = os.path.join(tmp, "feathered.png")
            im = Image.new("RGBA", (32, 32), (40, 80, 120, 128))
            im.save(alpha_png)

            bad_svg = os.path.join(tmp, "bad.svg")
            with open(bad_svg, "w", encoding="utf-8") as f:
                f.write(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100">'
                    '<g opacity="0.65"><rect width="100" height="100" fill="#112233"/></g>'
                    f'<image href="{alpha_png}" x="10" y="10" width="32" height="32"/>'
                    "</svg>"
                )
            warns = export_cmyk_pdf.check_svg_transparency(bad_svg)
            self.assertTrue(any("opacity" in w for w in warns))
            self.assertTrue(any("RGBA" in w for w in warns))

            clean_svg = os.path.join(tmp, "clean.svg")
            with open(clean_svg, "w", encoding="utf-8") as f:
                f.write(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100">'
                    '<rect width="100" height="100" fill="#112233"/>'
                    "</svg>"
                )
            self.assertEqual(export_cmyk_pdf.check_svg_transparency(clean_svg), [])

            # Build a simulated rasterized PDF (single full-page /Image XObject + tiny 59-byte stream)
            icc_path = os.path.join(tmp, "JapanColor2001Coated.icc")
            with open(icc_path, "wb") as f:
                f.write(b"FAKEICC" * 32)
            rast_pdf = os.path.join(tmp, "rasterized.pdf")
            with pikepdf.Pdf.new() as pdf:
                page = pdf.add_blank_page(page_size=(300, 300))
                im_stream = pdf.make_stream(b"\x00\x00\x00\xff" * 4)
                im_stream["/Type"] = pikepdf.Name("/XObject")
                im_stream["/Subtype"] = pikepdf.Name("/Image")
                im_stream["/Width"] = 2
                im_stream["/Height"] = 2
                im_stream["/ColorSpace"] = pikepdf.Name("/DeviceCMYK")
                im_stream["/BitsPerComponent"] = 8
                page["/Resources"] = pikepdf.Dictionary({"/XObject": pikepdf.Dictionary({"/R7": im_stream})})
                page["/Contents"] = pdf.make_stream(b"q 300 0 0 300 0 0 cm /R7 Do Q\n")
                pdf.save(rast_pdf, min_version="1.3", object_stream_mode=pikepdf.ObjectStreamMode.disable)
            export_cmyk_pdf.finalize_cmyk_pdf(rast_pdf, 100.0, 100.0, 3.0, crop_marks=False, icc_path=icc_path)

            # Track B raster input passes (expect_vector=False), but Track A/C SVG input MUST FAIL (expect_vector=True)
            export_cmyk_pdf.preflight_check(rast_pdf, expect_vector=False)
            with self.assertRaises(SystemExit) as ctx:
                export_cmyk_pdf.preflight_check(rast_pdf, expect_vector=True)
            self.assertIn("rasterized", str(ctx.exception).lower())

            # A real vector PDF with substantial vector path ops passes expect_vector=True
            vec_pdf = os.path.join(tmp, "vector.pdf")
            with pikepdf.Pdf.new() as pdf:
                page = pdf.add_blank_page(page_size=(300, 300))
                vec_ops = b"0 0 0 1 k\n" + (b"10 10 m 50 10 l 50 50 l 10 50 l f\n" * 40)
                page["/Contents"] = pdf.make_stream(vec_ops)
                pdf.save(vec_pdf, min_version="1.3", object_stream_mode=pikepdf.ObjectStreamMode.disable)
            export_cmyk_pdf.finalize_cmyk_pdf(vec_pdf, 100.0, 100.0, 3.0, crop_marks=False, icc_path=icc_path)
            export_cmyk_pdf.preflight_check(vec_pdf, expect_vector=True)

    def test_mixed_multiscript_cjk_latin_symbol_fallback_and_notdef_gate(self) -> None:
        # 1. Traditional Chinese with middle dot '・' (U+30FB) must stay 'tc', NOT 'ja'
        tc_dot_cps = outline_svg_text.extract_non_ascii_chars("<svg><text>高效點陣處理・實體印刷轉換</text></svg>")
        self.assertEqual(outline_svg_text.detect_cjk_script(tc_dot_cps), "tc")

        # 2. Target CJK script is preferred over cached SC when TC/JP/KR exists
        candidates = [
            "/cache/NotoSansCJKsc-Regular.otf",
            "/cache/NotoSansCJKtc-Regular.otf",
            "/cache/NotoSansCJKtc-Bold.otf",
            "/cache/NotoSansCJKjp-Regular.otf",
            "/cache/NotoSansCJKkr-Regular.otf",
            "/usr/share/fonts/Roboto-Regular.ttf",
        ]

        def fake_cov(path: str, _cps: set[int]) -> float:
            return 1.0 if "NotoSansCJK" in path else 0.0

        with mock.patch.object(outline_svg_text, "font_coverage_ratio", side_effect=fake_cov):
            cr, cb, _, _ = outline_svg_text.resolve_fonts_for_svg(
                "<svg><text>實體印刷轉換</text></svg>", candidates=candidates, cjk_variant="tc"
            )
            self.assertEqual(cr, "/cache/NotoSansCJKtc-Regular.otf")
            self.assertEqual(cb, "/cache/NotoSansCJKtc-Bold.otf")

            jp_r, _, _, _ = outline_svg_text.resolve_fonts_for_svg(
                "<svg><text>印刷</text></svg>", candidates=candidates, cjk_variant="jp"
            )
            self.assertEqual(jp_r, "/cache/NotoSansCJKjp-Regular.otf")

            kr_r, _, _, _ = outline_svg_text.resolve_fonts_for_svg(
                "<svg><text>印刷</text></svg>", candidates=candidates, cjk_variant="kr"
            )
            self.assertEqual(kr_r, "/cache/NotoSansCJKkr-Regular.otf")

        # 3. Per-run mixed Latin/CJK split + .notdef hard FAIL gate with real local fonts
        sys_fonts = outline_svg_text.collect_font_files()
        latin = outline_svg_text.find_system_font(sys_fonts, outline_svg_text.PREFERRED_LATIN_PATTERNS)
        if not latin:
            self.skipTest("No local Latin font available")

        cjk = outline_svg_text.find_system_font(
            sys_fonts,
            outline_svg_text.get_cjk_patterns("tc", bold=False, include_other_scripts=True),
            require_cjk=True,
            script="tc",
        )
        with tempfile.TemporaryDirectory() as tmp:
            if cjk and cjk != latin:
                mixed_in = os.path.join(tmp, "mixed.svg")
                mixed_out = os.path.join(tmp, "mixed_out.svg")
                with open(mixed_in, "w", encoding="utf-8") as f:
                    f.write(
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 120">'
                        '<text x="20" y="80" font-family="Roboto, sans-serif" font-size="36">'
                        "高效點陣處理 | Fast Raster ▪</text></svg>"
                    )
                outline_svg_text.outline_svg(mixed_in, mixed_out, cjk, cjk, latin, latin)
                with open(mixed_out, encoding="utf-8") as f:
                    out_svg = f.read()
                self.assertNotIn("<text", out_svg)
                self.assertIn("<path", out_svg)

            # Unmapped Private Use Area glyph U+E999 must trigger [Outline FAIL] (.notdef)
            bad_in = os.path.join(tmp, "missing_glyph.svg")
            bad_out = os.path.join(tmp, "missing_glyph_out.svg")
            with open(bad_in, "w", encoding="utf-8") as f:
                f.write(
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 100">'
                    '<text x="20" y="60" font-size="32">Test \ue999 Glyph</text></svg>'
                )
            with self.assertRaises(SystemExit) as ctx:
                outline_svg_text.outline_svg(bad_in, bad_out, latin, latin, latin, latin, system_candidates=[])
            self.assertIn("[Outline FAIL]", str(ctx.exception))
            self.assertIn("U+E999", str(ctx.exception))

    def test_icc_region_cross_fallback_emits_warn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fogra = os.path.join(tmp, "FOGRA39L_coated.icc")
            with open(fogra, "wb") as f:
                f.write(b"FAKEFOGRA")
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                found = export_cmyk_pdf.find_icc_profile(None, "asia", search_dirs=[tmp], gs_icc_globs=[])
            self.assertEqual(found, fogra)
            self.assertIn("[ICC Fallback WARN]", err_buf.getvalue())
            self.assertIn("FOGRA39L_coated.icc", err_buf.getvalue())

    def test_trace_border_speckle_filter_and_cv2_free_protect_manifest(self) -> None:
        # Tiny border-touching noise fleck should be stripped while main center icon stays intact
        mask = np.zeros((100, 100), dtype=bool)
        mask[30:70, 30:70] = True
        mask[0:4, 0:4] = True  # 16 px corner speckle touching top-left border
        cleaned = trace_region._clean_stray_border_speckles(mask, scale=1, max_colors=2)
        self.assertFalse(bool(cleaned[0:4, 0:4].any()))
        self.assertTrue(bool(cleaned[30:70, 30:70].all()))

        # Background-matching hex fill path should be dropped
        bg_rgb = np.array([15.0, 23.0, 42.0], dtype=np.float32)  # #0f172a
        paths = [
            '<path d="M0 0 L10 0 L10 10 Z" fill="#10182b"/>',
            '<path d="M20 20 L40 20 L40 40 Z" fill="#ffffff"/>',
        ]
        filtered = trace_region._filter_bg_fill_paths(paths, bg_rgb, bg_threshold=8.0)
        self.assertEqual(len(filtered), 1)
        self.assertIn("#ffffff", filtered[0])

        # _register_protected_region writes valid manifest JSON without importing verify_print/cv2
        with tempfile.TemporaryDirectory() as tmp:
            manifest = os.path.join(tmp, "protected.json")
            trace_region._register_protected_region(manifest, "brand-mark", (10, 20, 120, 60), mode="vtracer")
            with open(manifest, encoding="utf-8") as f:
                data = json.load(f)
            self.assertEqual(len(data["regions"]), 1)
            self.assertEqual(data["regions"][0]["bbox"], [10, 20, 120, 60])

    def test_verify_print_core_p95_color_calibration_and_ignore_region(self) -> None:
        # 1. Crisp solid-color vector icon vs slightly soft-antialiased source passes P95Color via interior core
        sharp_icon = Image.new("RGB", (200, 200), (15, 23, 42))
        d = ImageDraw.Draw(sharp_icon)
        d.rounded_rectangle((40, 40, 160, 160), radius=14, outline=(245, 248, 255), width=12)
        d.line((75, 100, 95, 120, 130, 80), fill=(56, 189, 248), width=10)
        soft_src = sharp_icon.filter(ImageFilter.GaussianBlur(radius=0.8))

        reg = {"id": "ui-icon", "bbox": [25, 25, 150, 150]}
        res_sharp = verify_print.evaluate_protected_region(soft_src, sharp_icon, reg, verify_print.PROFILES["svg"])
        self.assertTrue(bool(res_sharp["passed"]), f"Sharp vector icon should pass core P95Color: {res_sharp}")

        # Crushing the cyan check to dark gray must STILL fail palette/color checks
        bad_color_icon = Image.new("RGB", (200, 200), (15, 23, 42))
        d_bad = ImageDraw.Draw(bad_color_icon)
        d_bad.rounded_rectangle((40, 40, 160, 160), radius=14, outline=(245, 248, 255), width=12)
        d_bad.line((75, 100, 95, 120, 130, 80), fill=(35, 40, 48), width=10)
        res_bad = verify_print.evaluate_protected_region(soft_src, bad_color_icon, reg, verify_print.PROFILES["svg"])
        self.assertFalse(bool(res_bad["passed"]))

        # 2. Removing an AI watermark corner fails by default, but passes when excluded via ignore_regions
        src_wm = Image.new("RGB", (320, 320), (245, 247, 250))
        d_src = ImageDraw.Draw(src_wm)
        d_src.rectangle((40, 40, 220, 180), fill=(30, 64, 175))
        d_src.rectangle((260, 260, 305, 305), fill=(220, 38, 38))  # corner watermark

        clean_no_wm = Image.new("RGB", (320, 320), (245, 247, 250))
        ImageDraw.Draw(clean_no_wm).rectangle((40, 40, 220, 180), fill=(30, 64, 175))

        res_default = verify_print.verify_rendered_pair(src_wm, clean_no_wm, profile="svg", check_qr=False)
        self.assertFalse(bool(res_default["passed"]))
        self.assertGreater(len(res_default["fine_grid"]["omissions"]), 0)

        res_ignored = verify_print.verify_rendered_pair(
            src_wm,
            clean_no_wm,
            profile="svg",
            ignore_regions=[(250, 250, 65, 65)],
            check_qr=False,
        )
        self.assertTrue(bool(res_ignored["passed"]), f"Ignored watermark should pass: {res_ignored['issues']}")

    def test_cross_aspect_4x3_to_a1_svg_extension_raster_auto_fit_and_verify_alignment(self) -> None:
        # 1. Preset orientation auto-matching: 3:4 portrait -> A1 (594x841), 4:3 landscape -> A1 (841x594)
        self.assertEqual(inspect_image.resolve_preset_mm("A1", 300, 400), (594.0, 841.0))
        self.assertEqual(inspect_image.resolve_preset_mm("A1", 400, 300), (841.0, 594.0))

        with tempfile.TemporaryDirectory() as tmp:
            # 2. Track A SVG: 3:4 source (300x400) finalized to --preset A1 extends viewBox & passes verify_print
            src_3x4 = Image.new("RGB", (300, 400), (15, 23, 42))
            d = ImageDraw.Draw(src_3x4)
            d.rounded_rectangle((60, 120, 240, 280), radius=16, fill=(217, 119, 87))
            src_path = os.path.join(tmp, "poster_3x4.png")
            src_3x4.save(src_path)

            raw_svg = os.path.join(tmp, "poster_raw.svg")
            with open(raw_svg, "w", encoding="utf-8") as f:
                f.write(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="25.4mm" height="33.87mm" viewBox="0 0 300 400">\n'
                    '  <rect x="0" y="0" width="300" height="400" fill="#0f172a"/>\n'
                    '  <rect x="60" y="120" width="180" height="160" rx="16" ry="16" fill="#d97757"/>\n'
                    "</svg>\n"
                )

            fin_out = io.StringIO()
            argv_fin = [
                "finalize_svg.py",
                raw_svg,
                "--preset",
                "A1",
                "--source-image",
                src_path,
                "--protect-region",
                "50,110,200,180:center-mark",
            ]
            with mock.patch.object(sys, "argv", argv_fin), contextlib.redirect_stdout(fin_out):
                finalize_svg.main()
            out_log = fin_out.getvalue()
            self.assertIn("[Canvas Fit] Extended SVG viewBox", out_log)
            self.assertIn("Trim: 594.00x841.00mm", out_log)
            self.assertIn("[Print Verify PASS]", out_log)
            self.assertIn("fit=contain", out_log)

            # 3. Track B full-bleed 4:3 -> A1 landscape defaults to --fit cover (zero white bars) & passes verify_print
            yy, xx = np.mgrid[0:300, 0:400].astype(np.float32)
            fb_arr = np.stack([xx * 0.6, yy * 0.8, 220.0 - 0.3 * xx], axis=2)
            fb_img = Image.fromarray(np.clip(fb_arr, 0, 255).astype(np.uint8), mode="RGB")
            d_fb = ImageDraw.Draw(fb_img)
            d_fb.ellipse((140, 90, 260, 210), fill=(245, 240, 220), outline=(40, 30, 20), width=6)
            fb_path = os.path.join(tmp, "fullbleed_4x3.png")
            fb_img.save(fb_path)

            _bled, tw_mm, th_mm, _dpi, metrics = export_cmyk_pdf.prepare_raster_for_print(
                fb_path, bleed_mm=3.0, fit_mode="auto", preset="A1"
            )
            self.assertEqual(metrics["resolved_fit"], "cover")
            self.assertAlmostEqual(tw_mm, 841.0, places=1)
            self.assertAlmostEqual(th_mm, 594.0, places=1)
            trim_cover = metrics["trim_img"]
            # Standalone auto-alignment in verify_print detects cover alignment & shifts protected box cleanly
            res_cover = verify_print.verify_rendered_pair(
                fb_img,
                trim_cover,
                profile="raster",
                protected_regions=[{"id": "center-badge", "bbox": [130, 80, 140, 140]}],
                fit_mode="auto",
                check_qr=False,
            )
            self.assertTrue(bool(res_cover["passed"]), f"Cover-aligned verify should pass: {res_cover['issues']}")
            self.assertEqual(res_cover["aspect_fit"], "cover")

            # 4. Track B solid-bg 3:4 -> A1 portrait defaults to --fit contain (seamless bg pad, zero crop)
            _bled_s, tw_s, th_s, _dpi_s, metrics_s = export_cmyk_pdf.prepare_raster_for_print(
                src_path, bleed_mm=3.0, fit_mode="auto", preset="A1"
            )
            self.assertEqual(metrics_s["resolved_fit"], "contain")
            self.assertAlmostEqual(tw_s, 594.0, places=1)
            self.assertAlmostEqual(th_s, 841.0, places=1)
            res_contain = verify_print.verify_rendered_pair(
                src_3x4,
                metrics_s["trim_img"],
                profile="raster",
                protected_regions=[{"id": "center-mark", "bbox": [50, 110, 200, 180]}],
                fit_mode="auto",
                check_qr=False,
            )
            self.assertTrue(bool(res_contain["passed"]), f"Contain-aligned verify should pass: {res_contain['issues']}")
            self.assertEqual(res_contain["aspect_fit"], "contain")

    def test_qr_reconstruct_noisy_square_orthogonal_zero_bevels(self) -> None:
        if inspect_image._get_zxing() is None:
            self.skipTest("zxing-cpp not installed")
        import zxingcpp  # type: ignore[import-not-found]

        payload = "https://github.com/sylphlin/raster-to-print"
        bc = zxingcpp.create_barcode(payload, zxingcpp.BarcodeFormat.QRCode, ec_level="H", version=5, data_mask=6)
        raw_mat = np.array(bc.to_image(scale=1, add_quiet_zones=False))
        # Simulate an AI-generated 192x192 QR (5.19 px non-integer module width) with AA blur & mild noise
        qr_im = Image.fromarray(raw_mat, mode="L").convert("RGB").resize((192, 192), Image.Resampling.BILINEAR)
        qr_im = qr_im.filter(ImageFilter.GaussianBlur(radius=0.7))
        poster = Image.new("RGB", (300, 300), (248, 250, 252))
        poster.paste(qr_im, (54, 54))

        det = inspect_image.detect_qr_codes_detailed(poster, prefer_zxing=True)
        self.assertEqual(len(det), 1)
        self.assertEqual(det[0]["payload"], payload)
        self.assertEqual(det[0].get("ec_level"), "H")
        self.assertEqual(det[0].get("version"), 5)
        self.assertEqual(det[0].get("data_mask"), 6)

        with tempfile.TemporaryDirectory() as tmp:
            p_path = os.path.join(tmp, "ai_qr.png")
            poster.save(p_path)
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                frag = trace_region.trace_region(
                    p_path, 34, 34, 232, 232, mode="qr-reconstruct", fill="#111111", tolerance=0.1, smooth=False
                )
            self.assertIn("[QR Reconstruct PASS]", err_buf.getvalue())
            self.assertIn("style=square", err_buf.getvalue())
            self.assertIn('fill="#000000"', frag)
            self.assertIn('fill-rule="evenodd"', frag)
            # Strictly orthogonal M/H/V/Z path — zero diagonal L bevel segments
            d_match = re.search(r'\bd="([^"]+)"', frag)
            self.assertIsNotNone(d_match)
            d_str = d_match.group(1)  # type: ignore[union-attr]
            self.assertIn("H", d_str)
            self.assertIn("V", d_str)
            self.assertNotIn("L", d_str)

    def test_qr_reconstruct_styled_dots_brand_color_and_center_logo(self) -> None:
        if inspect_image._get_zxing() is None:
            self.skipTest("zxing-cpp not installed")
        import zxingcpp  # type: ignore[import-not-found]

        payload = "https://example.com/branded-qr-v122"
        bc = zxingcpp.create_barcode(payload, zxingcpp.BarcodeFormat.QRCode, ec_level="H")
        mat = np.array(bc.to_image(scale=1, add_quiet_zones=False)) < 128
        n = mat.shape[0]
        cell = 10
        pad = 30
        size = n * cell + 2 * pad
        finder = trace_region._finder_pattern_mask(n)

        # 1. Brand-blue (#1e40af) circular-dot QR code
        dot_im = Image.new("RGB", (size, size), (255, 255, 255))
        d_dot = ImageDraw.Draw(dot_im)
        brand_blue = (30, 64, 175)
        for r in range(n):
            for c in range(n):
                if not mat[r, c]:
                    continue
                x0, y0 = pad + c * cell, pad + r * cell
                if finder[r, c]:
                    d_dot.rectangle((x0, y0, x0 + cell - 1, y0 + cell - 1), fill=brand_blue)
                else:
                    d_dot.ellipse((x0 + 1, y0 + 1, x0 + cell - 2, y0 + cell - 2), fill=brand_blue)

        err_dot = io.StringIO()
        with contextlib.redirect_stderr(err_dot):
            frag_dot = trace_region.reconstruct_qr_region(dot_im.convert("RGBA"), 0, 0, group_id="blue-dot-qr")
        self.assertIn("[QR Reconstruct PASS]", err_dot.getvalue())
        self.assertIn("style=dot", err_dot.getvalue())
        self.assertIn("#1e40af", frag_dot.lower())
        self.assertIn("a", frag_dot)  # circular arc path commands

        # 2. Branded square QR with white backing pad + terracotta center brand logo
        logo_im = Image.new("RGB", (size, size), (255, 255, 255))
        d_logo = ImageDraw.Draw(logo_im)
        for r in range(n):
            for c in range(n):
                if not mat[r, c]:
                    continue
                x0, y0 = pad + c * cell, pad + r * cell
                d_logo.rectangle((x0, y0, x0 + cell - 1, y0 + cell - 1), fill=(0, 0, 0))
        mid = size // 2
        d_logo.rectangle((mid - 38, mid - 38, mid + 38, mid + 38), fill=(255, 255, 255))
        d_logo.ellipse((mid - 26, mid - 26, mid + 26, mid + 26), fill=(217, 119, 87))

        err_logo = io.StringIO()
        with contextlib.redirect_stderr(err_logo):
            frag_logo = trace_region.reconstruct_qr_region(logo_im.convert("RGBA"), 0, 0, group_id="branded-qr")
        self.assertIn("[QR Reconstruct PASS]", err_logo.getvalue())
        self.assertNotIn("center_logo=none", err_logo.getvalue())
        self.assertIn("branded-qr-logo", frag_logo)
        # Surrounding QR modules stay crisp black #000000 while center terracotta logo is preserved
        self.assertIn('fill="#000000"', frag_logo)

    def test_local_image_auto_data_uri_inlining_and_missing_file_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_dir = os.path.join(tmp, "assets")
            os.makedirs(img_dir, exist_ok=True)
            hero_png = os.path.join(img_dir, "hero_opaque.png")
            Image.new("RGB", (64, 48), (40, 120, 200)).save(hero_png)

            raw_svg = os.path.join(tmp, "track_c_raw.svg")
            with open(raw_svg, "w", encoding="utf-8") as f:
                f.write(
                    '<svg xmlns="http://www.w3.org/2000/svg" width="50mm" height="50mm" viewBox="0 0 200 200">\n'
                    '  <rect x="0" y="0" width="200" height="200" fill="#0f172a"/>\n'
                    '  <image href="assets/hero_opaque.png" x="20" y="20" width="64" height="48"/>\n'
                    f'  <image href="{hero_png}" x="100" y="100" width="64" height="48"/>\n'
                    "</svg>\n"
                )

            fin_out = io.StringIO()
            with mock.patch.object(sys, "argv", ["finalize_svg.py", raw_svg]), contextlib.redirect_stdout(fin_out):
                finalize_svg.main()
            self.assertIn("[Image Embed] Inlined 2 local <image> asset(s)", fin_out.getvalue())

            bleed_svg = os.path.join(tmp, "track_c_print_bleed.svg")
            with open(bleed_svg, encoding="utf-8") as f:
                bleed_text = f.read()
            self.assertFalse(assemble_svg.has_local_images(bleed_text))
            self.assertEqual(bleed_text.count("data:image/png;base64,"), 2)

            # Missing referenced local image MUST fail loudly
            broken_svg = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
                '<image href="assets/missing_hero.png" x="0" y="0" width="50" height="50"/></svg>'
            )
            with self.assertRaises(SystemExit) as ctx:
                assemble_svg.inline_local_images(broken_svg, tmp)
            self.assertIn("[Image Embed FAIL]", str(ctx.exception))

    def test_container_group_excluded_and_low_contrast_grid_calibration(self) -> None:
        # 1. Outer layout containers must NOT be reported as traced groups
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000">'
            '<g id="poster-content" transform="translate(0,70.4)">'
            '<g id="layer-bg" transform="translate(0,0)"><path d="M0,0 L1000,0 L1000,1000 L0,1000 Z"/></g>'
            '<g id="brand-icon" transform="translate(80,90)"><path d="M0,0 L40,0 L40,40 L0,40 Z"/></g>'
            "</g></svg>"
        )
        boxes = finalize_svg.extract_traced_group_boxes(svg)
        self.assertEqual(len(boxes), 1)
        self.assertEqual(boxes[0][0], "translate(80,90)")

        # 2. Visually near-identical low-contrast dark grid around artwork avoids P95Shift/SSIM false alarms
        bg_src = Image.new("RGB", (320, 320), (15, 23, 42))
        d_s = ImageDraw.Draw(bg_src)
        for g in range(0, 320, 32):
            d_s.line((g, 0, g, 320), fill=(26, 38, 62), width=1)
            d_s.line((0, g, 320, g), fill=(26, 38, 62), width=1)
        d_s.rounded_rectangle((90, 90, 230, 230), radius=12, fill=(217, 119, 87))

        bg_ren = Image.new("RGB", (320, 320), (15, 23, 42))
        d_r = ImageDraw.Draw(bg_ren)
        for g in range(2, 320, 32):  # 2 px subtle grid offset, visually near-identical (MAE ~ 1.0)
            d_r.line((g, 0, g, 320), fill=(24, 36, 58), width=1)
            d_r.line((0, g, 320, g), fill=(24, 36, 58), width=1)
        d_r.rounded_rectangle((90, 90, 230, 230), radius=12, fill=(217, 119, 87))

        res_grid = verify_print.verify_rendered_pair(bg_src, bg_ren, profile="svg", check_qr=False)
        self.assertTrue(bool(res_grid["passed"]), f"Low-contrast grid should not false-fail: {res_grid['issues']}")


if __name__ == "__main__":
    unittest.main()
