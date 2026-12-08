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

NON_TEXT_FONT_PATTERNS = (
    "symbol",
    "emoji",
    "math",
    "wingding",
    "dingbat",
    "ornament",
    "webding",
    "lastresort",
)

BOLD_FILENAME_MARKERS = ("bold", "heavy", "black", "semibold", "demibold", "extrabold")

PREFERRED_CJK_BOLD_PATTERNS = [
    "NotoSansCJKsc-Bold",
    "NotoSansCJKtc-Bold",
    "NotoSansCJKjp-Bold",
    "NotoSansCJKkr-Bold",
    "NotoSansCJK-Bold",
    "NotoSansSC-Bold",
    "NotoSansTC-Bold",
    "NotoSansJP-Bold",
    "NotoSansKR-Bold",
    "SourceHanSansSC-Bold",
    "SourceHanSansCN-Bold",
    "SourceHanSansTC-Bold",
    "SourceHanSansJP-Bold",
    "SourceHanSansKR-Bold",
    "NotoSansCJK",
    "NotoSansSC",
    "SourceHanSans",
    "PingFang",
    "Hiragino",
    "AppleSDGothicNeo",
    "WenQuanYi",
    "Arial Unicode",
]

PREFERRED_CJK_PATTERNS = [
    "NotoSansCJKsc-Regular",
    "NotoSansCJKtc-Regular",
    "NotoSansCJKjp-Regular",
    "NotoSansCJKkr-Regular",
    "NotoSansCJK-Regular",
    "NotoSansSC-Regular",
    "NotoSansTC-Regular",
    "NotoSansJP-Regular",
    "NotoSansKR-Regular",
    "SourceHanSansSC-Regular",
    "SourceHanSansTC-Regular",
    "SourceHanSansJP-Regular",
    "SourceHanSansKR-Regular",
    "NotoSansCJK",
    "NotoSansSC",
    "SourceHanSans",
    "PingFang",
    "Hiragino",
    "AppleSDGothicNeo",
    "WenQuanYi",
    "Arial Unicode",
]

PREFERRED_LATIN_PATTERNS = [
    "Inter-Regular",
    "Inter",
    "Roboto-Regular",
    "Roboto",
    "NotoSans-Regular",
    "HelveticaNeue",
    "LiberationSans-Regular",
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

# Script-specific marker sets for CJK font selection (mutually exclusive TC vs SC forms)
TC_MARKERS = set(
    "體臺灣國會與為這來時點經發業對開學關門問間車電語說讀買賣讓給從進運選還畫圖書寫廣應實線網設製產質標準機構數據訊號"
)
SC_MARKERS = set(
    "体湾国会与为这来时点经发业对开学习关门问间车电语说读买卖让给从进运选还画图书写广应实线网设产质标准机构数据讯号简"
)

SCRIPT_PROBE_CHARS = {
    "sc": "中国的人文",
    "tc": "臺灣國語文",
    "ja": "日本の文字あア",
    "ko": "한국어문자가",
}

FONT_CACHE_DIR = os.path.expanduser("~/.cache/raster-to-print/fonts")
NOTO_CJK_FALLBACK_URLS_BY_SCRIPT = {
    "sc": {
        "NotoSansCJKsc-Regular.otf": "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Regular.otf",
        "NotoSansCJKsc-Bold.otf": "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Bold.otf",
    },
    "tc": {
        "NotoSansCJKtc-Regular.otf": "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/TraditionalChinese/NotoSansCJKtc-Regular.otf",
        "NotoSansCJKtc-Bold.otf": "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/TraditionalChinese/NotoSansCJKtc-Bold.otf",
    },
    "ja": {
        "NotoSansCJKjp-Regular.otf": "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/Japanese/NotoSansCJKjp-Regular.otf",
        "NotoSansCJKjp-Bold.otf": "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/Japanese/NotoSansCJKjp-Bold.otf",
    },
    "ko": {
        "NotoSansCJKkr-Regular.otf": "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/Korean/NotoSansCJKkr-Regular.otf",
        "NotoSansCJKkr-Bold.otf": "https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/Korean/NotoSansCJKkr-Bold.otf",
    },
}
NOTO_CJK_FALLBACK_URLS = NOTO_CJK_FALLBACK_URLS_BY_SCRIPT["sc"]


def is_non_text_font(path: str) -> bool:
    """Return True if the font filename matches a symbol, emoji, or math font."""
    name_low = os.path.basename(path).lower()
    return any(pat in name_low for pat in NON_TEXT_FONT_PATTERNS)


def extract_non_ascii_chars(svg_text: str) -> set[int]:
    """Collect unique non-ASCII codepoints inside SVG <text> elements."""
    cps: set[int] = set()
    for m in re.finditer(r"<text\b[^>]*>([\s\S]*?)</text>", svg_text):
        plain = html.unescape(re.sub(r"<[^>]+>", "", m.group(1)))
        for ch in plain:
            if ord(ch) > 127 and not ch.isspace():
                cps.add(ord(ch))
    return cps


def filter_cjk_codepoints(codepoints: set[int]) -> set[int]:
    """Keep codepoints in CJK, Kana, and Hangul Unicode blocks."""
    out: set[int] = set()
    for cp in codepoints:
        if (
            0x3000 <= cp <= 0x30FF
            or 0x3130 <= cp <= 0x318F
            or 0x3400 <= cp <= 0x4DBF
            or 0x4E00 <= cp <= 0x9FFF
            or 0xAC00 <= cp <= 0xD7AF
            or 0x1100 <= cp <= 0x11FF
            or 0xF900 <= cp <= 0xFAFF
            or 0xFF00 <= cp <= 0xFFEF
        ):
            out.add(cp)
    return out


def detect_cjk_script(codepoints: set[int]) -> str:
    """Detect primary CJK script ('ko', 'ja', 'tc', or 'sc') from codepoints."""
    if any(0xAC00 <= cp <= 0xD7AF or 0x1100 <= cp <= 0x11FF or 0x3130 <= cp <= 0x318F for cp in codepoints):
        return "ko"
    if any(0x3040 <= cp <= 0x30FF or 0xFF65 <= cp <= 0xFF9F for cp in codepoints):
        return "ja"
    tc_hits = sum(1 for cp in codepoints if chr(cp) in TC_MARKERS)
    sc_hits = sum(1 for cp in codepoints if chr(cp) in SC_MARKERS)
    if tc_hits > sc_hits:
        return "tc"
    return "sc"


def get_cjk_patterns(script: str, bold: bool = False) -> list[str]:
    """Return ordered font filename prefixes for the target CJK script and weight."""
    spec = {
        "sc": ("sc", "SC", "SC", ["SourceHanSansCN", "PingFang", "Hiragino Sans GB", "WenQuanYi"]),
        "tc": ("tc", "TC", "TC", ["SourceHanSansTW", "SourceHanSansHK", "PingFang", "STHeiti", "Hiragino"]),
        "ja": ("jp", "JP", "JP", ["Hiragino Sans", "Hiragino Kaku Gothic", "YuGothic", "IPAexGothic", "IPAGothic"]),
        "ko": ("kr", "KR", "KR", ["AppleSDGothicNeo", "NanumGothic", "Malgun", "UnDotum"]),
    }
    noto_tag, sans_tag, source_tag, locals_list = spec.get(script, spec["sc"])
    weight = "Bold" if bold else "Regular"
    other_tags = [t for t in ("sc", "tc", "jp", "kr") if t != noto_tag]
    return [
        f"NotoSansCJK{noto_tag}-{weight}",
        f"NotoSansCJK-{weight}",
        f"NotoSans{sans_tag}-{weight}",
        f"SourceHanSans{source_tag}-{weight}",
        *[f"NotoSansCJK{t}-{weight}" for t in other_tags],
        *locals_list,
        f"NotoSansCJK{noto_tag}",
        "NotoSansCJK",
        f"NotoSans{sans_tag}",
        "SourceHanSans",
        "Arial Unicode",
    ]


def collect_font_files() -> list[str]:
    """Collect sorted TTF/OTF/TTC font files across standard Linux and macOS font dirs."""
    candidates: list[str] = []
    for root in [*DEFAULT_FONT_SEARCH_DIRS, FONT_CACHE_DIR]:
        if not os.path.isdir(root):
            continue
        for ext in ("*.ttf", "*.otf", "*.ttc"):
            candidates.extend(glob.glob(os.path.join(root, "**", ext), recursive=True))
    return sorted(set(candidates))


def font_coverage_ratio(path: str, codepoints: set[int]) -> float:
    """Return the fraction of codepoints present in the font cmap (0.0 for symbol fonts)."""
    if not codepoints or is_non_text_font(path):
        return 0.0
    try:
        tt = TTFont(path, fontNumber=0, lazy=True)
        cmap = tt.getBestCmap() or {}
        tt.close()
        covered = sum(1 for cp in codepoints if cp in cmap)
        return covered / len(codepoints)
    except Exception:
        return 0.0


def font_supports_cjk(
    path: str,
    codepoints: set[int] | None = None,
    script: str = "sc",
    min_coverage: float = 0.90,
) -> bool:
    """Verify the font covers the target SVG codepoints (or script probe chars) without symbol fonts."""
    if is_non_text_font(path):
        return False
    if codepoints:
        return font_coverage_ratio(path, codepoints) >= min_coverage
    probe = {ord(ch) for ch in SCRIPT_PROBE_CHARS.get(script, SCRIPT_PROBE_CHARS["sc"])}
    return font_coverage_ratio(path, probe) >= 1.0


def ensure_cached_noto_cjk(script: str = "sc") -> tuple[str | None, str | None]:
    """Download open-source Noto Sans CJK (Regular/Bold) for the script into local cache."""
    os.makedirs(FONT_CACHE_DIR, exist_ok=True)
    url_map = NOTO_CJK_FALLBACK_URLS_BY_SCRIPT.get(script, NOTO_CJK_FALLBACK_URLS_BY_SCRIPT["sc"])
    paths: list[str | None] = []
    for fname, url in url_map.items():
        dest = os.path.join(FONT_CACHE_DIR, fname)
        if not os.path.exists(dest):
            try:
                print(f"[Font Fallback] Downloading {fname} to {FONT_CACHE_DIR}...")
                urllib.request.urlretrieve(url, dest)
            except Exception as exc:
                print(f"[Font Fallback] Could not download {fname}: {exc}")
                paths.append(None)
                continue
        paths.append(dest if font_supports_cjk(dest, script=script) else None)
    return paths[0], paths[1] or paths[0]


def find_system_font(
    candidates: list[str],
    patterns: list[str],
    require_cjk: bool = False,
    required_codepoints: set[int] | None = None,
    script: str = "sc",
    want_bold: bool = False,
) -> str | None:
    """Find the best matching non-italic, non-symbol font from pre-scanned candidates."""
    def _eligible(path: str, allow_bold_name: bool) -> bool:
        name_low = os.path.basename(path).lower()
        if "italic" in name_low or "oblique" in name_low or is_non_text_font(path):
            return False
        if not want_bold and not allow_bold_name and any(b in name_low for b in BOLD_FILENAME_MARKERS):
            return False
        return True

    def _matches_coverage(path: str) -> bool:
        if not require_cjk:
            return True
        return font_supports_cjk(path, codepoints=required_codepoints, script=script)

    for allow_bold_name in (False, True) if not want_bold else (True,):
        for pat in patterns:
            pat_low = pat.lower()
            for path in candidates:
                if not _eligible(path, allow_bold_name):
                    continue
                if os.path.basename(path).lower().startswith(pat_low) and _matches_coverage(path):
                    return path

    if require_cjk:
        for allow_bold_name in (False, True) if not want_bold else (True,):
            for path in candidates:
                if _eligible(path, allow_bold_name) and _matches_coverage(path):
                    return path
        return None

    for path in candidates:
        if _eligible(path, allow_bold_name=True):
            return path
    return candidates[0] if candidates else None


def resolve_fonts_for_svg(
    raw_svg: str,
    explicit_cjk: str | None = None,
    explicit_latin: str | None = None,
    candidates: list[str] | None = None,
) -> tuple[str, str, str, str]:
    """Resolve (cjk_reg, cjk_bold, latin_reg, latin_bold) using actual SVG text coverage."""
    non_ascii = extract_non_ascii_chars(raw_svg)
    cjk_cps = filter_cjk_codepoints(non_ascii)
    script = detect_cjk_script(cjk_cps) if cjk_cps else "sc"

    if candidates is None:
        candidates = [] if (explicit_cjk and explicit_latin) else collect_font_files()

    latin_reg = explicit_latin or find_system_font(candidates, PREFERRED_LATIN_PATTERNS, want_bold=False)
    latin_bold = explicit_latin or find_system_font(candidates, PREFERRED_LATIN_BOLD_PATTERNS, want_bold=True) or latin_reg

    if explicit_cjk:
        cjk_reg = explicit_cjk
        cjk_bold = explicit_cjk
    else:
        reg_pats = get_cjk_patterns(script, bold=False)
        bold_pats = get_cjk_patterns(script, bold=True)
        cjk_reg = find_system_font(
            candidates, reg_pats, require_cjk=True, required_codepoints=cjk_cps or None, script=script, want_bold=False
        )
        cjk_bold = (
            find_system_font(
                candidates, bold_pats, require_cjk=True, required_codepoints=cjk_cps or None, script=script, want_bold=True
            )
            or cjk_reg
        )
        if not cjk_reg and cjk_cps:
            cjk_reg, cjk_bold = ensure_cached_noto_cjk(script=script)
        if not cjk_reg and not cjk_cps:
            cjk_reg = latin_reg
            cjk_bold = latin_bold or latin_reg

    latin_reg = latin_reg or cjk_reg
    latin_bold = latin_bold or latin_reg

    if not cjk_reg:
        raise SystemExit(
            f"No CJK font found for script '{script}' and auto-download failed. "
            "Install fonts-noto-cjk (Linux) or pass --cjk-font /path/to/font.ttf"
        )

    assert cjk_bold and latin_reg and latin_bold
    print(f"Using CJK ({script}) regular: {cjk_reg} | bold: {cjk_bold}")
    print(f"Using Latin regular: {latin_reg} | bold: {latin_bold}")
    return cjk_reg, cjk_bold, latin_reg, latin_bold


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

    with open(args.input_svg, encoding="utf-8") as f:
        raw_svg = f.read()

    cjk_reg, cjk_bold, latin_reg, latin_bold = resolve_fonts_for_svg(
        raw_svg, args.cjk_font, args.latin_font
    )
    outline_svg(args.input_svg, args.output_svg or args.input_svg, cjk_reg, cjk_bold, latin_reg, latin_bold)


if __name__ == "__main__":
    main()
