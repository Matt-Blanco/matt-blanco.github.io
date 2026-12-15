#!/usr/bin/env python3
"""Build web-sized images for the site from the full-resolution originals.

Full-resolution PNG/JPG originals live in _originals/ (Jekyll skips folders
starting with "_", so they are versioned but never deployed). For each one,
this script writes a WebP to the same relative path under assets/images
(_originals/foo/bar.jpg -> assets/images/foo/bar.webp), capped at MAX_SIDE
pixels on the longest side. If WebP would not be smaller (e.g. tiny logos),
the original is copied across unchanged instead.

It then rewrites references to local .png/.jpg/.jpeg images in the site's
HTML, Markdown, JSON and CSS so they use the WebP version.

To add an image: put it in _originals/ (mirroring the folder you want under
assets/images), reference it as /assets/images/... with its .jpg/.png name,
then run:

    python3 scripts/optimize_images.py

Requires Pillow (pip install Pillow).
"""

import re
import shutil
import sys
from pathlib import Path
from urllib.parse import unquote

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
ORIGINALS = ROOT / "_originals"
IMAGES = ROOT / "assets" / "images"
MAX_SIDE = 2000
QUALITY = 80
SOURCE_EXTS = {".png", ".jpg", ".jpeg"}
REWRITE_GLOBS = ["*.html", "_includes/*.html", "_layouts/*.html", "_projects/*.html",
                 "_posts/*.md", "_data/**/*.json", "stylesheets/*.css"]
REF_PATTERN = re.compile(r"(assets/images/[^\"')\s]+?)\.(png|jpe?g)\b", re.IGNORECASE)


def is_current(out: Path, src: Path) -> bool:
    return out.exists() and out.stat().st_mtime >= src.stat().st_mtime


def convert(src: Path) -> tuple[int, int] | None:
    """Write the web version of src. Returns (original, output) sizes, or None if up to date."""
    rel = src.relative_to(ORIGINALS)
    webp = (IMAGES / rel).with_suffix(".webp")
    copy = IMAGES / rel
    if is_current(webp, src) or is_current(copy, src):
        return None
    webp.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
        im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        im.save(webp, "WEBP", quality=QUALITY, method=6)

    if webp.stat().st_size >= src.stat().st_size:
        # Already small (e.g. tiny logos): serve the original as-is.
        webp.unlink()
        shutil.copy2(src, copy)
        copy.touch()
        return src.stat().st_size, copy.stat().st_size
    copy.unlink(missing_ok=True)
    return src.stat().st_size, webp.stat().st_size


def rewrite_refs() -> int:
    changed = 0
    files = {p for g in REWRITE_GLOBS for p in ROOT.glob(g)}
    for path in sorted(files):
        text = path.read_text(encoding="utf-8")

        def swap(m: re.Match) -> str:
            stem = m.group(1)
            if (ROOT / (unquote(stem) + ".webp")).exists():
                return stem + ".webp"
            return m.group(0)

        new = REF_PATTERN.sub(swap, text)
        if new != text:
            path.write_text(new, encoding="utf-8")
            changed += 1
            print(f"updated refs: {path.relative_to(ROOT)}")
    return changed


def main() -> int:
    if not ORIGINALS.is_dir():
        print(f"No originals folder at {ORIGINALS}", file=sys.stderr)
        return 1
    before = after = count = 0
    for src in sorted(ORIGINALS.rglob("*")):
        if src.suffix.lower() not in SOURCE_EXTS or not src.is_file():
            continue
        try:
            sizes = convert(src)
        except Exception as exc:  # keep going; report the bad file
            print(f"FAILED {src.relative_to(ROOT)}: {exc}", file=sys.stderr)
            continue
        if sizes:
            count += 1
            before += sizes[0]
            after += sizes[1]
            print(f"{sizes[0] / 1e6:7.2f} MB -> {sizes[1] / 1e6:5.2f} MB  {src.relative_to(ROOT)}")
    if count:
        print(f"\nProcessed {count} images: {before / 1e6:.1f} MB -> {after / 1e6:.1f} MB")
    rewrite_refs()
    return 0


if __name__ == "__main__":
    sys.exit(main())
