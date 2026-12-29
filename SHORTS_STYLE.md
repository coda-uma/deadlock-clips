# SOULLOCK Shorts — Reference Format (SFX + pacing playbook)

**Status:** Reference notes only. Shorts stay on hold until Comp 1 is live; then this is the format to test first.
**Source:** Teardown of Rankingvid's *Ranking The Best Skiing Moment* (46s, Dec 2026), a ViewHunt-style ranking Short.

## The one rule
**Source audio and voice do the heavy lifting. SFX are punctuation, not decoration.**

Across 46s there was only **one high-confidence added SFX** (a cartoon spring boing) and two probable cartoon-fall accents. No whoosh on every cut. No ding/pop on every word card or countdown reveal.

## SFX placement rules
1. **Land on the action, not the edit.** Hit the SFX on the visual contact frame (rail pop, collision, ski pop-off, rim hit), not on the cut into the clip.
2. **Wait for a pocket.** Let the line/comms finish, then drop the SFX. Reference: "I got this" ends ~14.86s, boing starts ~14.95s.
3. **Keep it short and front-loaded.** 0.3–0.8s. Sharp transient, fast decay, gone before the next line.
4. **Leave funny source audio clean.** If the line or original sound already sells it, add nothing.
5. **Match the emotional register.** Silly fail → cartoon boing/slide-whistle. Clutch dunk/kill → short hard impact or clean ding. No cinematic trailer booms on a goofy fail.
6. **One SFX per moment.** Don't stack five.
7. **Use quiet beats as a palate cleanser.** Clip → clean word card (voice only) → clip. The reset makes the next clip's audio hit harder.
8. **Keep a small signature kit.** 2–3 recurring effects > ten random ones. Repetition teaches the audience what a sound means.

## Reference SFX map (from the teardown)
| Time | Moment | Sound | Confidence |
|---|---|---|---|
| 14.95–15.6s | Rail-to-flip clip | Cartoon spring **boing** | High |
| 26.7–28.3s | Sneak-attack collision | Cartoon **boing + slide-whistle/fall** | Medium-high |
| 32.8–34.3s | Cartoon fall, skis pop off | **Slide-whistle/cartoon fall** + record-scratch/squeak accent | Medium |
| ~45.0–45.6s | Snow dunk | **Rim clang / dunk impact** | Medium — probably source audio |

- Clip 2's descending/rising whistles (6.2–7.9s) were **source music**, not added SFX.
- Clip 5 (20.5–24.6s) used **"GOOFY AHH BEAT" by Shmovin**.
- No per-word pop/ding or per-cut whoosh was found.

## Reference structure (ranking Short)
- 45–46s, 9 clips ranked 9→1, each clip 2.7–5s.
- Every clip cuts to a white card (1.3–1.9s) showing one word at a time while an AI voice reads the next line.
- Voice starts ~0.2s **before** the card appears — the ear is led into the transition.
- Countdown list on the left; the next rank reveals at the start of each clip.
- No SFX on the list reveal; the voice + pacing carry it.
- Last clip is the payoff (rank #1), then hard end — no outro.

## SOULLOCK version (when Shorts are unblocked)
- Use the same **pacing/SFX discipline**, not Rankingvid's branding or the ViewHunt layout.
- Own the look: SOULLOCK Y2K/brutalist type, Deadlock palette, consistent small watermark, @streamer credit on screen + in caption.
- Signature SFX kit (pick 2–3):
  - **boing / rubber-spring** for whiffs and fails
  - **slide-whistle fall** for long/absurd deaths or falls
  - **short impact or clean ding** for clutch kills, evades, or big plays
- Mix: SFX at roughly speech level or slightly below; never louder than the streamer line you need people to hear.
- Format options:
  - **Single-clip Short (15–40s):** cold open on the best 1–2s → clean payoff → one SFX max on the hit.
  - **Ranking Short (40–50s):** 5–9 clips, rank card/word-card rhythm, voiceover, sparse SFX, #1 last.
- Build it as a reusable template (FFmpeg/Python) so each Short is just clip choices + text + 2–3 SFX cues.
- Log every post in `clip-log.csv`; test this format only after Comp 1 is live and funneling works.

## Numbered series idea — "SOULLOCK Daily 3"
- **Format:** 3 clips ranked **3 → 2 → 1** on a persistent left-side number rail (the one thing worth borrowing from Rankingvid). **Fresh clips only (corrected Dec 22, 2026):** pull NEW clips from Twitch for every post (daily Shorts AND new long-form comps). Do NOT recycle Comp 1 / old-comp clips — "Top 3" (comp-sourced) is a separate label used only on request. Note: "a new SOULLOCK video for today" defaults to the 6–7 min long-form compilation, not a Short. **Exclusions (Dec 22, 2026):** skip any clip we've already used (`compilation-plan*.csv`, `dls-plan.csv`, `shorts/*.json`, `clip-log.csv`) and try to avoid clips COMPY DEADLOCK already used (screen candidates against COMPY's recent uploads with the `compy-watch` fingerprint check before picking).
- **Length:** ~25–35s.
  - Cold open: 1–2s flash of the #1 payoff (optional) or start straight on #3 if #3 is strong enough.
  - #3 clip (4–6s) → word card (~1.5–2s, voiceover line) → #2 clip (4–6s) → word card → #1 clip (best/longest, 6–10s) → hard end + small SOULLOCK end card.
- **Visual:** same title/number rail for every episode; rank number reveals at each clip start. White word card = palate cleanser, not a second TikTok.
- **Voiceover:** one short line per rank, read as the card appears; starts ~0.2s before the card.
- **SFX:** same rule as above — 2–3 signature sounds max, on the hit frame, never on every cut.
- **Title:** name the actual #1 moment, not "Top 3 Deadlock Clips of the Day" (generic title = no click + repetitive-content flag). Pattern: `[#1 moment hook] | SOULLOCK Daily 3`.
- **Workflow (daily):** run `node tools/find_clips.mjs --days 1 --min-views 100 --max-duration 40 --out clips-daily.csv` → shortlist by title/views → download + normalize with yt-dlp/ffmpeg → transcribe/frame-check → pick 3 → rank 3 → 2 → 1 → render with `tools/make_short.py` (manifest `shorts/daily-XX.json`, series "SOULLOCK Daily 3"). Never fall back to old Comp 1 clips.
- **Fresh-queue fallback:** pull 5–8 candidates → pick 3 → order by "would a Deadlock player send this to a friend?" Skip a day rather than pad with mid clips.
- **Supply math:** comp-sourced Shorts cost ~10 min each. Don't drain the whole comp into Shorts: use the 3–4 strongest moments and keep the rest exclusive to long-form. Fresh Daily 3 = 21 clips/week; keep those out of compilations for at least 7 days. Log every use in `clip-log.csv`.
- **Names to test:** SOULLOCK Daily 3 / The Daily Three / SOULLOCK Top 3. Pick one and keep it.
