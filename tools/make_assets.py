#!/usr/bin/env python3
"""One-time-ish asset builder for SOULLOCK Top 3 Shorts.

Idempotent, no network. Creates under shorts/assets/:
  fonts/impact.ttf, fonts/consolab.ttf   copied from the Windows font dir
  frame_overlay.png                      1080x1920 RGBA: gradient hairlines, sparkle, SOULLOCK watermark
  watermark_keyhole.png                  keyhole orb + SOULLOCK mark for full-bleed Shorts (bottom-right)
  bar.png                                520x14 cyan->magenta bar (word cards + end card)
  sfx/impact.wav, boing.wav, slide_whistle.wav   synthesized signature kit, peak -6 dBFS

Usage:  python tools/make_assets.py
"""
from __future__ import annotations

import array
import math
import os
import random
import shutil
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "shorts" / "assets"
FONTS = ASSETS / "fonts"
SFX = ASSETS / "sfx"

CYAN = (0x2F, 0xE6, 0xE0)
MAGENTA = (0xC1, 0x3B, 0xFF)
PAPER = (0xF2, 0xF4, 0xF3)
W, H = 1080, 1920


def gradient(w: int, h: int) -> Image.Image:
    img = Image.new("RGBA", (w, h))
    px = img.load()
    for x in range(w):
        k = x / max(1, w - 1)
        c = tuple(int(round(CYAN[i] + (MAGENTA[i] - CYAN[i]) * k)) for i in range(3))
        for y in range(h):
            px[x, y] = (*c, 255)
    return img


def copy_fonts() -> None:
    FONTS.mkdir(parents=True, exist_ok=True)
    win_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for name in ("impact.ttf", "consolab.ttf"):
        src = win_fonts / name
        if not src.exists():
            raise SystemExit(f"missing system font: {name}")
        dst = FONTS / name
        if not dst.exists() or src.stat().st_size != dst.stat().st_size:
            shutil.copyfile(src, dst)


def sparkle(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill) -> None:
    inner = r * 0.22
    pts = []
    for i in range(8):
        ang = math.radians(i * 45 - 90)
        rad = r if i % 2 == 0 else inner
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    draw.polygon(pts, fill=fill)


def build_overlay() -> None:
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    # cyan -> magenta hairlines framing the gameplay panel (panel sits at y=560..1168)
    bar = gradient(W, 6)
    img.alpha_composite(bar, (0, 552))
    img.alpha_composite(bar, (0, 1170))

    # SOULLOCK watermark under the panel, right-aligned with wide tracking
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(FONTS / "consolab.ttf"), 46)
    text, tracking = "SOULLOCK", 6
    widths = [font.getlength(ch) for ch in text]
    total = sum(widths) + tracking * (len(text) - 1)
    x = 1024 - total
    y = 1196
    for ch, cw in zip(text, widths):
        draw.text((x, y), ch, font=font, fill=(*PAPER, 255))
        x += cw + tracking
    sparkle(draw, 1024 - total - 34, y + 27, 15, (*CYAN, 255))

    img.save(ASSETS / "frame_overlay.png")


def build_bar() -> None:
    gradient(520, 14).save(ASSETS / "bar.png")


def build_keyhole_watermark() -> None:
    """Bottom-right SOULLOCK mark for full-bleed Shorts: keyhole orb + small tracked wordmark.

    Transparent PNG (~300x72) drawn with a soft dark shadow so it reads on bright gameplay.
    """
    font = ImageFont.truetype(str(FONTS / "consolab.ttf"), 36)
    text, tracking = "SOULLOCK", 6
    widths = [font.getlength(ch) for ch in text]
    text_w = int(sum(widths) + tracking * (len(text) - 1))
    orb_r = 24
    gap = 14
    pad = 10  # room for the shadow
    w = pad * 2 + orb_r * 2 + gap + text_w
    h = pad * 2 + orb_r * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = pad + orb_r, h // 2

    def draw_mark(draw: ImageDraw.ImageDraw, dx: int, dy: int, colors: bool) -> None:
        ox, oy = cx + dx, cy + dy
        d_fill = (*CYAN, 255) if colors else (0, 0, 0, 170)
        k_fill = (0x0B, 0x0E, 0x11, 255) if colors else (0, 0, 0, 0)
        draw.ellipse([ox - orb_r, oy - orb_r, ox + orb_r, oy + orb_r], fill=d_fill)
        if colors:
            # keyhole: round head + flared stem, cut in near-black
            draw.ellipse([ox - orb_r * 0.30, oy - orb_r * 0.52, ox + orb_r * 0.30, oy + orb_r * 0.08], fill=k_fill)
            draw.polygon([(ox - orb_r * 0.22, oy), (ox + orb_r * 0.22, oy),
                          (ox + orb_r * 0.40, oy + orb_r * 0.62), (ox - orb_r * 0.40, oy + orb_r * 0.62)], fill=k_fill)
        tx = pad + orb_r * 2 + gap + dx
        ty = (h - 36) // 2 - 2 + dy
        for ch, cw in zip(text, widths):
            draw.text((tx, ty), ch, font=font, fill=(*PAPER, 255) if colors else (0, 0, 0, 170))
            tx += cw + tracking

    # shadow copy first (slightly offset), then the real mark on top
    draw_mark(d, 2, 3, False)
    draw_mark(d, 0, 0, True)
    img.save(ASSETS / "watermark_keyhole.png")


def write_wav(path: Path, mono: list[float], sr: int = 48000, peak: float = 0.5) -> None:
    top = max(1e-9, max(abs(v) for v in mono))
    scale = peak / top
    data = array.array("h")
    for v in mono:
        s = max(-32767, min(32767, int(round(max(-1.0, min(1.0, v * scale)) * 32767))))
        data.append(s)
        data.append(s)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())


def fade_tail(x: list[float], sr: int, ms: float = 12) -> list[float]:
    n = int(sr * ms / 1000)
    for i in range(min(n, len(x))):
        x[-1 - i] *= i / n
    return x


def synth_impact(sr: int = 48000) -> list[float]:
    """Short hard thump + click for clutch hits. 0.40s."""
    rnd = random.Random(7)
    n = int(sr * 0.40)
    out, phase, prev = [], 0.0, 0.0
    for i in range(n):
        t = i / sr
        phase += 2 * math.pi * (46 + 150 * math.exp(-t / 0.032)) / sr
        thump = math.sin(phase) * math.exp(-t / 0.07) * min(1.0, t / 0.0015)
        noise = rnd.uniform(-1, 1)
        click = (noise - prev) * math.exp(-t / 0.005) * 0.30
        prev = noise
        snap = math.sin(2 * math.pi * 990 * t) * math.exp(-t / 0.016) * 0.18
        out.append(math.tanh(1.5 * (thump * 0.95 + click + snap)))
    return fade_tail(out, sr)


def synth_boing(sr: int = 48000) -> list[float]:
    """Rubber-spring boing for whiffs and fails. 0.55s."""
    n = int(sr * 0.55)
    out, phase = [], 0.0
    for i in range(n):
        t = i / sr
        f = (150 + 130 * math.exp(-t / 0.11)) * (1 + 0.11 * math.exp(-t / 1.2) * math.sin(2 * math.pi * 24 * t))
        phase += 2 * math.pi * f / sr
        env = math.exp(-t / 0.17) * min(1.0, t / 0.004)
        out.append((math.sin(phase) + 0.35 * math.sin(2 * phase) * math.exp(-t / 0.08) + 0.12 * math.sin(3 * phase)) * env)
    return fade_tail(out, sr)


def synth_slide_whistle(sr: int = 48000) -> list[float]:
    """Descending slide-whistle for long/absurd falls. 0.55s."""
    rnd = random.Random(13)
    n = int(sr * 0.55)
    out, phase = [], 0.0
    for i in range(n):
        t = i / sr
        f = max(300.0, 1550 * math.exp(-t / 0.26)) * (1 + 0.012 * math.sin(2 * math.pi * 7 * t))
        phase += 2 * math.pi * f / sr
        env = min(1.0, t / 0.012) * (0.65 + 0.35 * math.exp(-t / 0.5))
        out.append((math.sin(phase) + 0.05 * rnd.uniform(-1, 1)) * env)
    return fade_tail(out, sr, 25)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    SFX.mkdir(parents=True, exist_ok=True)
    copy_fonts()
    build_overlay()
    build_bar()
    build_keyhole_watermark()
    write_wav(SFX / "impact.wav", synth_impact())
    write_wav(SFX / "boing.wav", synth_boing())
    write_wav(SFX / "slide_whistle.wav", synth_slide_whistle())
    for p in ["fonts/impact.ttf", "fonts/consolab.ttf", "frame_overlay.png", "bar.png", "watermark_keyhole.png",
              "sfx/impact.wav", "sfx/boing.wav", "sfx/slide_whistle.wav"]:
        f = ASSETS / p
        print(f"  ok  {p:<28} {f.stat().st_size:>8} bytes")


if __name__ == "__main__":
    main()
