#!/usr/bin/env python3
"""SOULLOCK thumbnail builder — local Pillow composite (no AI image model).

Takes a clean gameplay frame and renders the SOULLOCK thumbnail system.
Two styles:
  clean (default, matches the live Comp 1 thumbnail): full-bleed frame, stacked solid
        off-white Impact headline with cyan/magenta split + black stroke, Y2K sparkle,
        cyan->magenta gradient border frame + bottom bar, keyhole orb + SOULLOCK wordmark.
  worn  (old Comp 1 kit style): cropped frame, grunge specks in the fill, optional badge.

Outputs 1280x720 PNG + JPG.

Usage:
    py -3.15 tools/make_thumbnail.py --frame publish/comp-2/frames/f_4.08.jpg \
        --hook "BACK TO WALMART" --top 400 --out publish/comp-2/thumb
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT_IMPACT = ROOT / "shorts" / "assets" / "fonts" / "impact.ttf"
FONT_DISPLAY = ROOT / "shorts" / "assets" / "fonts" / "consolab.ttf"

INK = (11, 14, 17)         # #0B0E11 near-black
CYAN = (47, 230, 224)      # #2FE6E0
MAGENTA = (193, 59, 255)   # #C13BFF
WHITE = (242, 244, 243)    # #F2F4F3 off-white

W, H = 1280, 720


class ThumbError(Exception):
    pass


def fit_font(path: Path, text: str, max_width: int, max_size: int, min_size: int = 40) -> ImageFont.FreeTypeFont:
    for size in range(max_size, min_size - 1, -2):
        font = ImageFont.truetype(str(path), size)
        box = font.getbbox(text)
        if box[2] - box[0] <= max_width:
            return font
    return ImageFont.truetype(str(path), min_size)


def text_layer(size: tuple[int, int], lines: list[str], font: ImageFont.FreeTypeFont, xy: tuple[int, int],
               fill: tuple[int, int, int, int], stroke_width: int = 0, stroke_fill=None, leading: float = 1.0,
               spacing_extra: int = 0) -> Image.Image:
    """Render left-aligned stacked lines onto a transparent layer. Returns layer."""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    x, y = xy
    for line in lines:
        if spacing_extra:
            cx = x
            for ch in line:
                draw.text((cx, y), ch, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke_fill)
                cx += draw.textlength(ch, font=font) + spacing_extra
        else:
            draw.text((x, y), line, font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke_fill)
        y += int(font.size * leading)
    return layer


def crop_frame(frame: Image.Image) -> Image.Image:
    """Crop out the right-side stream chat and the bottom burned-in caption; keep 16:9."""
    src_w, src_h = frame.size
    if src_w * 9 == src_h * 16 and src_w >= 1900:
        # 1920x1080 gameplay capture: keep x 0..1600, y 30..930 (1600x900) -> drops chat column + caption strip
        box = (0, 30, 1580, 919)
    else:
        box = (0, 0, src_w, src_h)
    return frame.crop(box).resize((W, H), Image.LANCZOS)


def grade(img: Image.Image) -> Image.Image:
    img = ImageEnhance.Color(img).enhance(1.22)
    img = ImageEnhance.Contrast(img).enhance(1.10)
    img = ImageEnhance.Brightness(img).enhance(1.02)
    return img.convert("RGB")


def add_grain_and_scanlines(img: Image.Image, seed: int = 7) -> Image.Image:
    rng = random.Random(seed)
    noise = Image.effect_noise((W, H), 14).convert("L")
    noise_rgb = Image.merge("RGB", (noise, noise, noise))
    img = Image.blend(img, ImageChops.overlay(img, noise_rgb), 0.10)
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    for y in range(0, H, 3):
        d.line([(0, y), (W, y)], fill=(0, 0, 0, 20))
    return Image.alpha_composite(img.convert("RGBA"), overlay)


def left_pocket(img: Image.Image) -> Image.Image:
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    px = overlay.load()
    edge = 720
    for x in range(edge):
        t = x / edge
        alpha = int(246 * (1 - t) ** 1.25)
        for y in range(H):
            px[x, y] = (INK[0], INK[1], INK[2], alpha)
    # subtle full-frame vignette
    vignette = Image.new("L", (W, H), 0)
    vd = ImageDraw.Draw(vignette)
    vd.ellipse([-W * 0.15, -H * 0.25, W * 1.15, H * 1.25], fill=255)
    vignette = vignette.filter(ImageFilter.GaussianBlur(120))
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 110))
    dark.putalpha(ImageChops.invert(vignette).point(lambda v: int(v * 0.45)))
    overlay = Image.alpha_composite(overlay, dark)
    return Image.alpha_composite(img, overlay)


def add_sparkle(img: Image.Image, cx: int, cy: int, r: int = 30) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for radius, alpha in ((r * 1.9, 60), (r * 1.25, 120), (r, 255)):
        pts = []
        for i in range(8):
            ang = i * 3.14159265 / 4
            rr = radius if i % 2 == 0 else radius * 0.16
            pts.append((cx + rr * __import__("math").cos(ang), cy + rr * __import__("math").sin(ang)))
        color = (47, 230, 224, alpha) if alpha < 255 else (255, 255, 255, 255)
        d.polygon(pts, fill=color)
    return Image.alpha_composite(img, layer)


def add_bottom_bar(img: Image.Image) -> Image.Image:
    bar_h = 10
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for x in range(W):
        t = x / (W - 1)
        c = tuple(int(CYAN[i] + (MAGENTA[i] - CYAN[i]) * t) for i in range(3))
        d.line([(x, H - bar_h), (x, H - 1)], fill=c + (255,))
    return Image.alpha_composite(img, layer)


def add_border_frame(img: Image.Image, width: int = 6) -> Image.Image:
    """Cyan->magenta gradient frame around the whole thumbnail (clean style)."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for x in range(W):
        t = x / (W - 1)
        c = tuple(int(CYAN[i] + (MAGENTA[i] - CYAN[i]) * t) for i in range(3)) + (255,)
        d.line([(x, 0), (x, width - 1)], fill=c)
        d.line([(x, H - width), (x, H - 1)], fill=c)
    for y in range(width, H - width):
        t = y / (H - 1)
        lc = tuple(int(CYAN[i] + (MAGENTA[i] - CYAN[i]) * (t * 0.35)) for i in range(3)) + (255,)
        rc = tuple(int(CYAN[i] + (MAGENTA[i] - CYAN[i]) * (0.65 + t * 0.35)) for i in range(3)) + (255,)
        d.line([(0, y), (width - 1, y)], fill=lc)
        d.line([(W - width, y), (W - 1, y)], fill=rc)
    return Image.alpha_composite(img, layer)


def draw_orb(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, color: tuple[int, int, int] = CYAN) -> None:
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color + (255,))
    # keyhole cutout in ink
    draw.ellipse([cx - r * 0.30, cy - r * 0.52, cx + r * 0.30, cy + r * 0.08], fill=INK + (255,))
    draw.polygon([(cx - r * 0.22, cy + r * 0.0), (cx + r * 0.22, cy + r * 0.0), (cx + r * 0.40, cy + r * 0.62), (cx - r * 0.40, cy + r * 0.62)], fill=INK + (255,))


def add_watermark_clean(img: Image.Image, text: str, right: int, bottom: int, color: tuple[int, int, int] = WHITE) -> Image.Image:
    """SOULLOCK wordmark with the keyhole orb on its right (clean style)."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    font = ImageFont.truetype(str(FONT_DISPLAY), 26)
    spacing = 6
    tw = sum(d.textlength(ch, font=font) + spacing for ch in text) - spacing
    x = right - int(tw)
    cx = x
    for ch in text:
        d.text((cx, bottom - 30), ch, font=font, fill=color + (255,))
        cx += d.textlength(ch, font=font) + spacing
    draw_orb(d, right + 22, bottom - 16, 13, color=color)
    return Image.alpha_composite(img, layer)


def add_badge(img: Image.Image, text: str, xy: tuple[int, int]) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    font = ImageFont.truetype(str(FONT_DISPLAY), 19)
    spacing = 3
    tw = sum(d.textlength(ch, font=font) + spacing for ch in text) - spacing
    pad_x, h = 16, 38
    x, y = xy
    d.rounded_rectangle([x, y, x + int(tw) + pad_x * 2, y + h], radius=7, fill=INK + (215,), outline=CYAN + (255,), width=2)
    cx = x + pad_x
    for ch in text:
        d.text((cx, y + 9), ch, font=font, fill=WHITE + (255,))
        cx += d.textlength(ch, font=font) + spacing
    return Image.alpha_composite(img, layer)


def add_watermark(img: Image.Image, text: str, right: int, bottom: int) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    font = ImageFont.truetype(str(FONT_DISPLAY), 28)
    spacing = 6
    tw = sum(d.textlength(ch, font=font) + spacing for ch in text) - spacing
    x = right - int(tw)
    draw_orb(d, x - 26, bottom - 16, 14)
    cx = x
    for ch in text:
        d.text((cx, bottom - 32), ch, font=font, fill=WHITE + (255,))
        cx += d.textlength(ch, font=font) + spacing
    return Image.alpha_composite(img, layer)


def add_headline(img: Image.Image, lines: list[str], x: int, top: int, max_width: int, max_size: int,
                 seed: int = 11, worn: bool = True) -> tuple[Image.Image, int, int]:
    """Stacked Impact headline. Returns (img, block_width, block_height)."""
    biggest = max(lines, key=lambda s: len(s))
    font = fit_font(FONT_IMPACT, biggest, max_width, max_size)
    leading = 1.0
    block_h = int(len(lines) * font.size * leading)
    block_w = max(int(font.getbbox(line)[2] - font.getbbox(line)[0]) for line in lines)

    # shadow layer
    shadow = text_layer((W, H), lines, font, (x + 6, top + 8), (0, 0, 0, 190), stroke_width=6,
                        stroke_fill=(0, 0, 0, 190), leading=leading).filter(ImageFilter.GaussianBlur(5))
    img = Image.alpha_composite(img, shadow)

    # chromatic ghosts: cyan on the right edge, magenta on the left, just wide of the black stroke
    off = 13 if worn else 9
    cyan_ghost = text_layer((W, H), lines, font, (x + off, top - 1), CYAN + (255,), stroke_width=off - 2, leading=leading)
    magenta_ghost = text_layer((W, H), lines, font, (x - off, top - 1), MAGENTA + (255,), stroke_width=off - 2, leading=leading)
    img = Image.alpha_composite(img, magenta_ghost)
    img = Image.alpha_composite(img, cyan_ghost)

    # heavy black stroke + fill
    stroke_layer = text_layer((W, H), lines, font, (x, top), INK + (255,), stroke_width=7, stroke_fill=INK + (255,), leading=leading)
    fill_layer = text_layer((W, H), lines, font, (x, top), WHITE + (255,), stroke_width=0, leading=leading)

    if worn:
        # worn grunge edge: punch stray specks out of the fill alpha
        rng = random.Random(seed)
        wear = Image.new("L", (W, H), 255)
        wd = ImageDraw.Draw(wear)
        for _ in range(520):
            sx = rng.randint(x - 10, x + max_width + 20)
            sy = rng.randint(top - 10, top + block_h + 20)
            r = rng.choice([1, 1, 2, 2, 3])
            wd.ellipse([sx - r, sy - r, sx + r, sy + r], fill=rng.randint(40, 140))
        alpha = fill_layer.getchannel("A")
        fill_layer.putalpha(ImageChops.multiply(alpha, wear))

    img = Image.alpha_composite(img, stroke_layer)
    img = Image.alpha_composite(img, fill_layer)
    return img, block_w, block_h


def build(frame_path: Path, hook: str, badge: str, out_base: Path, style: str = "clean",
          x: int = 44, top: int = 84, max_width: int = 560, max_size: int = 172) -> tuple[Path, Path]:
    if not frame_path.is_file():
        raise ThumbError(f"Frame not found: {frame_path}")
    for f in (FONT_IMPACT, FONT_DISPLAY):
        if not f.is_file():
            raise ThumbError(f"Font missing: {f}")
    worn = style == "worn"
    img = Image.open(frame_path).convert("RGB")
    if worn:
        img = crop_frame(img)
        img = grade(img)
        img = add_grain_and_scanlines(img)
        img = left_pocket(img)
    else:
        # clean: full-bleed frame like the live Comp 1 thumbnail, just resized
        img = img.resize((W, H), Image.LANCZOS)
        img = ImageEnhance.Contrast(img).enhance(1.06).convert("RGBA")

    words = hook.upper().split()
    if len(words) >= 3:
        # balanced 2-3 line stacks: "HIT BY A PARROT" -> ["HIT", "BY A", "PARROT"] via greedy fit at max width
        lines, cur = [], []
        for w in words:
            trial = " ".join(cur + [w])
            probe_font = ImageFont.truetype(str(FONT_IMPACT), 120)
            if cur and probe_font.getbbox(trial)[2] > max_width:
                lines.append(" ".join(cur))
                cur = [w]
            else:
                cur.append(w)
        if cur:
            lines.append(" ".join(cur))
    else:
        lines = [" ".join(words)]

    img, block_w, block_h = add_headline(img, lines, x=x, top=top, max_width=max_width, max_size=max_size, worn=worn)

    if worn:
        # sparkle on the headline's outer corner (top-right of the block)
        img = add_sparkle(img, 606, 92, 30)
        img = add_sparkle(img, 64, 640, 13)
        if badge:
            img = add_badge(img, badge.upper(), (40, 32))
        img = add_bottom_bar(img)
        img = add_watermark(img, "SOULLOCK", right=1240, bottom=690)
    else:
        img = add_sparkle(img, min(W - 90, x + block_w + 26), max(70, top - 6), 28)
        img = add_sparkle(img, 64, 640, 13)
        img = add_bottom_bar(img)
        img = add_border_frame(img)
        img = add_watermark_clean(img, "SOULLOCK", right=1232, bottom=690)

    out_base.parent.mkdir(parents=True, exist_ok=True)
    png_path = out_base.with_suffix(".png")
    jpg_path = out_base.with_suffix(".jpg")
    rgb = img.convert("RGB")
    rgb.save(png_path, "PNG", optimize=True)
    rgb.save(jpg_path, "JPEG", quality=92, optimize=True, subsampling=1)
    if png_path.stat().st_size > 2 * 1024 * 1024 and jpg_path.stat().st_size <= 2 * 1024 * 1024:
        print(f"NOTE: PNG is {png_path.stat().st_size / 1024:.0f} KB (>2 MB YouTube thumbnail limit) — upload the JPG instead.")
    return png_path, jpg_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a SOULLOCK thumbnail locally with Pillow.")
    parser.add_argument("--frame", required=True, help="Source gameplay frame (jpg/png).")
    parser.add_argument("--hook", required=True, help='Headline, e.g. "HIT BY A PARROT".')
    parser.add_argument("--badge", default="", help='Top-left badge, e.g. "EDITOR\'S PICK" (worn style only).')
    parser.add_argument("--style", choices=["clean", "worn"], default="clean", help="clean = live Comp 1 look (default); worn = old grunge kit look.")
    parser.add_argument("--x", type=int, default=44, help="Headline left x (clean style).")
    parser.add_argument("--top", type=int, default=84, help="Headline top y (clean style; lower it to keep a facecam clear).")
    parser.add_argument("--max-width", type=int, default=560, help="Headline max line width (clean style).")
    parser.add_argument("--max-size", type=int, default=172, help="Headline max font size (clean style).")
    parser.add_argument("--out", default=str(ROOT / "publish" / "comp-1" / "thumb"), help="Output path base (writes .png + .jpg).")
    args = parser.parse_args(argv)
    try:
        png, jpg = build(Path(args.frame), args.hook, args.badge, Path(args.out), style=args.style,
                         x=args.x, top=args.top, max_width=args.max_width, max_size=args.max_size)
    except ThumbError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {png} ({png.stat().st_size / 1024:.0f} KB)")
    print(f"Wrote {jpg} ({jpg.stat().st_size / 1024:.0f} KB)")
    im = Image.open(png)
    print(f"Size {im.size[0]}x{im.size[1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
