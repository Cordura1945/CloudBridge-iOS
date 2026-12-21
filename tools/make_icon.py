#!/usr/bin/env python3
"""Renders the CloudBridge app icon (1024x1024 PNG) with the standard library only.
Mark: two nodes joined by a single arc on a deep ink-blue gradient."""
import math
import struct
import sys
import zlib

N = 1024


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    return tuple(lerp(a, b, t) for a, b in zip(c1, c2))


TOP = (0x14, 0x20, 0x4A)
BOTTOM = (0x24, 0x45, 0xD6)
WHITE = (255, 255, 255)
NODE2 = (0x9D, 0xB0, 0xFF)

# Arc: quadratic Bezier from P0 to P2 with control P1 (same geometry as BridgeMark in the app)
P0 = (0.24 * N, 0.64 * N)
P1 = (0.50 * N, 0.18 * N)
P2 = (0.76 * N, 0.64 * N)
STROKE = 0.075 * N / 2
NODE_R = 0.17 * N / 2

SAMPLES = [P0]
for i in range(1, 401):
    t = i / 400
    x = (1 - t) ** 2 * P0[0] + 2 * (1 - t) * t * P1[0] + t * t * P2[0]
    y = (1 - t) ** 2 * P0[1] + 2 * (1 - t) * t * P1[1] + t * t * P2[1]
    SAMPLES.append((x, y))


def dist_curve(x, y):
    best = 1e9
    for i in range(len(SAMPLES) - 1):
        ax, ay = SAMPLES[i]
        bx, by = SAMPLES[i + 1]
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L)) if L else 0.0
        px, py = ax + t * dx, ay + t * dy
        d = (x - px) ** 2 + (y - py) ** 2
        if d < best:
            best = d
    return math.sqrt(best)


def coverage(d, r):
    """Anti-aliased coverage for a shape with signed distance d - r."""
    return max(0.0, min(1.0, r - d + 0.5))


def main(out):
    # Precompute a coarse mask so the expensive curve distance runs only near the arc.
    rows = []
    min_y = int(min(p[1] for p in SAMPLES) - STROKE - 4)
    max_y = int(max(p[1] for p in SAMPLES) + STROKE + 4)
    for y in range(N):
        row = bytearray([0])
        for x in range(N):
            t = (x + y) / (2 * N)
            c = mix(TOP, BOTTOM, t)
            # soft highlight top-left
            hl = max(0.0, 1 - math.hypot(x - 0.25 * N, y - 0.2 * N) / (0.9 * N)) * 0.10
            c = mix(c, WHITE, hl)
            px, py = x + 0.5, y + 0.5
            if min_y <= y <= max_y and P0[0] - STROKE - 4 <= x <= P2[0] + STROKE + 4:
                a = coverage(dist_curve(px, py), STROKE)
                if a:
                    c = mix(c, WHITE, a)
            a = coverage(math.hypot(px - P0[0], py - P0[1]), NODE_R)
            if a:
                c = mix(c, WHITE, a)
            a = coverage(math.hypot(px - P2[0], py - P2[1]), NODE_R)
            if a:
                c = mix(c, NODE2, a)
            row += bytes(int(round(v)) for v in c)
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", N, N, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    with open(out, "wb") as f:
        f.write(png)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "AppIcon.png")
