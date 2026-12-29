#!/usr/bin/env python3
"""SOULLOCK YouTube uploader — DRY RUN by default.

Reads a publish kit (publish/<kit>/metadata.json), checks the export, and
prints exactly what it would send. Nothing is uploaded or modified until you
add --go.

Credentials (never stored in the repo):
    YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET  env vars
    refresh token: YOUTUBE_REFRESH_TOKEN env var, or ~/.soullock/youtube_oauth.json
    (written by tools/youtube_auth.py; override the file with YOUTUBE_TOKEN_FILE)

Usage:
    py -3.15 tools/youtube_upload.py --kit publish/comp-1 --video <export.mp4> [--thumbnail <file>] [--check]
    py -3.15 tools/youtube_upload.py --kit publish/comp-1 --video <export.mp4> --thumbnail <file> --go
    py -3.15 tools/youtube_upload.py --kit publish/comp-1 --video <export.mp4> --go --publish-at 2026-12-22T15:00:00-05:00
"""

from __future__ import annotations

import argparse
import csv
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import youtube_client as yc  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CHUNK_SIZE = 4 * 1024 * 1024  # multiple of 256 KiB, resumable-friendly
MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024
DURATION_TOLERANCE_SECONDS = 1.0
CLIP_LOG_HEADER = ["date", "platform", "url", "streamer", "hero", "hook", "views_24h", "views_7d",
                   "likes", "comments", "shares", "saves", "notes"]


class UploadError(Exception):
    """Safe-to-print upload failure (no secrets)."""


# ---------------------------------------------------------------------------
# Local preflight
# ---------------------------------------------------------------------------

def probe_video(path: Path) -> dict | None:
    """Return {duration, width, height} using ffprobe if available, else None."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout)
        info = {"duration": float(data["format"]["duration"]), "width": None, "height": None}
        for st in data.get("streams", []):
            if st.get("codec_type") == "video":
                info["width"] = st.get("width")
                info["height"] = st.get("height")
                break
        return info
    except (KeyError, TypeError, ValueError):
        return None


def resolve_path(raw: str, base: Path) -> Path:
    path = Path(raw).expanduser()
    return path if path.is_absolute() else base / path


def load_kit(kit_dir: Path) -> dict:
    meta_path = kit_dir / "metadata.json"
    if not meta_path.is_file():
        raise UploadError(f"Kit metadata not found: {meta_path}. Run tools/publish_kit.py first.")
    try:
        kit = json.loads(meta_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise UploadError("Kit metadata.json is not valid JSON.") from exc
    for key in ("kit", "title", "description", "tags", "category_id", "duration_seconds"):
        if key not in kit:
            raise UploadError(f"Kit metadata is missing '{key}'. Rebuild the kit.")
    return kit


def preflight(kit: dict, video: Path, thumbnail: Path | None, force: bool) -> dict:
    """Validate kit + files; returns probe info. Raises UploadError on blockers."""
    if not (kit.get("title") or "").strip():
        raise UploadError("Kit title is empty. Rebuild the kit with --title \"...\".")
    if not video.is_file():
        raise UploadError(f"Video file not found: {video}")
    size = video.stat().st_size
    if size <= 0:
        raise UploadError("Video file is empty.")
    probe = probe_video(video)
    if probe:
        expected = float(kit["duration_seconds"])
        if abs(probe["duration"] - expected) > DURATION_TOLERANCE_SECONDS and not force:
            raise UploadError(
                f"Video duration {probe['duration']:.1f}s does not match the kit's {expected:.1f}s. "
                "Wrong export? Fix the file/timeline or rebuild the kit, or pass --force to override."
            )
        is_short = kit.get("kind") == "short"
        if not is_short and probe["width"] and probe["height"] and probe["width"] * 9 != probe["height"] * 16:
            print(f"WARNING: export is {probe['width']}x{probe['height']} — not 16:9.")
        if not is_short and probe["duration"] < 61:
            print("WARNING: export is under 61s — YouTube chapters may not show.")
    if thumbnail:
        if not thumbnail.is_file():
            raise UploadError(f"Thumbnail not found: {thumbnail}")
        if thumbnail.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            raise UploadError("Thumbnail must be .png, .jpg or .jpeg.")
        if thumbnail.stat().st_size > MAX_THUMBNAIL_BYTES:
            raise UploadError("Thumbnail is over YouTube's 2 MB limit.")
    return probe or {"duration": None, "width": None, "height": None}


# ---------------------------------------------------------------------------
# API calls (only reached with --go)
# ---------------------------------------------------------------------------

def _build_video_body(kit: dict, publish_at: str | None) -> dict:
    status: dict = {"privacyStatus": "private", "selfDeclaredMadeForKids": bool(kit.get("made_for_kids", False))}
    if publish_at:
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at
    return {
        "snippet": {
            "title": kit["title"],
            "description": kit["description"],
            "tags": kit.get("tags", []),
            "categoryId": str(kit.get("category_id", "20")),
        },
        "status": status,
    }


def _parse_video_response(resp: requests.Response) -> dict:
    try:
        payload = resp.json()
    except ValueError as exc:
        raise UploadError("Upload response was not valid JSON.") from exc
    video_id = payload.get("id") if isinstance(payload, dict) else None
    if not video_id:
        raise UploadError("Upload response missing video id.")
    return {"id": str(video_id)}


def _start_resumable(session: requests.Session, access_token: str, body: dict, size: int, mime: str) -> str:
    url = f"{yc.UPLOAD_BASE}/videos?uploadType=resumable&part=snippet,status"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Length": str(size),
        "X-Upload-Content-Type": mime,
    }
    try:
        resp = session.post(url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), headers=headers,
                            timeout=yc.REQUEST_TIMEOUT)
    except requests.RequestException as exc:
        raise UploadError(f"Upload init network error: {type(exc).__name__}") from exc
    if resp.status_code != 200:
        raise UploadError(f"Upload init failed: {yc.api_error(resp)}")
    location = resp.headers.get("Location")
    if not location:
        raise UploadError("Upload init returned no resumable Location header.")
    return location


def _accepted_offset(resp: requests.Response, fallback: int) -> int:
    rng = resp.headers.get("Range", "")  # e.g. "bytes=0-8388607"
    if "=" in rng and "-" in rng:
        try:
            return int(rng.split("=")[-1].split("-")[-1]) + 1
        except ValueError:
            pass
    return fallback


def _put_chunk(session: requests.Session, location: str, data: bytes, headers: dict) -> requests.Response:
    last_exc: Exception | None = None
    for attempt in range(1, 4):
        try:
            resp = session.put(location, data=data, headers=headers, timeout=yc.REQUEST_TIMEOUT)
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < 3:
                time.sleep(2 * attempt)
                continue
            raise UploadError(f"Upload network error: {type(exc).__name__}") from exc
        if resp.status_code in (200, 201, 308):
            return resp
        if resp.status_code in (429, 500, 502, 503, 504) and attempt < 3:
            time.sleep(2 * attempt)
            continue
        raise UploadError(f"Video upload failed: {yc.api_error(resp)}")
    raise UploadError(f"Video upload failed after retries ({type(last_exc).__name__ if last_exc else 'unknown'}).")


def upload_video(session: requests.Session, access_token: str, body: dict, video: Path) -> dict:
    size = video.stat().st_size
    mime = mimetypes.guess_type(str(video))[0] or "video/mp4"
    location = _start_resumable(session, access_token, body, size, mime)
    print(f"Resumable upload session started ({size / (1024 * 1024):.1f} MB, chunk {CHUNK_SIZE // (1024 * 1024)} MB)...")
    offset = 0
    with video.open("rb") as fh:
        while True:
            if offset >= size:
                data = b""
                headers = {"Content-Range": f"bytes */{size}"}
            else:
                fh.seek(offset)
                data = fh.read(min(CHUNK_SIZE, size - offset))
                headers = {
                    "Content-Range": f"bytes {offset}-{offset + len(data) - 1}/{size}",
                    "Content-Type": mime,
                }
            resp = _put_chunk(session, location, data, headers)
            if resp.status_code in (200, 201):
                print(f"Upload finished at {size / (1024 * 1024):.1f} MB.")
                return _parse_video_response(resp)
            if resp.status_code == 308:
                new_offset = _accepted_offset(resp, offset + len(data))
                if not data and new_offset == offset:
                    raise UploadError("Server has not finished processing the upload; rerun later (the upload session may still complete).")
                offset = new_offset
                print(f"  ... {min(offset, size) / (1024 * 1024):.1f} / {size / (1024 * 1024):.1f} MB")
                continue
            raise UploadError(f"Unexpected upload status: HTTP {resp.status_code}")


def set_thumbnail(session: requests.Session, access_token: str, video_id: str, thumbnail: Path) -> None:
    mime = "image/png" if thumbnail.suffix.lower() == ".png" else "image/jpeg"
    url = f"{yc.UPLOAD_BASE}/thumbnails/set?videoId={video_id}"
    try:
        resp = session.post(url, data=thumbnail.read_bytes(),
                            headers={"Authorization": f"Bearer {access_token}", "Content-Type": mime},
                            timeout=yc.REQUEST_TIMEOUT)
    except requests.RequestException as exc:
        raise UploadError(f"Thumbnail upload network error: {type(exc).__name__}") from exc
    if resp.status_code != 200:
        raise UploadError(f"Thumbnail upload failed: {yc.api_error(resp)}")


# ---------------------------------------------------------------------------
# Local outputs
# ---------------------------------------------------------------------------

def _backup_and_write(path: Path, text: str) -> None:
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def append_clip_log(kit: dict, video_url: str) -> Path:
    log = ROOT / "clip-log.csv"
    if log.exists():
        with log.open("r", encoding="utf-8-sig", newline="") as fh:
            first = next(csv.reader(fh), [])
        if [h.strip() for h in first] != CLIP_LOG_HEADER:
            raise UploadError("clip-log.csv header is unexpected; not appending automatically.")
        shutil.copy2(log, log.with_name(log.name + ".bak"))
    today = datetime.now().strftime("%Y-%m-%d")
    pick = kit.get("editor_pick") or ""
    hero = pick.split(" — ")[0].strip() if pick else ""
    row = [today, "youtube", video_url, f"{len(kit.get('streamers', []))} streamers", hero, kit.get("title", ""),
           "", "", "", "", "", "", f"auto: publish kit {kit.get('kit', '')}"]
    with log.open("a", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerow(row)
    return log


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload a SOULLOCK publish kit to YouTube (dry run unless --go).")
    parser.add_argument("--kit", required=True, help="Publish kit folder, e.g. publish/comp-1")
    parser.add_argument("--video", required=True, help="Final exported video file.")
    parser.add_argument("--thumbnail", default="", help="Optional thumbnail PNG/JPG (<=2 MB).")
    parser.add_argument("--privacy", choices=["private", "unlisted", "public"], default="private")
    parser.add_argument("--publish-at", default="", help="RFC 3339 schedule time, e.g. 2026-12-22T15:00:00-05:00 (keeps video private until then).")
    parser.add_argument("--go", action="store_true", help="Actually upload. Without this flag everything is a dry run.")
    parser.add_argument("--check", action="store_true", help="Also verify YouTube credentials (refreshes a token; dry-run friendly).")
    parser.add_argument("--force", action="store_true", help="Skip the export-duration vs kit-duration match check.")
    parser.add_argument("--no-log", action="store_true", help="Do not append a row to clip-log.csv after upload.")
    args = parser.parse_args(argv)

    kit_dir = resolve_path(args.kit, ROOT)
    video = resolve_path(args.video, Path.cwd())
    thumbnail = resolve_path(args.thumbnail, Path.cwd()) if args.thumbnail else None
    if args.publish_at and args.privacy != "private":
        print("ERROR: --publish-at implies the video stays private until the scheduled time; drop --privacy or use private.", file=sys.stderr)
        return 1

    try:
        kit = load_kit(kit_dir)
        probe = preflight(kit, video, thumbnail, args.force)
    except UploadError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print("SOULLOCK YouTube upload" + ("" if args.go else " — DRY RUN (no changes)"))
    print(f"  kit:       {kit['kit']} ({kit_dir})")
    print(f"  title:     {kit['title']}")
    print(f"  video:     {video.name} | {video.stat().st_size / (1024 * 1024):.1f} MB | probed duration "
          f"{probe['duration']:.1f}s | kit duration {kit['duration_seconds']:.1f}s" if probe["duration"] is not None
          else f"  video:     {video.name} | {video.stat().st_size / (1024 * 1024):.1f} MB | ffprobe unavailable (duration unchecked)")
    print(f"  privacy:   {args.privacy}" + (f" | scheduled publishAt {args.publish_at}" if args.publish_at else ""))
    print(f"  chapters:  {len(kit.get('chapters', []))} | tags: {len(kit.get('tags', []))} | description: {len(kit.get('description', ''))} chars")
    print(f"  thumbnail: {thumbnail.name if thumbnail else '(none)'}" + (" (skipped: --go uploads it after the video)" if thumbnail and args.go else ""))
    if kit.get("warnings"):
        print("  kit warnings:")
        for w in kit["warnings"]:
            print(f"    - {w}")

    creds, missing = yc.load_credentials()
    if args.check:
        if missing:
            print(f"  credentials: MISSING {', '.join(missing)}")
            return 1
        try:
            _token, expires_in = yc.refresh_access_token(creds)
        except yc.YouTubeError as exc:
            print(f"  credentials: FAIL — {exc}")
            return 1
        print(f"  credentials: OK (refresh works, access token ~{expires_in}s)")
    elif missing:
        print(f"  credentials: missing {', '.join(missing)} (needed before --go; see tools/README.md)")

    if not args.go:
        print("\nPlanned API calls (not sent):")
        step = 1
        print(f"  {step}. POST /upload/youtube/v3/videos?uploadType=resumable&part=snippet,status  (private, resumable)")
        step += 1
        print(f"  {step}. PUT  <upload session>  in 4 MB chunks until complete -> video id")
        if thumbnail:
            step += 1
            print(f"  {step}. POST /upload/youtube/v3/thumbnails/set?videoId=<id>  ({thumbnail.name})")
        if not args.no_log:
            step += 1
            print(f"  {step}. append row to clip-log.csv after success")
        print("\nRe-run with --go to upload for real.")
        return 0

    if missing:
        print(f"ERROR: cannot upload — missing credentials: {', '.join(missing)}", file=sys.stderr)
        return 1

    try:
        access_token, _expires = yc.refresh_access_token(creds)
    except yc.YouTubeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    body = _build_video_body(kit, args.publish_at or None)
    session = requests.Session()
    try:
        result = upload_video(session, access_token, body, video)
        video_id = result["id"]
        watch_url = f"https://www.youtube.com/watch?v={video_id}"
        thumb_set = False
        if thumbnail:
            set_thumbnail(session, access_token, video_id, thumbnail)
            thumb_set = True
    except UploadError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    record = {
        "video_id": video_id,
        "url": watch_url,
        "title": kit["title"],
        "privacy_status": "private" if args.publish_at else args.privacy,
        "publish_at": args.publish_at or None,
        "thumbnail_set": thumb_set,
        "uploaded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "kit": kit["kit"],
    }
    _backup_and_write(kit_dir / "upload-result.json", json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    if not args.no_log:
        try:
            append_clip_log(kit, watch_url)
        except UploadError as exc:
            print(f"WARNING: uploaded, but clip-log.csv was not updated: {exc}", file=sys.stderr)

    print("\nUploaded (not public yet unless you scheduled it):")
    print(f"  video id: {video_id}")
    print(f"  url:      {watch_url}")
    print(f"  studio:   https://studio.youtube.com/video/{video_id}/edit")
    if thumbnail and not thumb_set:
        print("  thumbnail was NOT set.")
    print("\nStill manual in YouTube Studio: pin the credits comment (optional) and attach the Short's related video.")

    if args.publish_at:
        try:
            when = datetime.fromisoformat(args.publish_at.replace("Z", "+00:00"))
            if when <= datetime.now(when.tzinfo):
                print("WARNING: publishAt is in the past — YouTube may reject or publish immediately; check the video in Studio.")
        except ValueError:
            print("WARNING: publishAt is not valid ISO 8601; check the video in Studio.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
