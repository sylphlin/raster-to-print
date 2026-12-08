"""Offline unit tests for raster-to-print scripts."""

import os
import sys
import tempfile
import unittest
from unittest import mock

import pikepdf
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


class TestAdaptiveTiling(unittest.TestCase):
    """Verify tile grid math and gutter energy validation prevent text splitting."""

    def test_tall_poster_and_bleed_width_stay_single_column(self) -> None:
        # 5417x13543 poster and its bleed-expanded 5665x13791 canvas both keep cols=1
        self.assertEqual(inspect_image.compute_tile_grid(5417, 13543), (1, 3))
        self.assertEqual(inspect_image.compute_tile_grid(5665, 13791), (1, 3))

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

    def test_add_bleed_and_marks_returns_pre_bleed_trim_size(self) -> None:
        sample_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="458.64mm" height="1146.64mm" '
            'viewBox="0 0 5417 13543"><rect x="0" y="0" width="5417" height="13543" fill="#ffffff"/></svg>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            in_svg = os.path.join(tmp, "in.svg")
            out_svg = os.path.join(tmp, "out.svg")
            with open(in_svg, "w", encoding="utf-8") as f:
                f.write(sample_svg)
            trim_vw, trim_vh = finalize_svg.add_bleed_and_marks(in_svg, out_svg, 3.0, True, 300.0)
            self.assertAlmostEqual(trim_vw, 5417.0)
            self.assertAlmostEqual(trim_vh, 13543.0)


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
