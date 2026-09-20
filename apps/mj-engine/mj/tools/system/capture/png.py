"""A minimal PNG encoder, so a screenshot needs no imaging library.

Pillow is installed only because another package depends on it, so it cannot be relied on. PNG is simple
enough to write directly: a signature, a header, one zlib-compressed image chunk and an end marker.
"""

from __future__ import annotations

import struct
import zlib

_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunk(kind: bytes, data: bytes) -> bytes:
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def encode_png(width: int, height: int, bgra: bytes, *, compression: int = 6) -> bytes:
    """A 24-bit RGB PNG of top-down BGRA pixels. The alpha channel is dropped: a screen is opaque."""
    if width <= 0 or height <= 0:
        raise ValueError("The image must have a size.")
    if len(bgra) != width * height * 4:
        raise ValueError(f"Expected {width * height * 4} bytes of pixels for {width}x{height}, got {len(bgra)}.")

    # Slicing with a step runs in C, so this stays fast for millions of pixels.
    rgb = bytearray(width * height * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]

    row = width * 3
    raw = bytearray((row + 1) * height)  # every row starts with its filter type, 0 = none
    for y in range(height):
        start = y * (row + 1)
        raw[start + 1 : start + 1 + row] = rgb[y * row : (y + 1) * row]

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return _SIGNATURE + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(bytes(raw), compression)) + _chunk(b"IEND", b"")


def read_png_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) of PNG data, or None if it is not a PNG."""
    if len(data) < 24 or not data.startswith(_SIGNATURE) or data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return width, height
