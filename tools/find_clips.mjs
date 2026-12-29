#!/usr/bin/env node
// Deadlock clip finder — pulls top Twitch clips via the official Helix API.
// Zero dependencies. Needs Node 18+ and TWITCH_CLIENT_ID / TWITCH_CLIENT_SECRET env vars.
//
// Usage:
//   node tools/find_clips.mjs
//   node tools/find_clips.mjs --days 3 --lang en --max-duration 40 --top 20
//   node tools/find_clips.mjs --broadcaster deadlocknightshift --min-views 0 --out clips-dls.csv

import { writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const API = 'https://api.twitch.tv/helix';
const TIMEOUT_MS = 15000;

function parseArgs(argv) {
  const opts = {
    days: 7,
    minViews: 100,
    maxDuration: 60,
    minDuration: 3,
    lang: [],
    excludeLang: [],
    broadcasters: [],
    top: 20,
    maxPages: 10,
    out: path.join(ROOT, 'clips-queue.csv'),
  };
  for (let i = 2; i < argv.length; i++) {
    const key = argv[i];
    const val = argv[i + 1];
    if (!val || val.startsWith('--')) continue;
    switch (key) {
      case '--days': opts.days = Math.min(7, Math.max(1, Number(val) || 7)); i++; break;
      case '--min-views': opts.minViews = Math.max(0, Number(val) || 0); i++; break;
      case '--max-duration': opts.maxDuration = Math.max(1, Number(val) || 60); i++; break;
      case '--min-duration': opts.minDuration = Math.max(0, Number(val) || 0); i++; break;
      case '--lang': opts.lang = String(val).toLowerCase().split(',').map((s) => s.trim()).filter(Boolean); i++; break;
      case '--exclude-lang': opts.excludeLang = String(val).toLowerCase().split(',').map((s) => s.trim()).filter(Boolean); i++; break;
      case '--broadcaster': opts.broadcasters = String(val).toLowerCase().split(',').map((s) => s.trim()).filter(Boolean); i++; break;
      case '--top': opts.top = Math.max(1, Number(val) || 20); i++; break;
      case '--out': opts.out = path.resolve(val); i++; break;
      default: break;
    }
  }
  return opts;
}

function csvCell(value) {
  const s = String(value ?? '');
  return /[",\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
}

// YYYY-MM-DD in the local timezone (falls back to raw prefix if unparseable).
function localDate(iso) {
  const d = new Date(iso ?? '');
  if (Number.isNaN(d.getTime())) return String(iso ?? '').slice(0, 10);
  const two = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
}

async function fetchJson(url, options = {}) {
  let res;
  try {
    res = await fetch(url, { ...options, signal: AbortSignal.timeout(TIMEOUT_MS) });
  } catch (err) {
    throw new Error(`Network error (${err.name})`);
  }
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  try {
    return await res.json();
  } catch {
    throw new Error('Malformed response (not JSON)');
  }
}

async function getAppToken(clientId, clientSecret) {
  const body = new URLSearchParams({
    client_id: clientId,
    client_secret: clientSecret,
    grant_type: 'client_credentials',
  });
  const data = await fetchJson('https://id.twitch.tv/oauth2/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body,
  });
  if (!data || typeof data.access_token !== 'string') {
    throw new Error('Auth response missing access_token');
  }
  return data.access_token;
}

async function main() {
  const opts = parseArgs(process.argv);
  const clientId = process.env.TWITCH_CLIENT_ID;
  const clientSecret = process.env.TWITCH_CLIENT_SECRET;

  if (!clientId || !clientSecret) {
    console.error(
      'Missing TWITCH_CLIENT_ID or TWITCH_CLIENT_SECRET.\n' +
      'See tools/README.md for the 2-minute setup. Do not put secrets in files.'
    );
    process.exit(1);
  }

  let token;
  try {
    token = await getAppToken(clientId, clientSecret);
  } catch (err) {
    console.error(`Twitch auth failed: ${err.message}. Check your Client ID/Secret.`);
    process.exit(1);
  }

  const headers = { 'Client-Id': clientId, Authorization: `Bearer ${token}` };

  let game;
  try {
    const games = await fetchJson(`${API}/games?name=Deadlock`, { headers });
    if (!Array.isArray(games.data) || games.data.length === 0) {
      throw new Error('game "Deadlock" not found');
    }
    game = games.data[0];
  } catch (err) {
    console.error(`Could not look up Deadlock game ID: ${err.message}`);
    process.exit(1);
  }

  const now = new Date();
  const startedAt = new Date(now.getTime() - opts.days * 86400 * 1000);
  const clips = [];
  let lastError = '';

  const fetchAll = async (base) => {
    let cursor = '';
    let page = 0;
    let count = 0;
    while (page < opts.maxPages) {
      page++;
      const url = new URL(base);
      if (cursor) url.searchParams.set('after', cursor);
      let data;
      try {
        data = await fetchJson(url, { headers });
      } catch (err) {
        lastError = err.message;
        break;
      }
      if (!data || !Array.isArray(data.data)) {
        lastError = 'Malformed clips payload';
        break;
      }
      clips.push(...data.data);
      count += data.data.length;
      cursor = data.pagination?.cursor || '';
      if (!cursor || data.data.length === 0) break;
    }
    return count;
  };

  if (opts.broadcasters.length > 0) {
    for (const login of opts.broadcasters) {
      let user;
      try {
        const users = await fetchJson(`${API}/users?login=${encodeURIComponent(login)}`, { headers });
        if (!Array.isArray(users.data) || users.data.length === 0) {
          console.warn(`Streamer not found: ${login}`);
          continue;
        }
        user = users.data[0];
      } catch (err) {
        lastError = err.message;
        continue;
      }
      const base = new URL(`${API}/clips`);
      base.searchParams.set('broadcaster_id', user.id);
      base.searchParams.set('first', '100');
      base.searchParams.set('started_at', startedAt.toISOString());
      base.searchParams.set('ended_at', now.toISOString());
      const n = await fetchAll(base);
      console.log(`  ${user.display_name}: ${n} clip(s) in window`);
    }
  } else {
    const base = new URL(`${API}/clips`);
    base.searchParams.set('game_id', game.id);
    base.searchParams.set('first', '100');
    base.searchParams.set('started_at', startedAt.toISOString());
    base.searchParams.set('ended_at', now.toISOString());
    await fetchAll(base);
  }

  const seenIds = new Set();
  const uniqueClips = clips.filter((c) => {
    const id = c.id || c.url;
    if (!id || seenIds.has(id)) return false;
    seenIds.add(id);
    return true;
  });
  clips.splice(0, clips.length, ...uniqueClips);

  if (clips.length === 0 && lastError) {
    console.error(`Could not fetch clips: ${lastError}`);
    process.exit(1);
  }
  if (clips.length === 0) {
    console.log(`No Deadlock clips found in the last ${opts.days} day(s). Try --days 7.`);
    return;
  }

  const filtered = clips
    .filter((c) => String(c.game_id ?? game.id) === String(game.id))
    .filter((c) => (c.view_count ?? 0) >= opts.minViews)
    .filter((c) => (c.duration ?? 0) >= opts.minDuration && (c.duration ?? 0) <= opts.maxDuration)
    .filter((c) => opts.lang.length === 0 || opts.lang.includes(String(c.language || '').toLowerCase()))
    .filter((c) => !opts.excludeLang.includes(String(c.language || '').toLowerCase()))
    .sort((a, b) => (b.view_count ?? 0) - (a.view_count ?? 0));

  if (filtered.length === 0) {
    console.log(`Fetched ${clips.length} clips but none matched the filters. Loosen --min-views or --max-duration.`);
    return;
  }

  const rows = [
    ['rank', 'picked', 'clip_url', 'streamer', 'title', 'date', 'views', 'duration_sec', 'language', 'created_at', 'thumbnail_url'],
    ...filtered.map((c, idx) => [
      idx + 1,
      '',
      c.url,
      c.broadcaster_name || c.broadcaster_login || '',
      (c.title || '').replace(/\s+/g, ' ').trim(),
      localDate(c.created_at),
      c.view_count ?? 0,
      Math.round(c.duration ?? 0),
      c.language || '',
      c.created_at || '',
      c.thumbnail_url || '',
    ]),
  ];
  const csv = rows.map((r) => r.map(csvCell).join(',')).join('\n') + '\n';
  writeFileSync(opts.out, csv, 'utf8');

  console.log(`Game: ${game.name} (id ${game.id}) | window: last ${opts.days} day(s) | fetched: ${clips.length} | kept: ${filtered.length}`);
  console.log(`Saved queue -> ${opts.out}\n`);
  const label = (s, n) => String(s).padEnd(n).slice(0, n);
  console.log(`${label('#', 3)} ${label('views', 7)} ${label('sec', 4)} ${label('date', 10)} ${label('lang', 5)} ${label('streamer', 18)} title`);
  filtered.slice(0, opts.top).forEach((c, idx) => {
    console.log(
      `${label(idx + 1, 3)} ${label(c.view_count ?? 0, 7)} ${label(Math.round(c.duration ?? 0), 4)} ${label(localDate(c.created_at), 10)} ` +
      `${label(c.language || '', 5)} ${label(c.broadcaster_name || '', 18)} ${(c.title || '').replace(/\s+/g, ' ').slice(0, 70)}`
    );
  });
  if (lastError) console.warn(`\nNote: stopped paginating early (${lastError}).`);
}

main().catch((err) => {
  console.error(`Unexpected failure: ${err.message}`);
  process.exit(1);
});
