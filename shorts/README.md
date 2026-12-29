# SOULLOCK Top 3 — Shorts template

Comp-sourced ranking Short: 3 clips from the latest long-form comp, ranked **3 → 2 → 1**, the clips speak for themselves.
Reserved name: **Daily 3** = fresh last-24h clips only. Never mix the two labels.
**Rule (Dec 22, 2026): daily Shorts use FRESH Twitch clips pulled that day (`tools/find_clips.mjs`) — never reuse Comp 1 / old-comp clips.** Top 3 (comp-sourced) only when explicitly asked.
Shorts funnel to the long-form — nothing gets posted until the comp is live, and every end card points back at it.

## Files

| Path | What |
|---|---|
| `tools/make_assets.py` | builds everything in `shorts/assets/` once (fonts copy, overlay PNG, bar PNG, 3 synthesized SFX). No network. |
| `tools/make_short.py` | the renderer. One JSON in → one 1080×1920 MP4 + copy-kit `.txt` out, then ffprobe QC. |
| `shorts/epXX.json` | one episode manifest (the only file you edit per Short). |
| `shorts/out/` | renders + copy kits (gitignored). |

Run with the Python install that has Pillow (the bare `python` alias may be the Store stub — use the real interpreter, e.g. `py -3.15`):

```powershell
py -3.15 tools/make_assets.py                      # once
py -3.15 tools/make_short.py shorts/top3-01.json --dry-run   # timeline + ffmpeg command
py -3.15 tools/make_short.py shorts/top3-01.json             # render + QC
```

## Template (locked)

| Slot | Length | Rules |
|---|---|---|
| #3 clip | 10–15s | full beat: run-up + reaction + laugh/tail; rank "3" shows top-right of the panel; no VO |
| → blur cut | ~0.65s across the join | outgoing clip blurs out over its last 0.30s, incoming clip resolves from blur over its first 0.35s. Gameplay panel blurs; rank number, eyebrow, credit, bars and watermark stay crisp. No text card, no SFX on the transition. |
| #2 clip | 10–20s | rank "2" top-right; include the trigger event and enough lead-in that the reaction makes sense cold |
| → blur cut | ~0.65s | same as above |
| #1 clip | 6–16s | payoff slot — full setup → punchline story; must end on the punchline; rank "1" top-right |
| **Total** | **25–55s** | hard cut on the #1 payoff — **no end card, no outro**; renderer QC fails outside this range (override per episode with `"target_dur": [min, max]`) |

- **Funnel without an end card:** the comp pointer lives in the YouTube description line, the pinned credits/engagement comment, and the short's Related-video attachment (pick the full comp in YouTube Studio).

- **Context over tightness:** every ranked clip must show its own setup — start at the beginning of the beat (not mid-reaction), end after the payoff/laugh. Don't cut a clip so short that a viewer who hasn't seen the comp can't tell what happened. #1 is the only slot that stays as locked once it works.
- No voiceover, no white text cards. The reset between ranks is the blur cut itself. No SFX on transitions or rank changes.
- **SFX kit:** `impact.wav` (clutch hit), `boing.wav` (silly fail), `slide_whistle.wav` (long/absurd fall). Max 2 cues per episode, on the action frame, gain 0.5 (≈ −6 dB under dialogue). If the source audio already sells it, add nothing.
- **Pick logic:** title names the #1 moment; Short's #1 = the comp's opening clip when it's the strongest moment. Only the 3–4 strongest moments per comp get used — the rest stay exclusive to long-form.

## Manifest fields (`shorts/top3-01.json`)

- `clips[]`: `rank` 3/2/1, `src` (normalized file in `edit/clips/`), `streamer` (on-screen credit), `in`/`out` in **source-clip seconds**.
- `transition` (optional): `blur_in` (default 0.35s), `blur_out` (default 0.30s), `sigma` (default 28). Applied automatically at every clip-to-clip join.
- `cards[]` (optional, legacy — off by default): only if you ever want white word cards back: `after_rank`, `eyebrow`, `label`, `seconds`. Omitting `cards` gives the blur cut.
- `sfx[]`: `clip_rank`, `src_time` (source-clip seconds of the hit frame), `file`, `gain`.
- `headline` (optional): 1–2 lines on screen. Not used in Top 3 — the clips + title carry the hook; leave it out.
- `end_card` (optional, off by default): only drawn when `end_seconds` > 0. Fields: `eyebrow`, `main` (1–2 lines), `sub`. Leave both out for a hard end on #1.
- `master_gain_db`: default 3.0 — lifts the mix to about −14 LUFS because silent cards drag the integrated loudness down.
- `copy`: `title`, `caption`, `hashtags`, `description`, `question` → written to `out/<id>_<slug>.txt`. The credits comment is auto-built from `clips[].streamer` (Twitch URL = `twitch.tv/<handle>`; add `"twitch": "..."` per clip or `copy.credits_comment` to override).

## Visual layout (1080×1920 @ 30fps, y from top)

- `#0B0E11` canvas · cyan `#2FE6E0` · magenta `#C13BFF` · off-white `#F2F4F3`. Impact (display) + Consolas Bold (eyebrow/credit/watermark).
- y 484: eyebrow `SOULLOCK // TOP 3` sits as a tag right above the panel. No big headline (if `headline` is supplied it draws at y 262–540 with cyan/magenta chromatic ghosts and pushes the eyebrow back to y 206).
- y 552/1170: cyan→magenta hairlines framing the panel. y 560–1168: gameplay panel (1080×608, full width, full-bleed — no scrim). The current rank number sits top-right inside the panel (Impact 150, cyan/magenta chromatic ghosts + dark border, ~36px from the right edge) and swaps 3 → 2 → 1 at each clip start; no stacked rail.
- y 1196: `@streamer` credit left · `SOULLOCK` watermark right with cyan sparkle.
- All critical text lives in x 50–880, y 200–1500 (Shorts/TikTok UI lives top, bottom and right edge).
- Blur cut: at each clip join the gameplay panel blurs out (last 0.30s) and the next clip resolves from blur (first 0.35s); all text, bars and the rank number are drawn after the blur so they stay sharp.
- White cards (optional, legacy, not used): off-white full bleed, `SOULLOCK // TOP 3` eyebrow top-left, `NO. X` magenta, label capped at 2 lines, gradient bar under `NO. X`.
- End card (optional, not used): `SOULLOCK` wordmark, bar, eyebrow, `FULL COMP ON / THE CHANNEL`, comp stats line.

## Templates (`"template"` in the manifest, or `--template framed|fullbleed`)

- **`framed`** (default) — the Top 3 panel layout described above.
- **`fullbleed`** — CF3-style 9:16 Short: gameplay fills the whole 1080×1920 frame.
  - Source 16:9 clip is cropped to a 9:16 window (default centered; `crop_x` 0..1 moves it) and scaled up. No panel, hairlines, eyebrow or credit row; cards/end card are ignored.
  - Rank number is a floating ghost numeral (cyan/magenta split, black stroke) **centered directly under the in-game score plates** at the top: pops in over 0.12s, holds 0.6s at full strength, then settles to 55%. `rank_y` (default 150) slides it up/down; `rank_pos: [x, y]` pins an explicit corner instead.
  - **Streamer tag** (`@handle`, Consolas Bold 46 with black outline) sits top-left where the numeral used to be, default `[44, 246]`.
  - **Keyhole orb + SOULLOCK mark** sits bottom-right of the gameplay, anchored inside the Shorts-safe zone (right edge x=920, bottom y=1470) so the like/comment column and caption strip don't cover it.
  - Blur cuts stay (gameplay only); rank + name + mark are drawn crisp on top.
  - Tuning lives under `"fullbleed": { ... }` or per clip:
    | key | default | what |
    |---|---|---|
    | `crop_x` / clip `crop_x` | 0.5 | horizontal 9:16 crop window (0 left … 1 right) |
    | `rank_y` | 150 | rank numeral top y (horizontally centered under the score) |
    | `rank_pos` | — | explicit `[x, y]` override instead of under-score centering |
    | `rank_size` | 150 | numeral size |
    | `rank_hold` / `rank_fade` / `rank_rest_alpha` | 0.6 / 0.12 / 0.55 | pop-in, full-strength hold, settled opacity |
    | per-clip `rank_xy` / `rank_hidden` | — | move or hide the numeral for one clip |
    | `name_pos` / `name_size` | `[44, 246]` / 46 | streamer tag top-left position + size |
    | per-clip `name_hidden` | — | hide the streamer tag for one clip |
    | `watermark.right` / `.bottom` / `.opacity` | 920 / 1470 / 0.92 | keyhole mark anchor + opacity |

## Copy kit (`out/<id>_<slug>.txt`)

YouTube Shorts keep credits out of the description: the kit writes a **CREDITS COMMENT (post first, then pin)** with every streamer's `@handle — twitch.tv/...` plus the opt-out line, and a short description. TikTok/Reels/X keep the `@handles` in the caption line (those platforms have no channel comments).

## After every render

1. Watch the file once in a player — check the in/out cuts, the SFX hit frame, and that nothing sits under the platform UI.
2. Tweak the JSON (source seconds stay the same clock you scrub in the player) and re-render; ~1 minute per pass.
3. Log every post in `../clip-log.csv` (one row per platform, `streamer` = all three, `hook` = title, notes = "Top 3 #X, Comp 1 clips NN/NN/NN").
