#!/usr/bin/env python3
"""Auto-trim a SOULLOCK comp in the user's edit style (see EDIT_STYLE.md).

Applies the rules measured from the Comp 1 Premiere project to the normalized clips
produced by tools/prepare_edit.mjs:

  * head: start at the first speech / active audio window (cuts digital-silence intros,
    otherwise trims a hair ~0.1s),
  * tail: end shortly after the last speech / active audio beat, capped at ~28.5s,
  * mid jump-cuts: drop long interior pauses / dead-air runs (>= 1.6s) between speech,
  * no overlays, no filters, hard cuts (matches the Comp 1 final cut).

Modes:
  build   (default) write <out>/autocut.json (+ --render autocut MP4, --trimmed-xml
          Premiere FCP7 XML with the trims already applied).
  validate  compare the auto plan against a real Premiere project's trims (Comp 1):

    py -3.15 tools/auto_edit.py --validate-proj "<SOULLOCK.prproj>" \
        --validate-manifest edit/manifest.json --clips edit/clips

Optional word-level refinement (better cut points than audio energy alone):
    <voice venv python> tools/whisper_words.py --manifest edit-comp2/manifest.json --out edit-comp2/words.json
    py -3.15 tools/auto_edit.py --plan compilation-plan-comp2.csv --out edit-comp2 --name "SOULLOCK Comp 2" \
        --words-json edit-comp2/words.json --render --trimmed-xml
"""

from __future__ import annotations

import argparse
import array
import csv
import json
import math
import shutil
import uuid
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_kit as pk  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FPS = 60
WIDTH = 1920
HEIGHT = 1080
SR = 8000
WIN = 0.1  # audio envelope window (seconds)

# Style parameters (EDIT_STYLE.md, measured on Comp 1)
CAP_SECONDS = 28.5        # soft cap on kept clip length
ACTIVE_DB = -38.0         # window above this counts as speech/action
DEAD_DB = -50.0           # window below this counts as dead air
MIN_DEAD_GAP = 1.5        # interior dead-air run (s) that becomes a jump cut
HEAD_PAD = 0.10           # hair trim at the head
TAIL_PAD = 0.10           # keep a hair after the last active window
WORDS_TAIL_PAD = 0.45     # end this long after the last word (hybrid tail rule)


class AutoEditError(Exception):
    pass


# --------------------------------------------------------------------------- audio analysis

def envelope(path: Path) -> list[float]:
    """RMS envelope in dB, one value per WIN seconds (ffmpeg PCM s16le mono 8 kHz)."""
    proc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
         "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"],
        capture_output=True, timeout=180,
    )
    if proc.returncode != 0:
        raise AutoEditError(f"ffmpeg could not decode audio: {path.name}")
    a = array.array("h")
    a.frombytes(proc.stdout)
    n = int(SR * WIN)
    out = []
    for i in range(0, len(a) - n + 1, n):
        seg = a[i:i + n]
        rms = math.sqrt(sum(x * x for x in seg) / n) / 32768.0
        out.append(20 * math.log10(rms + 1e-9))
    return out


def plan_energy(e: list[float], dur: float) -> list[tuple[float, float]]:
    """Trim from audio energy only (fallback / clips without speech)."""
    n = len(e)
    act = [i for i in range(n) if e[i] > ACTIVE_DB]
    if not act:
        return [(0.0, round(min(dur, CAP_SECONDS), 2))]
    first = act[0]
    start = 0.0 if first * WIN < 0.25 else max(0.0, first * WIN - 0.05)
    limit = min(dur, CAP_SECONDS)
    idx = [i for i in act if i * WIN < limit]
    last = idx[-1] if idx else first
    end = min(limit, (last + 1) * WIN + 0.05)
    segs: list[tuple[float, float]] = []
    cur = start
    i = int(round(start / WIN))
    end_i = min(n, int(round(end / WIN)))
    while i < end_i:
        if e[i] <= DEAD_DB:
            j = i
            while j < end_i and e[j] <= DEAD_DB:
                j += 1
            if (j - i) * WIN >= MIN_DEAD_GAP and i > int(round(start / WIN)) and cur < i * WIN - 0.05:
                segs.append((round(cur, 2), round(i * WIN, 2)))
                cur = j * WIN
            i = j
        else:
            i += 1
    if end - cur > 0.05:
        segs.append((round(cur, 2), round(end, 2)))
    return segs or [(round(start, 2), round(end, 2))]


def plan_clip(path: Path, dur: float, words: list[list] | None) -> tuple[list[tuple[float, float]], str]:
    """Hybrid: energy envelope for head/tail, word timestamps refine the tail when speech ends early.

    Word-only trimming over-cuts (base.en stretches/misses words on music/laughs and non-English
    clips), so words are only trusted to move the tail earlier when the last real word ends late
    in the clip (>60% of raw duration) and before the energy tail. Validated on Comp 1 in EDIT_STYLE.md.
    """
    segs = plan_energy(envelope(path), dur)
    if words:
        cap = min(dur, CAP_SECONDS)
        speech = [w for w in words if w[0] < cap - 0.2 and w[1] > w[0]]
        last_end = max((w[1] for w in speech if w[1] <= cap + 0.5), default=0.0)
        if last_end > 0.6 * dur:
            end_w = min(cap, last_end + WORDS_TAIL_PAD)
            if end_w < segs[-1][1]:
                return [(segs[0][0], round(end_w, 2))], "hybrid"
    return segs, "energy"


# --------------------------------------------------------------------------- actual trims (Premiere)

def actual_intervals(prproj: Path, manifest_path: Path, clips_dir: Path) -> dict[int, list[tuple[float, float]]]:
    """Per manifest clip index -> kept local-source intervals (merged) from the .prproj."""
    project = pk.PremiereProject(prproj)
    timeline = project.timeline(None)
    clips, spans = pk.load_manifest(manifest_path)
    per: dict[int, list[tuple[float, float]]] = {}
    for seg in timeline["segments"]:
        for src_start, src_end, clip_idx in spans:
            a = max(seg["src_in"], src_start)
            b = min(seg["src_out"], src_end)
            if b - a <= pk.MIN_OVERLAP_SECONDS:
                continue
            li = a - src_start
            lo = b - src_start
            ivs = per.setdefault(clip_idx + 1, [])  # spans are 0-based; clip index is 1-based
            if ivs and abs(ivs[-1][1] - li) <= pk.MIN_OVERLAP_SECONDS:
                ivs[-1] = (ivs[-1][0], lo)
            else:
                ivs.append((li, lo))
    return per


def validate(prproj: Path, manifest_path: Path, clips_dir: Path, words_json: Path | None) -> int:
    clips, _ = pk.load_manifest(manifest_path)
    raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = {i + 1: item["file"] for i, item in enumerate(raw_manifest)}
    actual = actual_intervals(prproj, manifest_path, clips_dir)
    words = json.loads(words_json.read_text(encoding="utf-8")) if words_json else {}
    tot_act = tot_auto = 0.0
    exact = 0
    print(f"{'#':>2} {'streamer':16} {'raw':>5} {'actual kept':>22} {'auto kept':>26} {'A':>5} {'auto':>5} {'diff':>6} src")
    for c in clips:
        i = c["index"]
        path = clips_dir / files[i]
        w = (words.get(str(i)) or {}).get("words")
        segs, src = plan_clip(path, c["duration"], w)
        a = actual.get(i, [])
        ka = sum(b - x for x, b in a)
        kp = sum(b - x for x, b in segs)
        tot_act += ka
        tot_auto += kp
        if abs(ka - kp) <= 0.5:
            exact += 1
        fmt = lambda ivs: "+".join(f"{x:.2f}-{y:.2f}" for x, y in ivs)
        print(f"{i:>2} {c['streamer'][:16]:16} {c['duration']:5.1f} {fmt(a):>22} {fmt(segs):>26} {ka:5.1f} {kp:5.1f} {kp - ka:+6.1f} {src}")
    print(f"\nTOTAL actual {tot_act:.1f}s | auto {tot_auto:.1f}s | diff {tot_auto - tot_act:+.1f}s | within 0.5s: {exact}/{len(clips)}")
    return 0


# --------------------------------------------------------------------------- Premiere XML (trimmed)

def to_path_url(abs_path: Path) -> str:
    segs = abs_path.as_posix().split("/")
    enc = [s.replace(":", "%3a") if i == 0 else s for i, s in enumerate(segs)]
    return "file://localhost/" + "/".join(enc)


def xml_esc(v: str) -> str:
    return (str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def build_trimmed_xml(entries: list[dict], seq_name: str) -> str:
    rate = f"<rate><timebase>{FPS}</timebase><ntsc>FALSE</ntsc></rate>"
    total = sum(max(0, round(o * FPS) - round(i * FPS)) for e in entries for i, o in e["kept"])
    v_items, a1, a2 = [], [], []
    cursor = 0
    item_no = 0
    for e in entries:
        file_frames = e["frames"]
        for (ki, ko) in e["kept"]:
            in_f = round(ki * FPS)
            out_f = min(file_frames, round(ko * FPS))
            n_frames = out_f - in_f
            if n_frames <= 0:
                continue
            item_no += 1
            n = item_no
            start, end = cursor, cursor + n_frames
            cursor = end
            pu = xml_esc(to_path_url(Path(e["path"])))
            fn = xml_esc(e["file"])
            links = (
                f"<link><linkclipref>clipitem-{n}</linkclipref><mediatype>video</mediatype><trackindex>1</trackindex><clipindex>1</clipindex></link>"
                f"<link><linkclipref>clipitem-{n}-1</linkclipref><mediatype>audio</mediatype><trackindex>1</trackindex><clipindex>1</clipindex><groupindex>1</groupindex></link>"
                f"<link><linkclipref>clipitem-{n}-2</linkclipref><mediatype>audio</mediatype><trackindex>2</trackindex><clipindex>1</clipindex><groupindex>1</groupindex></link>"
            )
            logging = (f"<logginginfo><description>{xml_esc(e['moment'])}</description><scene/><shottake/><lognote/><good/>"
                       f"<originalvideofilename/><originalaudiofilename/></logginginfo>")
            v_items.append(f"""<clipitem id="clipitem-{n}"><masterclipid>masterclip-{n}</masterclipid><name>{fn}</name><enabled>TRUE</enabled><duration>{file_frames}</duration>{rate}<start>{start}</start><end>{end}</end><in>{in_f}</in><out>{out_f}</out><alphatype>none</alphatype><pixelaspectratio>square</pixelaspectratio><anamorphic>FALSE</anamorphic><file id="file-{n}"><name>{fn}</name><pathurl>{pu}</pathurl>{rate}<duration>{file_frames}</duration><timecode>{rate}<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode><media><video><samplecharacteristics>{rate}<width>{WIDTH}</width><height>{HEIGHT}</height><anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio><fielddominance>none</fielddominance></samplecharacteristics></video><audio><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate></samplecharacteristics><channelcount>2</channelcount></audio></media></file>{links}{logging}<labels><label2>Iris</label2></labels></clipitem>""")
            for ch, bucket in ((1, a1), (2, a2)):
                bucket.append(f"""<clipitem id="clipitem-{n}-{ch}" premiereChannelType="stereo"><masterclipid>masterclip-{n}</masterclipid><name>{fn}</name><enabled>TRUE</enabled><duration>{file_frames}</duration>{rate}<start>{start}</start><end>{end}</end><in>{in_f}</in><out>{out_f}</out><file id="file-{n}"/><sourcetrack><mediatype>audio</mediatype><trackindex>{ch}</trackindex></sourcetrack>{links}{logging}<colorinfo><lut/><lut1/><asc_sop/><asc_sat/><lut2/></colorinfo><labels><label2>Iris</label2></labels></clipitem>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE xmeml>
<xmeml version="4">
  <sequence id="sequence-1">
    <uuid>{uuid.uuid4()}</uuid>
    <duration>{total}</duration>
    {rate}
    <name>{xml_esc(seq_name)}</name>
    <media>
      <video>
        <format><samplecharacteristics>{rate}<width>{WIDTH}</width><height>{HEIGHT}</height><anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio><fielddominance>none</fielddominance><colordepth>24</colordepth></samplecharacteristics></format>
        <track TL.SQTrackShy="0" TL.SQTrackExpandedHeight="80" TL.SQTrackExpanded="0" MZ.TrackTargeted="1">
{''.join(v_items)}
        </track>
      </video>
      <audio>
        <numOutputChannels>2</numOutputChannels>
        <format><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate></samplecharacteristics></format>
        <outputs><group><index>1</index><numchannels>1</numchannels><downmix>0</downmix><channel><index>1</index></channel></group><group><index>2</index><numchannels>1</numchannels><downmix>0</downmix><channel><index>2</index></channel></group></outputs>
        <track TL.SQTrackAudioKeyframeStyle="0" TL.SQTrackShy="0" TL.SQTrackExpandedHeight="41" TL.SQTrackExpanded="0" MZ.TrackTargeted="1" PannerCurrentValue="0.5" PannerIsInverted="true" PannerStartKeyframe="-91445760000000000,0.5,0,0,0,0,0,0" PannerName="Balance" currentExplodedTrackIndex="0" totalExplodedTrackCount="2" premiereTrackType="Stereo">
{''.join(a1)}
          <enabled>TRUE</enabled><locked>FALSE</locked><outputchannelindex>1</outputchannelindex>
        </track>
        <track TL.SQTrackAudioKeyframeStyle="0" TL.SQTrackShy="0" TL.SQTrackExpandedHeight="41" TL.SQTrackExpanded="0" MZ.TrackTargeted="1" PannerCurrentValue="0.5" PannerIsInverted="true" PannerStartKeyframe="-91445760000000000,0.5,0,0,0,0,0,0" PannerName="Balance" currentExplodedTrackIndex="1" totalExplodedTrackCount="2" premiereTrackType="Stereo">
{''.join(a2)}
          <enabled>TRUE</enabled><locked>FALSE</locked><outputchannelindex>2</outputchannelindex>
        </track>
      </audio>
    </media>
  </sequence>
</xmeml>
"""


# --------------------------------------------------------------------------- render (ffmpeg, hard cuts)

def render_autocut(entries: list[dict], out: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AutoEditError("ffmpeg not found on PATH")
    segs = []
    for e in entries:
        for ki, ko in e["kept"]:
            in_f = round(ki * FPS)
            out_f = min(e["frames"], round(ko * FPS))
            if out_f - in_f > 0:
                segs.append((Path(e["path"]), in_f, out_f))
    if not segs:
        raise AutoEditError("no segments to render")
    inputs, parts, pairs = [], [], []
    for k, (path, in_f, out_f) in enumerate(segs):
        inputs += ["-i", str(path)]
        n = out_f - in_f
        a0 = round(in_f / FPS * 48000)
        a1 = a0 + round(n / FPS * 48000)
        parts.append(f"[{k}:v]trim=start_frame={in_f}:end_frame={out_f},setpts=PTS-STARTPTS,fps={FPS}[v{k}]")
        parts.append(f"[{k}:a]atrim=start_sample={a0}:end_sample={a1},asetpts=PTS-STARTPTS[a{k}]")
        pairs.append(f"[v{k}][a{k}]")
    parts.append("".join(pairs) + f"concat=n={len(segs)}:v=1:a=1[vout][aout]")
    tmp = out.with_name("." + out.name + ".tmp.mp4")
    if out.exists():
        shutil.copy2(out, out.with_name(out.name + ".bak"))
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *inputs,
           "-filter_complex", ";".join(parts), "-map", "[vout]", "-map", "[aout]",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", str(tmp)]
    proc = subprocess.run(cmd, timeout=1800)
    if proc.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise AutoEditError("ffmpeg autocut render failed")
    tmp.replace(out)


# --------------------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Auto-trim a SOULLOCK comp in the user's edit style.")
    ap.add_argument("--plan", help="compilation-plan CSV (comp order)")
    ap.add_argument("--manifest", help="edit-compN/manifest.json (default: <out>/manifest.json)")
    ap.add_argument("--clips", help="normalized clips dir (default: <out>/clips)")
    ap.add_argument("--out", help="edit-compN folder")
    ap.add_argument("--name", default="SOULLOCK Comp")
    ap.add_argument("--words-json", help="Optional whisper word timestamps JSON (from tools/whisper_words.py)")
    ap.add_argument("--render", action="store_true", help="Render <seq>_autocut.mp4 with ffmpeg.")
    ap.add_argument("--trimmed-xml", action="store_true", help="Write <seq>_trimmed_premiere.xml.")
    ap.add_argument("--validate-proj", help="Validate against a .prproj (instead of building).")
    ap.add_argument("--validate-manifest", help="manifest.json for --validate-proj")
    args = ap.parse_args(argv)

    try:
        if args.validate_proj:
            if not args.validate_manifest or not args.clips:
                raise AutoEditError("--validate-proj needs --validate-manifest and --clips")
            return validate(Path(args.validate_proj), Path(args.validate_manifest), Path(args.clips),
                            Path(args.words_json) if args.words_json else None)
        if not args.out:
            raise AutoEditError("--out is required")
        out_dir = Path(args.out)
        if not out_dir.is_absolute():
            out_dir = ROOT / out_dir
        manifest_path = Path(args.manifest) if args.manifest else out_dir / "manifest.json"
        clips_dir = Path(args.clips) if args.clips else out_dir / "clips"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        words = json.loads(Path(args.words_json).read_text(encoding="utf-8")) if args.words_json else {}

        entries = []
        for c in manifest:
            path = clips_dir / c["file"]
            if not path.is_file():
                raise AutoEditError(f"missing clip: {path}")
            w = (words.get(str(c["index"])) or {}).get("words")
            kept, src = plan_clip(path, float(c["duration"]), w)
            entries.append({**c, "path": str(path), "kept": [[round(a, 2), round(b, 2)] for a, b in kept],
                            "kept_sec": round(sum(b - a for a, b in kept), 2), "trim_source": src})
            print(f"  #{c['index']:02d} {c['streamer']:14} raw {c['duration']:5.1f}s -> kept {entries[-1]['kept_sec']:5.1f}s "
                  f"{entries[-1]['kept']} ({src})")
        total = round(sum(e["kept_sec"] for e in entries), 2)
        seq_slug = "".join(ch if ch.isalnum() else "-" for ch in args.name.lower()).strip("-").replace("--", "-")
        result = {"generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "name": args.name,
                  "style_profile": "EDIT_STYLE.md", "cap_seconds": CAP_SECONDS, "total_kept_seconds": total,
                  "total_raw_seconds": round(sum(float(e["duration"]) for e in entries), 2), "clips": entries}
        (out_dir / "autocut.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nautocut plan: {total:.1f}s kept of {result['total_raw_seconds']:.1f}s raw "
              f"({100 * total / result['total_raw_seconds']:.0f}%) -> {out_dir / 'autocut.json'}")
        if args.trimmed_xml:
            xml_path = out_dir / f"{seq_slug}_trimmed_premiere.xml"
            xml_path.write_text(build_trimmed_xml(entries, args.name), encoding="utf-8")
            print(f"trimmed Premiere XML: {xml_path}")
        if args.render:
            mp4 = out_dir / f"{seq_slug}_autocut.mp4"
            print(f"rendering autocut -> {mp4} ...")
            render_autocut(entries, mp4)
            print(f"autocut mp4: {mp4}")
        return 0
    except (AutoEditError, pk.KitError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
