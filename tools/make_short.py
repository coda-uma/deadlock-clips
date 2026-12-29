#!/usr/bin/env python3
"""SOULLOCK Top 3 renderer - one JSON in, one vertical MP4 out.

Two templates:
    framed    (default) Top 3 panel layout: hairlines, eyebrow, rank top-right of the panel, watermark below.
    fullbleed CF3-style 9:16 gameplay crop, floating ghost rank number top-left, keyhole orb + SOULLOCK mark
              bottom-right of the gameplay. Set "template": "fullbleed" in the manifest or pass --template.

Usage:
    python tools/make_short.py shorts/top3-01.json              # render + QC
    python tools/make_short.py shorts/top3-01.json --dry-run    # timeline + command only
    python tools/make_short.py shorts/top3-01.json --out path.mp4
    python tools/make_short.py shorts/top3-01.json --template fullbleed

Needs FFmpeg + ffprobe on PATH and shorts/assets/ built once by tools/make_assets.py.
No network calls. Output is written to a temp file, ffprobe-validated, then moved into place.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

try:  # Pillow only measures text widths; without it we fall back to a rough estimate
    from PIL import ImageFont
except Exception:
    ImageFont = None

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "shorts" / "assets"
FONT_IMPACT = ASSETS / "fonts" / "impact.ttf"
FONT_CONSOLAS = ASSETS / "fonts" / "consolab.ttf"
OVERLAY = ASSETS / "frame_overlay.png"
BAR = ASSETS / "bar.png"
WATERMARK = ASSETS / "watermark_keyhole.png"
SFX_DIR = ASSETS / "sfx"
OUT_DIR = ROOT / "shorts" / "out"

W, H, FPS = 1080, 1920, 30
PANEL_Y, PANEL_H, PANEL_W = 560, 608, 1080
SAFE_W = 980

INK, PAPER, CYAN, MAGENTA, MUTED = "0x0B0E11", "0xF2F4F3", "0x2FE6E0", "0xC13BFF", "0x8A929B"
TARGET_DUR = (25.0, 55.0)  # override per episode with "target_dur": [min, max] in the manifest


# ---------------------------------------------------------------- helpers

def fnum(x: float) -> str:
    return f"{x:.3f}".rstrip("0").rstrip(".")


def clean(text: str) -> str:
    """Make text safe inside a single-quoted FFmpeg filter option (double-level escaping:
    apostrophes become typographic apostrophes; \\ : , ; are backslash-escaped)."""
    s = text.replace("'", "\u2019").replace("\n", " ").strip()
    for ch in ("\\", ":", ",", ";"):
        s = s.replace(ch, "\\" + ch)
    return s


def text_w(text: str, font: Path, size: int) -> float:
    if ImageFont is not None:
        try:
            return float(ImageFont.truetype(str(font), size).getlength(text))
        except Exception:
            pass
    k = 0.50 if font == FONT_IMPACT else 0.55
    return len(text) * size * k


def dt(text: str, font: Path, size: int, color: str, x, y, extra: str = "") -> str:
    """One drawtext filter. font path must be relative to ROOT (no drive colon)."""
    f = font.relative_to(ROOT).as_posix()
    return (f"drawtext=fontfile={f}:text='{clean(text)}':fontsize={size}:fontcolor={color}:"
            f"x={x}:y={y}:expansion=none{extra}")


def fit_size(lines: list[str], font: Path, base: int, max_w: float = SAFE_W) -> int:
    widest = max(text_w(l, font, base) for l in lines)
    if widest <= max_w:
        return base
    return max(24, int(base * max_w / widest))


def wrap_label(label: str, font: Path, max_w: float = SAFE_W, max_size: int = 190, max_lines: int = 2):
    words = label.upper().split()
    for size in range(max_size, 60, -4):
        lines, cur = [], ""
        for w in words:
            trial = (cur + " " + w).strip()
            if text_w(trial, font, size) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        if len(lines) <= max_lines:
            return size, lines
    return 60, words


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


# ---------------------------------------------------------------- timeline

def build_timeline(data: dict) -> list[dict]:
    clips = sorted(data["clips"], key=lambda c: -int(c["rank"]))
    cards = {int(c["after_rank"]): c for c in data.get("cards", [])}
    segs: list[dict] = []
    for clip in clips:
        clip = dict(clip)
        clip["length"] = round(float(clip["out"]) - float(clip["in"]), 3)
        if clip["length"] <= 0.5:
            raise SystemExit(f"clip rank {clip['rank']}: out must be after in")
        segs.append({"type": "clip", "clip": clip, "frames": int(round(clip["length"] * FPS))})
        card = cards.get(int(clip["rank"]))
        if card:
            secs = float(card.get("seconds", 1.1))
            segs.append({"type": "card", "card": card, "seconds": secs, "frames": int(round(secs * FPS))})
    end_secs = float(data.get("end_seconds", 0))  # 0 = hard end on the #1 payoff, no end card
    if end_secs > 0:
        segs.append({"type": "end", "seconds": end_secs, "frames": int(round(end_secs * FPS))})
    f = 0
    for s in segs:
        s["start_frame"] = f
        s["start"] = f / FPS
        f += s["frames"]
        s["end"] = f / FPS
    return segs


def seg_label(s: dict) -> str:
    if s["type"] == "clip":
        c = s["clip"]
        return f"clip #{c['rank']}  {c['streamer']}  (in {fnum(float(c['in']))} -> out {fnum(float(c['out']))})"
    if s["type"] == "card":
        c = s["card"]
        return f"card  {c.get('eyebrow', '')} {c.get('label', '')}".rstrip()
    return "end card  FULL COMP ON THE CHANNEL"


def print_timeline(segs: list[dict], total: float) -> None:
    print(f"{'seg':>3}  {'start':>6}  {'end':>6}  {'len':>6}  what")
    for i, s in enumerate(segs, 1):
        print(f"{i:>3}  {s['start']:>6.2f}  {s['end']:>6.2f}  {s['end'] - s['start']:>6.2f}  {seg_label(s)}")
    print(f"total {total:.2f}s ({sum(s['frames'] for s in segs)} frames @ {FPS}fps)")


# ---------------------------------------------------------------- filter graph

def build_command(data: dict, segs: list[dict], tmp_out: Path):
    inputs: list[str] = []
    graph: list[str] = []
    n_in = 0

    def add_input(args: list[str]) -> int:
        nonlocal n_in
        inputs.extend(args)
        idx = n_in
        n_in += 1
        return idx

    headline = [str(l) for l in data.get("headline", []) if str(l).strip()]
    has_headline = bool(headline)
    h_size = fit_size(headline, FONT_IMPACT, 148) if has_headline else 148
    eyebrow_y = 206 if has_headline else 484  # no headline -> eyebrow sits as a tag right above the panel
    end = data.get("end_card") or {}
    e_main = [str(l) for l in end.get("main", [])] or ["FULL COMP ON", "THE CHANNEL"]
    e_size = fit_size(e_main, FONT_IMPACT, 104)
    e_eyebrow = end.get("eyebrow", "SOULLOCK TOP 3")
    e_sub = end.get("sub", "")

    v_labels: list[str] = []
    a_labels: list[str] = []
    clip_start: dict[int, tuple[float, float]] = {}  # rank -> (episode start s, in s)

    for si, s in enumerate(segs):
        if s["type"] == "clip":
            c = s["clip"]
            length = c["length"]
            frames = s["frames"]
            start_ms = int(round(s["start"] * 1000))
            clip_start[int(c["rank"])] = (s["start"], float(c["in"]))
            ci = add_input(["-ss", fnum(float(c["in"])), "-t", fnum(length), "-i", rel(ROOT / c["src"])])
            oi = add_input(["-loop", "1", "-framerate", str(FPS), "-t", fnum(length), "-i", rel(OVERLAY)])

            # blur cut at joins with another clip: outgoing blurs out, incoming resolves from blur.
            # The blur is applied to the gameplay panel only - UI text/bars/number stay crisp on top.
            blur_in = si > 0 and segs[si - 1]["type"] == "clip"
            blur_out = si < len(segs) - 1 and segs[si + 1]["type"] == "clip"
            tr = data.get("transition") or {}
            t_in = float(tr.get("blur_in", 0.35))
            t_out = float(tr.get("blur_out", 0.30))
            sigma = float(tr.get("sigma", 28))
            pre = (f"trim=end={fnum(length)},setpts=PTS-STARTPTS,fps={FPS},"
                   f"scale={PANEL_W}:{PANEL_H}:flags=lanczos,setsar=1")
            if blur_in or blur_out:
                graph.append(f"[{ci}:v]{pre},split[q{si}s][q{si}b]")
                graph.append(f"[q{si}b]gblur=sigma={fnum(sigma)}[q{si}blur]")
                fades = ["format=rgba"]
                if blur_in:
                    fades.append(f"fade=t=in:st=0:d={fnum(t_in)}:alpha=1")
                if blur_out:
                    fades.append(f"fade=t=out:st={fnum(max(0.0, length - t_out))}:d={fnum(t_out)}:alpha=1")
                graph.append(f"[q{si}s]" + ",".join(fades) + f"[q{si}sharp]")
                graph.append(f"[q{si}blur][q{si}sharp]overlay=0:0:format=auto,format=yuv420p,"
                             f"pad={W}:{H}:0:{PANEL_Y}:color={INK}[q{si}pad]")
            else:
                graph.append(f"[{ci}:v]{pre},pad={W}:{H}:0:{PANEL_Y}:color={INK}[q{si}pad]")

            chain = [
                # eyebrow (optional headline sits above it when provided)
                dt(data.get("series", "SOULLOCK Top 3").upper().replace("SOULLOCK ", "SOULLOCK // "), FONT_CONSOLAS, 40, CYAN, 56, eyebrow_y),
            ]
            # headline (optional): cyan ghost, magenta ghost, main
            if has_headline:
                for li, line in enumerate(headline[:2]):
                    y = 262 + li * 140
                    chain += [
                        dt(line, FONT_IMPACT, h_size, CYAN, 45, y),
                        dt(line, FONT_IMPACT, h_size, MAGENTA, 55, y),
                        dt(line, FONT_IMPACT, h_size, PAPER, 50, y),
                    ]
            # rank number: single active rank, top-right corner of the gameplay panel (over the video, no scrim)
            active = str(int(c["rank"]))
            chain += [
                dt(active, FONT_IMPACT, 150, CYAN, "w-41-text_w", 574),
                dt(active, FONT_IMPACT, 150, MAGENTA, "w-31-text_w", 574),
                dt(active, FONT_IMPACT, 150, PAPER, "w-36-text_w", 574, ":borderw=7:bordercolor=black@0.85"),
            ]
            # credit chip under the panel
            chain.append(dt(str(c["streamer"]), FONT_CONSOLAS, 48, PAPER, 56, 1196))
            graph.append(f"[q{si}pad]" + ",".join(chain) + f"[b{si}]")
            graph.append(f"[{oi}:v]format=rgba[ov{si}]")
            graph.append(f"[b{si}][ov{si}]overlay=0:0:format=auto,trim=end_frame={frames},setpts=PTS-STARTPTS,format=yuv420p[v{si}]")
            v_labels.append(f"[v{si}]")
            # audio: clip at its episode start
            graph.append(f"[{ci}:a]atrim=end={fnum(length)},asetpts=PTS-STARTPTS,aresample=48000,"
                         f"aformat=sample_fmts=fltp:channel_layouts=stereo,volume=1.0,"
                         f"adelay=delays={start_ms}:all=1[a{si}]")
            a_labels.append(f"[a{si}]")

        elif s["type"] == "card":
            card = s["card"]
            secs, frames = s["seconds"], s["frames"]
            t = fnum(secs)
            col = add_input(["-f", "lavfi", "-t", t, "-i", f"color=c={PAPER}:s={W}x{H}:r={FPS}"])
            bi = add_input(["-loop", "1", "-framerate", str(FPS), "-t", t, "-i", rel(BAR)])
            size, lines = wrap_label(str(card["label"]), FONT_IMPACT)
            line_h = int(round(size * 0.95))
            y0 = 930 if len(lines) > 1 else 960
            graph.append(f"[{col}:v]setsar=1[c0_{si}]")
            graph.append(f"[{bi}:v]format=rgba[bar{si}]")
            graph.append(f"[c0_{si}][bar{si}]overlay=280:850[c1_{si}]")
            card_dt = [
                dt(data.get("series", "SOULLOCK Top 3").upper().replace("SOULLOCK ", "SOULLOCK // "), FONT_CONSOLAS, 40, INK, 56, 206),
                dt(str(card.get("eyebrow", "")), FONT_IMPACT, 190, MAGENTA, "(w-text_w)/2", 620),
            ]
            for li, line in enumerate(lines):
                card_dt.append(dt(line, FONT_IMPACT, size, INK, "(w-text_w)/2", y0 + li * line_h))
            graph.append(f"[c1_{si}]" + ",".join(card_dt) +
                         f",trim=end_frame={frames},setpts=PTS-STARTPTS,format=yuv420p[v{si}]")
            v_labels.append(f"[v{si}]")

        else:  # end card
            secs, frames = s["seconds"], s["frames"]
            t = fnum(secs)
            col = add_input(["-f", "lavfi", "-t", t, "-i", f"color=c={INK}:s={W}x{H}:r={FPS}"])
            bi = add_input(["-loop", "1", "-framerate", str(FPS), "-t", t, "-i", rel(BAR)])
            graph.append(f"[{col}:v]setsar=1[c0_{si}]")
            graph.append(f"[{bi}:v]format=rgba[bar{si}]")
            graph.append(f"[c0_{si}][bar{si}]overlay=280:840[c1_{si}]")
            chain = [
                # SOULLOCK wordmark with chromatic split
                dt("SOULLOCK", FONT_IMPACT, 150, CYAN, "(w-text_w)/2-5", 620),
                dt("SOULLOCK", FONT_IMPACT, 150, MAGENTA, "(w-text_w)/2+5", 620),
                dt("SOULLOCK", FONT_IMPACT, 150, PAPER, "(w-text_w)/2", 620),
                dt(e_eyebrow, FONT_CONSOLAS, 40, CYAN, "(w-text_w)/2", 900),
            ]
            for li, line in enumerate(e_main[:2]):
                chain.append(dt(line, FONT_IMPACT, e_size, PAPER, "(w-text_w)/2", 966 + li * int(round(e_size * 0.98))))
            if e_sub:
                chain.append(dt(e_sub, FONT_CONSOLAS, 40, MUTED, "(w-text_w)/2", 1206))
            graph.append(f"[c1_{si}]" + ",".join(chain) +
                         f",trim=end_frame={frames},setpts=PTS-STARTPTS,format=yuv420p[v{si}]")
            v_labels.append(f"[v{si}]")

    # SFX cues (source-clip time -> episode time)
    for k, cue in enumerate(data.get("sfx", [])):
        rank = int(cue["clip_rank"])
        if rank not in clip_start:
            raise SystemExit(f"sfx cue references unknown clip_rank {rank}")
        f = SFX_DIR / cue["file"]
        if not f.exists():
            raise SystemExit(f"missing sfx asset: {rel(f)} (run tools/make_assets.py)")
        ms = int(round((clip_start[rank][0] + float(cue["src_time"]) - clip_start[rank][1]) * 1000))
        if ms < 0:
            raise SystemExit(f"sfx cue {k} lands before episode start")
        si_idx = add_input(["-i", rel(f)])
        graph.append(f"[{si_idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                     f"volume={fnum(float(cue.get('gain', 0.5)))},adelay=delays={ms}:all=1[sfx{k}]")
        a_labels.append(f"[sfx{k}]")

    n_seg = len(segs)
    graph.append("".join(v_labels) + f"concat=n={n_seg}:v=1:a=0[vout]")
    total = segs[-1]["end"]
    gain_db = float(data.get("master_gain_db", 3.0))  # lifts the mix to ~-14 LUFS (silent cards pull it down)
    graph.append("".join(a_labels) + f"amix=inputs={len(a_labels)}:normalize=0:duration=longest,"
                 f"volume={fnum(gain_db)}dB,alimiter=limit=0.89:level=false:attack=5:release=60,"
                 f"apad=whole_dur={total:.6f},atrim=end={total:.6f}[aout]")

    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *inputs,
           "-filter_complex", ";".join(graph),
           "-map", "[vout]", "-map", "[aout]",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-r", str(FPS),
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", "-t", f"{total:.6f}", rel(tmp_out)]
    return cmd, total


# ---------------------------------------------------------------- full-bleed template

CROP_W_16X9 = 608  # 9:16 window inside a 1920x1080 gameplay frame (even width for yuv420)


def build_command_fullbleed(data: dict, segs: list[dict], tmp_out: Path):
    """Full-bleed 9:16 template (CF3-style): gameplay fills the vertical frame.

    - Each 16:9 source clip is cropped to a 9:16 window (default centered; per-clip
      "crop_x" 0..1 moves the window left/right) and scaled to 1080x1920.
    - Rank number floats as a ghost numeral (cyan/magenta split + black stroke) centered
      directly under the in-game score plates at the top; pops in, then settles to partial
      opacity so it never fights the action. fullbleed.rank_pos [x, y] overrides the spot,
      fullbleed.rank_y (default 150) moves it vertically; per-clip "rank_xy" / "rank_hidden" override.
    - Streamer name tag sits top-left where the rank numeral used to be (Consolas Bold,
      black outline; default [44, 246]; fullbleed.name_pos / name_size override).
    - Keyhole orb + SOULLOCK mark sits bottom-right inside the Shorts-safe zone
      (fullbleed.watermark.right / .bottom override).
    - Blur cuts still apply to the gameplay; rank + name + mark are drawn crisp on top.
    - Legacy cards and end card are ignored in this template.
    """
    fb = data.get("fullbleed") or {}
    rank_size = int(fb.get("rank_size", 150))
    rank_pos = fb.get("rank_pos")  # optional [x, y]; default = centered under the score
    rank_y = int(fb.get("rank_y", 150))
    hold = float(fb.get("rank_hold", 0.6))
    fade = float(fb.get("rank_fade", 0.12))
    rest_alpha = float(fb.get("rank_rest_alpha", 0.55))
    name_pos = fb.get("name_pos", [44, 246])
    name_size = int(fb.get("name_size", 46))
    alpha_expr = f"if(lt(t,{fnum(fade)}),t/{fnum(fade)},if(lt(t,{fnum(hold)}),1,{fnum(rest_alpha)}))"
    wm_cfg = fb.get("watermark") or {}
    wm_right = int(wm_cfg.get("right", 920))    # inside Shorts safe zone (right UI column starts ~x=940)
    wm_bottom = int(wm_cfg.get("bottom", 1470))  # above the Shorts caption/music strip
    wm_opacity = float(wm_cfg.get("opacity", 0.92))
    if ImageFont is None:
        raise SystemExit("Pillow is required to read the watermark size for the fullbleed template.")
    from PIL import Image
    with Image.open(WATERMARK) as wm_im:
        wm_w, wm_h = wm_im.size
    wm_x, wm_y = wm_right - wm_w, wm_bottom - wm_h

    inputs: list[str] = []
    graph: list[str] = []
    n_in = 0

    def add_input(args: list[str]) -> int:
        nonlocal n_in
        inputs.extend(args)
        idx = n_in
        n_in += 1
        return idx

    tr = data.get("transition") or {}
    t_in = float(tr.get("blur_in", 0.35))
    t_out = float(tr.get("blur_out", 0.30))
    sigma = float(tr.get("sigma", 28))

    v_labels: list[str] = []
    a_labels: list[str] = []
    clip_start: dict[int, tuple[float, float]] = {}
    clip_segs = [s for s in segs if s["type"] == "clip"]

    for si, s in enumerate(clip_segs):
        c = s["clip"]
        length = c["length"]
        frames = s["frames"]
        start_ms = int(round(s["start"] * 1000))
        clip_start[int(c["rank"])] = (s["start"], float(c["in"]))
        ci = add_input(["-ss", fnum(float(c["in"])), "-t", fnum(length), "-i", rel(ROOT / c["src"])])
        wi = add_input(["-loop", "1", "-framerate", str(FPS), "-t", fnum(length), "-i", rel(WATERMARK)])

        crop_x = float(c.get("crop_x", fb.get("crop_x", 0.5)))
        blur_in = si > 0
        blur_out = si < len(clip_segs) - 1
        pre = (f"trim=end={fnum(length)},setpts=PTS-STARTPTS,fps={FPS},"
               f"crop={CROP_W_16X9}:ih:(iw-{CROP_W_16X9})*{fnum(crop_x)}:0,"
               f"scale={W}:{H}:flags=lanczos,setsar=1")
        if blur_in or blur_out:
            graph.append(f"[{ci}:v]{pre},split[q{si}s][q{si}b]")
            graph.append(f"[q{si}b]gblur=sigma={fnum(sigma)}[q{si}blur]")
            fades = ["format=rgba"]
            if blur_in:
                fades.append(f"fade=t=in:st=0:d={fnum(t_in)}:alpha=1")
            if blur_out:
                fades.append(f"fade=t=out:st={fnum(max(0.0, length - t_out))}:d={fnum(t_out)}:alpha=1")
            graph.append(f"[q{si}s]" + ",".join(fades) + f"[q{si}sharp]")
            graph.append(f"[q{si}blur][q{si}sharp]overlay=0:0:format=auto,format=yuv420p[q{si}base]")
        else:
            graph.append(f"[{ci}:v]{pre},format=yuv420p[q{si}base]")

        chain: list[str] = []
        # streamer tag where the rank numeral used to sit (top-left)
        if not c.get("name_hidden"):
            tag = str(c["streamer"])
            if not tag.startswith("@"):
                tag = "@" + tag
            nx, ny = int(name_pos[0]), int(name_pos[1])
            chain.append(dt(tag, FONT_CONSOLAS, name_size, PAPER, nx, ny,
                            ":borderw=5:bordercolor=black@0.80:alpha='if(lt(t,0.12),t/0.12,1)'"))
        # rank numeral: centered under the in-game score by default
        if not c.get("rank_hidden"):
            active = str(int(c["rank"]))
            aopt = f":alpha='{alpha_expr}'"
            xy = c.get("rank_xy") or rank_pos
            if xy:
                rx, ry = int(xy[0]), int(xy[1])
                xs = (str(rx - 7), str(rx + 7), str(rx))
            else:
                ry = rank_y
                xs = ("((w-text_w)/2)-7", "((w-text_w)/2)+7", "(w-text_w)/2")
            chain += [
                dt(active, FONT_IMPACT, rank_size, CYAN, xs[0], ry - 2, aopt),
                dt(active, FONT_IMPACT, rank_size, MAGENTA, xs[1], ry - 2, aopt),
                dt(active, FONT_IMPACT, rank_size, PAPER, xs[2], ry, aopt + ":borderw=7:bordercolor=black@0.85"),
            ]
        if chain:
            graph.append(f"[q{si}base]" + ",".join(chain) + f"[b{si}]")
            base = f"[b{si}]"
        else:
            base = f"[q{si}base]"
        graph.append(f"[{wi}:v]format=rgba,colorchannelmixer=aa={fnum(wm_opacity)}[wm{si}]")
        graph.append(f"{base}[wm{si}]overlay={wm_x}:{wm_y}:format=auto,trim=end_frame={frames},"
                     f"setpts=PTS-STARTPTS,format=yuv420p[v{si}]")
        v_labels.append(f"[v{si}]")
        graph.append(f"[{ci}:a]atrim=end={fnum(length)},asetpts=PTS-STARTPTS,aresample=48000,"
                     f"aformat=sample_fmts=fltp:channel_layouts=stereo,volume=1.0,"
                     f"adelay=delays={start_ms}:all=1[a{si}]")
        a_labels.append(f"[a{si}]")

    for k, cue in enumerate(data.get("sfx", [])):
        rank = int(cue["clip_rank"])
        if rank not in clip_start:
            raise SystemExit(f"sfx cue references unknown clip_rank {rank}")
        f = SFX_DIR / cue["file"]
        if not f.exists():
            raise SystemExit(f"missing sfx asset: {rel(f)} (run tools/make_assets.py)")
        ms = int(round((clip_start[rank][0] + float(cue["src_time"]) - clip_start[rank][1]) * 1000))
        if ms < 0:
            raise SystemExit(f"sfx cue {k} lands before episode start")
        si_idx = add_input(["-i", rel(f)])
        graph.append(f"[{si_idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                     f"volume={fnum(float(cue.get('gain', 0.5)))},adelay=delays={ms}:all=1[sfx{k}]")
        a_labels.append(f"[sfx{k}]")

    graph.append("".join(v_labels) + f"concat=n={len(v_labels)}:v=1:a=0[vout]")
    total = sum(s["length"] for s in (s["clip"] for s in clip_segs))
    gain_db = float(data.get("master_gain_db", 3.0))
    graph.append("".join(a_labels) + f"amix=inputs={len(a_labels)}:normalize=0:duration=longest,"
                 f"volume={fnum(gain_db)}dB,alimiter=limit=0.89:level=false:attack=5:release=60,"
                 f"apad=whole_dur={total:.6f},atrim=end={total:.6f}[aout]")

    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y", *inputs,
           "-filter_complex", ";".join(graph),
           "-map", "[vout]", "-map", "[aout]",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-r", str(FPS),
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", "-t", f"{total:.6f}", rel(tmp_out)]
    return cmd, total


# ---------------------------------------------------------------- QC

def ffprobe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, cwd=ROOT)
    if r.returncode != 0:
        raise RuntimeError("ffprobe failed: " + r.stderr.strip()[:400])
    return json.loads(r.stdout)


def loudness(path: Path) -> str:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-filter_complex", "ebur128=peak=true",
                        "-f", "null", "-"], capture_output=True, text=True, cwd=ROOT)
    txt = r.stderr
    i = re.findall(r"I:\s+(-?[\d.]+)\s+LUFS", txt)
    tp = re.findall(r"Peak:\s+(-?[\d.]+)\s+dBFS", txt)
    if not i:
        return "loudness: n/a"
    return f"integrated {i[-1]} LUFS, true peak {tp[-1] if tp else '?'} dBFS"


def qc(path: Path, expect_total: float, target: tuple[float, float] = TARGET_DUR) -> list[str]:
    info = ffprobe(path)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    dur = float(info["format"]["duration"])
    problems = []
    if not v:
        problems.append("no video stream")
    else:
        if (v["width"], v["height"]) != (W, H):
            problems.append(f"size {v['width']}x{v['height']} != {W}x{H}")
        if v.get("r_frame_rate") != f"{FPS}/1":
            problems.append(f"frame rate {v.get('r_frame_rate')} != {FPS}/1")
    if not a:
        problems.append("no audio stream")
    else:
        if int(a.get("sample_rate", 0)) != 48000 or int(a.get("channels", 0)) != 2:
            problems.append(f"audio {a.get('sample_rate')} Hz / {a.get('channels')} ch")
    if not (target[0] <= dur <= target[1]):
        problems.append(f"duration {dur:.2f}s outside {target[0]:.0f}-{target[1]:.0f}s")
    if abs(dur - expect_total) > 0.15:
        problems.append(f"duration {dur:.2f}s != planned {expect_total:.2f}s")

    print("QC:")
    print(f"  file      {rel(path)}")
    print(f"  video     {v['codec_name']} {v['width']}x{v['height']} @ {v.get('r_frame_rate')}  ({v.get('pix_fmt')})" if v else "  video     MISSING")
    print(f"  audio     {a['codec_name']} {a.get('sample_rate')} Hz, {a.get('channels')} ch, {a.get('bit_rate', '?')} bps" if a else "  audio     MISSING")
    print(f"  duration  {dur:.2f}s (planned {expect_total:.2f}s)")
    print(f"  size      {path.stat().st_size / 1e6:.2f} MB")
    print(f"  {loudness(path)}")
    return problems


# ---------------------------------------------------------------- copy kit

def ascii_copy(text: str) -> str:
    """Copy-paste-safe punctuation for the kit txt (em/en dashes, arrows, middle dots)."""
    for a, b in (("\u2014", "-"), ("\u2013", "-"), ("\u2192", "->"), ("\u00b7", "-"), ("\u2019", "'")):
        text = text.replace(a, b)
    return text


def credits_comment(data: dict, segs: list[dict]) -> str:
    """Auto-built credits comment for YouTube Shorts (post first, then pin). Override with copy.credits_comment."""
    override = (data.get("copy") or {}).get("credits_comment")
    if override:
        return ascii_copy(str(override))
    out = ["clips in this one:"]
    seen = set()
    for s in segs:
        if s["type"] != "clip":
            continue
        handle = str(s["clip"]["streamer"]).lstrip("@")
        key = handle.lower()
        if key in seen:
            continue
        seen.add(key)
        url = s["clip"].get("twitch") or f"https://www.twitch.tv/{key}"
        out.append(f"@{handle} - {url}")
    out.append("Your clip's in here and you want it out? Comment - it's gone, no questions.")
    return "\n".join(out)


def write_kit(data: dict, segs: list[dict], total: float, out_txt: Path) -> None:
    copy = {k: ascii_copy(str(v)) for k, v in (data.get("copy") or {}).items()}
    lines = [f"SOULLOCK Top 3 - {data.get('id', '')} ({data.get('slug', '')})", "=" * 48, ""]
    if copy.get("title"):
        lines += ["TITLE", copy["title"], ""]
    if copy.get("caption"):
        lines += ["CAPTION (TikTok / Reels / X - one line)", copy["caption"], ""]
    if copy.get("hashtags"):
        lines += ["HASHTAGS", copy["hashtags"], ""]
    if copy.get("description"):
        lines += ["YOUTUBE DESCRIPTION (short - credits live in the pinned comment)", copy["description"], ""]
    lines += ["CREDITS COMMENT (post first on YouTube, then pin)", credits_comment(data, segs), ""]
    if copy.get("question"):
        lines += ["ENGAGEMENT COMMENT (optional second comment)", copy["question"], ""]
    credits = ", ".join(f"{s['clip']['streamer']} ({Path(s['clip']['src']).stem})" for s in segs if s["type"] == "clip")
    lines += ["ON-SCREEN CREDITS", credits, "", "TIMELINE"]
    for i, s in enumerate(segs, 1):
        lines.append(f"  {s['start']:6.2f}-{s['end']:6.2f}  {seg_label(s)}")
    for cue in data.get("sfx", []):
        rank = int(cue["clip_rank"])
        st = next(s for s in segs if s["type"] == "clip" and int(s["clip"]["rank"]) == rank)
        ep = st["start"] + float(cue["src_time"]) - float(st["clip"]["in"])
        lines.append(f"  sfx  {ep:6.2f}  {cue['file']} (src {fnum(float(cue['src_time']))} on #{rank}, gain {cue.get('gain', 0.5)})")
    lines.append(f"  total   {total:.2f}s")
    out_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description="Render a SOULLOCK Top 3 Short from a JSON manifest.")
    ap.add_argument("manifest", help="path to shorts/epXX.json (relative to project root or absolute)")
    ap.add_argument("--out", help="output mp4 path (default: shorts/out/<id>_<slug>.mp4)")
    ap.add_argument("--dry-run", action="store_true", help="print timeline + ffmpeg command, do not render")
    ap.add_argument("--no-kit", action="store_true", help="skip writing the copy-kit txt")
    ap.add_argument("--template", choices=["framed", "fullbleed"], default=None,
                    help="override the manifest's template (framed = Top 3 panel, fullbleed = CF3-style 9:16 gameplay)")
    args = ap.parse_args()

    manifest = Path(args.manifest)
    if not manifest.is_absolute():
        manifest = ROOT / manifest
    data = json.loads(manifest.read_text(encoding="utf-8"))
    template = (args.template or data.get("template") or "framed").lower()
    if template not in ("framed", "fullbleed"):
        raise SystemExit(f"unknown template '{template}' (use framed or fullbleed)")
    required = [FONT_IMPACT, FONT_CONSOLAS, BAR, WATERMARK] if template == "fullbleed" else [FONT_IMPACT, FONT_CONSOLAS, OVERLAY, BAR]
    for asset in required:
        if not asset.exists():
            raise SystemExit(f"missing asset {rel(asset)} - run: python tools/make_assets.py")

    segs = build_timeline(data)
    total = segs[-1]["end"]
    print(f"{data.get('series', 'SOULLOCK Top 3')} | {data.get('id', '')}_{data.get('slug', '')} | template: {template}")
    print_timeline(segs, total)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = Path(args.out) if args.out else OUT_DIR / f"{data.get('id', 'short')}_{data.get('slug', 'out')}.mp4"
    if not out.is_absolute():
        out = ROOT / out
    tmp = out.with_name("." + out.stem + ".rendering.mp4")

    if template == "fullbleed":
        cmd, total = build_command_fullbleed(data, segs, tmp)
    else:
        cmd, total = build_command(data, segs, tmp)
    if args.dry_run:
        print("\nffmpeg command:\n" + " ".join(f'"{c}"' if " " in c or ";" in c else c for c in cmd))
        return

    print("\nrendering...")
    sys.stdout.flush()
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        print("FFMPEG FAILED\n" + (r.stderr or "")[-3000:])
        if tmp.exists():
            tmp.unlink()
        raise SystemExit(1)

    target = tuple(data.get("target_dur", TARGET_DUR))
    problems = qc(tmp, total, target)
    if problems:
        print("QC FAILED:")
        for p in problems:
            print("  -", p)
        print(f"(kept for inspection: {rel(tmp)})")
        raise SystemExit(2)

    final = out
    try:
        os.replace(tmp, out)  # validated -> atomically move into place
    except OSError:
        # target is locked (e.g. open in a player) - keep the old file intact and save alongside as _vN
        n = 2
        while True:
            final = out.with_name(f"{out.stem}_v{n}{out.suffix}")
            if final.exists():
                n += 1
                continue
            try:
                os.replace(tmp, final)
                break
            except OSError:
                n += 1
        print(f"\nNOTE: {rel(out)} is locked (open in a player?). Wrote {rel(final)} instead - close the player and re-render to replace the original.")
    print(f"\nwrote {rel(final)}")
    if not args.no_kit:
        kit = final.with_suffix(".txt")
        write_kit(data, segs, total, kit)
        print(f"wrote {rel(kit)}")

    print("\nQC PASS - ready for you to watch. Nothing is posted automatically.")


if __name__ == "__main__":
    main()
