#!/usr/bin/env python3
"""Optimise the persona photos into assets/personas/<name>.webp.

One file per persona. To swap in the design team's full-size originals, put them in one
folder named after the persona (satellite.png, red-giant.jpg, ...; a "-332" or other
"-<size>" suffix is ignored) and run:

    python3 scripts/persona_photos.py path/to/originals

Each photo is scaled to at most 1200 px wide (never enlarged) and saved as WebP, which
rewind.py embeds in the replay as data. Needs cwebp (brew install webp); nothing is
uploaded. Then rebuild the replay.
"""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets/personas"
# The photo names, one per persona (web/profile.js PHOTOS maps persona ids to these).
NAMES = ("red-giant", "satellite", "constellation", "eclipse", "supernova", "orbiter", "moon", "galaxy")
MAX_WIDTH = 1200
QUALITY = 80


def image_width(path):
    """Pixel width of a PNG, JPEG or WebP, read from its header (no image library needed)."""
    data = path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(data[16:20], "big")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = data[12:16]
        if kind == b"VP8X":
            return 1 + int.from_bytes(data[24:27], "little")
        if kind == b"VP8 ":
            return int.from_bytes(data[26:28], "little") & 0x3FFF
        if kind == b"VP8L":
            return 1 + (int.from_bytes(data[21:25], "little") & 0x3FFF)
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker, size = data[i + 1], int.from_bytes(data[i + 2:i + 4], "big")
            if marker in (0xC0, 0xC1, 0xC2):
                return int.from_bytes(data[i + 7:i + 9], "big")
            i += 2 + size
    return None


def source_for(folder, name):
    for path in sorted(folder.iterdir()):
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"):
            continue
        if re.sub(r"-\d+$", "", path.stem.lower()) == name:
            return path
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="folder with one photo per persona")
    parser.add_argument("--quality", type=int, default=QUALITY)
    args = parser.parse_args()
    cwebp = shutil.which("cwebp")
    if not cwebp:
        sys.exit("cwebp not found. Install it with: brew install webp")
    OUT.mkdir(parents=True, exist_ok=True)
    missing = []
    for name in NAMES:
        src = source_for(args.folder, name)
        if not src:
            missing.append(name)
            continue
        target = OUT / f"{name}.webp"
        # -resize W 0 keeps the aspect ratio; the width is only ever reduced.
        width = image_width(src) or MAX_WIDTH + 1
        resize = ["-resize", str(MAX_WIDTH), "0"] if width > MAX_WIDTH else []
        subprocess.run([cwebp, "-quiet", "-q", str(args.quality), "-m", "6", "-metadata", "none", *resize,
                        str(src), "-o", str(target)], check=True)
        print(f"{target.relative_to(ROOT)}: {target.stat().st_size / 1024:.1f} KB")
    if missing:
        sys.exit("No photo found for: " + ", ".join(missing))


if __name__ == "__main__":
    main()
