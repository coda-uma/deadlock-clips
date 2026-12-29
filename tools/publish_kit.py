#!/usr/bin/env python3
"""SOULLOCK publish-kit builder (dry run, zero network).

Reads the finished Premiere Pro project + the edit manifest + the plan CSV and
writes a ready-to-review publish kit:

    publish/<kit>/title.txt
    publish/<kit>/chapters.txt
    publish/<kit>/description.txt
    publish/<kit>/metadata.json

Chapters come from the REAL timeline (Premiere project -> video track cuts ->
mapped back to the source clips via edit/manifest.json), not from clip lengths
or plan order. If you trim/reorder in Premiere and save, rerun this and the
timestamps follow the edit.

Usage:
    py -3.15 tools/publish_kit.py --prproj "<path to SOULLOCK.prproj>" --title "<video title>"
    py -3.15 tools/publish_kit.py --help
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import math
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Adobe Premiere timebase constants (ticks per second / video track group GUID).
PREMIERE_TICKS_PER_SECOND = 254016000000
PREMIERE_VIDEO_TRACK_GUID = "228cda18-3625-4d2d-951e-348879e4ed93"

MIN_OVERLAP_SECONDS = 0.05
DEFAULT_HASHTAGS = ["#deadlock", "#deadlockclips", "#deadlockhighlights"]
OPTOUT_LINE = ("Your clip's in here and you dont want to be on the channel in the future? "
               "Leave a comment or message me directly and I wont use your clips again")
OUTRO_LINE = "Leave a comment and a like if you want to help my channel grow \u2665"
DEFAULT_TITLE_SUFFIX = " | SOULLOCK — Deadlock Clips"
# Title rule: no raw curses — bleep them in the title (e.g. "F*cking Parrot"). Checked by validate_title().
RAW_CURSES = ("fuck", "fucking", "fucked", "fucker", "shit", "bitch", "cunt", "asshole", "dick",
              "whore", "slut", "nigga", "faggot")
BASE_TAGS = [
    "deadlock",
    "deadlock clips",
    "deadlock highlights",
    "deadlock funny moments",
    "deadlock twitch clips",
    "soullock",
]
CATEGORY_ID = "20"  # Gaming


class KitError(Exception):
    """User-facing failure; message is safe to print (never contains secrets)."""


def validate_title(title: str) -> None:
    """Reject raw curse words in video titles (bleeped forms like F*cking are fine)."""
    lowered = title.lower()
    for word in RAW_CURSES:
        if re.search(r"\b%s\b" % re.escape(word), lowered):
            raise KitError(
                f'Title contains a raw curse ("{word}"). Bleep it in the title (e.g. "F*cking") or reword it.'
            )


# ---------------------------------------------------------------------------
# Premiere project parsing
# ---------------------------------------------------------------------------

class PremiereProject:
    """Minimal reader for a gzipped .prproj (Premiere Pro 2020+ XML format)."""

    def __init__(self, path: Path):
        self.path = path
        raw = path.read_bytes()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        self.text = raw.decode("utf-8", errors="replace")
        self.objects: dict[str, tuple[str, int]] = {}
        self.by_uid: dict[str, str] = {}
        for m in re.finditer(r'<(\w+) ObjectID="(\d+)"[^>]*>', self.text):
            self.objects[m.group(2)] = (m.group(1), m.start())
        for m in re.finditer(r'<(\w+) ObjectUID="([^"]+)"[^>]*>', self.text):
            self.by_uid[m.group(2)] = m.group(1)

    def obj_text(self, oid: str) -> str:
        if oid not in self.objects:
            raise KitError(f"Premiere object {oid} not found")
        tag, start = self.objects[oid]
        end = self.text.find(f"</{tag}>", start)
        if end == -1:
            raise KitError(f"Premiere object {oid} is malformed (no closing </{tag}>)")
        return self.text[start:end + len(tag) + 3]

    def text_by_uid(self, uid: str) -> str | None:
        tag = self.by_uid.get(uid)
        if not tag:
            return None
        m = re.search(r'<%s ObjectUID="%s"[^>]*>' % (re.escape(tag), re.escape(uid)), self.text)
        if not m:
            return None
        start = m.start()
        end = self.text.find(f"</{tag}>", start)
        return self.text[start:end + len(tag) + 3]

    def sequences(self) -> list[tuple[str, str]]:
        """Return (object uid, sequence name) for every Sequence in the project."""
        out = []
        for uid, tag in self.by_uid.items():
            if tag != "Sequence":
                continue
            body = self.text_by_uid(uid) or ""
            name = re.search(r"<Name>([^<]*)</Name>", body)
            out.append((uid, name.group(1) if name else "(unnamed)"))
        return out

    def timeline(self, sequence: str | None = None) -> dict:
        """Return {name, fps, duration, segments:[{start,end,src_in,src_out}]}.

        Only the top video track group's clips are read (V1).
        """
        seqs = self.sequences()
        if not seqs:
            raise KitError("No Sequence found in the Premiere project.")
        if sequence:
            matches = [(oid, name) for oid, name in seqs if sequence.lower() in name.lower()]
            if not matches:
                names = ", ".join(n for _, n in seqs)
                raise KitError(f"No sequence matching '{sequence}'. Found: {names}")
            seq_oid, seq_name = matches[0]
        else:
            if len(seqs) > 1:
                names = ", ".join(n for _, n in seqs)
                raise KitError(f"Multiple sequences found ({names}); pass --sequence <name>.")
            seq_oid, seq_name = seqs[0]
        body = self.text_by_uid(seq_oid) or ""

        # Sequence -> TrackGroups -> video TrackGroup's ObjectRef
        video_group_oid = None
        for tg in re.finditer(r"<TrackGroup\b[^>]*>(.*?)</TrackGroup>", body, re.S):
            block = tg.group(1)
            first = re.search(r"<First>([^<]+)</First>", block)
            second = re.search(r'<Second ObjectRef="(\d+)"\s*/>', block)
            if first and second and first.group(1) == PREMIERE_VIDEO_TRACK_GUID:
                video_group_oid = second.group(1)
                break
        if not video_group_oid:
            raise KitError("Could not find the video track group in the sequence.")
        group = self.obj_text(video_group_oid)

        fps = None
        fr = re.search(r"<FrameRate>(\d+)</FrameRate>", group)
        if fr and int(fr.group(1)) > 0:
            fps = PREMIERE_TICKS_PER_SECOND / int(fr.group(1))

        # Video track (first track, Index 0) -> ClipItems -> TrackItem refs
        track_uids = re.findall(r'<Track Index="\d+" ObjectURef="([^"]+)"\s*/>', group)
        if not track_uids:
            raise KitError("Could not find the video track in the track group.")
        track_text = self.text_by_uid(track_uids[0])
        if not track_text:
            raise KitError("Video track object missing from project.")

        item_refs = re.findall(r'<TrackItem Index="\d+" ObjectRef="(\d+)"\s*/>', track_text)
        segments = []
        for ref in item_refs:
            item = self.obj_text(ref)
            end_m = re.search(r"<End>(\d+)</End>", item)
            if not end_m:
                continue
            start_m = re.search(r"<Start>(\d+)</Start>", item)
            start = int(start_m.group(1)) / PREMIERE_TICKS_PER_SECOND if start_m else 0.0
            end = int(end_m.group(1)) / PREMIERE_TICKS_PER_SECOND
            sub_m = re.search(r'<SubClip ObjectRef="(\d+)"\s*/>', item)
            if not sub_m:
                continue
            sub = self.obj_text(sub_m.group(1))
            clip_m = re.search(r'<Clip ObjectRef="(\d+)"\s*/>', sub)
            if not clip_m:
                continue
            clip = self.obj_text(clip_m.group(1))
            in_m = re.search(r"<InPoint>([\d.]+)</InPoint>", clip)
            out_m = re.search(r"<OutPoint>([\d.]+)</OutPoint>", clip)
            if not in_m:
                raise KitError("Timeline clip is missing its source InPoint (project layout not understood).")
            # Clip InPoint/OutPoint are stored in Premiere ticks, like Start/End.
            src_in = float(in_m.group(1)) / PREMIERE_TICKS_PER_SECOND
            src_out = (float(out_m.group(1)) / PREMIERE_TICKS_PER_SECOND) if out_m else src_in + (end - start)
            if end - start <= 0.01:
                continue
            segments.append({"start": start, "end": end, "src_in": src_in, "src_out": src_out})

        if not segments:
            raise KitError("The sequence has no video clips on track V1.")
        segments.sort(key=lambda s: s["start"])
        duration = max(s["end"] for s in segments)
        return {"name": seq_name, "fps": fps or 0.0, "duration": duration, "segments": segments}


# ---------------------------------------------------------------------------
# Manifest + plan
# ---------------------------------------------------------------------------

def load_manifest(path: Path) -> tuple[list[dict], list[tuple[float, float, int]]]:
    """Load edit/manifest.json and return (clips, [(src_start, src_end, clip_index)])."""
    if not path.is_file():
        raise KitError(f"Manifest not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise KitError(f"Manifest is not valid JSON: {path.name}") from exc
    if not isinstance(raw, list) or not raw:
        raise KitError("Manifest must be a non-empty list of clips.")
    clips = []
    spans = []
    cursor = 0.0
    for i, item in enumerate(raw):
        try:
            duration = float(item["duration"])
            streamer = str(item["streamer"]).strip()
            moment = str(item.get("moment", "")).strip()
        except (KeyError, TypeError, ValueError) as exc:
            raise KitError(f"Manifest entry #{i + 1} is missing duration/streamer.") from exc
        if duration <= 0:
            raise KitError(f"Manifest entry #{i + 1} has a non-positive duration.")
        clips.append({"index": i + 1, "streamer": streamer, "moment": moment, "duration": duration})
        spans.append((cursor, cursor + duration, i))
        cursor += duration
    return clips, spans


def load_plan(path: Path) -> list[dict]:
    """Load compilation-plan.csv rows in order (streamer, moment, twitch_url, pick)."""
    if not path.is_file():
        raise KitError(f"Plan file not found: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    plan = []
    for row in rows:
        streamer = (row.get("streamer") or "").strip().lstrip("@")
        moment = (row.get("moment") or "").strip()
        if not streamer and not moment:
            continue
        plan.append({
            "streamer": streamer,
            "moment": moment,
            "twitch_url": (row.get("twitch_url") or "").strip(),
            "pick": (row.get("pick") or "").strip().lower() == "x",
        })
    if not plan:
        raise KitError("Plan CSV has no clip rows.")
    return plan


def attach_plan(clips: list[dict], plan: list[dict]) -> tuple[list[dict], list[str]]:
    """Map manifest clips to plan rows by streamer + occurrence order.

    The manifest keeps the roughcut order; the plan carries the hand-written
    moments and twitch URLs, so match each manifest clip to the Nth plan row
    for the same streamer (case-insensitive). Falls back to manifest data.
    """
    warnings = []
    by_streamer: dict[str, list[dict]] = {}
    for row in plan:
        by_streamer.setdefault(row["streamer"].lower(), []).append(row)
    used = {k: 0 for k in by_streamer}
    for clip in clips:
        key = clip["streamer"].lower()
        rows = by_streamer.get(key, [])
        pos = used.get(key, 0)
        if pos < len(rows):
            row = rows[pos]
            used[key] = pos + 1
            clip["display_streamer"] = row["streamer"] or clip["streamer"]
            clip["moment"] = row["moment"] or clip["moment"]
            clip["twitch_url"] = row["twitch_url"] or f"https://www.twitch.tv/{key}"
            clip["pick"] = bool(row["pick"])
        else:
            clip["display_streamer"] = clip["streamer"]
            clip["twitch_url"] = f"https://www.twitch.tv/{key}"
            clip["pick"] = False
            warnings.append(f"Manifest clip '{clip['streamer']}' has no matching plan row; using manifest moment.")
    extra = [(row["streamer"], row["moment"]) for key, rows in by_streamer.items()
             for row in rows[used.get(key, 0):]]
    if extra:
        warnings.append("Plan rows not found in the edit manifest: " +
                        "; ".join(f"{s} — {m}" for s, m in extra))
    return clips, warnings


# ---------------------------------------------------------------------------
# Timeline -> chapter mapping
# ---------------------------------------------------------------------------

def map_timeline_to_clips(timeline: dict, spans: list[tuple[float, float, int]]) -> list[dict]:
    """Slice timeline segments against roughcut clip spans.

    Returns merged play intervals [{start, end, clip}] in timeline order.
    A single Premiere segment can span several source clips (e.g. eido + RangeRns
    when the joiner wasn't cut), so every overlap becomes its own interval.
    """
    events: list[tuple[float, float, int]] = []
    for seg in timeline["segments"]:
        for src_start, src_end, clip_idx in spans:
            a = max(seg["src_in"], src_start)
            b = min(seg["src_out"], src_end)
            if b - a <= MIN_OVERLAP_SECONDS:
                continue
            tl_start = seg["start"] + (a - seg["src_in"])
            tl_end = seg["start"] + (b - seg["src_in"])
            events.append((tl_start, tl_end, clip_idx))
    events.sort(key=lambda e: e[0])

    merged: list[dict] = []
    for start, end, clip_idx in events:
        if merged and merged[-1]["clip"] == clip_idx and abs(merged[-1]["end"] - start) <= MIN_OVERLAP_SECONDS:
            merged[-1]["end"] = max(merged[-1]["end"], end)
        else:
            merged.append({"start": start, "end": end, "clip": clip_idx})
    if not merged:
        raise KitError("Timeline segments do not line up with the edit manifest at all — wrong manifest or project?")
    return merged


def fmt_time(seconds: float) -> str:
    total = int(math.floor(seconds + 0.5))  # round-half-up, matches JS Math.round
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def build_chapters(intervals: list[dict], clips: list[dict]) -> list[dict]:
    chapters = []
    for iv in intervals:
        clip = clips[iv["clip"]]
        chapters.append({
            "start": iv["start"],
            "end": iv["end"],
            "time": fmt_time(iv["start"]),
            "round_seconds": int(math.floor(iv["start"] + 0.5)),
            "streamer": clip["display_streamer"],
            "moment": clip["moment"],
            "clip_index": clip["index"],
        })
    return chapters


def chapter_warnings(chapters: list[dict], duration: float) -> list[str]:
    warns: list[str] = []
    if len(chapters) < 3:
        warns.append(f"Only {len(chapters)} chapter(s) — YouTube needs at least 3.")
    if chapters and chapters[0]["round_seconds"] != 0:
        warns.append("First chapter does not round to 0:00 — YouTube chapters must start at 0:00.")
    if duration < 60:
        warns.append(f"Video is {duration:.1f}s — YouTube chapters need a 60s+ video.")
    for i, ch in enumerate(chapters):
        end = chapters[i + 1]["start"] if i + 1 < len(chapters) else duration
        if end - ch["start"] < 10:
            warns.append(f"Chapter at {ch['time']} ({ch['streamer']}) is {end - ch['start']:.1f}s — under YouTube's 10s minimum.")
        if i and ch["round_seconds"] <= chapters[i - 1]["round_seconds"]:
            warns.append(f"Chapter at {ch['time']} does not advance a whole second past the previous one.")
    return warns


# ---------------------------------------------------------------------------
# Description + metadata
# ---------------------------------------------------------------------------

def build_description(chapters: list[dict]) -> str:
    """SOULLOCK description format: opt-out line, chapters, call-to-action, hashtags.

    No title line, no streamer credit list, no editor's-pick callout (those live in
    metadata.json only). The wording matches the hand-approved Comp 1 description.
    """
    lines: list[str] = [OPTOUT_LINE, ""]
    lines += [f"{ch['time']} {ch['streamer']} — {ch['moment']}" for ch in chapters]
    lines += ["", OUTRO_LINE, "", " ".join(DEFAULT_HASHTAGS)]
    return "\n".join(lines) + "\n"


def write_with_backup(path: Path, text: str) -> None:
    """Atomically replace a file, keeping a .bak of any previous version."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    if path.read_text(encoding="utf-8") != text:
        raise KitError(f"Verification failed after writing {path.name}")


def build_kit(args: argparse.Namespace) -> dict:
    prproj_path = Path(args.prproj).expanduser()
    if not prproj_path.is_file():
        raise KitError(f"Premiere project not found: {prproj_path}")
    manifest_path = Path(args.manifest).expanduser()
    plan_path = Path(args.plan).expanduser()
    out_dir = Path(args.out).expanduser()
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir

    project = PremiereProject(prproj_path)
    timeline = project.timeline(args.sequence)
    clips, spans = load_manifest(manifest_path)
    plan = load_plan(plan_path)
    clips, warnings = attach_plan(clips, plan)

    intervals = map_timeline_to_clips(timeline, spans)
    chapters = build_chapters(intervals, clips)
    warnings += chapter_warnings(chapters, timeline["duration"])

    # sanity: coverage of timeline
    covered = sum(iv["end"] - iv["start"] for iv in intervals)
    if abs(covered - timeline["duration"]) > 0.5:
        warnings.append(f"Timeline coverage {covered:.1f}s vs sequence {timeline['duration']:.1f}s — check unmapped segments.")

    # streamer credits in final video order (first appearance)
    streamers: list[dict] = []
    seen: set[str] = set()
    for ch in chapters:
        key = ch["streamer"].lower()
        if key in seen:
            continue
        seen.add(key)
        clip = next(c for c in clips if c["display_streamer"] == ch["streamer"])
        streamers.append({"name": ch["streamer"], "url": clip["twitch_url"]})

    pick = next((f"{c['display_streamer']} — {c['moment']}" for c in clips if c.get("pick")),
                None)

    title = (args.title or "").strip()
    if title:
        validate_title(title)
    else:
        warnings.append(f"Title not set — pass --title \"...{DEFAULT_TITLE_SUFFIX}\".")

    description = build_description(chapters)
    tags: list[str] = list(BASE_TAGS)
    for s in streamers:
        login = s["name"].lower().lstrip("@")
        if login and login not in tags:
            tags.append(login)

    kit_json = {
        "kit": out_dir.name,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "title": title,
        "description": description,
        "tags": tags,
        "category_id": CATEGORY_ID,
        "privacy_status": "private",
        "made_for_kids": False,
        "duration_seconds": round(timeline["duration"], 3),
        "duration_display": fmt_time(timeline["duration"]),
        "chapters": [
            {"time": ch["time"], "time_seconds": round(ch["start"], 3), "streamer": ch["streamer"], "moment": ch["moment"]}
            for ch in chapters
        ],
        "streamers": streamers,
        "editor_pick": pick,
        "outro": OUTRO_LINE,
        "hashtags": DEFAULT_HASHTAGS,
        "source": {
            "project": prproj_path.name,
            "sequence": timeline["name"],
            "fps": round(timeline["fps"], 3),
            "segments": len(timeline["segments"]),
        },
        "warnings": warnings,
    }

    write_with_backup(out_dir / "chapters.txt", "\n".join(f"{ch['time']} {ch['streamer']} — {ch['moment']}" for ch in chapters) + "\n")
    write_with_backup(out_dir / "title.txt", (title or "") + "\n")
    write_with_backup(out_dir / "description.txt", description)
    write_with_backup(out_dir / "metadata.json", json.dumps(kit_json, ensure_ascii=False, indent=2) + "\n")
    return kit_json


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the SOULLOCK publish kit from a Premiere project (dry run, no network).")
    parser.add_argument("--prproj", default=os.environ.get("PREMIERE_PROJ", ""),
                        help="Path to the .prproj file (or set PREMIERE_PROJ).")
    parser.add_argument("--sequence", default=None, help="Sequence name (substring) if the project has more than one.")
    parser.add_argument("--manifest", default=str(ROOT / "edit" / "manifest.json"), help="Edit manifest JSON.")
    parser.add_argument("--plan", default=str(ROOT / "compilation-plan.csv"), help="Plan CSV (moments, Twitch URLs, pick).")
    parser.add_argument("--title", default="", help="Video title.")
    parser.add_argument("--out", default="publish/comp-1", help="Kit output folder (relative to deadlock-clips/).")
    args = parser.parse_args(argv)

    if not args.prproj:
        parser.error("--prproj is required (or set the PREMIERE_PROJ environment variable).")

    try:
        kit = build_kit(args)
    except KitError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"Kit: {kit['kit']}  |  {len(kit['chapters'])} chapters  |  runtime {kit['duration_display']} ({kit['duration_seconds']}s)")
    print(f"Source: {kit['source']['project']} › sequence '{kit['source']['sequence']}' @ {kit['source']['fps']} fps, {kit['source']['segments']} timeline segments")
    print("\nChapters:")
    for ch in kit["chapters"]:
        print(f"  {ch['time']:>5}  {ch['streamer']} — {ch['moment']}")
    if kit["warnings"]:
        print("\nWarnings:")
        for w in kit["warnings"]:
            print(f"  - {w}")
    print("\nWrote:")
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    for name in ("title.txt", "chapters.txt", "description.txt", "metadata.json"):
        print(f"  {out_dir / name}")
    print("\nDry run only — nothing was uploaded. Next: py -3.15 tools/youtube_upload.py --kit <kit dir> --video <export.mp4>")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
