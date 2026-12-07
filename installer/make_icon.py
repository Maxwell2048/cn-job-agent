"""Draw installer/app.ico (no image libraries): a rounded blue square with a white magnifier
over three evidence lines. Sizes 16-256 px, PNG-compressed entries.

    python installer/make_icon.py
"""
import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).with_name("app.ico")
SIZES = (16, 24, 32, 48, 64, 128, 256)
SS = 4  # supersampling per axis


def inside(x, y):
    """Colour at a point of the unit square (0..1), or None for transparent."""
    r = 0.2
    cx, cy = min(max(x, r), 1 - r), min(max(y, r), 1 - r)
    if (x - cx) ** 2 + (y - cy) ** 2 > r * r:
        return None
    t = (x + y) / 2
    bg = (int(37 + 30 * t), int(99 - 40 * t), int(235 - 40 * t))          # blue to indigo
    white = (255, 255, 255)
    for i, (y0, x1) in enumerate(((0.30, 0.62), (0.45, 0.50), (0.60, 0.42))):
        if 0.20 <= x <= x1 and y0 <= y <= y0 + 0.06:
            return white if i else (191, 219, 254)
    mx, my, mr = 0.58, 0.55, 0.17
    d = math.hypot(x - mx, y - my)
    if mr - 0.05 <= d <= mr:
        return white
    # handle: a thick segment from the ring towards the lower right
    hx0, hy0, hx1, hy1 = mx + mr * 0.70, my + mr * 0.70, 0.84, 0.81
    vx, vy = hx1 - hx0, hy1 - hy0
    u = max(0.0, min(1.0, ((x - hx0) * vx + (y - hy0) * vy) / (vx * vx + vy * vy)))
    if math.hypot(x - (hx0 + u * vx), y - (hy0 + u * vy)) <= 0.045:
        return white
    return bg


def render(n):
    rows = []
    for py in range(n):
        row = bytearray([0])
        for px in range(n):
            acc = [0, 0, 0, 0]
            for sy in range(SS):
                for sx in range(SS):
                    c = inside((px + (sx + 0.5) / SS) / n, (py + (sy + 0.5) / SS) / n)
                    if c:
                        acc[0] += c[0]; acc[1] += c[1]; acc[2] += c[2]; acc[3] += 255
            k = SS * SS
            a = acc[3] // k
            row += bytes([acc[0] // max(1, acc[3] // 255), acc[1] // max(1, acc[3] // 255),
                          acc[2] // max(1, acc[3] // 255), a]) if a else bytes(4)
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main():
    images = [render(n) for n in SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, data = b"", b""
    for n, png in zip(SIZES, images):
        entries += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(png), offset + len(data))
        data += png
    OUT.write_bytes(header + entries + data)
    print(OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
