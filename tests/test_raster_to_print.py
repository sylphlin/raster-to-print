"""Offline unit tests for raster-to-print scripts."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

import pikepdf
import resvg_py
from PIL import Image, ImageDraw

SCRIPTS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "skills", "raster-to-print", "scripts")
)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import export_cmyk_pdf  # noqa: E402
import finalize_svg  # noqa: E402
import inspect_image  # noqa: E402
import outline_svg_text  # noqa: E402
import trace_region  # noqa: E402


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
            tiles = inspect_image.slice_image_tiles(
                img, out_dir=tmp, prefix="poster", grid_override=(2, 3)
            )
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
        fg_mask, _bg_rgb, _thr, is_trans = trace_region.extract_bg_and_mask(crop)
        self.assertFalse(is_trans)
        self.assertLess(float(fg_mask.mean()), 0.25)

        stderr_buf = io.StringIO()
        with contextlib.redirect_stderr(stderr_buf):
            traced_g = trace_region.trace_vtracer(crop, offset_x=20, offset_y=10, max_colors=4)

        self.assertTrue(traced_g.startswith('<g transform="translate(20,10) scale(0.2500)">'))
        self.assertIn("[Logo Fidelity PASS]", stderr_buf.getvalue())

        _mask, bg_rgb, thr, is_trans = trace_region.extract_bg_and_mask(crop)
        metrics = trace_region.verify_trace_fidelity(crop, traced_g, 20, 10, bg_rgb, thr, is_trans)
        self.assertIsNotNone(metrics)
        assert metrics is not None
        self.assertGreaterEqual(float(metrics["iou"]), 0.90)
        self.assertGreaterEqual(float(metrics["area_ratio"]), 0.92)
        self.assertLessEqual(float(metrics["area_ratio"]), 1.08)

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
        fg_mask, _bg, _thr, is_trans = trace_region.extract_bg_and_mask(trans_crop)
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
        p_mask, _p_bg, _p_thr, p_trans = trace_region.extract_bg_and_mask(pastel_crop)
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
        _mask, bg_rgb, thr, is_trans = trace_region.extract_bg_and_mask(orig_img)

        # Deliberately corrupted trace: huge gray box covering almost the whole canvas
        bad_g = '<g transform="translate(0,0)"><path d="M5,5 L235,5 L235,115 L5,115 Z" fill="#555555"/></g>'
        metrics = trace_region.verify_trace_fidelity(orig_img, bad_g, 0, 0, bg_rgb, thr, is_trans)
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
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(stdout_buf), contextlib.redirect_stderr(stderr_buf):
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


if __name__ == "__main__":
    unittest.main()
