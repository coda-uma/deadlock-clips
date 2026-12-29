#!/usr/bin/env python3
"""Build a YouTube publish kit for a rendered SOULLOCK Short.

Reads a short manifest (shorts/top3-XX.json) and its rendered MP4/copy-kit in
shorts/out/, then writes publish/<short-id>/metadata.json (+ title/description)
in the same shape as publish_kit.py so youtube_upload.py can upload it.

Usage:
    py -3.15 tools/short_kit.py --json shorts/top3-01.json --out publish/top3-01
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_kit as pk  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CATEGORY_ID = "20"  # Gaming
BASE_TAGS = ["deadlock", "deadlock clips", "deadlock highlights", "deadlock shorts", "soullock"]
PLACEHOLDER_RE = re.compile(r"\[COMP\s*1\s*LINK[^\]]*\]", re.I)


def probe_video(path: Path) -> tuple[float, int | None, int | None]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0.0, None, None
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0:
        return 0.0, None, None
    data = json.loads(proc.stdout)
    width = height = None
    for st in data.get("streams", []):
        if st.get("codec_type") == "video":
            width, height = st.get("width"), st.get("height")
            break
    return float(data.get("format", {}).get("duration", 0) or 0), width, height


def clean_description(desc: str) -> tuple[str, bool]:
    """Drop the '[COMP 1 LINK ...]' placeholder line until Comp 1 is live."""
    had_placeholder = bool(PLACEHOLDER_RE.search(desc))
    lines = [ln for ln in desc.splitlines() if not PLACEHOLDER_RE.search(ln)]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    return text, had_placeholder


def build(manifest_path: Path, out_dir: Path) -> dict:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise pk.KitError(f"Short manifest unreadable: {manifest_path.name}") from exc
    short_id = str(manifest.get("id", "")).strip()
    slug = str(manifest.get("slug", "")).strip()
    copy = manifest.get("copy") or {}
    title = str(copy.get("title", "")).strip()
    if not short_id or not title:
        raise pk.KitError("Short manifest needs id and copy.title.")
    pk.validate_title(title)

    video = ROOT / "shorts" / "out" / f"{short_id}_{slug}.mp4"
    if not video.is_file():
        raise pk.KitError(f"Rendered Short not found: {video}")
    duration, width, height = probe_video(video)
    if duration <= 0:
        raise pk.KitError("Could not probe the rendered Short's duration (ffprobe missing or file unreadable).")

    description, had_placeholder = clean_description(str(copy.get("description", "")).strip())
    warnings: list[str] = []
    if had_placeholder:
        warnings.append("Removed the '[COMP 1 LINK ...]' placeholder line — add the full-comp link to the description once Comp 1 is live.")
    if width and height and height > width:
        kind = "vertical Short (9:16) — YouTube will treat it as a Short"
    else:
        kind = f"{width}x{height} — NOT vertical; won't be treated as a Short"
    if not str(copy.get("title", "")).lower().count("top 3"):
        warnings.append("Title has no 'Top 3' label — check before publishing.")

    streamers = []
    handles = []
    for clip in manifest.get("clips", []):
        s = str(clip.get("streamer", "")).strip()
        if s and s not in streamers:
            streamers.append(s)
            handles.append(s if s.startswith("@") else "@" + s)

    tags = list(BASE_TAGS)
    for s in streamers:
        login = s.lstrip("@").lower()
        if login not in tags:
            tags.append(login)

    kit = {
        "kit": out_dir.name,
        "generated_at": pk.datetime.now(pk.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "kind": "short",
        "title": title,
        "description": description,
        "tags": tags,
        "category_id": CATEGORY_ID,
        "privacy_status": "private",
        "made_for_kids": False,
        "duration_seconds": round(duration, 3),
        "duration_display": pk.fmt_time(duration),
        "chapters": [],
        "streamers": [{"name": s, "url": f"https://www.twitch.tv/{s.lstrip('@').lower()}"} for s in streamers],
        "credits_comment": (
            "clips in this one:\n" + "\n".join(f"{h} - https://www.twitch.tv/{h.lstrip('@').lower()}" for h in handles) +
            "\nYour clip's in here and you want it out? Comment - it's gone, no questions."
        ),
        "engagement_comment": str(copy.get("question", "")).strip(),
        "caption": str(copy.get("caption", "")).strip(),
        "hashtags": str(copy.get("hashtags", "")).split(),
        "video": str(video.relative_to(ROOT)),
        "video_info": {"width": width, "height": height, "aspect": kind},
        "warnings": warnings,
    }

    pk.write_with_backup(out_dir / "title.txt", title + "\n")
    pk.write_with_backup(out_dir / "description.txt", description)
    pk.write_with_backup(out_dir / "metadata.json", json.dumps(kit, ensure_ascii=False, indent=2) + "\n")
    return kit


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a YouTube publish kit for a rendered SOULLOCK Short.")
    parser.add_argument("--json", default=str(ROOT / "shorts" / "top3-01.json"), help="Short manifest JSON.")
    parser.add_argument("--out", default="", help="Kit folder (default publish/<short id>).")
    args = parser.parse_args(argv)
    manifest_path = Path(args.json).expanduser()
    if not args.out:
        try:
            short_id = json.loads(manifest_path.read_text(encoding="utf-8")).get("id", "short")
        except (OSError, ValueError):
            short_id = "short"
        out_dir = ROOT / "publish" / short_id
    else:
        out_dir = Path(args.out)
        if not out_dir.is_absolute():
            out_dir = ROOT / out_dir
    try:
        kit = build(manifest_path, out_dir)
    except pk.KitError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Short kit: {kit['kit']} | {kit['duration_display']} ({kit['duration_seconds']}s) | {kit['video_info']['aspect']}")
    print(f"Title: {kit['title']}")
    print("Description:\n" + kit["description"])
    if kit["warnings"]:
        print("Warnings:\n" + "\n".join(f"  - {w}" for w in kit["warnings"]))
    print(f"Wrote: {out_dir / 'metadata.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
