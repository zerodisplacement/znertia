#!/usr/bin/env python3
"""Render the ZNERTIA wordmark to a graphical asset.

Stdlib-only. The canonical lettering lives in ``znertia-wordmark.txt`` (the
exact terminal reference: chunky bitmap letters with layered shadow outlines
and a subtle offset 3D effect). This tool renders that same grid to a PNG
suitable for Plymouth on a black background. No external font, no third-party
imaging library, and no typesetting of an unrelated font are used.

Usage:

    python3 render_wordmark.py [--text WORDMARK] [--out OUT.png] [--cell N]
"""

from __future__ import annotations

import argparse
import struct
import zlib
from pathlib import Path

# Palette: black background, off-white lettering, slightly dimmer shadow edges.
BACKGROUND = (0x00, 0x00, 0x00)
FACE = (0xF4, 0xF1, 0xEA)      # off-white letter body
SHADOW = (0xC9, 0xC4, 0xB8)    # subtle offset 3D shadow layer (dimmer off-white)

# Box-drawing / block glyphs used by the reference wordmark.
FULL = "█"
HORIZ = "═"
VERT = "║"
CORNER_TL = "╔"  # down + right
CORNER_TR = "╗"  # down + left
CORNER_BL = "╚"  # up + right
CORNER_BR = "╝"  # up + left

SUPPORTED = {FULL, HORIZ, VERT, CORNER_TL, CORNER_TR, CORNER_BL, CORNER_BR, " "}


def _normalize(text: str) -> list[str]:
    """Pad every line to a uniform width; drop trailing blank lines."""
    lines = [line.rstrip("\n").rstrip("\r") for line in text.split("\n")]
    while lines and lines[-1].strip() == "":
        lines.pop()
    width = max((len(line) for line in lines), default=0)
    return [line.ljust(width) for line in lines]


def _draw_cell(
    pixels: bytearray,
    width: int,
    height: int,
    ox: int,
    oy: int,
    cell: int,
    glyph: str,
    color: tuple[int, int, int],
    *,
    shadow: bool = True,
    channels: int = 3,
) -> None:
    """Draw one grid cell at pixel offset (ox, oy) into an RGB/RGBA buffer."""

    if glyph not in SUPPORTED or glyph == " ":
        return

    stroke = max(1, cell // 8)
    mid = cell // 2
    half = stroke // 2

    def fill(x0: int, y0: int, x1: int, y1: int) -> None:
        x0 = max(0, x0)
        y0 = max(0, y0)
        x1 = min(cell, x1)
        y1 = min(cell, y1)
        for yy in range(y0, y1):
            row = oy + yy
            if row < 0 or row >= height:
                continue
            for xx in range(x0, x1):
                col = ox + xx
                if col < 0 or col >= width:
                    continue
                idx = (row * width + col) * channels
                pixels[idx] = color[0]
                pixels[idx + 1] = color[1]
                pixels[idx + 2] = color[2]
                if channels == 4:
                    pixels[idx + 3] = 0xFF

    def hbar(x0: int, x1: int) -> None:
        fill(x0, mid - half, x1, mid - half + stroke)

    def vbar(y0: int, y1: int) -> None:
        fill(mid - half, y0, mid - half + stroke, y1)

    if glyph == FULL:
        fill(0, 0, cell, cell)
        return

    # Layered shadow outlines are drawn in a subtle dimmer off-white for 3D.
    # On a transparent background they read as a halo, so callers can omit
    # them; the face lettering is unaffected.
    if not shadow:
        return
    color = SHADOW

    if glyph == HORIZ:
        hbar(0, cell)
        return
    if glyph == VERT:
        vbar(0, cell)
        return
    if glyph == CORNER_TL:  # down + right
        vbar(mid, cell)
        hbar(mid, cell)
        return
    if glyph == CORNER_TR:  # down + left
        vbar(mid, cell)
        hbar(0, mid + stroke)
        return
    if glyph == CORNER_BL:  # up + right
        vbar(0, mid + stroke)
        hbar(mid, cell)
        return
    if glyph == CORNER_BR:  # up + left
        vbar(0, mid + stroke)
        hbar(0, mid + stroke)
        return


def render_grid(
    grid: list[str],
    *,
    cell: int,
    margin: int,
    pixels_rgb: tuple,
    shadow: bool = True,
    channels: int = 3,
) -> tuple[bytearray, int, int]:
    rows = len(grid)
    cols = max((len(line) for line in grid), default=0)
    width = cols * cell + margin * 2
    height = rows * cell + margin * 2
    pixels = bytearray(width * height * channels)
    if channels == 3:
        for i in range(0, len(pixels), 3):
            pixels[i] = BACKGROUND[0]
            pixels[i + 1] = BACKGROUND[1]
            pixels[i + 2] = BACKGROUND[2]
    for ry, line in enumerate(grid):
        for cx, glyph in enumerate(line):
            _draw_cell(
                pixels,
                width,
                height,
                margin + cx * cell,
                margin + ry * cell,
                cell,
                glyph,
                pixels_rgb,
                shadow=shadow,
                channels=channels,
            )
    return pixels, width, height


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    chunk = struct.pack(">I", len(data)) + tag + data
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return chunk + struct.pack(">I", crc)


def encode_png(pixels: bytearray, width: int, height: int, channels: int = 3) -> bytes:
    """Encode an RGB (type 2) or RGBA (type 6) buffer as a PNG, no interlace."""

    color_type = 2 if channels == 3 else 6
    raw = bytearray()
    stride = width * channels
    for y in range(height):
        raw.append(0)  # filter type 0 (None)
        raw.extend(pixels[y * stride : (y + 1) * stride])
    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    idat = zlib.compress(bytes(raw), 9)
    return (
        signature
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def render_wordmark_png(
    text: str, *, cell: int = 18, margin: int = 36, transparent: bool = False
) -> bytes:
    grid = _normalize(text)
    if transparent:
        # Only the letter face is opaque; the dim 3D shadow layer would read as
        # a halo over an arbitrary (non-black) login background.
        pixels, width, height = render_grid(
            grid, cell=cell, margin=margin, pixels_rgb=FACE, shadow=False, channels=4
        )
    else:
        pixels, width, height = render_grid(grid, cell=cell, margin=margin, pixels_rgb=FACE)
    return encode_png(pixels, width, height, channels=4 if transparent else 3)


def solid_png(width: int, height: int, color: tuple[int, int, int]) -> bytes:
    """Tiny solid-color PNG (used for the minimal loading indicator)."""

    pixels = bytearray(width * height * 3)
    for i in range(0, len(pixels), 3):
        pixels[i] = color[0]
        pixels[i + 1] = color[1]
        pixels[i + 2] = color[2]
    return encode_png(pixels, width, height)


def main(argv: list[str] | None = None) -> int:
    here = Path(__file__).resolve()
    default_text = here.parent.parent / "znertia-wordmark.txt"
    parser = argparse.ArgumentParser(description="Render the ZNERTIA wordmark to PNG.")
    parser.add_argument("--text", type=Path, default=default_text, help="source wordmark text")
    parser.add_argument("--out", type=Path, default=None, help="output PNG path")
    parser.add_argument("--cell", type=int, default=18, help="pixels per glyph cell")
    parser.add_argument("--margin", type=int, default=36, help="pixel margin around the wordmark")
    parser.add_argument(
        "--transparent",
        action="store_true",
        help="write RGBA with a transparent background (for non-black backdrops)",
    )
    args = parser.parse_args(argv)

    text = args.text.read_text(encoding="utf-8")
    if args.out is not None:
        out = args.out
    elif args.transparent:
        out = here.parent.parent / "znertia-wordmark-alpha.png"
    else:
        out = here.parent.parent / "znertia-wordmark.png"
    png = render_wordmark_png(
        text, cell=args.cell, margin=args.margin, transparent=args.transparent
    )
    out.write_bytes(png)
    print(f"wrote {out} ({len(png)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def render_wordmark_svg(text: str, *, cell: int = 18, margin: int = 36) -> str:
    """Render the same canonical grid as a scalable SVG (black bg, off-white).

    Vector output preserves lettering/proportions at any scale; not a separate
    font. Mirrors :func:`render_wordmark_png`.
    """

    grid = _normalize(text)
    rows = len(grid)
    cols = max((len(line) for line in grid), default=0)
    width = cols * cell + margin * 2
    height = rows * cell + margin * 2
    stroke = max(1, cell // 8)
    mid = cell // 2
    half = stroke // 2

    def face_color() -> str:
        return "#%02x%02x%02x" % FACE

    def shadow_color() -> str:
        return "#%02x%02x%02x" % SHADOW

    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="ZNERTIA wordmark">',
        f'<title>ZNERTIA</title>',
        f'<rect width="{width}" height="{height}" fill="#000000"/>',
    ]

    def rect(x: int, y: int, w: int, h: int, color: str) -> None:
        if w <= 0 or h <= 0:
            return
        parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}"/>'
        )

    for ry, line in enumerate(grid):
        for cx, glyph in enumerate(line):
            if glyph == " " or glyph not in SUPPORTED:
                continue
            ox = margin + cx * cell
            oy = margin + ry * cell
            if glyph == FULL:
                rect(ox, oy, cell, cell, face_color())
                continue
            color = shadow_color()

            def hbar(x0: int, x1: int, ox=ox, oy=oy, color=color) -> None:
                rect(ox + x0, oy + mid - half, max(0, x1 - x0), stroke, color)

            def vbar(y0: int, y1: int, ox=ox, oy=oy, color=color) -> None:
                rect(ox + mid - half, oy + y0, stroke, max(0, y1 - y0), color)

            if glyph == HORIZ:
                hbar(0, cell)
            elif glyph == VERT:
                vbar(0, cell)
            elif glyph == CORNER_TL:
                vbar(mid, cell); hbar(mid, cell)
            elif glyph == CORNER_TR:
                vbar(mid, cell); hbar(0, mid + stroke)
            elif glyph == CORNER_BL:
                vbar(0, mid + stroke); hbar(mid, cell)
            elif glyph == CORNER_BR:
                vbar(0, mid + stroke); hbar(0, mid + stroke)

    parts.append("</svg>")
    return "\n".join(parts) + "\n"
