#!/usr/bin/env python3
"""Render the Premiere sequence cut to an MP4 with ffmpeg (no Premiere GUI needed).

Premiere sequences are rendered by cutting the source media at the exact
timeline in/out points and concatenating. This script reads the same sequence
data as publish_kit.py and builds one ffmpeg trim+concat job.

Note: this is a frame-accurate cut/re-encode of the single continuous source
(the roughcut mp4 in the current project). For projects whose clips come from
many separate source files, export from Premiere instead.

Usage:
    py -3.15 tools/render_cut.py --prproj "<SOULLOCK.prproj>" --source edit/soullock-comp-1_roughcut.mp4 \
        --out publish/comp-1/comp-1.mp4
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_kit as pk  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


class RenderError(Exception):
    pass


def probe(path: Path) -> dict:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RenderError("ffprobe not found on PATH.")
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries",
         "format=duration:stream=codec_type,width,height,r_frame_rate,sample_rate,channels", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0:
        raise RenderError("ffprobe could not read the source/output file.")
    data = json.loads(proc.stdout)
    info = {"duration": float(data["format"]["duration"])}
    for st in data.get("streams", []):
        if st.get("codec_type") == "video":
            info["fps"] = st.get("r_frame_rate", "60/1")
            info["width"] = st.get("width")
            info["height"] = st.get("height")
        elif st.get("codec_type") == "audio":
            info["sample_rate"] = int(st.get("sample_rate", 48000))
            info["channels"] = int(st.get("channels", 2))
            info["has_audio"] = True
    return info


def build_filtergraph(segments: list[dict], fps: float, sample_rate: int, has_audio: bool) -> str:
    n = len(segments)
    parts: list[str] = []
    # Every segment needs its own split output; several trims cannot read one label directly.
    parts.append("[0:v]split=%d%s" % (n, "".join(f"[vs{i}]" for i in range(n))))
    if has_audio:
        parts.append("[0:a]asplit=%d%s" % (n, "".join(f"[as{i}]" for i in range(n))))
    pairs: list[str] = []
    for i, seg in enumerate(segments):
        start_f = int(round(seg["start"] * fps))
        end_f = int(round(seg["end"] * fps))
        src_in_f = int(round(seg["src_in"] * fps))
        src_out_f = int(round(seg["src_out"] * fps))
        count = min(end_f - start_f, src_out_f - src_in_f)
        if count <= 0:
            raise RenderError("Timeline contains an empty segment.")
        parts.append(f"[vs{i}]trim=start_frame={src_in_f}:end_frame={src_in_f + count},setpts=PTS-STARTPTS[v{i}]")
        pairs.append(f"[v{i}]")
        if has_audio:
            a0 = int(round(seg["src_in"] * sample_rate))
            a1 = a0 + int(round(count / fps * sample_rate))
            parts.append(f"[as{i}]atrim=start_sample={a0}:end_sample={a1},asetpts=PTS-STARTPTS[a{i}]")
            pairs.append(f"[a{i}]")
    if has_audio:
        parts.append("".join(pairs) + f"concat=n={n}:v=1:a=1[vout][aout]")
    else:
        parts.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vout]")
    return ";\n".join(parts)


def render(prproj: Path, source: Path, out: Path, sequence: str | None, crf: int, preset: str) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RenderError("ffmpeg not found on PATH.")
    if not source.is_file():
        raise RenderError(f"Source media not found: {source}")
    project = pk.PremiereProject(prproj)
    timeline = project.timeline(sequence)
    info = probe(source)
    fps = 60.0 if abs(timeline["fps"] - 60.0) < 0.01 else timeline["fps"]
    has_audio = bool(info.get("has_audio"))
    sample_rate = info.get("sample_rate", 48000)

    graph = build_filtergraph(timeline["segments"], fps, sample_rate, has_audio)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        shutil.copy2(out, out.with_name(out.name + ".bak"))

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-stats",
           "-i", str(source), "-filter_complex", graph,
           "-map", "[vout]"]
    if has_audio:
        cmd += ["-map", "[aout]"]
    cmd += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-r", f"{fps:.0f}", "-movflags", "+faststart"]
    if has_audio:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", str(sample_rate), "-ac", "2"]
    cmd += [str(out)]
    print(f"Rendering {len(timeline['segments'])} segments -> {out} ({timeline['duration']:.1f}s @ {fps:.0f} fps)")
    started = time.time()
    proc = subprocess.run(cmd, timeout=3600)
    if proc.returncode != 0:
        raise RenderError(f"ffmpeg failed with exit code {proc.returncode}.")

    result = probe(out)
    expected = timeline["duration"]
    if abs(result["duration"] - expected) > 0.2:
        raise RenderError(f"Rendered duration {result['duration']:.2f}s != timeline {expected:.2f}s")
    print(f"Done in {time.time() - started:.0f}s | {result['duration']:.2f}s | {out.stat().st_size / (1024 * 1024):.1f} MB")
    print(f"Output: {out}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the Premiere sequence cut to MP4 with ffmpeg.")
    parser.add_argument("--prproj", default=pk.os.environ.get("PREMIERE_PROJ", ""), help="Path to the .prproj file.")
    parser.add_argument("--sequence", default=None, help="Sequence name (substring) if the project has several.")
    parser.add_argument("--source", required=True, help="Continuous source media (the roughcut mp4).")
    parser.add_argument("--out", default=str(ROOT / "publish" / "comp-1" / "comp-1.mp4"), help="Output MP4 path.")
    parser.add_argument("--crf", type=int, default=17, help="x264 quality (lower = better; default 17).")
    parser.add_argument("--preset", default="medium", help="x264 preset (default medium).")
    args = parser.parse_args(argv)
    if not args.prproj:
        parser.error("--prproj is required (or set PREMIERE_PROJ).")
    try:
        render(Path(args.prproj).expanduser(), Path(args.source), Path(args.out), args.sequence, args.crf, args.preset)
    except (RenderError, pk.KitError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
