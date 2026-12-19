"""Assemble a compact skeleton SVG by inlining traced SVG fragment files locally."""

import argparse
import base64
import mimetypes
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET

_G_INCLUDE_RE = re.compile(
    r"<g\b(?P<attrs>[^>]*\bdata-include\s*=\s*(?P<quote>[\"'])(?P<path>[^\"']+)(?P=quote)[^>]*)(?:/>|>\s*</g>)"
)
_COMMENT_INCLUDE_RE = re.compile(r"<!--\s*INCLUDE:\s*(?P<path>[^-\s][^\n]*?)\s*-->", re.IGNORECASE)
_DATA_INCLUDE_ATTR_RE = re.compile(r'\s*\bdata-include\s*=\s*(?:"[^"]*"|\'[^\']*\')')
_IMAGE_TAG_RE = re.compile(r"<image\b[^>]*>", re.IGNORECASE)
_HREF_ATTR_RE = re.compile(r"""(?P<prefix>\b(?:xlink:)?href\s*=\s*)(?P<quote>["'])(?P<href>[^"']+)(?P=quote)""")

_EXT_MIME_MAP = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}


def has_includes(svg_text: str) -> bool:
    """Return True if svg_text contains any data-include or INCLUDE comment directive."""
    return bool(_G_INCLUDE_RE.search(svg_text) or _COMMENT_INCLUDE_RE.search(svg_text))


def has_local_images(svg_text: str) -> bool:
    """Return True if svg_text contains any <image> referencing a local file path rather than a data/http URI."""
    for tag_m in _IMAGE_TAG_RE.finditer(svg_text):
        href_m = _HREF_ATTR_RE.search(tag_m.group(0))
        if not href_m:
            continue
        href = href_m.group("href").strip()
        if href and not href.startswith(("data:", "http://", "https://", "#")):
            return True
    return False


def inline_local_images(svg_text: str, base_dir: str) -> tuple[str, int]:
    """Inline local <image href='...'> file paths as base64 Data URIs so Chromium and portable SVGs never drop art.

    Args:
        svg_text: SVG XML content to scan.
        base_dir: Base directory used to resolve relative image paths.

    Returns:
        A tuple of (updated_svg_text, inlined_image_count).
    """
    inlined = 0

    def _replace_image_tag(tag_match: re.Match[str]) -> str:
        nonlocal inlined
        tag = tag_match.group(0)

        def _replace_href(href_match: re.Match[str]) -> str:
            nonlocal inlined
            href = href_match.group("href").strip()
            if not href or href.startswith(("data:", "http://", "https://", "#")):
                return href_match.group(0)
            local_ref = urllib.parse.unquote(href[7:]) if href.startswith("file://") else href
            resolved = local_ref if os.path.isabs(local_ref) else os.path.join(base_dir, local_ref)
            if not os.path.isfile(resolved):
                raise SystemExit(f"[Image Embed FAIL] Referenced local image not found: {resolved}")
            try:
                with open(resolved, "rb") as img_f:
                    raw_bytes = img_f.read()
            except OSError as exc:
                raise SystemExit(f"[Image Embed FAIL] Could not read local image {resolved}: {exc}") from exc
            if not raw_bytes:
                raise SystemExit(f"[Image Embed FAIL] Referenced local image is empty: {resolved}")
            ext = os.path.splitext(resolved)[1].lower()
            mime = _EXT_MIME_MAP.get(ext) or mimetypes.guess_type(resolved)[0] or "application/octet-stream"
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            inlined += 1
            q = href_match.group("quote")
            return f"{href_match.group('prefix')}{q}data:{mime};base64,{b64}{q}"

        return _HREF_ATTR_RE.sub(_replace_href, tag, count=1)

    updated = _IMAGE_TAG_RE.sub(_replace_image_tag, svg_text)
    return updated, inlined


def _load_fragment(rel_or_abs_path: str, base_dir: str) -> str:
    """Load and validate a non-empty UTF-8 SVG fragment file."""
    cleaned = rel_or_abs_path.strip()
    if not cleaned:
        raise SystemExit("[Assemble FAIL] Empty include path directive.")
    resolved = cleaned if os.path.isabs(cleaned) else os.path.join(base_dir, cleaned)
    if not os.path.isfile(resolved):
        raise SystemExit(f"[Assemble FAIL] Included fragment file not found: {resolved}")
    with open(resolved, encoding="utf-8") as f:
        content = f.read().strip()
    if not content:
        raise SystemExit(f"[Assemble FAIL] Included fragment file is empty: {resolved}")
    return content


def assemble_svg_text(svg_text: str, base_dir: str, inline_images: bool = True) -> tuple[str, int]:
    """Inline all fragment include directives and local <image> file paths, then validate well-formed XML.

    Args:
        svg_text: Skeleton SVG content containing data-include or INCLUDE directives.
        base_dir: Base directory used to resolve relative fragment and image paths.
        inline_images: When True, convert local <image href> file paths to base64 Data URIs.

    Returns:
        A tuple of (assembled_svg_text, included_fragment_count).
    """
    count = 0

    def replace_g_include(match: re.Match[str]) -> str:
        nonlocal count
        frag_path = match.group("path")
        content = _load_fragment(frag_path, base_dir)
        count += 1
        raw_attrs = match.group("attrs")
        cleaned_attrs = _DATA_INCLUDE_ATTR_RE.sub("", raw_attrs).strip()
        open_tag = f"<g {cleaned_attrs}>" if cleaned_attrs else "<g>"
        indented = "\n  ".join(content.splitlines())
        return f"{open_tag}\n  {indented}\n</g>"

    def replace_comment_include(match: re.Match[str]) -> str:
        nonlocal count
        frag_path = match.group("path")
        content = _load_fragment(frag_path, base_dir)
        count += 1
        return content

    assembled = _G_INCLUDE_RE.sub(replace_g_include, svg_text)
    assembled = _COMMENT_INCLUDE_RE.sub(replace_comment_include, assembled)
    if inline_images and has_local_images(assembled):
        assembled, _ = inline_local_images(assembled, base_dir)

    try:
        ET.fromstring(assembled)
    except ET.ParseError as exc:
        raise SystemExit(f"[Assemble FAIL] Assembled SVG is not well-formed XML: {exc}") from exc

    return assembled, count


def assemble_svg_file(input_svg: str, output_svg: str, base_dir: str | None = None) -> tuple[int, int]:
    """Read input_svg, inline fragment includes, write output_svg, and return (fragment_count, byte_count)."""
    with open(input_svg, encoding="utf-8") as f:
        raw_svg = f.read()

    root_dir = os.path.abspath(base_dir) if base_dir else os.path.dirname(os.path.abspath(input_svg))
    assembled, count = assemble_svg_text(raw_svg, root_dir)

    out_parent = os.path.dirname(os.path.abspath(output_svg))
    if out_parent:
        os.makedirs(out_parent, exist_ok=True)
    encoded = assembled.encode("utf-8")
    with open(output_svg, "wb") as f:
        f.write(encoded)
    return count, len(encoded)


def main() -> None:
    parser = argparse.ArgumentParser(description="Assemble a skeleton SVG by inlining traced SVG fragments.")
    parser.add_argument("input_layout_svg", help="Input skeleton SVG file containing include directives")
    parser.add_argument("output_assembled_svg", help="Output assembled SVG file path")
    parser.add_argument(
        "--base-dir",
        default=None,
        help="Base directory for relative include paths (defaults to input SVG directory)",
    )
    args = parser.parse_args()

    count, byte_count = assemble_svg_file(args.input_layout_svg, args.output_assembled_svg, base_dir=args.base_dir)
    print(f"Assembled SVG: {args.output_assembled_svg} | fragments={count} | bytes={byte_count}")


if __name__ == "__main__":
    main()
