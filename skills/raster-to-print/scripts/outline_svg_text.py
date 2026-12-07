"""Convert all <text> elements in an SVG to pure vector <path> outlines (cross-platform).

Uses fonttools + uharfbuzz so it runs identically on Linux and macOS.
"""

import argparse
import glob
import html
import os
import re
import urllib.request
import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

DEFAULT_FONT_SEARCH_DIRS = [
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    os.path.expanduser("~/.fonts"),
    os.path.expanduser("~/.local/share/fonts"),
    "/System/Library/Fonts",
    "/Library/Fonts",
    os.path.expanduser("~/Library/Fonts"),
]

PREFERRED_CJK_BOLD_PATTERNS = [
    "NotoSansCJK-Bold",
    "NotoSansSC-Bold",
    "SourceHanSansSC-Bold",
    "SourceHanSansCN-Bold",
    "NotoSansCJK",
    "NotoSansSC",
    "SourceHanSans",
    "PingFang",
    "Hiragino",
    "WenQuanYi",
    "Arial Unicode",
]

PREFERRED_CJK_PATTERNS = [
    "NotoSansCJK-Regular",
    "NotoSansSC-Regular",
    "SourceHanSansSC-Regular",
    "NotoSansCJK",
    "NotoSansSC",
    "SourceHanSans",
    "PingFang",
    "Hiragino",
    "WenQuanYi",
    "Arial Unicode",
]

PREFERRED_LATIN_PATTERNS = [
    "Inter",
    "Roboto-Regular",
    "Roboto",
    "NotoSans-Regular",
    "HelveticaNeue",
    "LiberationSans",
    "DejaVuSans",
    "Arial",
]

PREFERRED_LATIN_BOLD_PATTERNS = [
    "Inter-Bold",
    "Roboto-Bold",
    "NotoSans-Bold",
    "HelveticaNeue",
    "LiberationSans-Bold",
    "DejaVuSans-Bold",
    "Arial-Bold",
]


FONT_CACHE_DIR = os.path.expanduser("~/.cache/raster-to-print/fonts")
NOTO_CJK_FALLBACK_URLS = {
    "NotoSansCJKsc-Regular.otf": "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Regular.otf",
    "NotoSansCJKsc-Bold.otf": "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Bold.otf",
}


def collect_font_files() -> list[str]:
    """Collect all TTF/OTF/TTC font files across standard Linux and macOS font dirs once."""
    candidates: list[str] = []
    for root in [*DEFAULT_FONT_SEARCH_DIRS, FONT_CACHE_DIR]:
        if not os.path.isdir(root):
            continue
        for ext in ("*.ttf", "*.otf", "*.ttc"):
            candidates.extend(glob.glob(os.path.join(root, "**", ext), recursive=True))
    return candidates


def font_supports_cjk(path: str) -> bool:
    """Verify the font cmap actually contains CJK ideographs (e.g. U+4E2D) to avoid tofu."""
    try:
        tt = TTFont(path, fontNumber=0, lazy=True)
        cmap = tt.getBestCmap() or {}
        tt.close()
        return 0x4E2D in cmap
    except Exception:
        return False


def ensure_cached_noto_cjk() -> tuple[str | None, str | None]:
    """Download open-source Noto Sans CJK (Regular/Bold) into local cache if no CJK font exists."""
    os.makedirs(FONT_CACHE_DIR, exist_ok=True)
    paths: list[str | None] = []
    for fname, url in NOTO_CJK_FALLBACK_URLS.items():
        dest = os.path.join(FONT_CACHE_DIR, fname)
        if not os.path.exists(dest):
            try:
                print(f"[Font Fallback] Downloading {fname} to {FONT_CACHE_DIR}...")
                urllib.request.urlretrieve(url, dest)
            except Exception as exc:
                print(f"[Font Fallback] Could not download {fname}: {exc}")
                paths.append(None)
                continue
        paths.append(dest if font_supports_cjk(dest) else None)
    return paths[0], paths[1] or paths[0]


def find_system_font(
    candidates: list[str], patterns: list[str], require_cjk: bool = False
) -> str | None:
    """Find the first matching non-italic font file from pre-scanned candidates."""
    for pat in patterns:
        pat_low = pat.lower()
        for path in candidates:
            name_low = os.path.basename(path).lower()
            if "italic" in name_low or "oblique" in name_low:
                continue
            if name_low.startswith(pat_low):
                if not require_cjk or font_supports_cjk(path):
                    return path
    if require_cjk:
        for path in candidates:
            if font_supports_cjk(path):
                return path
        return None
    return candidates[0] if candidates else None


def find_face_index(path: str, want_bold: bool) -> int:
    """Pick the best matching weight face index inside a TTC or single font file."""
    if not path.lower().endswith(".ttc"):
        return 0
    best_idx = 0
    best_diff = 9999
    target_weight = 700 if want_bold else 400
    for idx in range(12):
        try:
            tt = TTFont(path, fontNumber=idx, lazy=True)
            w = tt["OS/2"].usWeightClass if "OS/2" in tt else 400
            tt.close()
            diff = abs(w - target_weight)
            if diff < best_diff:
                best_diff = diff
                best_idx = idx
        except Exception:
            break
    return best_idx


class FontLoader:
    """Cache loaded TTFont and HarfBuzz fonts by (path, face_index)."""

    def __init__(self, cjk_reg: str, cjk_bold: str, latin_reg: str, latin_bold: str) -> None:
        self.cjk_reg = cjk_reg
        self.cjk_bold = cjk_bold
        self.latin_reg = latin_reg
        self.latin_bold = latin_bold
        self._cache: dict[tuple[str, int], tuple[TTFont, hb.Font]] = {}
        self._face_map: dict[tuple[str, bool], int] = {}

    def get(self, path: str, want_bold: bool) -> tuple[TTFont, hb.Font]:
        if (path, want_bold) not in self._face_map:
            self._face_map[(path, want_bold)] = find_face_index(path, want_bold)
        face_index = self._face_map[(path, want_bold)]
        key = (path, face_index)
        if key not in self._cache:
            tt = TTFont(path, fontNumber=face_index)
            blob = hb.Blob.from_file_path(path)
            face = hb.Face(blob, face_index)
            hb_font = hb.Font(face)
            self._cache[key] = (tt, hb_font)
        return self._cache[key]

    def pick_path(self, family_attr: str, want_bold: bool) -> str:
        low = family_attr.lower()
        if any(k in low for k in ("google sans", "helvetica", "arial", "inter", "roboto")):
            return self.latin_bold if want_bold else self.latin_reg
        return self.cjk_bold if want_bold else self.cjk_reg


def parse_attr(attrs: str, name: str) -> str | None:
    m = re.search(rf'{name}="([^"]*)"', attrs)
    return m.group(1) if m else None


def inherited_attr(prefix: str, attr_name: str) -> str | None:
    stack: list[str] = []
    for m in re.finditer(r"<(/?)g(\s[^>]*)?>", prefix):
        if m.group(1) == "/":
            if stack:
                stack.pop()
        else:
            stack.append(m.group(2) or "")
    for g_attrs in reversed(stack):
        val = parse_attr(g_attrs, attr_name)
        if val is not None:
            return val
    return None


def shape_and_draw(
    segments: list[tuple[str, str, str]],
    base_size: float,
    letter_spacing: float,
    anchor: str,
    x: float,
    y: float,
    opacity: str | None,
    loader: FontLoader,
    font_family: str,
) -> str:
    """Shape text segments with HarfBuzz and convert glyphs to SVG <path> tags."""
    shaped_runs: list[tuple[str, TTFont, list[tuple[int, float, float]]]] = []
    total_width = 0.0

    for text, fill, weight_str in segments:
        if not text:
            continue
        want_bold = weight_str in ("600", "700", "800", "900", "bold")
        font_path = loader.pick_path(font_family, want_bold)
        tt, hb_font = loader.get(font_path, want_bold)
        upem = tt["head"].unitsPerEm
        scale = base_size / upem

        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(hb_font, buf)
        infos = buf.glyph_infos
        positions = buf.glyph_positions
        glyphs: list[tuple[int, float, float]] = []
        for info, pos in zip(infos, positions, strict=True):
            adv = pos.x_advance * scale + letter_spacing
            glyphs.append((info.codepoint, total_width + pos.x_offset * scale, pos.y_offset * scale))
            total_width += adv
        shaped_runs.append((fill, tt, glyphs))

    start_x = x
    if anchor == "middle":
        start_x -= total_width / 2.0
    elif anchor == "end":
        start_x -= total_width

    fill_order: list[str] = []
    paths_by_fill: dict[str, list[str]] = {}

    for fill, tt, glyphs in shaped_runs:
        if fill == "none":
            continue
        glyph_set = tt.getGlyphSet()
        glyph_names = tt.getGlyphOrder()
        scale = base_size / tt["head"].unitsPerEm
        if fill not in paths_by_fill:
            fill_order.append(fill)
            paths_by_fill[fill] = []
        for gid, gx, gy in glyphs:
            if gid >= len(glyph_names):
                continue
            gname = glyph_names[gid]
            pen = SVGPathPen(glyph_set)
            tpen = TransformPen(pen, (scale, 0, 0, -scale, start_x + gx, y - gy))
            glyph_set[gname].draw(tpen)
            cmd = pen.getCommands()
            if cmd:
                paths_by_fill[fill].append(cmd)

    op_attr = f' opacity="{opacity}"' if opacity else ""
    out_tags = []
    for fcolor in fill_order:
        combined = "".join(paths_by_fill[fcolor])
        if combined:
            out_tags.append(f'<path d="{combined}" fill="{fcolor}"{op_attr}/>')
    return "\n    ".join(out_tags)


def outline_svg(
    input_svg: str,
    output_svg: str,
    cjk_reg: str,
    cjk_bold: str,
    latin_reg: str,
    latin_bold: str,
) -> None:
    """Replace all <text> tags in input_svg with pure vector <path> outlines."""
    with open(input_svg, encoding="utf-8") as f:
        svg = f.read()

    loader = FontLoader(cjk_reg, cjk_bold, latin_reg, latin_bold)
    text_pattern = re.compile(r"<text\s+([^>]*)>([\s\S]*?)</text>")
    tspan_pattern = re.compile(r"<tspan([^>]*)>([\s\S]*?)</tspan>")

    matches = list(text_pattern.finditer(svg))
    print(f"Found <text> elements: {len(matches)}")

    result = svg
    for m in reversed(matches):
        attrs = m.group(1)
        body = m.group(2)
        prefix = result[: m.start()]

        x = float(parse_attr(attrs, "x") or 0)
        y = float(parse_attr(attrs, "y") or 0)
        anchor = parse_attr(attrs, "text-anchor") or "start"
        base_size = float(parse_attr(attrs, "font-size") or inherited_attr(prefix, "font-size") or 100)
        base_weight = parse_attr(attrs, "font-weight") or inherited_attr(prefix, "font-weight") or "400"
        base_fill = parse_attr(attrs, "fill") or inherited_attr(prefix, "fill") or "#000000"
        opacity = parse_attr(attrs, "opacity")
        letter_spacing = float(parse_attr(attrs, "letter-spacing") or 0)
        font_family = parse_attr(attrs, "font-family") or inherited_attr(prefix, "font-family") or ""

        segments: list[tuple[str, str, str]] = []
        tspans = list(tspan_pattern.finditer(body))
        if not tspans:
            segments.append((html.unescape(body.strip()), base_fill, base_weight))
        else:
            cursor = 0
            for tm in tspans:
                if tm.start() > cursor:
                    between = re.sub(r"\s+", " ", body[cursor : tm.start()])
                    if between and between != " ":
                        segments.append((html.unescape(between), base_fill, base_weight))
                    elif between == " " and segments:
                        segments.append((" ", base_fill, base_weight))
                t_attrs = tm.group(1)
                t_text = html.unescape(tm.group(2))
                t_fill = parse_attr(t_attrs, "fill") or base_fill
                t_weight = parse_attr(t_attrs, "font-weight") or base_weight
                segments.append((t_text, t_fill, t_weight))
                cursor = tm.end()
            if cursor < len(body):
                tail = body[cursor:].replace("\n", "").strip()
                if tail:
                    segments.append((html.unescape(tail), base_fill, base_weight))

        replacement = shape_and_draw(
            segments, base_size, letter_spacing, anchor, x, y, opacity, loader, font_family
        )
        result = result[: m.start()] + replacement + result[m.end() :]

    with open(output_svg, "w", encoding="utf-8") as f:
        f.write(result)
    print(f"Outlined all text to {output_svg}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert SVG <text> elements to vector <path> outlines.")
    parser.add_argument("input_svg", help="Input SVG file path")
    parser.add_argument("output_svg", nargs="?", default=None, help="Output SVG file path (defaults to overwrite input)")
    parser.add_argument("--cjk-font", default=None, help="Path to CJK TTF/OTF/TTC font file")
    parser.add_argument("--latin-font", default=None, help="Path to Latin TTF/OTF/TTC font file")
    args = parser.parse_args()

    candidates = [] if (args.cjk_font and args.latin_font) else collect_font_files()
    cjk_reg = args.cjk_font or find_system_font(candidates, PREFERRED_CJK_PATTERNS, require_cjk=True)
    cjk_bold = args.cjk_font or find_system_font(candidates, PREFERRED_CJK_BOLD_PATTERNS, require_cjk=True) or cjk_reg
    if not cjk_reg:
        cjk_reg, cjk_bold = ensure_cached_noto_cjk()
    latin_reg = args.latin_font or find_system_font(candidates, PREFERRED_LATIN_PATTERNS) or cjk_reg
    latin_bold = args.latin_font or find_system_font(candidates, PREFERRED_LATIN_BOLD_PATTERNS) or latin_reg
    if not cjk_reg:
        raise SystemExit(
            "No CJK font found and auto-download failed. "
            "Install fonts-noto-cjk (Linux) or pass --cjk-font /path/to/font.ttf"
        )

    print(f"Using CJK regular: {cjk_reg} | bold: {cjk_bold}")
    print(f"Using Latin regular: {latin_reg} | bold: {latin_bold}")
    outline_svg(args.input_svg, args.output_svg or args.input_svg, cjk_reg, cjk_bold, latin_reg, latin_bold)


if __name__ == "__main__":
    main()
