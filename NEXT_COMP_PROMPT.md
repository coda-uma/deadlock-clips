# SOULLOCK — new long-form comp (fast-path prompt)

Paste into a fresh session. Details only if a step breaks: `EDIT_STYLE.md`, `tools/README.md`.

```
SOULLOCK new long-form comp (Comp N) in ~/deadlock-clips. Be fast and terse: minimal tool calls, minimal output, no explanations unless asked.

1. Clips: reuse a pull <24h old, else node tools/find_clips.mjs --days 7 --lang en --min-views 100 --out clips-compN.csv (plus --exclude-lang en -> clips-intl-compN.csv). Build edit-compN/candidates.csv from yesterday's unused clips (widen to 2-3 days only if thin): rank, streamer, title, views, seconds, lang, clip_url, intl_flag, compy_result. Drop used clips. Cheap COMPY check = chapter lists in compy-watch/descriptions.json + edit-comp-2-candidates/compy_matches.txt (confirmed match = drop, close = caution).
2. Reply ONLY the ranked shortlist (streamer, title, views, s, lang, URL, clean/flagged) + dropped list with reasons. Stop for my pick.
3. On pick: write compilation-plan-compN.csv (streamer,moment,seconds,twitch_url,clip_url,pick) in edit order: cold open = strongest hook, intl clip mid, embarrassing/bad-play end cap. Run once: node tools/prepare_edit.mjs --plan compilation-plan-compN.csv --out edit-compN --name "SOULLOCK Comp N". Give me edit-compN/soullock-comp-N_roughcut.mp4 (New Sequence From Clip) or clips/ — never the XML.
4. When I send the export (E:\☻ soullock ☻\soullock-comp-N_roughcut.mp4): copy to publish/comp-N/comp-N_LATEST.mp4. Build kit: py -3.15 tools/publish_kit.py --prproj "<SOULLOCK.prproj>" --manifest edit-compN/manifest.json --plan compilation-plan-N.csv --out publish/comp-N --title "<title>". If my saved prproj is stale, detect cuts on the export (audio alignment + scene-cut select='gt(scene,0.25)') and rebuild chapters with publish_kit helpers. Give me title + description (chapters included).
5. Title: 5-8 options from real clip quotes + which clip to move to slot 1 if the best line isn't the opener. Thumbnail: resize my nano-banana image (newest E:\DOWNLOADS\Gemini_Generated_Image_*.jpeg) to 1280x720 JPG <2MB -> publish/comp-N/thumb.jpg (back up old as thumb_old_*).
6. Upload: dry run tools/youtube_upload.py --check, then give me the same command with --go for my PowerShell window (YOUTUBE_CLIENT_ID/SECRET live there; setx if missing).

RULES: never reuse clips in compilation-plan*.csv, dls-plan.csv, shorts/*.json, clip-log.csv. No raw curses in titles. No FCP7 XML (Premiere 26 mangles it). One folder edit-compN/ per comp. Never run heavy jobs (ffmpeg/Whisper/hash) in parallel with prepare_edit. No re-renders, extra files, or rewrites unless I ask. No secrets in files. After my upload: verify video, append clip-log.csv row, update README status.
```
