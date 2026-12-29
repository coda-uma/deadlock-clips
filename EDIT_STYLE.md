# SOULLOCK — edit style profile (learned from Comp 1)

Source of truth: the Comp 1 Premiere project (`~/OneDrive/Documents/Adobe/Premiere Pro/26.0/SOULLOCK.prproj`,
sequence `soullock-comp-1_roughcut`, 21 timeline segments → 16 source clips) measured against the
raw normalized clips in `edit/clips/` + `edit/manifest.json`. Final cut: 326.5 s from a 400.15 s roughcut
(−73.65 s, −18.4%). This profile is what `tools/auto_edit.py` applies to new comps; update it after every
comp the user edits (the diff between auto-trim and the user's final cut is the training signal).

## 1. Per-clip trims (Comp 1, measured)

| Final slot | Streamer | Moment | Raw s | Kept intervals (local source s) | Kept s | Head cut | Tail cut | Mid cut |
|---|---|---|---|---|---|---|---|---|
| 1 | LIGHTBRINGER | and he got hit by a PARROT | 20.17 | 0.25–20.13 | 19.88 | 0.25 | 0.04 | — |
| 2 | eskay | just don't look at me | 28.88 | 0.03–17.43 + 22.41–25.63 | 20.62 | 0.03 | 3.25 | 4.98 |
| 3 | DeadlockNightShift | wow | 15.07 | 0.02–14.23 | 14.22 | 0.02 | 0.84 | — |
| 4 | pge4 | what the fuck just happened to me? | 22.80 | 0.11–7.86 + 14.53–17.68 | 10.90 | 0.11 | 5.12 | 6.67 |
| 5 | pge4 | 0 PR training | 21.75 | 4.38–20.58 | 16.20 | 4.38 | 1.17 | — |
| 6 | hoot | Telepath shot | 18.37 | 1.00–16.51 | 15.52 | 1.00 | 1.86 | — |
| 7 | hoot | WHAT??? | 23.73 | 0.00–17.15 | 17.15 | 0.00 | 6.58 | — |
| 8 | jamside | "cheat" (RU) | 28.48 | 0.05–17.21 | 17.17 | 0.05 | 11.27 | — |
| 9 | pinnkpawz | I LUV U I LUV U | 29.07 | 0.22–28.55 | 28.33 | 0.22 | 0.52 | — |
| 10 | eido | ... | 15.75 | 0.00–15.75 | 15.75 | 0.00 | 0.00 | — |
| 11 | RangeRns | dew lane classic | 31.60 | 0.00–28.45 | 28.45 | 0.00 | 3.15 | — |
| 12 | CF3clips | MLG moment | 29.98 | 0.15–23.27 | 23.12 | 0.15 | 6.71 | — |
| 13 | togetherdl | "massacre" (RU) | 33.67 | 0.00–28.72 | 28.72 | 0.00 | 4.96 | — |
| 14 | Lomein | LOOOL | 29.98 | 0.25–22.80 | 22.55 | 0.25 | 7.18 | — |
| 15 | axl_dl | Impressive, Dimov | 23.42 | 0.00–20.50 | 20.50 | 0.00 | 2.92 | — |
| 16 | LordNM | "just delete the game" | 27.43 | 0.03–27.43 | 27.40 | 0.03 | 0.00 | — |

## 2. Rules distilled

**Pacing / length**
- Final clip length: **10.9–28.7 s**, mean 20.4 s (raw mean 25.0 s). Soft cap **≈28.5 s**: every clip longer
  than 29 s raw was brought to 22–28.7 s kept. Short clips (≤21 s) are kept almost whole.
- Overall trim: ≈18% of the roughcut cut; kept ratio ranges 48%–100% (median ≈83%).

**In / out points**
- **Head:** keep from the very start (trim ≤0.25 s) for 11/16 clips. Only cut head when the clip opens on
  dead air (pge4 #2: 4.5 s of digital silence → starts at 4.38 s) or slow setup (hoot: −1.0 s).
- **Tail:** cut trailing dead air / post-punchline meander. Median tail cut ≈3.2 s, range 0–11.3 s. The cut
  usually lands on the energy drop right after the last real beat (audio dip), not at a round number.
- **Mid jump-cuts:** when a clip drags in the middle, cut the slow span out and keep rolling (eskay −5.0 s,
  pge4 #1 −6.7 s and only 48% kept). No crossfades, no B-roll — straight jump cut.

**Order / structure**
- **Cold open = strongest hook** (the parrot clip was moved from roughcut slot 10 to slot 1). No intro, no logo.
- Roughcut order otherwise mostly preserved; the old opener (axl_dl) slid down to slot 15.
- **Duplicate streamers are grouped adjacent** (pge4 ×2 at slots 4–5, hoot ×2 at 6–7).
- **RU / intl "lost in translation" separator(s) sit mid-video**: 1st RU clip at slot 8/16, 2nd RU at slot 13/16.
- **End cap = rage / bad-play clip** (LordNM "just delete the game" stays last).

**Visual / audio**
- Raw clip picture only: **hard cuts, no SOULLOCK watermark, no on-screen streamer tag, no zoom punches,
  no captions/burned subs, no added music** in the Comp 1 final cut (checked frames across the timeline).
  Streamer subtitles/cam overlays are whatever Twitch baked into the clip.
- Sources pre-normalized to 1080p60 CFR H.264 + AAC 48 kHz, loudness-normalized −16 LUFS by `prepare_edit.mjs`;
  no per-clip gain moves in the Premiere timeline.

**Chapters / copy**
- Moments are hand-written in SOULLOCK's voice, quoting the line ("just delete the game", "0 PR training");
  RU clips tagged `(RU)`; some moments are plain (`wow`, `...`, `LOOOL`).

## 3. What one comp can't teach yet (needs Comp 2+ diffs)
- Exact punchline end-points (semantic — audio-energy dips only approximate it; see §4).
- Whether branding/captions/music get added later (Comp 1 final cut has none).
- Title/thumbnail pairing (not an edit-style property; see THUMBNAIL_PROMPTS.md + publish kit).

## 4. Automation mapping (`tools/auto_edit.py`)
| Style rule | Automated how |
|---|---|
| Pacing cap ≈28.5 s, head a hair, tail to last beat | Audio RMS envelope (ffmpeg PCM, 0.1 s windows): start at first active window (cuts digital-silence intros), end at last active window (after trailing dead-air skip), then cap at 28.5 s on the nearest energy dip |
| Mid jump-cut | Cut interior runs of ≥1.5 s below the dead-air floor when both sides are active |
| Order (cold open / RU mid / end cap) | `--cold-open <rank>`, RU clip placed at middle slot, `--end-cap <rank>` |
| 1080p60, −16 LUFS, hard cuts, no overlays | `prepare_edit.mjs` normalization + ffmpeg frame-accurate concat render (no filters/overlays) |
| Chapters / description / title / thumbnail / upload | `auto_edit.py` → `publish_kit.py` → `make_thumbnail.py` → `youtube_upload.py` |

## 5. Validation on Comp 1 (auto plan vs. the real Premiere trims)

```powershell
py -3.15 tools/auto_edit.py --validate-proj "C:\Users\<you>\OneDrive\Documents\Adobe\Premiere Pro\26.0\SOULLOCK.prproj" --validate-manifest edit\manifest.json --clips edit\clips [--words-json edit\words.json]
```

| Method | Total kept vs actual 326.5 s | Clips within ±0.5 s | Notes |
|---|---|---|---|
| Audio energy only | 378.3 s (+51.8 s, +16%) | 8/16 | nails digital-silence intros/tails and the ≈28.5 s cap; misses semantic tail cuts when music/game audio keeps the envelope loud |
| Energy + Whisper base.en word tail (hybrid, used) | 364.0 s (+37.5 s, +11%) | 9/16 | word end trusted only when the last word ends after 60% of the clip; fixes several tails (LIGHTBRINGER 20.15 vs 20.13, RangeRns 28.35 vs 28.45, pinnkpawz 27.95 vs 28.55) |
| Word timestamps only | 276.7 s (−49.8 s, −15%) | 1/16 | over-cuts: base.en stretches/skips words over music/laughs and non-English audio — not used |

- Comp 2 auto plan (energy only, `edit-comp2/autocut.json`): 382.1 s kept of 488.1 s raw (78%).
- **Known gap:** semantic trim points — punchline end, dead-air-free slow middles that need a jump cut (eskay, pge4 #1), non-English clips (jamside/bezzbash), clips where base.en hallucinates. A stronger ASR model or smarter VAD is the next upgrade; the real learning loop is rerunning the validator on each comp the user edits.
- `--render` renders `<name>_autocut.mp4`; `--trimmed-xml` writes `<name>_trimmed_premiere.xml` (FCP7 XML with the trims baked in as source in/out).
