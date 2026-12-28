"""Generate the application icon (PNG + multi-resolution ICO) with Pillow."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
DESKTOP_BUILD = ROOT / "desktop" / "build"
PUBLIC_ICONS = ROOT / "frontend" / "public" / "icons"
DESKTOP_BUILD.mkdir(parents=True, exist_ok=True)
PUBLIC_ICONS.mkdir(parents=True, exist_ok=True)

S = 1024


def lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient_square(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = img.load()
    c0, c1, c2 = (15, 118, 110), (14, 116, 144), (37, 99, 235)
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * size)
            if t < 0.55:
                col = lerp(c0, c1, t / 0.55)
            else:
                col = lerp(c1, c2, (t - 0.55) / 0.45)
            px[x, y] = (*col, 255)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.265), fill=255)
    img.putalpha(mask)
    return img


def dashed_curve(draw: ImageDraw.ImageDraw, points: list[tuple[float, float]], color: tuple[int, int, int, int], width: int, dash: int = 34, gap: int = 26) -> None:
    # Sample along a quadratic Bezier through three points and draw dashes.
    p0, p1, p2 = points
    samples = 600
    coords = []
    for i in range(samples + 1):
        t = i / samples
        x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t ** 2 * p2[0]
        y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t ** 2 * p2[1]
        coords.append((x, y))
    # Walk along the polyline, drawing dashes.
    acc = 0.0
    drawing = True
    on_left = dash
    prev = coords[0]
    for pt in coords[1:]:
        seg = math.dist(prev, pt)
        acc += seg
        if drawing:
            draw.line([prev, pt], fill=color, width=width)
        if drawing and acc >= on_left:
            drawing = False
            acc = 0.0
            on_left = gap
        elif not drawing and acc >= on_left:
            drawing = True
            acc = 0.0
            on_left = dash
        prev = pt


def build_icon() -> Image.Image:
    base = gradient_square(S)
    overlay = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    # subtle decorative circles
    d.ellipse([600, -180, 1160, 380], fill=(255, 255, 255, 20))
    d.ellipse([-220, 640, 330, 1190], fill=(253, 230, 138, 26))

    # route curve from bottom-left to top-right (dashed white)
    dashed_curve(d, [(170, 760), (430, 470), (850, 220)], (255, 255, 255, 150), 42, dash=38, gap=34)
    d.ellipse([112, 702, 228, 818], fill=(253, 230, 138, 255))
    d.ellipse([792, 162, 908, 278], fill=(253, 230, 138, 255))

    # location pin (white) with teal center
    cx, cy = 512, 470
    r = 205
    # pin body: circle + tapering tail
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, 255))
    d.polygon([(cx - 150, cy + 140), (cx + 150, cy + 140), (cx, cy + 330)], fill=(255, 255, 255, 255))
    d.ellipse([cx - 72, cy - 72, cx + 72, cy + 72], fill=(15, 118, 110, 255))
    d.ellipse([cx - 30, cy - 30, cx + 30, cy + 30], fill=(255, 255, 255, 255))

    # sparkle bottom-right
    sx, sy, sr = 790, 760, 74
    pts = []
    for i in range(8):
        ang = -math.pi / 2 + i * math.pi / 4
        rr = sr if i % 2 == 0 else sr * 0.28
        pts.append((sx + rr * math.cos(ang), sy + rr * math.sin(ang)))
    d.polygon(pts, fill=(253, 230, 138, 255))

    combined = Image.alpha_composite(base, overlay)
    # soft inner highlight
    hl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hl)
    hd.rounded_rectangle([26, 26, S - 26, S - 26], radius=int(S * 0.25), outline=(255, 255, 255, 46), width=14)
    combined = Image.alpha_composite(combined, hl)
    return combined


def main() -> None:
    icon = build_icon()
    icon.resize((512, 512), Image.LANCZOS).save(DESKTOP_BUILD / "icon.png")
    icon.resize((512, 512), Image.LANCZOS).save(PUBLIC_ICONS / "icon-512.png")
    icon.resize((192, 192), Image.LANCZOS).save(PUBLIC_ICONS / "icon-192.png")
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    icon.save(DESKTOP_BUILD / "icon.ico", format="ICO", sizes=ico_sizes)
    # Also produce a 256 PNG for NSIS / shortcuts
    icon.resize((256, 256), Image.LANCZOS).save(DESKTOP_BUILD / "icon-256.png")
    print("Icons written to", DESKTOP_BUILD, "and", PUBLIC_ICONS)


if __name__ == "__main__":
    main()
