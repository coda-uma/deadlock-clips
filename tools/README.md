# Clip finder (Twitch official API)

Zero dependencies — runs on Node 18+ (you have Node 24 installed).

## One-time setup (2 minutes)

1. Go to https://dev.twitch.tv/console/apps and sign in.
2. Click **Register Your Application**.
   - Name: anything (e.g. `clip-queue`)
   - OAuth Redirect URL: `http://localhost`
   - Category: `Game Integration` (or `Other`)
   - Client Type: `Confidential`
3. Open the app -> copy the **Client ID** -> click **New Secret** and copy it.
4. Set them as environment variables (never save them in a file):

   PowerShell, current window only:
   ```powershell
   $env:TWITCH_CLIENT_ID = "your-client-id"
   $env:TWITCH_CLIENT_SECRET = "your-client-secret"
   ```

   To keep them for future windows:
   ```powershell
   setx TWITCH_CLIENT_ID "your-client-id"
   setx TWITCH_CLIENT_SECRET "your-client-secret"
   ```
   (Open a new terminal after `setx`.)

## Run it

```powershell
node tools/find_clips.mjs
node tools/find_clips.mjs --days 2 --min-views 30 --max-duration 40 --lang en --top 25
```

Options:

| Flag | Default | Meaning |
|---|---|---|
| `--days N` | 7 | Look back N days (max 7, Twitch API limit) |
| `--min-views N` | 100 | Hide clips under N views (use `0` for small pools like DLS) |
| `--min-duration N` | 3 | Min seconds |
| `--max-duration N` | 60 | Max seconds (short-form sweet spot is 15-40) |
| `--lang xx` | all | `en`, `ru`, etc. — or comma-separated: `ru,ja,pt,he,es` for the "no language barrier" separator clips |
| `--exclude-lang xx` | none | Skip languages, e.g. `en` to get every non-English clip. `node tools/find_clips.mjs --exclude-lang en --out clips-intl.csv` |
| `--broadcaster x,y` | whole game | Only clips from these Twitch logins, e.g. `--broadcaster deadlocknightshift --min-views 0 --out clips-dls.csv` (Thursday DLS series) |
| `--top N` | 20 | Rows printed to terminal |
| `--out path` | `../clips-queue.csv` | Output CSV |

## Output

`deadlock-clips/clips-queue.csv` — ranked by views. Mark the `picked` column with `x` for clips you're using, then edit the top picks.

- Downloading a Twitch clip for editing: `yt-dlp <clip_url>` (install yt-dlp first) or use a clip downloader. Always credit the streamer in the post.
- Twitch only returns clips created in the last 7 days, so run it a couple of times a week.

---

# Description / chapter generator

Turns your compilation plan into a paste-ready YouTube description in SOULLOCK's own format (not COMPY's template): streamers inline with links, plain-English opt-out line, optional editor's pick, `0:00 STREAMER — moment` chapters, a pinned-comment question, hashtags.

## 1. Fill `deadlock-clips/compilation-plan.csv` in your edit order

```csv
streamer,moment,seconds,twitch_url,clip_url,pick
mikaels1,"180 quick scope line",14,,,x
goober,silver restoreshot value,21,,
average,gun doorman,18,,
```

- `streamer`: Twitch login (no @ needed).
- `moment`: the actual moment/quote in SOULLOCK's voice — quote what's said where you can ("just delete the game"), not a bare COMPY-style fragment.
- `seconds`: clip length in seconds — timestamps are auto-computed cumulatively from row 1 at 0:00.
- `twitch_url`: optional — leave blank to auto-fill `https://www.twitch.tv/<streamer>`.
- `pick`: optional — put `x` on one row to mark it as `EDITOR'S PICK` in the description. Leave blank on the rest.

## 2. Run it

```powershell
node tools/make_description.mjs --title "Yoshi's Naughty List | SOULLOCK — Deadlock Clips"
```

Flags: `--in <file>` (default `compilation-plan.csv`), `--out <file>` (default `description.txt`), `--title "..."` (optional first line).

## 3. Output

- `deadlock-clips/description.txt` — paste into YouTube description.
- Terminal preview prints warnings if a clip is under 10s or the video is under 60s (YouTube won't show chapters then).
- Uses `#deadlock #deadlockclips #deadlockhighlights`. Keep rows in the exact order they appear in the edit; if you reorder clips, reorder the rows.

---

# Premiere edit package builder

Downloads every clip in a plan and builds a ready-to-edit Premiere package (`edit/` by default):
- `edit/clips/NN_streamer_moment.mp4` — normalized source clips: 1920x1080, 60fps CFR, H.264 yuv420p, AAC 48kHz stereo, loudness-normalized to -16 LUFS (Twitch clips are HEVC, so this also converts them to easy-to-edit H.264).
- `edit/<name>_roughcut.mp4` — full sequence spliced in plan order (constant 60fps H.264/AAC).
- `edit/<name>_premiere.xml` — FCP7 XML timeline to import into Premiere Pro (`File > Import`), clips in order on V1 + 2 stereo audio tracks linked to the normalized clips.
- `edit/manifest.json` — order, durations, frame counts.

Requires `clip_url` column in the plan CSV (already added to `compilation-plan.csv`), plus `yt-dlp`, `ffmpeg`, `ffprobe` on PATH.

```powershell
node tools/prepare_edit.mjs --plan compilation-plan.csv --out edit --name "SOULLOCK Comp 1"
node tools/prepare_edit.mjs --plan dls-plan.csv --out edit-dls --name "SOULLOCK DLS 01"
```

- Existing normalized clips are cached/skipped; rerun after editing the plan to rebuild roughcut + XML (it will only download/transcode new rows).
- One folder per comp: keep everything for a comp inside its single `edit-compN\` folder (clips, trimmed clips, candidates, transcripts, reports, roughcut) — no separate `edit-comp-N-candidates` sibling folders.
- Don't run other CPU-heavy jobs (Whisper, perceptual hashing, thumbnail renders, another ffmpeg encode) while `prepare_edit.mjs` is building — it saturates all cores and slows the roughcut concat badly. Wait for the build to finish first.
- `--force` re-downloads and re-encodes everything.
- Import steps + fallback are in `edit/README.md` (Comp 2: `edit-comp2/README.md`).

## Auto-edit / style learning (`auto_edit.py`, `whisper_words.py`)

Applies the user's edit style measured from Comp 1 (`EDIT_STYLE.md`): head/tail trims to speech/active audio, ~28.5s soft cap, jump-cut of long interior dead air, hard cuts, no overlays.

```powershell
# auto-trim plan for a comp (writes <out>/autocut.json; optional rendered mp4 + trimmed Premiere XML)
py -3.15 tools/auto_edit.py --out edit-comp2 --name "SOULLOCK Comp 2" --trimmed-xml --render

# optional word timestamps for better tail cuts (webcam clips, fast talkers, non-English clips)
& "$HOME\.config\opencode\voice\.venv\Scripts\python.exe" tools/whisper_words.py --manifest edit-comp2/manifest.json --out edit-comp2/words.json
py -3.15 tools/auto_edit.py --out edit-comp2 --name "SOULLOCK Comp 2" --words-json edit-comp2/words.json --trimmed-xml

# compare the auto plan against a real Premiere project (style-accuracy check / learning loop)
py -3.15 tools/auto_edit.py --validate-proj "<SOULLOCK.prproj>" --validate-manifest edit\manifest.json --clips edit\clips --words-json edit\words.json
```

- `whisper_words.py` must run with the voice venv Python (faster-whisper + cached `base.en` model); `auto_edit.py` runs under `py -3.15`. Run Whisper after any video build finishes (see CPU note above).
- Word-only trimming over-cuts; `auto_edit.py` uses words only to pull the tail earlier when the last word ends late in the clip (see `EDIT_STYLE.md` §5 for validation numbers).

---

# Publish kit + YouTube upload (dry run first)

Turns the finished Premiere project into a reviewable publish kit, then (only when you say so) uploads it as a private YouTube video. You pick clips and edit; the kit builder owns chapters/description/metadata and the uploader owns the upload. Python needs `requests` (already installed with `py -3.15`).

Flow: **edit in Premiere → save project → export MP4 → build kit → dry-run → approve with `--go`**.

## 1. Build the publish kit (local only, no network)

```powershell
py -3.15 tools/publish_kit.py --prproj "<path to SOULLOCK.prproj>" --title "Your Title | SOULLOCK — Deadlock Clips"
```

- Reads the **real cut points** from the sequence's video track V1 in the `.prproj`, maps each timeline segment back to the source clips via `edit/manifest.json`, and pulls the hand-written moments / Twitch URLs / editor's pick from `compilation-plan.csv`. Chapters follow the timeline, so if you trim/reorder in Premiere and save, just rerun.
- Outputs to `publish/comp-1/` (gitignored): `title.txt`, `chapters.txt`, `description.txt` (paste-ready SOULLOCK format), `metadata.json` (what the uploader reads). Existing files are backed up as `.bak` before replacement.
- Checks YouTube chapter rules and warns: 3+ chapters, first at 0:00, every chapter 10s+, runtime 60s+, timeline coverage.
- Flags: `--sequence "<name>"` (only needed if the project has multiple sequences), `--out publish/<kit>`, `--manifest`, `--plan`, `--title`. The project path can also come from the `PREMIERE_PROJ` env var.

## 2. One-time YouTube auth

1. Google Cloud Console → create a project (e.g. `soullock-clips`) → **APIs & Services → Library → YouTube Data API v3 → Enable**.
2. **OAuth consent screen**: External, add your Google account as a test user. In Testing mode refresh tokens expire after 7 days — when uploads start failing auth, just rerun `tools/youtube_auth.py`. (Publishing the app removes the 7-day expiry but needs Google verification for the upload scope.)
3. **Credentials → Create credentials → OAuth client ID → Desktop app**. Copy the Client ID and Client secret.
4. Set env vars (never save them inside the repo; `setx` persists for new terminals):

   ```powershell
   $env:YOUTUBE_CLIENT_ID = "<client id>"
   $env:YOUTUBE_CLIENT_SECRET = "<client secret>"
   ```

5. Run the consent flow once. It stores **only the refresh token** in `~/.soullock/youtube_oauth.json` (outside the repo; override with `YOUTUBE_TOKEN_FILE`); nothing secret is printed:

   ```powershell
   py -3.15 tools/youtube_auth.py
   py -3.15 tools/youtube_auth.py --check    # expect: OK: credentials present and refresh token works
   ```

## 3. Dry run, then upload

```powershell
# dry run: validates the export against the kit and prints the planned API calls. Uploads nothing.
py -3.15 tools/youtube_upload.py --kit publish/comp-1 --video "<export.mp4>" --thumbnail "<thumb.png>" --check

# the real thing: uploads PRIVATE by default (video + optional thumbnail)
py -3.15 tools/youtube_upload.py --kit publish/comp-1 --video "<export.mp4>" --thumbnail "<thumb.png>" --go

# schedule it instead (stays private until the time; timezone-aware RFC 3339)
py -3.15 tools/youtube_upload.py --kit publish/comp-1 --video "<export.mp4>" --thumbnail "<thumb.png>" --go --publish-at 2026-12-22T15:00:00-05:00
```

- **Wrong-export guard:** the uploader probes the MP4 duration and refuses if it doesn't match the kit's timeline (±1s) — e.g. uploading the old 6:40 roughcut against the 5:27 Premiere cut. `--force` overrides.
- `--privacy private|unlisted|public` (default `private`). `--no-log` skips the `clip-log.csv` row. `--check` works without `--go`.
- On success it writes `upload-result.json` (video id, URL, privacy) into the kit folder and appends a row to `clip-log.csv` (backed up first).
- Uploads use a resumable session in 4 MB chunks with retries; all network calls are timeout-guarded (`15s`), and errors show only HTTP status + API reason, never credentials.
- Still manual in YouTube Studio: pinning the credits comment and attaching a Short's Related video (neither is exposed in the API).

---

# COMPY upload watcher (clip-overlap check)

Checks COMPY DEADLOCK (`https://www.youtube.com/@compyDL`, channel id `UCbQf6mox2bMSSDySbVLHsOQ`) for new uploads and flags any that reuse a SOULLOCK clip.

```powershell
py -3.15 tools/compy_watch.py                    # check new uploads (first run: newest 1)
py -3.15 tools/compy_watch.py --latest 3         # first run: newest 3
py -3.15 tools/compy_watch.py --video <VIDEO_ID> # force-check one upload
py -3.15 tools/compy_watch.py --refresh-ref      # rebuild our clip fingerprint cache
```

- Our reference set = every `edit/clips/*.mp4` (hashed at 2 frames/sec, cached in `compy-watch/ref_hashes.json`).
- Each new COMPY upload is downloaded at ≤360p into `compy-watch/tmp/` (deleted after), sampled at 1 frame/sec, and compared with a perceptual dHash of the central gameplay area (HUD/abilities/minimap/chat excluded).
- A clip is flagged only when **≥4 seconds of frames match at a consistent time offset** (median dHash ≤8/64) — one stray lookalike frame can't trigger it. Evidence side-by-side stills go to `compy-watch/reports/`.
- State lives in `compy-watch/state.json` (a failed check never marks an upload as seen; it retries next run). Feed = YouTube RSS (`youtube.com/feeds/videos.xml?channel_id=...`), 15s timeout.
- Outputs: console summary, `compy-watch/latest-report.md`, `compy-watch/last-result.json`, `compy-watch/history.csv` (all gitignored).
- Daily automation: **COMPY daily clip-overlap watch** (cron `0 10 * * *`, America/New_York).
