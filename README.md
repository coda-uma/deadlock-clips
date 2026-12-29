# Deadlock Clips — 90-Day Sprint (100% focus)

## Goal
Build the SOULLOCK Deadlock highlight brand: YouTube long-form compilations + Shorts/TikTok/Reels/X as the discovery layer.
Win condition by Day 90: 1+ channel with real traction (repeat 10k+ view videos or 1k+ subs), first sponsor/affiliate conversations, and an audience that can feed a future Twitch/YouTube channel.

## Market snapshot (verified Dec 20, 2026)
- Steam: ~147k avg concurrent players in Dec (peaked 303k Oct 16, 2026); #7 most played game on Steam.
- Twitch: 11,125 avg viewers last 30 days (+43% vs prior 30), peak 31,962, 7.9M hours watched (+45%).
- Audience is real and growing. Niche has competition, but it is concentrated in long-form compilations and single-streamer channels — short-form vertical is the open lane.

## Competitor recon (what's taken vs. the gap)
| Account | What they do | Takeaway |
|---|---|---|
| **COMPY DEADLOCK (@compyDL) — reference channel** | 6-10 min compilations + Shorts, daily-ish, ~10k-98k views/video (Dec 2026) | The model to study and beat on brand/curation (full breakdown below) |
| supertf clips (YouTube, 107k subs) | Official-style clips for streamer supertf, viral titles | Single-streamer clips channel works; supertf is covered already |
| Blink Deadlock (YouTube) | 8-min curated compilations, 20k-100k+ views, steady weekly | Long-form compilations are established |
| DEADLOCK HIGH (YouTube, 11k subs, 6.1M views) | ~13-min daily-ish compilations, ~17/mo | Volume compilations work but low brand/taste differentiation |
| Deadlock Night Shift | Tournaments + long-form (8h streams) | Esports/events lane, not clips |
| EDL.GG / cravvnn | Esports news + short-form clips + X montages | Proof short clips get 50k-300k on TikTok and 100k+ on X; also a possible client/partner |
| cliplock.gg | Community clip library organized by hero, clean source clips | Useful sourcing tool (check permissions/credit) |

**Our lane:** same two-format engine as COMPY (long-form compilation as the main product, Shorts as the discovery layer), but with SOULLOCK's taste, branding, and cross-platform push (TikTok/Reels/X).

## Reference channel: COMPY DEADLOCK (@compyDL)
Bio: "Daily compy clips from eternus 6 and pro players". Active since at least April 2026 (early videos ~1.2k views, now 10k-98k).

**The formula (verified from channel RSS, Dec 20, 2026):**
- **Long-form compilations (6-10 min):** 15-21 clips per video from 8-15 different streamers. Title format: `[Specific hook] | Deadlock Compy Clips` — e.g. "How a Counterspell Ended the C9 Winstreak" (73.9k), "Yoshi's Naughty List" (98k), "1000$ Tournament BM Backfires" (48.7k), "Silver Wipes the Enemy Team in less than 20 Seconds" (14.1k).
- **Shorts (single clip, vertical):** titled `[Hook] | Deadlock Compy Shorts` — e.g. "Impossible 0.1% Vyper Knife" (31k), "Superman Haze" (38.5k), "Doorman Ragebait" (11.2k).
- **Cadence:** 15 uploads in the last 17 days = 8 long-form + 7 Shorts (about 1 long-form every 2 days + a short every 2-3 days).
- **Description template:** `follow the streamers:` list of Twitch links, then "If you wish to not be featured in my videos please let me know in a comment", then timestamped chapters `[streamer] moment` (long-form only), then `#deadlock #deadlockclips #deadlockhighlights`.
- **Sourcing:** 20+ named streamers reused across videos (mikaels1, eido, goober, crayon_fps, pinnkpawz, zerggyyyy, average, lomein, ashires2, lordnm, cosmetical, oses, range, hootdl, etc.) — multi-streamer pool means no single-relationship bottleneck.
- **Content mix:** pro/Eternus plays, funny moments, hero tech, bugs/exploits, patch-day reactions, tournament drama.
- **Weaknesses to beat:** zero personality/brand beyond the clips, generic thumbnails/titles, no cross-platform/TikTok presence, no community angle. No face, no voice, no editorial POV.

**What SOULLOCK copies:** two-format engine (long-form + Shorts), specific-hook titles, chaptered descriptions, streamer link credits + opt-out line, multi-streamer pool, daily-ish cadence, hero/moment keywords.
**Where SOULLOCK differentiates:** stronger brand identity (brutalist/Y2K type, consistent watermark, thumbnail system), curated "editor's pick" taste, own hooks/commentary framing, cross-post Shorts to TikTok/Reels/X, patch-day speed, community (Discord later).

## Sourcing list
See `sources.csv`. Top Twitch streamers by 30-day watch hours include: MikaelS1, pge4, Lomein, supertf, eido, Surefour, DeadlockNightShift, average, crayon_fps, Lacari, pinnkpawz, Zerggyyyy, eskay, DeathyDL, LordNM, CDNThe3rd, Goober, RangeRns, AShires2, Zerggyyyy.
- X clips: curate manually from a list of Deadlock streamer/pro accounts for now. X API is pay-per-use (~$5 per 1,000 posts read, $70 starter credits); automate only after the channel earns.
- Twitch clips: free official API (clip lookup by game + top clips in window). This is what the future sourcing script will use.

## Clip selection criteria
- **Default queue floor: 100+ views** (`--min-views 100` is now the default in `find_clips.mjs`). It strips dead clips without losing sleep.
- **Duration:** 8-40s window; 15-30s is the sweet spot. Under 10s is only worth it if the moment is loud/clear.
- **Exceptions to the 100-view floor:**
  - Clips under 24h old from a streamer on `sources.csv` (views haven't accumulated yet).
  - Deadlock Night Shift tournament clips — the DLS pool is smaller and under-clipped, so curate by moment, not view count (`--min-views 0`).
- **Views are a floor, not a quality score.** A clip still has to pass the human bar: best moment in the first 1-2s, readable visual, streamer audio clear, no dead air, understandable without context. When in doubt, cut it.
- **Bad-play end-cap:** every long-form ends with one funny/bad-play clip as the retention bait (Lomein/LordNM slot in compilation #1).

## Weekly series: Deadlock Night Shift Thursdays
- **Every Thursday** (day after the DLS tournament): publish a dedicated DLS episode — clips from the DeadlockNightShift channel's tournament broadcast, titled `[Hook] | Deadlock Night Shift Highlights`.
- **Sourcing (repeat weekly):**
  ```powershell
  node tools/find_clips.mjs --broadcaster deadlocknightshift --days 7 --min-views 0 --max-duration 40 --out clips-dls.csv
  ```
  Tested Dec 20: 49 DLS clips in 7 days, 33 under 40s — enough for a full ~6+ min episode before padding.
- **Build:** move picks into `dls-plan.csv` (same columns), then:
  ```powershell
  node tools/make_description.mjs --in dls-plan.csv --out dls-description.txt --title "<Hook> | Deadlock Night Shift Highlights"
  ```
- **Padding rule:** if the DLS cut is under ~5:30 or fewer than 10 clips, stretch with regular-format clips (add rows from the main queue; mark/credit them normally) until 6+ min. DLS clips stay the spine of the episode.
- **Credit/partner:** credit DeadlockNightShift + link their Twitch/YouTube in the description, and DM them once the series is live — it's free promo for their tournament and gives you a weekly anchor format. Avoid reusing a clip in both the main compilation and the Thursday episode in the same week.
- **Outputs:** `clips-dls.csv` (queue), `dls-plan.csv` (edit order), `dls-description.txt` (chapters + links).

## Format spec (v1 — iterate after 20 posts)

### Format A — YouTube long-form compilation (main product)
- 6-9 min, 12-20 clips, 8-15 different streamers per video (model: COMPY).
- Title: `[Specific hook] | SOULLOCK — Deadlock Clips` — name the hero/moment/event; no generic "Deadlock Highlights #12". **No raw curses in titles — bleep them** (`And He Got Hit by a F*cking Parrot | SOULLOCK — Deadlock Clips`); the kit builders reject unbleeped curse words in titles.
- Intro: 0-2s cold open on the best clip; no long branded intro.
- Between clips: clean hard cuts, tiny streamer handle tag on-screen; no long transitions.
- Description (SOULLOCK format, not COMPY's template): `streamers in this one:` with inline `HANDLE — Twitch link` lines, plain-English opt-out ("Your clip's in here and you want it out? Comment — it's gone, no questions."), optional `EDITOR'S PICK →` callout, timestamped chapters `STREAMER — moment` (quote the actual moment), pinned-comment question ("Which clip broke you? Tell me below."), hashtags `#deadlock #deadlockclips #deadlockhighlights`.
- Thumbnail: consistent SOULLOCK template (brutalist/Y2K type, 1 hero + 3-4 word hook).
- Prioritize moments: pro/Eternus plays, funny moments, hero tech, bugs, patch-day firsts, tournament drama.
- **Signature separator idea (SOULLOCK's "no language barrier" bit):** drop 1 non-English clip in as a mid-video palette cleanser (RU/JP/PT/HE/ES streamers) with clean two-line subtitles — original + English translation — burned in. Sets SOULLOCK apart from COMPY (English-only) and taps a huge under-clipped pool (jamside, Oses, SunnyDrive, yamatonjp, OdedSVR, Revolta). Source them with `node tools/find_clips.mjs --lang ru,ja,pt,he,es --days 7`. Keep translations hand-checked (auto-translate mangles game slang); label the segment "SOULLOCK // LOST IN TRANSLATION" or similar.

### Format B — Shorts/TikTok/Reels/X (discovery layer)
- Length: 15-40s. Vertical 1080x1920, one clip per post.
- Cold open: best 1-2 seconds first, no intro.
- Hook on-screen text 3-6 words, specific ("Impossible 0.1% Vyper Knife"), not clickbait slop.
- Credit: @streamer handle on-screen + in caption.
- Branding: consistent small SOULLOCK watermark; visual identity in his taste lane (Y2K/brutalist type).
- Caption: one short line + 3-4 niche hashtags (#deadlock #deadlockclips + hero name).
- No filler outros. Loop the clip where possible. Cross-post the same Short to TikTok, Reels, X.
- **SFX + pacing playbook:** see `SHORTS_STYLE.md` — sparse SFX on the action frame, after dialogue, 0.3–0.8s, 2–3 signature sounds max; reference format + SOULLOCK recipe.

## Cadence & weekly rhythm
- Long-form: 3-4/week (start with 2/week in week 1, ramp to every other day).
- Shorts: 1/day (minimum 5/week), cross-posted to TikTok/Reels/X — **currently on hold until Comp 1 is published; Shorts funnel back to the long-form video.**
- Batch day: pull 60-100 clips from the queue in one sitting (queue 5 min/day); mark ~40 for compilations + ~10 for Shorts.
- Weekly: 2-3 editing sessions; daily 15-min engagement (reply to comments, follow Deadlock accounts, check streamers for permission/opt-outs).
- Source clips from the Twitch clip queue (`tools/find_clips.mjs`) + streamer VODs + X (manual for now).

## KPIs (log every post in clip-log.csv)
- Day 7: any Short over 2k views? Long-form baseline views + average view duration.
- Day 30: any video over 10k views? 100+ subs? Best 3 hooks/thumbnails identified.
- Day 60: repeat 10k+ views? 1k+ subs? 1+ streamer publicly sharing your clip?
- Kill/change rule: if after 8 long-form videos the best is under 2k views, change titles/thumbnails/clip selection — not the niche. If after 90 days no repeat traction, reassess.

## Monetization ladder
1. Months 1-3: $0 expected. Build audience + relationships with streamers.
2. Month 3-6: affiliate codes, small sponsorships (peripherals, gaming gear, services), Twitch Affiliate if streaming under the brand, YouTube/TikTok program revenue.
3. Month 6+: owned audience (Discord, newsletter), deeper sponsor deals, use channel as promo engine for his own Twitch/YouTube and PlaySignal.

## Rules
- Always credit the streamer. Ask mid-size streamers first; many say yes for free promo.
- Never claim ownership of clips; take down on request.
- AI uses: sourcing, transcription, hook/caption variants, scheduling, analytics logging. Human (you) picks the clip and approves the edit/post. No autopilot until a format is proven.

## This week (Week 1) — status Dec 20, 2026
- [x] Set up a Twitch developer app + `TWITCH_CLIENT_ID` / `TWITCH_CLIENT_SECRET` env vars, then run `node tools/find_clips.mjs` (see tools/README.md) — queues pulled (585 main / 230 intl / 33 DLS)
- [ ] Lock handle `@soullockclips` across YouTube, TikTok, X, Reels (display name: SOULLOCK — Deadlock Clips) — unverified; branding assets ready in `~/deadlock-channel/`
- [x] Pick 10 streamers from sources.csv to follow and clip first — 41 in sources.csv; Comp 1 uses 14
- [x] Study 3 recent COMPY long-form videos + 3 Shorts: note hooks, thumbnails, clip order, pacing — formula captured in recon section
- [x] Build compilation #1 (12-15 clips, 6-8 min, 8+ streamers) — edit DONE (16 clips, 14 streamers, 5:27 final Premiere cut; 6:40 roughcut was the pre-trim source-order cut). Not yet published.
- [ ] **Publish Comp 1** — blocked on Google channel verification (links in YouTube description). Waiting on verification; once cleared, build the publish kit (`py -3.15 tools/publish_kit.py --prproj "<SOULLOCK.prproj>" --title "..."`), dry-run `tools/youtube_upload.py`, then upload + schedule (see `tools/README.md`).
- [ ] Start clip-log.csv on post #1
- [ ] DM 3 mid-size streamers: "Yo, I run SOULLOCK, clipping Deadlock plays with full credit — cool if I pull from your clips?"

**Strategy note (Dec 20, 2026):** Shorts are ON HOLD until the full-length Comp 1 is published — Shorts then act as the funnel back to the long-form video. Don't cut/post Shorts first. Long-form leads, Shorts follow.

## Focus rule
- 100% of business hours: this project for 90 days. No side bets, no job applications, no new ventures.
- Depop is parked until the Day 90 review (`../depop-flip/` stays as-is if you ever want it).
- Day 90 decision: scale, change format, or stop — based on the KPIs above, not vibes.
