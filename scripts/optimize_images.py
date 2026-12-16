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

Privacy: GPS location is removed from the JPEG originals in place (without
re-encoding), since _originals/ is committed to the repository. The WebPs
are written without any EXIF metadata. Location embedded in .mov/.mp4 files
(e.g. from an iPhone) in _originals/ or assets/images is blanked in place too.

To add an image: put it in _originals/ (mirroring the folder you want under
assets/images), reference it as /assets/images/... with its .jpg/.png name,
then run:

    python3 scripts/optimize_images.py

Requires Pillow (pip install Pillow).
"""

import os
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


_TIFF_TYPE_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}


def _blank_gps(data: bytearray, tiff: int) -> bool:
    """Empty the GPS IFD of the TIFF/EXIF block starting at `tiff`, in place.

    Values and entries are zeroed and the entry count set to 0, so no byte
    offsets move: pixel data and any embedded images (iPhone MPO files) stay
    byte-for-byte identical.
    """
    order = {b"II": "little", b"MM": "big"}.get(bytes(data[tiff:tiff + 2]))
    if not order or int.from_bytes(data[tiff + 2:tiff + 4], order) != 42:
        return False

    def u16(at: int) -> int:
        return int.from_bytes(data[at:at + 2], order)

    def u32(at: int) -> int:
        return int.from_bytes(data[at:at + 4], order)

    ifd0 = tiff + u32(tiff + 4)
    if ifd0 + 2 > len(data):
        return False
    for i in range(u16(ifd0)):
        entry = ifd0 + 2 + 12 * i
        if entry + 12 > len(data) or u16(entry) != 0x8825:
            continue
        gps = tiff + u32(entry + 8)
        if gps + 2 > len(data):
            return False
        count = u16(gps)
        if count == 0:
            return False
        for j in range(count):
            e = gps + 2 + 12 * j
            if e + 12 > len(data):
                break
            size = _TIFF_TYPE_SIZES.get(u16(e + 2), 1) * u32(e + 4)
            if size > 4:
                start = tiff + u32(e + 8)
                if start + size <= len(data):
                    data[start:start + size] = bytes(size)
            data[e:e + 12] = bytes(12)
        data[gps:gps + 2] = bytes(2)
        return True
    return False


def strip_gps(path: Path) -> bool:
    """Remove GPS location from a JPEG (including MPO sub-images) without re-encoding.

    Keeps the file's modification time so it isn't treated as a new image.
    """
    if path.suffix.lower() not in (".jpg", ".jpeg"):
        with Image.open(path) as im:
            if im.getexif().get_ifd(0x8825):
                print(f"WARNING: {path.relative_to(ROOT)} has GPS data; strip it manually", file=sys.stderr)
        return False
    data = bytearray(path.read_bytes())
    changed = False
    at = data.find(b"Exif\x00\x00")
    while at != -1:
        if data[at - 4:at - 2] == b"\xff\xe1":  # inside an APP1 segment
            changed |= _blank_gps(data, at + 6)
        at = data.find(b"Exif\x00\x00", at + 6)
    if changed:
        stat = path.stat()
        path.write_bytes(data)
        os.utime(path, (stat.st_atime, stat.st_mtime))
    return changed


VIDEO_EXTS = {".mov", ".mp4", ".m4v"}
_LOCATION_KEYS = {b"com.apple.quicktime.location.ISO6709"}


def strip_video_location(path: Path) -> bool:
    """Blank the GPS location iPhones embed in .mov/.mp4 metadata, in place.

    Handles QuickTime keys/ilst metadata (com.apple.quicktime.location.ISO6709)
    and the older udta '\\xa9xyz' atom. The value is overwritten with spaces so
    no sizes or offsets change and the video stream is untouched.
    """
    data = bytearray(path.read_bytes())
    changed = False

    # Older style: udta/\xa9xyz -> size(4) type(4) len(2) lang(2) "+DD.DDDD+DDD.DDDD/"
    at = data.find(b"\xa9xyz")
    while at != -1:
        size = int.from_bytes(data[at - 4:at], "big")
        if 12 < size < 256:
            start, end = at + 8, at - 4 + size
            if any(c != 0x20 for c in data[start:end]):
                data[start:end] = b" " * (end - start)
                changed = True
        at = data.find(b"\xa9xyz", at + 4)

    # QuickTime metadata: keys box lists names; ilst items are keyed by 1-based index.
    at = data.find(b"keys")
    while at != -1:
        keys_start = at - 4
        keys_size = int.from_bytes(data[keys_start:at], "big")
        if 16 <= keys_size < 1 << 20:
            count = int.from_bytes(data[at + 8:at + 12], "big")
            pos, wanted = at + 12, set()
            for index in range(1, count + 1):
                entry = int.from_bytes(data[pos:pos + 4], "big")
                if entry < 8:
                    break
                if bytes(data[pos + 8:pos + entry]) in _LOCATION_KEYS:
                    wanted.add(index)
                pos += entry
            ilst = data.find(b"ilst", keys_start + keys_size - 4, keys_start + keys_size + 64)
            if wanted and ilst != -1:
                ilst_end = ilst - 4 + int.from_bytes(data[ilst - 4:ilst], "big")
                item = ilst + 4
                while item + 8 <= ilst_end:
                    item_size = int.from_bytes(data[item:item + 4], "big")
                    if item_size < 8:
                        break
                    index = int.from_bytes(data[item + 4:item + 8], "big")
                    if index in wanted and data[item + 12:item + 16] == b"data":
                        start, end = item + 24, item + item_size  # skip data header + type + locale
                        if any(c != 0x20 for c in data[start:end]):
                            data[start:end] = b" " * (end - start)
                            changed = True
                    item += item_size
        at = data.find(b"keys", at + 4)

    if changed:
        stat = path.stat()
        path.write_bytes(data)
        os.utime(path, (stat.st_atime, stat.st_mtime))
    return changed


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
            if strip_gps(src):
                print(f"removed GPS location: {src.relative_to(ROOT)}")
            sizes = convert(src)
        except Exception as exc:  # keep going; report the bad file
            print(f"FAILED {src.relative_to(ROOT)}: {exc}", file=sys.stderr)
            continue
        if sizes:
            count += 1
            before += sizes[0]
            after += sizes[1]
            print(f"{sizes[0] / 1e6:7.2f} MB -> {sizes[1] / 1e6:5.2f} MB  {src.relative_to(ROOT)}")
    for video in sorted([*ORIGINALS.rglob("*"), *IMAGES.rglob("*")]):
        if video.suffix.lower() in VIDEO_EXTS and video.is_file() and strip_video_location(video):
            print(f"removed GPS location: {video.relative_to(ROOT)}")
    if count:
        print(f"\nProcessed {count} images: {before / 1e6:.1f} MB -> {after / 1e6:.1f} MB")
    rewrite_refs()
    return 0


if __name__ == "__main__":
    sys.exit(main())
