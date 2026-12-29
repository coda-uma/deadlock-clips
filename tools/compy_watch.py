#!/usr/bin/env python3
"""COMPY upload watcher — flags when a new COMPY upload reuses a SOULLOCK clip.

Checks https://www.youtube.com/@compyDL for new uploads. For each unseen upload:
  1. downloads a low-res copy with yt-dlp (temp, deleted afterwards),
  2. samples 1 frame/sec and computes a perceptual dHash of the central gameplay area,
  3. compares against cached hashes of our own clips (edit/clips/*.mp4, 2 frames/sec),
  4. flags a reuse when >= 4 seconds of frames match at a consistent time offset
     (single accidental lookalike frames can't trigger it), and
  5. saves side-by-side evidence frames for human confirmation.

All network calls are timeout-guarded; a failed check never overwrites state.
Results: compy-watch/last-result.json, latest-report.md, history.csv, reports/.

Usage:
    py -3.15 tools/compy_watch.py                    # check new uploads (first run checks the newest 1)
    py -3.15 tools/compy_watch.py --latest 3         # first run: check the newest 3 uploads
    py -3.15 tools/compy_watch.py --video <VIDEO_ID> # force-check one specific upload
    py -3.15 tools/compy_watch.py --refresh-ref      # rebuild our clip fingerprint cache
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
WATCH_DIR = ROOT / "compy-watch"
CLIPS_DIR = ROOT / "edit" / "clips"
STATE_PATH = WATCH_DIR / "state.json"
REF_PATH = WATCH_DIR / "ref_hashes.json"
REPORT_DIR = WATCH_DIR / "reports"
HISTORY_PATH = WATCH_DIR / "history.csv"
LAST_RESULT = WATCH_DIR / "last-result.json"
LATEST_REPORT = WATCH_DIR / "latest-report.md"

CHANNEL_ID = "UCbQf6mox2bMSSDySbVLHsOQ"  # https://www.youtube.com/@compyDL (COMPY DEADLOCK)
FEED_URL = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
TIMEOUT = 15

SAMPLE_W, SAMPLE_H = 320, 180
# Central gameplay region as fractions of the frame (skips hero bar, abilities, minimap, stream chat).
CROP = (0.25, 0.22, 0.75, 0.72)
COMPY_FPS = 1.0
OUR_FPS = 2.0
MAX_CANDIDATE_DIST = 10   # per-frame hamming distance to count as a candidate match (of 64 bits)
MAX_MEDIAN_DIST = 8       # median hamming distance a confirmed match must beat
MIN_VOTES = 4             # matching seconds required to flag a clip
MIN_SPAN = 3.0            # matched COMPY seconds span
OFFSET_TOL = 1.0          # seconds of offset jitter allowed inside one cluster


# --------------------------------------------------------------------------- perceptual hash

def dhash(rgb: Image.Image) -> int:
    w, h = rgb.size
    box = (int(w * CROP[0]), int(h * CROP[1]), int(w * CROP[2]), int(h * CROP[3]))
    g = rgb.crop(box).convert("L").resize((9, 8), Image.BILINEAR)
    px = g.tobytes()
    bits = 0
    for row in range(8):
        base = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if px[base + col] > px[base + col + 1] else 0)
    return bits


def video_hashes(path: Path, fps: float) -> list[tuple[float, int]]:
    """Sample frames with ffmpeg (piped raw RGB) and return [(t_seconds, dhash), ...]."""
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
           "-vf", f"fps={fps},scale={SAMPLE_W}:{SAMPLE_H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"ffmpeg frame sampling failed: {type(exc).__name__}") from exc
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg frame sampling failed (decoder error)")
    frame_bytes = SAMPLE_W * SAMPLE_H * 3
    raw = proc.stdout
    count = len(raw) // frame_bytes
    out: list[tuple[float, int]] = []
    for i in range(count):
        img = Image.frombytes("RGB", (SAMPLE_W, SAMPLE_H), raw[i * frame_bytes:(i + 1) * frame_bytes])
        out.append((round(i / fps, 3), dhash(img)))
    return out


def load_ref_hashes(refresh: bool = False) -> dict:
    clips = sorted(CLIPS_DIR.glob("*.mp4"))
    if not clips:
        raise RuntimeError(f"No clips found in {CLIPS_DIR}")
    cache: dict = {}
    if REF_PATH.exists() and not refresh:
        try:
            cache = json.loads(REF_PATH.read_text(encoding="utf-8"))
        except ValueError:
            cache = {}
    out: dict = {}
    changed = False
    for clip in clips:
        st = clip.stat()
        ent = cache.get(clip.name)
        if refresh or not ent or ent.get("size") != st.st_size or abs(float(ent.get("mtime", 0)) - st.st_mtime) > 1:
            frames = video_hashes(clip, OUR_FPS)
            ent = {"size": st.st_size, "mtime": st.st_mtime, "frames": frames}
            changed = True
        out[clip.name] = ent
    if changed:
        WATCH_DIR.mkdir(parents=True, exist_ok=True)
        REF_PATH.write_text(json.dumps(out), encoding="utf-8")
    return out


# --------------------------------------------------------------------------- matching

def match_against_ours(compy_frames: list[tuple[float, int]], ref: dict) -> list[dict]:
    votes_by_clip: dict[str, list[tuple[float, float, int]]] = {}
    # flatten ref frames once
    flat = [(name, t, h) for name, ent in ref.items() for t, h in ent["frames"]]
    for t, h in compy_frames:
        for name, tref, href in flat:
            d = (h ^ href).bit_count()
            if d <= MAX_CANDIDATE_DIST:
                votes_by_clip.setdefault(name, []).append((t, tref, d))

    matches: list[dict] = []
    for clip, votes in votes_by_clip.items():
        best_cluster: list[tuple[float, float, int]] = []
        best_center = 0.0
        for center in {round(v[0] - v[1], 2) for v in votes}:
            cl = [v for v in votes if abs((v[0] - v[1]) - center) <= OFFSET_TOL]
            if (len(cl), -sorted(x[2] for x in cl)[len(cl) // 2]) > \
               (len(best_cluster), -sorted(x[2] for x in best_cluster)[len(best_cluster) // 2] if best_cluster else -99):
                best_cluster, best_center = cl, center
        if not best_cluster:
            continue
        by_t: dict[float, tuple[float, int]] = {}
        for t, tref, d in best_cluster:
            if t not in by_t or d < by_t[t][1]:
                by_t[t] = (tref, d)
        items = sorted((t, by_t[t][0], by_t[t][1]) for t in by_t)
        median = sorted(i[2] for i in items)[len(items) // 2]
        span = items[-1][0] - items[0][0] + 1.0
        if len(items) >= MIN_VOTES and median <= MAX_MEDIAN_DIST and span >= MIN_SPAN:
            best_item = min(items, key=lambda i: i[2])
            matches.append({
                "our_clip": clip,
                "compy_start": round(items[0][0], 2),
                "compy_end": round(items[-1][0] + 1.0, 2),
                "our_start": round(items[0][1], 2),
                "our_end": round(items[-1][1] + 1.0, 2),
                "offset_seconds": round(best_center, 2),
                "matched_seconds": len(items),
                "median_hash_distance": median,
                "best_compy_t": best_item[0],
                "best_our_t": best_item[1],
                "best_distance": best_item[2],
            })
    matches.sort(key=lambda m: (-m["matched_seconds"], m["median_hash_distance"]))
    return matches


def grab_frame(video: Path, t: float, out_jpg: Path) -> bool:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, t):.3f}",
           "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out_jpg)]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=60).returncode == 0 and out_jpg.exists()
    except (OSError, subprocess.SubprocessError):
        return False


def make_evidence(compy_video: Path, video_id: str, match: dict, idx: int) -> str | None:
    """Side-by-side still: COMPY frame (left) vs our clip frame (right)."""
    name = f"{video_id}_match{idx}_{Path(match['our_clip']).stem}.jpg"
    out_path = REPORT_DIR / name
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    left = out_path.with_name("_l.jpg")
    right = out_path.with_name("_r.jpg")
    try:
        ok_l = grab_frame(compy_video, match["best_compy_t"], left)
        ok_r = grab_frame(CLIPS_DIR / match["our_clip"], match["best_our_t"], right)
        if not (ok_l and ok_r):
            return None
        with Image.open(left) as im:
            w = 640
            a = im.convert("RGB").resize((w, int(im.height * w / im.width)), Image.LANCZOS)
        with Image.open(right) as im:
            b = im.convert("RGB").resize((w, int(im.height * w / im.width)), Image.LANCZOS)
        sheet = Image.new("RGB", (a.width + b.width + 12, max(a.height, b.height)), (11, 14, 17))
        sheet.paste(a, (0, 0))
        sheet.paste(b, (a.width + 12, 0))
        sheet.save(out_path, "JPEG", quality=88)
        return str(out_path.relative_to(ROOT).as_posix())
    finally:
        for p in (left, right, out_path.with_name("_l.jpg"), out_path.with_name("_r.jpg")):
            p.unlink(missing_ok=True)


# --------------------------------------------------------------------------- feed / download

def fetch_feed() -> list[dict]:
    try:
        resp = requests.get(FEED_URL, timeout=TIMEOUT, headers={"User-Agent": "Mozilla/5.0 (SOULLOCK watch)"})
    except requests.RequestException as exc:
        raise RuntimeError(f"YouTube feed network error: {type(exc).__name__}") from exc
    if resp.status_code != 200:
        raise RuntimeError(f"YouTube feed returned HTTP {resp.status_code}")
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as exc:
        raise RuntimeError("YouTube feed was not valid XML") from exc
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    entries = []
    for e in root.findall("a:entry", ns):
        vid = e.findtext("yt:videoId", default="", namespaces=ns).strip()
        if not vid:
            continue
        entries.append({
            "id": vid,
            "title": (e.findtext("a:title", default="", namespaces=ns) or "").strip(),
            "published": (e.findtext("a:published", default="", namespaces=ns) or "").strip(),
            "url": f"https://www.youtube.com/watch?v={vid}",
        })
    return entries


def download_video(video_id: str) -> Path:
    if not shutil.which("yt-dlp"):
        raise RuntimeError("yt-dlp not found on PATH")
    tmp = WATCH_DIR / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    existing = sorted(tmp.glob(f"{video_id}.*"))
    if existing:
        return existing[0]
    out_tpl = str(tmp / f"{video_id}.%(ext)s")
    cmd = ["yt-dlp", "--no-playlist", "-q", "--no-warnings",
           "-f", "bv*[height<=360][ext=mp4]+ba[ext=m4a]/b[height<=360]/b",
           "--merge-output-format", "mp4", "-o", out_tpl, f"https://www.youtube.com/watch?v={video_id}"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("yt-dlp download timed out") from exc
    if proc.returncode != 0:
        raise RuntimeError("yt-dlp download failed: " + (proc.stderr or "").strip().splitlines()[-1][:200])
    files = sorted(tmp.glob(f"{video_id}.*"))
    if not files:
        raise RuntimeError("yt-dlp reported success but no file was written")
    return files[0]


def video_duration(path: Path) -> float:
    try:
        proc = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                              capture_output=True, text=True, timeout=60)
        return float(proc.stdout.strip() or 0)
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0.0


# --------------------------------------------------------------------------- reporting / state

def fmt_ts(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60}:{s % 60:02d}"


def write_report(result: dict) -> None:
    lines = [f"# COMPY watch — {result['checked_at']}", ""]
    lines.append(f"Channel: https://www.youtube.com/@{'compyDL'} ({CHANNEL_ID})")
    if not result["videos"]:
        lines.append("")
        lines.append("No new uploads since the last check.")
    for v in result["videos"]:
        lines.append("")
        lines.append(f"## [{v['title']}]({v['url']})")
        lines.append(f"- published: {v['published']} | local length: {fmt_ts(v['duration'])}")
        if v.get("error"):
            lines.append(f"- ERROR: {v['error']}")
            continue
        if not v["matches"]:
            lines.append("- overlaps with SOULLOCK clips: **none found**")
        else:
            lines.append(f"- overlaps with SOULLOCK clips: **{len(v['matches'])}**")
            for m in v["matches"]:
                lines.append(
                    f"  - `{m['our_clip']}` — COMPY {fmt_ts(m['compy_start'])}–{fmt_ts(m['compy_end'])} "
                    f"vs ours {fmt_ts(m['our_start'])}–{fmt_ts(m['our_end'])} "
                    f"({m['matched_seconds']} matched sec, median dHash {m['median_hash_distance']})"
                    + (f" | evidence: {m['evidence']}" if m.get("evidence") else "")
                )
    LATEST_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def append_history(result: dict) -> None:
    new = not HISTORY_PATH.exists()
    with HISTORY_PATH.open("a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["checked_at", "video_id", "title", "url", "published", "duration_s", "matches", "details"])
        for v in result["videos"]:
            details = "; ".join(
                f"{m['our_clip']} @ compy {fmt_ts(m['compy_start'])}-{fmt_ts(m['compy_end'])}" for m in v.get("matches", [])
            ) or (v.get("error") or "")
            w.writerow([result["checked_at"], v["id"], v["title"], v["url"], v["published"], v.get("duration"),
                        len(v.get("matches", [])), details])


def save_state(state: dict, entry: dict, result: dict) -> None:
    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_name(STATE_PATH.name + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if STATE_PATH.exists():
        shutil.copy2(STATE_PATH, STATE_PATH.with_name(STATE_PATH.name + ".bak"))
    tmp.replace(STATE_PATH)


# --------------------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check new COMPY uploads for reused SOULLOCK clips.")
    ap.add_argument("--latest", type=int, default=1, help="First run only: how many of the newest uploads to check.")
    ap.add_argument("--video", default="", help="Force-check a specific YouTube video id.")
    ap.add_argument("--refresh-ref", action="store_true", help="Rebuild our clip fingerprint cache.")
    ap.add_argument("--keep-video", action="store_true", help="Keep the downloaded low-res video in compy-watch/tmp.")
    args = ap.parse_args(argv)

    WATCH_DIR.mkdir(parents=True, exist_ok=True)
    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        ref = load_ref_hashes(refresh=args.refresh_ref)
    except (RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    state = {"channel_id": CHANNEL_ID, "seen": {}}
    first_run = not STATE_PATH.exists()
    if not first_run:
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {"channel_id": CHANNEL_ID, "seen": {}}

    feed: list[dict] = []
    feed_error = ""
    try:
        feed = fetch_feed()
    except RuntimeError as exc:
        if not args.video:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        feed_error = str(exc)

    # pick targets
    if args.video:
        targets = [{"id": args.video, "title": f"(manual check {args.video})", "published": "", "url": f"https://www.youtube.com/watch?v={args.video}"}]
        if feed:
            for e in feed:
                if e["id"] == args.video:
                    targets = [e]
                    break
    else:
        seen = state.setdefault("seen", {})
        unseen = [e for e in feed if e["id"] not in seen]
        if first_run:
            targets = unseen[:max(1, args.latest)]
            for e in unseen[max(1, args.latest):]:
                seen[e["id"]] = {"title": e["title"], "published": e["published"], "baseline": True,
                                 "checked_at": checked_at, "matches": []}
        else:
            targets = unseen

    result = {"checked_at": checked_at, "channel": CHANNEL_ID, "new_uploads": len(targets), "videos": []}
    if not targets and not args.video:
        print(f"COMPY watch {checked_at}: no new uploads ({len(feed)} in feed, all seen).")
        write_report(result)
        LAST_RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0

    problems = 0
    for t in targets:
        vid = t["id"]
        record = {"id": vid, "title": t["title"], "url": t["url"], "published": t["published"], "duration": 0.0,
                  "matches": [], "error": ""}
        video_path: Path | None = None
        try:
            video_path = download_video(vid)
            duration = video_duration(video_path)
            record["duration"] = round(duration, 1)
            compy_frames = video_hashes(video_path, COMPY_FPS)
            if not compy_frames:
                raise RuntimeError("no frames sampled from download")
            matches = match_against_ours(compy_frames, ref)
            for i, m in enumerate(matches, 1):
                ev = make_evidence(video_path, vid, m, i)
                if ev:
                    m["evidence"] = ev
            record["matches"] = matches
            state.setdefault("seen", {})[vid] = {
                "title": t["title"], "published": t["published"], "checked_at": checked_at,
                "matches": [m["our_clip"] for m in matches],
            }
        except Exception as exc:  # noqa: BLE001 - one failed video must not lose the others
            record["error"] = str(exc)[:300]
            problems += 1
            # do NOT mark as seen so the next run retries it
        finally:
            if video_path and not args.keep_video:
                for f in (WATCH_DIR / "tmp").glob(f"{vid}.*"):
                    try:
                        f.unlink()
                    except OSError:
                        pass
        result["videos"].append(record)

    write_report(result)
    LAST_RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    append_history(result)
    save_state(state, {}, result)

    print(f"COMPY watch {checked_at}: checked {len(targets)} upload(s), {sum(len(v['matches']) for v in result['videos'])} match(es).")
    for v in result["videos"]:
        print(f"\n[{v['title']}] {v['url']} ({fmt_ts(v.get('duration', 0))})")
        if v.get("error"):
            print(f"  ERROR: {v['error']}")
            continue
        if not v["matches"]:
            print("  No overlapping SOULLOCK clips found.")
        for m in v["matches"]:
            print(f"  MATCH {m['our_clip']}: COMPY {fmt_ts(m['compy_start'])}-{fmt_ts(m['compy_end'])} "
                  f"vs ours {fmt_ts(m['our_start'])}-{fmt_ts(m['our_end'])} | {m['matched_seconds']}s | median dHash {m['median_hash_distance']}"
                  + (f" | evidence {m['evidence']}" if m.get("evidence") else ""))
    print(f"\nReport: {LATEST_REPORT.relative_to(ROOT)}")
    return 1 if problems == len(targets) else 0


if __name__ == "__main__":
    raise SystemExit(main())
