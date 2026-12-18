"""Convert all <text> elements in an SVG to pure vector <path> outlines (cross-platform).

Uses fonttools + uharfbuzz so it runs identically on Linux and macOS.
"""

import argparse
import glob
import html
import os
import re
import unicodedata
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

PREFERRED_LATIN_SERIF_PATTERNS = [
    "NotoSerif-Regular",
    "NotoSerif",
    "Georgia",
    "LiberationSerif-Regular",
    "LiberationSerif",
    "DejaVuSerif",
    "Times",
]

PREFERRED_LATIN_SERIF_BOLD_PATTERNS = [
    "NotoSerif-Bold",
    "Georgia Bold",
    "Georgia-Bold",
    "LiberationSerif-Bold",
    "DejaVuSerif-Bold",
    "Times-Bold",
]

# Script-specific marker sets for CJK font selection (mutually exclusive TC vs SC forms)
TC_MARKERS = set(
    "體臺灣國會與為這來時點經發業對開學關門問間車電語說讀買賣讓給從進運選還畫圖書寫廣應實線網設製產質標準機構數據訊號轉換處無專業藝術區際優勢頭條樣顏動顯紙張節"
)
SC_MARKERS = set(
    "体湾国会与为这来时点经发业对开学习关门问间车电语说读买卖让给从进运选还画图书写广应实线网设产质标准机构数据讯号简转换处无专业艺术区际优势头条样颜动显纸张节"
)

CJK_VARIANT_ALIASES = {
    "auto": "auto",
    "sc": "sc",
    "zh-cn": "sc",
    "zh-hans": "sc",
    "tc": "tc",
    "tw": "tc",
    "hk": "tc",
    "zh-tw": "tc",
    "zh-hk": "tc",
    "zh-hant": "tc",
    "jp": "ja",
    "ja": "ja",
    "ja-jp": "ja",
    "kr": "ko",
    "ko": "ko",
    "ko-kr": "ko",
}

FALLBACK_SYSTEM_FONT_PREFS = (
    "dejavusans",
    "notosans",
    "liberationsans",
    "arial unicode",
    "freesans",
    "notosanssymbols",
    "notosanscjk",
    "pingfang",
    "hiragino",
    "applesdgothicneo",
    "arial",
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
NOTO_SERIF_CJK_FALLBACK_URLS_BY_SCRIPT = {
    "sc": {
        "NotoSerifCJKsc-Regular.otf": "https://github.com/notofonts/noto-cjk/raw/main/Serif/OTF/SimplifiedChinese/NotoSerifCJKsc-Regular.otf",
        "NotoSerifCJKsc-Bold.otf": "https://github.com/notofonts/noto-cjk/raw/main/Serif/OTF/SimplifiedChinese/NotoSerifCJKsc-Bold.otf",
    },
    "tc": {
        "NotoSerifCJKtc-Regular.otf": "https://github.com/notofonts/noto-cjk/raw/main/Serif/OTF/TraditionalChinese/NotoSerifCJKtc-Regular.otf",
        "NotoSerifCJKtc-Bold.otf": "https://github.com/notofonts/noto-cjk/raw/main/Serif/OTF/TraditionalChinese/NotoSerifCJKtc-Bold.otf",
    },
    "ja": {
        "NotoSerifCJKjp-Regular.otf": "https://github.com/notofonts/noto-cjk/raw/main/Serif/OTF/Japanese/NotoSerifCJKjp-Regular.otf",
        "NotoSerifCJKjp-Bold.otf": "https://github.com/notofonts/noto-cjk/raw/main/Serif/OTF/Japanese/NotoSerifCJKjp-Bold.otf",
    },
    "ko": {
        "NotoSerifCJKkr-Regular.otf": "https://github.com/notofonts/noto-cjk/raw/main/Serif/OTF/Korean/NotoSerifCJKkr-Regular.otf",
        "NotoSerifCJKkr-Bold.otf": "https://github.com/notofonts/noto-cjk/raw/main/Serif/OTF/Korean/NotoSerifCJKkr-Bold.otf",
    },
}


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


def normalize_cjk_variant(variant: str | None) -> str:
    """Normalize CLI or XML lang CJK variant tag into 'auto', 'sc', 'tc', 'ja', or 'ko'."""
    if not variant:
        return "auto"
    key = variant.strip().lower().replace("_", "-")
    if key in CJK_VARIANT_ALIASES:
        return CJK_VARIANT_ALIASES[key]
    if key.startswith("zh-hant") or key.startswith("zh-tw") or key.startswith("zh-hk"):
        return "tc"
    if key.startswith("zh-hans") or key.startswith("zh-cn") or key.startswith("zh-sg"):
        return "sc"
    if key.startswith("ja"):
        return "ja"
    if key.startswith("ko"):
        return "ko"
    return "auto"


def detect_cjk_script(codepoints: set[int]) -> str:
    """Detect primary CJK script ('ko', 'ja', 'tc', or 'sc') from codepoints."""
    if any(0xAC00 <= cp <= 0xD7AF or 0x1100 <= cp <= 0x11FF or 0x3130 <= cp <= 0x318F for cp in codepoints):
        return "ko"
    # Match Hiragana and Katakana letters only; exclude U+30FB ('・') and U+30FC ('ー') used in TC/SC copy
    if any(0x3041 <= cp <= 0x3096 or 0x30A1 <= cp <= 0x30FA or 0xFF66 <= cp <= 0xFF9F for cp in codepoints):
        return "ja"
    tc_hits = sum(1 for cp in codepoints if chr(cp) in TC_MARKERS)
    sc_hits = sum(1 for cp in codepoints if chr(cp) in SC_MARKERS)
    if tc_hits > sc_hits:
        return "tc"
    return "sc"


def detect_present_cjk_scripts(codepoints: set[int], primary_script: str) -> set[str]:
    """Return all distinct CJK scripts present in codepoints (supports multilingual ko/ja/tc/sc posters)."""
    scripts: set[str] = set()
    if any(0xAC00 <= cp <= 0xD7AF or 0x1100 <= cp <= 0x11FF or 0x3130 <= cp <= 0x318F for cp in codepoints):
        scripts.add("ko")
    if any(0x3041 <= cp <= 0x3096 or 0x30A1 <= cp <= 0x30FA or 0xFF66 <= cp <= 0xFF9F for cp in codepoints):
        scripts.add("ja")
    if any(0x3400 <= cp <= 0x4DBF or 0x4E00 <= cp <= 0x9FFF or 0xF900 <= cp <= 0xFAFF for cp in codepoints):
        scripts.add(primary_script)
    return scripts


def get_cjk_patterns(
    script: str,
    bold: bool = False,
    style: str = "sans",
    include_other_scripts: bool = True,
) -> list[str]:
    """Return ordered font filename prefixes for the target CJK script, weight, and style (sans/serif)."""
    weight = "Bold" if bold else "Regular"
    if style == "serif":
        serif_spec = {
            "sc": ("sc", "SC", ["Songti", "STSong", "NotoSerifSC"]),
            "tc": ("tc", "TC", ["Songti", "STSong", "NotoSerifTC"]),
            "ja": ("jp", "JP", ["Hiragino Mincho", "YuMincho", "IPAMincho", "NotoSerifJP"]),
            "ko": ("kr", "KR", ["AppleMyungjo", "Batang", "NotoSerifKR"]),
        }
        noto_tag, sans_tag, locals_list = serif_spec.get(script, serif_spec["sc"])
        other_tags = [t for t in ("sc", "tc", "jp", "kr") if t != noto_tag]
        pats = [
            f"NotoSerifCJK{noto_tag}-{weight}",
            f"NotoSerif{sans_tag}-{weight}",
            f"SourceHanSerif{sans_tag}-{weight}",
            *locals_list,
            f"NotoSerifCJK{noto_tag}",
        ]
        if include_other_scripts:
            pats.extend(
                [
                    f"NotoSerifCJK-{weight}",
                    *[f"NotoSerifCJK{t}-{weight}" for t in other_tags],
                    "NotoSerifCJK",
                    "SourceHanSerif",
                ]
            )
        return pats

    spec = {
        "sc": ("sc", "SC", "SC", ["SourceHanSansCN", "PingFang", "Hiragino Sans GB", "WenQuanYi"]),
        "tc": ("tc", "TC", "TC", ["SourceHanSansTW", "SourceHanSansHK", "PingFang", "STHeiti", "Hiragino"]),
        "ja": ("jp", "JP", "JP", ["Hiragino Sans", "Hiragino Kaku Gothic", "YuGothic", "IPAexGothic", "IPAGothic"]),
        "ko": ("kr", "KR", "KR", ["AppleSDGothicNeo", "NanumGothic", "Malgun", "UnDotum"]),
    }
    noto_tag, sans_tag, source_tag, locals_list = spec.get(script, spec["sc"])
    other_tags = [t for t in ("sc", "tc", "jp", "kr") if t != noto_tag]
    pats = [
        f"NotoSansCJK{noto_tag}-{weight}",
        f"NotoSans{sans_tag}-{weight}",
        f"SourceHanSans{source_tag}-{weight}",
        *locals_list,
        f"NotoSansCJK{noto_tag}",
        f"NotoSans{sans_tag}",
    ]
    if include_other_scripts:
        pats.extend(
            [
                f"NotoSansCJK-{weight}",
                *[f"NotoSansCJK{t}-{weight}" for t in other_tags],
                "NotoSansCJK",
                "SourceHanSans",
                "Arial Unicode",
            ]
        )
    return pats


def collect_font_files_in_dir(root: str) -> list[str]:
    """Collect sorted TTF/OTF/TTC font files inside a single directory."""
    if not root or not os.path.isdir(root):
        return []
    found: list[str] = []
    for ext in ("*.ttf", "*.otf", "*.ttc"):
        found.extend(glob.glob(os.path.join(root, "**", ext), recursive=True))
    return sorted(set(found))


def collect_font_files() -> list[str]:
    """Collect sorted TTF/OTF/TTC font files across standard Linux and macOS font dirs."""
    candidates: list[str] = []
    for root in [*DEFAULT_FONT_SEARCH_DIRS, FONT_CACHE_DIR]:
        candidates.extend(collect_font_files_in_dir(root))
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


def ensure_cached_noto_cjk(script: str = "sc", style: str = "sans") -> tuple[str | None, str | None]:
    """Download open-source Noto Sans/Serif CJK (Regular/Bold) for the script into local cache."""
    os.makedirs(FONT_CACHE_DIR, exist_ok=True)
    by_script = NOTO_SERIF_CJK_FALLBACK_URLS_BY_SCRIPT if style == "serif" else NOTO_CJK_FALLBACK_URLS_BY_SCRIPT
    url_map = by_script.get(script, by_script["sc"])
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
    allow_any_fallback: bool = True,
) -> str | None:
    """Find the best matching non-italic, non-symbol font from pre-scanned candidates."""

    def _eligible(path: str, allow_bold_name: bool) -> bool:
        name_low = os.path.basename(path).lower()
        if "italic" in name_low or "oblique" in name_low or is_non_text_font(path):
            return False
        return want_bold or allow_bold_name or not any(b in name_low for b in BOLD_FILENAME_MARKERS)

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

    if not allow_any_fallback:
        return None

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


def _pick_from_brand_dir(
    brand_files: list[str],
    require_cjk: bool,
    required_codepoints: set[int] | None,
    script: str,
    want_bold: bool,
) -> str | None:
    """Pick a matching font from a user-supplied brand font directory regardless of family name."""
    if not brand_files:
        return None
    bold_only = [p for p in brand_files if any(b in os.path.basename(p).lower() for b in BOLD_FILENAME_MARKERS)]
    reg_only = [p for p in brand_files if p not in bold_only]
    ordered = (bold_only + reg_only) if want_bold else (reg_only + bold_only)
    for path in ordered:
        name_low = os.path.basename(path).lower()
        if "italic" in name_low or "oblique" in name_low or is_non_text_font(path):
            continue
        if not require_cjk or font_supports_cjk(path, codepoints=required_codepoints, script=script):
            return path
    return None


def resolve_cjk_font_pair(
    script: str,
    candidates: list[str],
    brand_files: list[str],
    required_codepoints: set[int] | None,
    font_style: str = "sans",
    allow_download: bool = True,
) -> tuple[str | None, str | None]:
    """Resolve (regular, bold) CJK fonts prioritizing exact script variant and cache before cross-script fallback."""
    cjk_reg = _pick_from_brand_dir(brand_files, True, required_codepoints, script, want_bold=False)
    cjk_bold = _pick_from_brand_dir(brand_files, True, required_codepoints, script, want_bold=True)
    if cjk_reg:
        return cjk_reg, cjk_bold or cjk_reg

    # Pass 1: exact target-script patterns (prevents cached NotoSansCJKsc from hijacking tc/ja/ko)
    exact_reg_pats = get_cjk_patterns(script, bold=False, style=font_style, include_other_scripts=False)
    exact_bold_pats = get_cjk_patterns(script, bold=True, style=font_style, include_other_scripts=False)
    cjk_reg = find_system_font(
        candidates,
        exact_reg_pats,
        require_cjk=True,
        required_codepoints=required_codepoints,
        script=script,
        want_bold=False,
        allow_any_fallback=False,
    )
    cjk_bold = find_system_font(
        candidates,
        exact_bold_pats,
        require_cjk=True,
        required_codepoints=required_codepoints,
        script=script,
        want_bold=True,
        allow_any_fallback=False,
    )
    if cjk_reg:
        return cjk_reg, cjk_bold or cjk_reg

    # Pass 2: download the exact Noto CJK variant if online/allowed before settling for another CJK variant
    if allow_download and required_codepoints:
        dl_reg, dl_bold = ensure_cached_noto_cjk(script=script, style=font_style)
        if not dl_reg and font_style == "serif":
            dl_reg, dl_bold = ensure_cached_noto_cjk(script=script, style="sans")
        if dl_reg:
            return dl_reg, dl_bold or dl_reg

    # Pass 3: cross-script fallback (offline or custom local CJK font)
    all_reg_pats = get_cjk_patterns(script, bold=False, style=font_style, include_other_scripts=True)
    all_bold_pats = get_cjk_patterns(script, bold=True, style=font_style, include_other_scripts=True)
    cjk_reg = find_system_font(
        candidates,
        all_reg_pats,
        require_cjk=True,
        required_codepoints=required_codepoints,
        script=script,
        want_bold=False,
        allow_any_fallback=True,
    )
    cjk_bold = (
        find_system_font(
            candidates,
            all_bold_pats,
            require_cjk=True,
            required_codepoints=required_codepoints,
            script=script,
            want_bold=True,
            allow_any_fallback=True,
        )
        or cjk_reg
    )
    if cjk_reg and required_codepoints:
        print(
            f"[Font Notice] Exact CJK '{script}' font unavailable locally; using fallback {os.path.basename(cjk_reg)}."
        )
    return cjk_reg, cjk_bold


def resolve_extra_script_fonts(
    raw_svg: str,
    primary_cjk_pair: tuple[str, str],
    candidates: list[str] | None = None,
    font_dir: str | None = None,
    font_style: str = "sans",
    cjk_variant: str = "auto",
) -> dict[str, tuple[str, str]]:
    """Resolve per-script CJK font pairs when an SVG mixes multiple CJK scripts (e.g. TC + JA + KO)."""
    non_ascii = extract_non_ascii_chars(raw_svg)
    cjk_cps = filter_cjk_codepoints(non_ascii)
    norm_var = normalize_cjk_variant(cjk_variant)
    primary_script = norm_var if norm_var != "auto" else (detect_cjk_script(cjk_cps) if cjk_cps else "sc")

    present = detect_present_cjk_scripts(cjk_cps, primary_script)
    # Also honor explicit lang/xml:lang attributes inside <text> / <tspan>
    for m in re.finditer(r'(?:xml:)?lang="([^"]+)"', raw_svg):
        lang_script = normalize_cjk_variant(m.group(1))
        if lang_script != "auto":
            present.add(lang_script)

    script_fonts: dict[str, tuple[str, str]] = {primary_script: primary_cjk_pair}
    extra_scripts = sorted(s for s in present if s != primary_script)
    if not extra_scripts:
        return script_fonts

    allow_download = candidates is None
    cand_list = candidates if candidates is not None else collect_font_files()
    brand_files = collect_font_files_in_dir(font_dir) if font_dir else []
    for sc in extra_scripts:
        reg, bold = resolve_cjk_font_pair(
            sc,
            cand_list,
            brand_files,
            required_codepoints={ord(ch) for ch in SCRIPT_PROBE_CHARS.get(sc, SCRIPT_PROBE_CHARS["sc"])},
            font_style=font_style,
            allow_download=allow_download,
        )
        if reg:
            script_fonts[sc] = (reg, bold or reg)
    return script_fonts


def resolve_fonts_for_svg(
    raw_svg: str,
    explicit_cjk: str | None = None,
    explicit_latin: str | None = None,
    candidates: list[str] | None = None,
    font_dir: str | None = None,
    font_style: str = "sans",
    cjk_variant: str = "auto",
) -> tuple[str, str, str, str]:
    """Resolve (cjk_reg, cjk_bold, latin_reg, latin_bold) using brand font_dir and SVG text coverage."""
    non_ascii = extract_non_ascii_chars(raw_svg)
    cjk_cps = filter_cjk_codepoints(non_ascii)
    norm_var = normalize_cjk_variant(cjk_variant)
    script = norm_var if norm_var != "auto" else (detect_cjk_script(cjk_cps) if cjk_cps else "sc")

    brand_files = collect_font_files_in_dir(font_dir) if font_dir else []
    allow_download = candidates is None
    if candidates is None:
        candidates = [] if (explicit_cjk and explicit_latin) else collect_font_files()

    latin_reg_pats = PREFERRED_LATIN_SERIF_PATTERNS if font_style == "serif" else PREFERRED_LATIN_PATTERNS
    latin_bold_pats = PREFERRED_LATIN_SERIF_BOLD_PATTERNS if font_style == "serif" else PREFERRED_LATIN_BOLD_PATTERNS

    latin_reg = (
        explicit_latin
        or _pick_from_brand_dir(brand_files, False, None, script, want_bold=False)
        or find_system_font(candidates, latin_reg_pats, want_bold=False)
    )
    latin_bold = (
        explicit_latin
        or _pick_from_brand_dir(brand_files, False, None, script, want_bold=True)
        or find_system_font(candidates, latin_bold_pats, want_bold=True)
        or latin_reg
    )

    if explicit_cjk:
        cjk_reg = explicit_cjk
        cjk_bold = explicit_cjk
    else:
        cjk_reg, cjk_bold = resolve_cjk_font_pair(
            script,
            candidates,
            brand_files,
            required_codepoints=cjk_cps or None,
            font_style=font_style,
            allow_download=allow_download and bool(cjk_cps),
        )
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
    print(f"Using CJK ({script}/{font_style}) regular: {cjk_reg} | bold: {cjk_bold}")
    print(f"Using Latin ({font_style}) regular: {latin_reg} | bold: {latin_bold}")
    return cjk_reg, cjk_bold, latin_reg, latin_bold


def parse_weight(weight_str: str) -> int:
    """Convert CSS font-weight value into numeric weight class (300..900)."""
    low = weight_str.strip().lower()
    mapping = {
        "thin": 200,
        "extralight": 200,
        "light": 300,
        "normal": 400,
        "regular": 400,
        "medium": 500,
        "semibold": 600,
        "demibold": 600,
        "bold": 700,
        "extrabold": 800,
        "black": 900,
    }
    if low in mapping:
        return mapping[low]
    try:
        return int(float(low))
    except ValueError:
        return 400


def find_face_index(path: str, target_weight: int | bool) -> int:
    """Pick the best matching weight face index inside a TTC or single font file."""
    if not path.lower().endswith(".ttc"):
        return 0
    best_idx = 0
    best_diff = 9999
    weight_num = (700 if target_weight else 400) if isinstance(target_weight, bool) else int(target_weight)
    for idx in range(16):
        try:
            tt = TTFont(path, fontNumber=idx, lazy=True)
            w = tt["OS/2"].usWeightClass if "OS/2" in tt else 400
            tt.close()
            diff = abs(w - weight_num)
            if diff < best_diff:
                best_diff = diff
                best_idx = idx
        except Exception:
            break
    return best_idx


def _classify_char_script(ch: str) -> str:
    """Classify a Unicode character into 'ko', 'ja', 'cjk', 'latin', or 'other' for font routing."""
    cp = ord(ch)
    if 0xAC00 <= cp <= 0xD7AF or 0x1100 <= cp <= 0x11FF or 0x3130 <= cp <= 0x318F:
        return "ko"
    if 0x3041 <= cp <= 0x3096 or 0x30A1 <= cp <= 0x30FA or 0xFF66 <= cp <= 0xFF9F:
        return "ja"
    if (
        0x2E80 <= cp <= 0x303F
        or 0x30FB <= cp <= 0x30FF
        or 0x3400 <= cp <= 0x4DBF
        or 0x4E00 <= cp <= 0x9FFF
        or 0xF900 <= cp <= 0xFAFF
        or 0xFF00 <= cp <= 0xFFEF
    ):
        return "cjk"
    if cp <= 0x024F or 0x1E00 <= cp <= 0x1EFF:
        return "latin"
    return "other"


def _hint_script_from_family(family_attr: str) -> str | None:
    """Infer explicit CJK script hint from CSS font-family names when present."""
    low = family_attr.lower()
    if any(k in low for k in ("cjkkr", "sans kr", "serif kr", "applesdgothic", "nanum", "malgun", "dotum")):
        return "ko"
    if any(k in low for k in ("cjkjp", "sans jp", "serif jp", "hiragino", "yugothic", "yumincho", "ipaex", "meiryo")):
        return "ja"
    if any(k in low for k in ("cjktc", "sans tc", "serif tc", "pingfang tc", "sourcehansanstw", "sourcehansanshk")):
        return "tc"
    if any(k in low for k in ("cjksc", "sans sc", "serif sc", "pingfang sc", "sourcehansanscn")):
        return "sc"
    return None


def _is_outline_font(tt: TTFont) -> bool:
    """Return True if the TTFont contains vector outlines (glyf/CFF/CFF2), excluding bitmap-only emoji fonts."""
    return "glyf" in tt or "CFF " in tt or "CFF2" in tt


class FontLoader:
    """Cache loaded TTFont and HarfBuzz fonts with multi-script and per-character cmap fallback."""

    def __init__(
        self,
        cjk_reg: str,
        cjk_bold: str,
        latin_reg: str,
        latin_bold: str,
        script_fonts: dict[str, tuple[str, str]] | None = None,
        system_candidates: list[str] | None = None,
    ) -> None:
        self.cjk_reg = cjk_reg
        self.cjk_bold = cjk_bold
        self.latin_reg = latin_reg
        self.latin_bold = latin_bold
        self.script_fonts: dict[str, tuple[str, str]] = dict(script_fonts or {})
        self._system_candidates: list[str] | None = system_candidates
        self._cache: dict[tuple[str, int], tuple[TTFont, hb.Font]] = {}
        self._cmap_cache: dict[tuple[str, int], dict[int, str]] = {}
        self._face_map: dict[tuple[str, int], int] = {}
        self._sibling_cache: dict[tuple[str, int], str] = {}
        self._sys_cmap_cache: dict[str, set[int]] = {}
        self._fallback_cp_cache: dict[tuple[int, bool], str | None] = {}

    def _resolve_weight_sibling(self, base_path: str, target_weight: int) -> str:
        """Check for sibling -Light/-Medium font files in the same folder for non-TTC fonts."""
        key = (base_path, target_weight)
        if key in self._sibling_cache:
            return self._sibling_cache[key]
        if base_path.lower().endswith(".ttc") or target_weight in (400, 700):
            self._sibling_cache[key] = base_path
            return base_path

        want_tag = "Light" if target_weight <= 350 else ("Medium" if target_weight <= 550 else None)
        if want_tag:
            folder = os.path.dirname(base_path)
            stem, ext = os.path.splitext(os.path.basename(base_path))
            stem_base = re.sub(r"[-_](Regular|Bold|Medium|Light)$", "", stem, flags=re.IGNORECASE)
            for sep in ("-", "_"):
                cand = os.path.join(folder, f"{stem_base}{sep}{want_tag}{ext}")
                if os.path.exists(cand):
                    self._sibling_cache[key] = cand
                    return cand
        self._sibling_cache[key] = base_path
        return base_path

    def get(self, path: str, target_weight: int | bool) -> tuple[TTFont, hb.Font]:
        """Load and cache the TTFont and HarfBuzz font handle for the requested weight."""
        weight_num = (700 if target_weight else 400) if isinstance(target_weight, bool) else int(target_weight)
        resolved = self._resolve_weight_sibling(path, weight_num)
        if (resolved, weight_num) not in self._face_map:
            self._face_map[(resolved, weight_num)] = find_face_index(resolved, weight_num)
        face_index = self._face_map[(resolved, weight_num)]
        key = (resolved, face_index)
        if key not in self._cache:
            tt = TTFont(resolved, fontNumber=face_index)
            blob = hb.Blob.from_file_path(resolved)
            face = hb.Face(blob, face_index)
            hb_font = hb.Font(face)
            self._cache[key] = (tt, hb_font)
            self._cmap_cache[key] = tt.getBestCmap() or {}
        return self._cache[key]

    def has_glyph(self, path: str, target_weight: int, codepoint: int) -> bool:
        """Return True if the font at path covers codepoint with a non-.notdef vector outline glyph."""
        tt, _ = self.get(path, target_weight)
        resolved = self._resolve_weight_sibling(path, target_weight)
        face_index = self._face_map[(resolved, target_weight)]
        cmap = self._cmap_cache.get((resolved, face_index), {})
        gname = cmap.get(codepoint)
        return bool(gname and gname != ".notdef" and _is_outline_font(tt))

    def _ordered_system_candidates(self, want_bold: bool) -> list[str]:
        """Return system outline fonts prioritized by preferred fallback names and matching weight."""
        if self._system_candidates is None:
            self._system_candidates = collect_font_files()

        def _rank(path: str) -> tuple[int, int, int, str]:
            name = os.path.basename(path).lower()
            is_italic = 1 if ("italic" in name or "oblique" in name) else 0
            is_bold_name = any(b in name for b in BOLD_FILENAME_MARKERS)
            weight_mismatch = 0 if (is_bold_name == want_bold) else 1
            pref_idx = len(FALLBACK_SYSTEM_FONT_PREFS)
            for idx, pref in enumerate(FALLBACK_SYSTEM_FONT_PREFS):
                if pref in name:
                    pref_idx = idx
                    break
            return (is_italic, pref_idx, weight_mismatch, name)

        eligible = [p for p in self._system_candidates if "emoji" not in os.path.basename(p).lower()]
        return sorted(eligible, key=_rank)

    def find_fallback_font_for_codepoint(self, codepoint: int, target_weight: int) -> str | None:
        """Lazily scan local outline-capable system fonts for the first font covering codepoint."""
        want_bold = target_weight >= 600
        cache_key = (codepoint, want_bold)
        if cache_key in self._fallback_cp_cache:
            return self._fallback_cp_cache[cache_key]

        for path in self._ordered_system_candidates(want_bold):
            if path not in self._sys_cmap_cache:
                try:
                    tt = TTFont(path, fontNumber=0, lazy=True)
                    if _is_outline_font(tt):
                        cmap = tt.getBestCmap() or {}
                        self._sys_cmap_cache[path] = {cp for cp, gn in cmap.items() if gn != ".notdef"}
                    else:
                        self._sys_cmap_cache[path] = set()
                    tt.close()
                except Exception:
                    self._sys_cmap_cache[path] = set()
            if codepoint in self._sys_cmap_cache[path]:
                self._fallback_cp_cache[cache_key] = path
                return path

        self._fallback_cp_cache[cache_key] = None
        return None

    def pick_path(self, family_attr: str, target_weight: int | bool) -> str:
        """Select the Latin or CJK font path matching the SVG font-family and weight."""
        want_bold = target_weight if isinstance(target_weight, bool) else int(target_weight) >= 600
        low = family_attr.lower()
        if any(k in low for k in ("google sans", "helvetica", "arial", "inter", "roboto", "georgia", "times")):
            return self.latin_bold if want_bold else self.latin_reg
        return self.cjk_bold if want_bold else self.cjk_reg

    def _pair_for_weight(self, pair: tuple[str, str], want_bold: bool) -> str:
        return pair[1] if want_bold else pair[0]

    def resolve_char_font(
        self,
        ch: str,
        family_attr: str,
        target_weight: int,
        elem_lang: str | None = None,
    ) -> str:
        """Resolve the best available font path for a single Unicode character via script + cmap fallback."""
        want_bold = target_weight >= 600
        cjk_path = self.cjk_bold if want_bold else self.cjk_reg
        latin_path = self.latin_bold if want_bold else self.latin_reg
        primary_path = self.pick_path(family_attr, target_weight)
        other_path = cjk_path if primary_path == latin_path else latin_path

        char_script = _classify_char_script(ch)
        lang_script = normalize_cjk_variant(elem_lang) if elem_lang else "auto"
        fam_script = _hint_script_from_family(family_attr)
        preferred_cjk_script = lang_script if lang_script != "auto" else fam_script

        chain: list[str] = []
        if char_script in ("ko", "ja"):
            if char_script in self.script_fonts:
                chain.append(self._pair_for_weight(self.script_fonts[char_script], want_bold))
            chain.extend([cjk_path, latin_path])
        elif char_script == "cjk":
            if preferred_cjk_script and preferred_cjk_script in self.script_fonts:
                chain.append(self._pair_for_weight(self.script_fonts[preferred_cjk_script], want_bold))
            chain.extend([cjk_path, latin_path])
        elif char_script == "latin":
            # Prefer Latin font for ASCII/Latin unless family explicitly requests CJK only
            if fam_script and primary_path == cjk_path:
                chain.extend([cjk_path, latin_path])
            else:
                chain.extend([latin_path, cjk_path])
        else:
            chain.extend([primary_path, other_path])
            for pair in self.script_fonts.values():
                chain.append(self._pair_for_weight(pair, want_bold))

        # Deduplicate while preserving priority order
        ordered_chain: list[str] = []
        for p in chain:
            if p and p not in ordered_chain:
                ordered_chain.append(p)

        cp = ord(ch)
        for cand in ordered_chain:
            if self.has_glyph(cand, target_weight, cp):
                return cand

        sys_fallback = self.find_fallback_font_for_codepoint(cp, target_weight)
        if sys_fallback:
            return sys_fallback
        return ordered_chain[0]

    def split_runs(
        self,
        text: str,
        family_attr: str,
        target_weight: int,
        elem_lang: str | None = None,
    ) -> list[tuple[str, str]]:
        """Split text into contiguous (run_text, font_path) segments preserving script kerning and cmap coverage."""
        if not text:
            return []
        runs: list[tuple[str, str]] = []
        cur_chars: list[str] = []
        cur_font: str | None = None

        for ch in text:
            # Keep whitespace inside the current run if that font covers the space char
            if ch.isspace() and cur_font is not None and self.has_glyph(cur_font, target_weight, ord(ch)):
                cur_chars.append(ch)
                continue
            font_path = self.resolve_char_font(ch, family_attr, target_weight, elem_lang=elem_lang)
            if cur_font is None:
                cur_font = font_path
                cur_chars.append(ch)
            elif font_path == cur_font:
                cur_chars.append(ch)
            else:
                runs.append(("".join(cur_chars), cur_font))
                cur_font = font_path
                cur_chars = [ch]
        if cur_chars and cur_font is not None:
            runs.append(("".join(cur_chars), cur_font))
        return runs


def parse_attr(attrs: str, name: str) -> str | None:
    """Extract a quoted XML attribute value by name from an attribute string."""
    m = re.search(rf'(?:^|\s){re.escape(name)}="([^"]*)"', attrs)
    return m.group(1) if m else None


def inherited_attr(prefix: str, attr_name: str) -> str | None:
    """Resolve an inherited attribute value from the nearest enclosing <g> tag."""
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
    segments: list[tuple[str, str, str]] | list[tuple[str, str, str, str | None]],
    base_size: float,
    letter_spacing: float,
    anchor: str,
    x: float,
    y: float,
    opacity: str | None,
    loader: FontLoader,
    font_family: str,
    text_length: float | None = None,
    elem_lang: str | None = None,
    missing_glyphs: list[tuple[str, int, str]] | None = None,
) -> str:
    """Shape multi-script text segments with per-run cmap fallback, textLength fitting, and .notdef tracking."""
    shaped_runs: list[tuple[str, TTFont, list[tuple[int, float, float]]]] = []
    total_width = 0.0
    total_glyphs = 0

    for seg in segments:
        if len(seg) == 4:
            text, fill, weight_str, seg_lang = seg
        else:
            text, fill, weight_str = seg
            seg_lang = elem_lang
        if not text:
            continue
        weight_num = parse_weight(weight_str)
        char_runs = loader.split_runs(text, font_family, weight_num, elem_lang=seg_lang or elem_lang)
        for run_text, font_path in char_runs:
            tt, hb_font = loader.get(font_path, weight_num)
            upem = tt["head"].unitsPerEm
            scale = base_size / upem

            buf = hb.Buffer()
            buf.add_str(run_text)
            buf.guess_segment_properties()
            hb.shape(hb_font, buf)
            infos = buf.glyph_infos
            positions = buf.glyph_positions
            glyphs: list[tuple[int, float, float]] = []
            for info, pos in zip(infos, positions, strict=True):
                if info.codepoint == 0 and missing_glyphs is not None:
                    cluster_idx = info.cluster
                    ch = run_text[cluster_idx] if 0 <= cluster_idx < len(run_text) else "?"
                    if not ch.isspace() and unicodedata.category(ch) != "Cf":
                        missing_glyphs.append((ch, ord(ch), os.path.basename(font_path)))
                adv = pos.x_advance * scale + letter_spacing
                glyphs.append((info.codepoint, total_width + pos.x_offset * scale, pos.y_offset * scale))
                total_width += adv
                total_glyphs += 1
            shaped_runs.append((fill, tt, glyphs))

    # Calibrate letter-spacing within natural typographic limits when SVG textLength is provided
    if text_length is not None and text_length > 0 and total_glyphs > 1 and abs(total_width - text_length) > 0.5:
        raw_delta = (text_length - total_width) / (total_glyphs - 1)
        delta = max(-0.18 * base_size, min(0.25 * base_size, raw_delta))
        g_idx = 0
        adjusted_runs: list[tuple[str, TTFont, list[tuple[int, float, float]]]] = []
        for fill, tt, glyphs in shaped_runs:
            new_glyphs = []
            for gid, gx, gy in glyphs:
                new_glyphs.append((gid, gx + g_idx * delta, gy))
                g_idx += 1
            adjusted_runs.append((fill, tt, new_glyphs))
        shaped_runs = adjusted_runs
        total_width += delta * (total_glyphs - 1)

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
    script_fonts: dict[str, tuple[str, str]] | None = None,
    system_candidates: list[str] | None = None,
    strict_notdef: bool = True,
) -> None:
    """Replace all <text> tags in input_svg with pure vector <path> outlines and fail on missing .notdef glyphs."""
    with open(input_svg, encoding="utf-8") as f:
        svg = f.read()

    loader = FontLoader(
        cjk_reg,
        cjk_bold,
        latin_reg,
        latin_bold,
        script_fonts=script_fonts,
        system_candidates=system_candidates,
    )
    text_pattern = re.compile(r"<text\s+([^>]*)>([\s\S]*?)</text>")
    tspan_pattern = re.compile(r"<tspan([^>]*)>([\s\S]*?)</tspan>")

    matches = list(text_pattern.finditer(svg))
    print(f"Found <text> elements: {len(matches)}")

    missing_glyphs: list[tuple[str, int, str]] = []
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
        tl_raw = parse_attr(attrs, "textLength")
        text_length = float(tl_raw) if tl_raw else None
        font_family = parse_attr(attrs, "font-family") or inherited_attr(prefix, "font-family") or ""
        elem_lang = (
            parse_attr(attrs, "xml:lang")
            or parse_attr(attrs, "lang")
            or inherited_attr(prefix, "xml:lang")
            or inherited_attr(prefix, "lang")
        )

        segments: list[tuple[str, str, str, str | None]] = []
        tspans = list(tspan_pattern.finditer(body))
        if not tspans:
            segments.append((html.unescape(body.strip()), base_fill, base_weight, elem_lang))
        else:
            cursor = 0
            for tm in tspans:
                if tm.start() > cursor:
                    between = re.sub(r"\s+", " ", body[cursor : tm.start()])
                    if between and between != " ":
                        segments.append((html.unescape(between), base_fill, base_weight, elem_lang))
                    elif between == " " and segments:
                        segments.append((" ", base_fill, base_weight, elem_lang))
                t_attrs = tm.group(1)
                t_text = html.unescape(tm.group(2))
                t_fill = parse_attr(t_attrs, "fill") or base_fill
                t_weight = parse_attr(t_attrs, "font-weight") or base_weight
                t_lang = parse_attr(t_attrs, "xml:lang") or parse_attr(t_attrs, "lang") or elem_lang
                segments.append((t_text, t_fill, t_weight, t_lang))
                cursor = tm.end()
            if cursor < len(body):
                tail = body[cursor:].replace("\n", "").strip()
                if tail:
                    segments.append((html.unescape(tail), base_fill, base_weight, elem_lang))

        replacement = shape_and_draw(
            segments,
            base_size,
            letter_spacing,
            anchor,
            x,
            y,
            opacity,
            loader,
            font_family,
            text_length=text_length,
            elem_lang=elem_lang,
            missing_glyphs=missing_glyphs,
        )
        result = result[: m.start()] + replacement + result[m.end() :]

    if missing_glyphs and strict_notdef:
        unique_missing = sorted(set(missing_glyphs), key=lambda item: (item[1], item[2]))
        lines = [
            f"[Outline FAIL] Missing glyph (.notdef) for U+{cp:04X} '{ch}' in {fname}"
            for ch, cp, fname in unique_missing
        ]
        raise SystemExit("\n".join(lines))

    with open(output_svg, "w", encoding="utf-8") as f:
        f.write(result)
    print(f"Outlined all text to {output_svg}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert SVG <text> elements to vector <path> outlines.")
    parser.add_argument("input_svg", help="Input SVG file path")
    parser.add_argument(
        "output_svg", nargs="?", default=None, help="Output SVG file path (defaults to overwrite input)"
    )
    parser.add_argument(
        "-o", "--output", dest="output_flag", default=None, help="Output SVG file path (alias for output_svg)"
    )
    parser.add_argument("--cjk-font", default=None, help="Path to CJK TTF/OTF/TTC font file")
    parser.add_argument("--latin-font", default=None, help="Path to Latin TTF/OTF/TTC font file")
    parser.add_argument("--font-dir", default=None, help="Optional directory containing brand TTF/OTF/TTC fonts")
    parser.add_argument("--font-style", choices=["sans", "serif"], default="sans", help="Preferred fallback style")
    parser.add_argument(
        "--cjk-variant",
        choices=["auto", "tc", "sc", "jp", "kr"],
        default="auto",
        help="Preferred CJK glyph variant: auto (detect), tc, sc, jp, or kr",
    )
    args = parser.parse_args()

    if args.output_svg and args.output_flag:
        parser.error("Provide either positional output_svg or -o/--output, not both.")
    target_svg = args.output_flag or args.output_svg or args.input_svg

    with open(args.input_svg, encoding="utf-8") as f:
        raw_svg = f.read()

    cjk_reg, cjk_bold, latin_reg, latin_bold = resolve_fonts_for_svg(
        raw_svg,
        args.cjk_font,
        args.latin_font,
        font_dir=args.font_dir,
        font_style=args.font_style,
        cjk_variant=args.cjk_variant,
    )
    script_fonts = (
        None
        if args.cjk_font
        else resolve_extra_script_fonts(
            raw_svg,
            (cjk_reg, cjk_bold),
            font_dir=args.font_dir,
            font_style=args.font_style,
            cjk_variant=args.cjk_variant,
        )
    )
    outline_svg(args.input_svg, target_svg, cjk_reg, cjk_bold, latin_reg, latin_bold, script_fonts=script_fonts)


if __name__ == "__main__":
    main()
