#!/usr/bin/env python3
"""Write a simple Locus icns without extra image libraries."""

from __future__ import annotations

import struct
import subprocess
import tempfile
import zlib
from pathlib import Path


def _png(size: int) -> bytes:
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            cx = (x + 0.5) / size - 0.5
            cy = (y + 0.5) / size - 0.5
            r = (cx * cx + cy * cy) ** 0.5
            in_ring = 0.28 < r < 0.38
            in_dot = r < 0.09
            if in_ring or in_dot:
                row.extend((227, 160, 8, 255))
            else:
                shade = 18 + int(10 * (1 - min(1, r * 1.4)))
                row.extend((shade, shade - 2, shade - 4, 255))
        rows.append(b"\x00" + bytes(row))
    raw = b"".join(rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return b"".join(
        [
            b"\x89PNG\r\n\x1a\n",
            chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)),
            chunk(b"IDAT", zlib.compress(raw, 9)),
            chunk(b"IEND", b""),
        ]
    )


def main() -> None:
    dest = Path(__file__).resolve().parent / "Locus.app" / "Contents" / "Resources"
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "AppIcon.iconset"
        iconset.mkdir()
        mapping = {
            16: "icon_16x16.png",
            32: "icon_16x16@2x.png",
            32: "icon_32x32.png",
            64: "icon_32x32@2x.png",
            128: "icon_128x128.png",
            256: "icon_128x128@2x.png",
            256: "icon_256x256.png",
            512: "icon_256x256@2x.png",
            512: "icon_512x512.png",
            1024: "icon_512x512@2x.png",
        }
        # Last assignment wins for duplicate keys; write each needed file explicitly.
        files = {
            "icon_16x16.png": 16,
            "icon_16x16@2x.png": 32,
            "icon_32x32.png": 32,
            "icon_32x32@2x.png": 64,
            "icon_128x128.png": 128,
            "icon_128x128@2x.png": 256,
            "icon_256x256.png": 256,
            "icon_256x256@2x.png": 512,
            "icon_512x512.png": 512,
            "icon_512x512@2x.png": 1024,
        }
        for name, size in files.items():
            (iconset / name).write_bytes(_png(size))
        subprocess.check_call(["iconutil", "-c", "icns", str(iconset), "-o", str(dest / "AppIcon.icns")])
    print(dest / "AppIcon.icns")


if __name__ == "__main__":
    main()
